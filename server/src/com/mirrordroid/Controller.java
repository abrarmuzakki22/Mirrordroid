// server/src/com/mirrordroid/Controller.java
// Reads control messages from the desktop client and injects input events.
// Implements the control protocol defined in PROTOCOL.md.

package com.mirrordroid;

import android.os.SystemClock;
import android.view.InputDevice;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;
import android.view.MotionEvent;

import android.net.LocalSocket;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;

/**
 * Controller reads binary control messages from the client socket and injects
 * them as Android InputEvents via the Device's InputManager reflection wrapper.
 *
 * Runs on its own thread. Also handles the reverse channel (server → client)
 * for clipboard sync and rotation notifications.
 */
public class Controller implements Runnable {

    // Control message types (client → server)
    private static final int TYPE_INJECT_KEYCODE = 0;
    private static final int TYPE_INJECT_TEXT = 1;
    private static final int TYPE_INJECT_TOUCH = 2;
    private static final int TYPE_INJECT_SCROLL = 3;
    private static final int TYPE_BACK_OR_SCREEN_ON = 4;
    private static final int TYPE_EXPAND_NOTIFICATION_PANEL = 5;
    private static final int TYPE_COLLAPSE_NOTIFICATION_PANEL = 6;
    private static final int TYPE_SET_CLIPBOARD = 7;
    private static final int TYPE_SET_SCREEN_POWER_MODE = 8;
    private static final int TYPE_ROTATE_DEVICE = 9;

    // Reverse channel types (server → client)
    private static final int REVERSE_TYPE_CLIPBOARD = 0;
    private static final int REVERSE_TYPE_DEVICE_ROTATED = 1;
    private static final int REVERSE_TYPE_SCREEN_POWER_STATE = 2;

    // Limits
    private static final int MAX_TEXT_LENGTH = 300;
    private static final int MAX_CLIPBOARD_SIZE = 262_144; // 256 KiB

    private final LocalSocket socket;
    private final Device device;
    private final InputStream input;
    private final OutputStream output;
    private int screenWidth;
    private int screenHeight;
    private volatile boolean running = true;

    // For MotionEvent creation
    private long lastTouchDown = 0;
    private static final int POINTER_ID_MOUSE = 0;

    private static class ActivePointer {
        int id;
        float x;
        float y;
        float pressure;
        ActivePointer(int id, float x, float y, float pressure) {
            this.id = id;
            this.x = x;
            this.y = y;
            this.pressure = pressure;
        }
    }
    private final java.util.List<ActivePointer> activePointers = new java.util.ArrayList<>();

    public Controller(StreamConnection conn, Device device,
                      int screenWidth, int screenHeight) throws IOException {
        this.socket = null;
        this.device = device;
        this.screenWidth = screenWidth;
        this.screenHeight = screenHeight;
        this.input = conn.getInputStream();
        this.output = conn.getOutputStream();
    }

    public Controller(LocalSocket socket, Device device,
                      int screenWidth, int screenHeight) throws IOException {
        this.socket = socket;
        this.device = device;
        this.screenWidth = screenWidth;
        this.screenHeight = screenHeight;
        this.input = socket.getInputStream();
        this.output = socket.getOutputStream();
    }

    @Override
    public void run() {
        System.out.println("[MirrorDroid] Controller started.");
        device.setScreenPowerListener(() -> sendScreenPowerState(2));
        try {
            while (running) {
                int type = readByte();
                if (type < 0) {
                    System.out.println("[MirrorDroid] Control socket closed.");
                    break;
                }
                handleMessage(type);
            }
        } catch (IOException e) {
            System.out.println("[MirrorDroid] Control connection lost: " + e.getMessage());
        } catch (Exception e) {
            System.err.println("[MirrorDroid] Controller error: " + e);
            e.printStackTrace();
        } finally {
            running = false;
            device.setScreenPowerListener(null);
            System.out.println("[MirrorDroid] Controller stopped.");
        }
    }

    private void handleMessage(int type) throws IOException {
        switch (type) {
            case TYPE_INJECT_KEYCODE:
                handleInjectKeycode();
                break;
            case TYPE_INJECT_TEXT:
                handleInjectText();
                break;
            case TYPE_INJECT_TOUCH:
                handleInjectTouch();
                break;
            case TYPE_INJECT_SCROLL:
                handleInjectScroll();
                break;
            case TYPE_BACK_OR_SCREEN_ON:
                handleBackOrScreenOn();
                break;
            case TYPE_EXPAND_NOTIFICATION_PANEL:
                handleExpandNotificationPanel();
                break;
            case TYPE_COLLAPSE_NOTIFICATION_PANEL:
                handleCollapseNotificationPanel();
                break;
            case TYPE_SET_CLIPBOARD:
                handleSetClipboard();
                break;
            case TYPE_SET_SCREEN_POWER_MODE:
                handleSetScreenPowerMode();
                break;
            case TYPE_ROTATE_DEVICE:
                handleRotateDevice();
                break;
            default:
                System.err.println("[MirrorDroid] Unknown control message type: " + type);
                // Protocol says: drop unknown messages. But we can't know the
                // length, so we have to close the connection.
                running = false;
                break;
        }
    }

    // --- Message handlers ---

    private void handleInjectKeycode() throws IOException {
        // 1 byte action + 4 bytes keycode + 4 bytes repeat + 4 bytes metastate = 13 bytes
        byte[] data = readExact(13);
        ByteBuffer buf = ByteBuffer.wrap(data);
        int action = buf.get() & 0xFF;
        int keycode = buf.getInt();
        int repeat = buf.getInt();
        int metaState = buf.getInt();

        long now = SystemClock.uptimeMillis();
        KeyEvent event = new KeyEvent(now, now, action, keycode, repeat, metaState,
                KeyCharacterMap.VIRTUAL_KEYBOARD, 0, 0,
                InputDevice.SOURCE_KEYBOARD);

        if (!device.injectInputEvent(event)) {
            System.err.println("[MirrorDroid] Failed to inject keycode: " + keycode);
        }
    }

    private void handleInjectText() throws IOException {
        // 4 bytes length + text
        byte[] lenData = readExact(4);
        int length = ByteBuffer.wrap(lenData).getInt();

        if (length <= 0 || length > MAX_TEXT_LENGTH) {
            if (length > 0) {
                // Skip the data
                readExact(Math.min(length, MAX_TEXT_LENGTH * 2));
            }
            return;
        }

        byte[] textData = readExact(length);
        String text = new String(textData, StandardCharsets.UTF_8);

        // Inject each character as a key event
        char[] chars = text.toCharArray();
        for (char c : chars) {
            // Use KeyCharacterMap to find the keycode for this character
            KeyEvent[] events = KeyCharacterMap.load(
                    KeyCharacterMap.VIRTUAL_KEYBOARD).getEvents(new char[]{c});
            if (events != null) {
                for (KeyEvent event : events) {
                    device.injectInputEvent(event);
                }
            }
        }
    }

    private void handleInjectTouch() throws IOException {
        // 1 action + 8 pointer_id + 4 x + 4 y + 2 screen_w + 2 screen_h +
        // 2 pressure + 4 buttons = 27 bytes
        byte[] data = readExact(27);
        ByteBuffer buf = ByteBuffer.wrap(data);

        int action = buf.get() & 0xFF;
        long pointerId = buf.getLong();
        int x = buf.getInt();
        int y = buf.getInt();
        int clientWidth = buf.getShort() & 0xFFFF;
        int clientHeight = buf.getShort() & 0xFFFF;
        int pressure = buf.getShort() & 0xFFFF;
        int buttons = buf.getInt();

        // Ensure we scale to the real physical display digitizer dimensions
        int targetWidth = screenWidth;
        int targetHeight = screenHeight;
        try {
            android.graphics.Point phys = device.getLogicalDimensions();
            if (phys != null && phys.x > 0 && phys.y > 0) {
                targetWidth = phys.x;
                targetHeight = phys.y;
            }
        } catch (Throwable ignored) {}

        // Scale coordinates from client video size to physical device screen size
        if (clientWidth > 0 && clientHeight > 0) {
            x = (int) Math.round((double) x * targetWidth / clientWidth);
            y = (int) Math.round((double) y * targetHeight / clientHeight);
        }

        // Clamp coordinates
        x = Math.max(0, Math.min(x, targetWidth - 1));
        y = Math.max(0, Math.min(y, targetHeight - 1));

        float pressureFloat = pressure / 65535.0f;
        int pid = (int) (pointerId & 0xF);

        int pIndex = -1;
        for (int i = 0; i < activePointers.size(); i++) {
            if (activePointers.get(i).id == pid) {
                pIndex = i;
                break;
            }
        }

        long now = SystemClock.uptimeMillis();
        int eventAction;

        if (action == MotionEvent.ACTION_DOWN) {
            if (activePointers.isEmpty()) {
                lastTouchDown = now;
                eventAction = MotionEvent.ACTION_DOWN;
                activePointers.add(new ActivePointer(pid, x, y, pressureFloat));
            } else {
                if (pIndex < 0) {
                    activePointers.add(new ActivePointer(pid, x, y, pressureFloat));
                    pIndex = activePointers.size() - 1;
                } else {
                    ActivePointer p = activePointers.get(pIndex);
                    p.x = x;
                    p.y = y;
                    p.pressure = pressureFloat;
                }
                eventAction = MotionEvent.ACTION_POINTER_DOWN | (pIndex << MotionEvent.ACTION_POINTER_INDEX_SHIFT);
            }
        } else if (action == MotionEvent.ACTION_MOVE) {
            eventAction = MotionEvent.ACTION_MOVE;
            if (pIndex >= 0) {
                ActivePointer p = activePointers.get(pIndex);
                p.x = x;
                p.y = y;
                p.pressure = pressureFloat;
            } else {
                activePointers.add(new ActivePointer(pid, x, y, pressureFloat));
            }
        } else if (action == MotionEvent.ACTION_UP) {
            if (activePointers.size() <= 1) {
                eventAction = MotionEvent.ACTION_UP;
            } else {
                if (pIndex < 0) pIndex = 0;
                eventAction = MotionEvent.ACTION_POINTER_UP | (pIndex << MotionEvent.ACTION_POINTER_INDEX_SHIFT);
            }
        } else {
            eventAction = action;
        }

        int count = activePointers.size();
        if (count == 0) {
            count = 1;
            activePointers.add(new ActivePointer(pid, x, y, pressureFloat));
        }

        MotionEvent.PointerProperties[] props = new MotionEvent.PointerProperties[count];
        MotionEvent.PointerCoords[] coords = new MotionEvent.PointerCoords[count];
        for (int i = 0; i < count; i++) {
            ActivePointer p = activePointers.get(i);
            props[i] = new MotionEvent.PointerProperties();
            props[i].id = p.id;
            props[i].toolType = MotionEvent.TOOL_TYPE_FINGER;

            coords[i] = new MotionEvent.PointerCoords();
            coords[i].x = p.x;
            coords[i].y = p.y;
            coords[i].pressure = p.pressure;
            coords[i].size = 1.0f;
        }

        MotionEvent event = MotionEvent.obtain(
                lastTouchDown, now, eventAction, count, props, coords,
                0, buttons, 1.0f, 1.0f,
                -1, 0, InputDevice.SOURCE_TOUCHSCREEN, 0);

        if (!device.injectInputEvent(event)) {
            System.err.println("[MirrorDroid] Failed to inject touch (pointers=" + count + ") at " + x + "," + y);
        }
        event.recycle();

        if (action == MotionEvent.ACTION_UP) {
            if (activePointers.size() <= 1) {
                activePointers.clear();
            } else if (pIndex >= 0 && pIndex < activePointers.size()) {
                activePointers.remove(pIndex);
            }
        }
    }

    private void handleInjectScroll() throws IOException {
        // 4 x + 4 y + 2 screen_w + 2 screen_h + 4 h_scroll + 4 v_scroll + 4 buttons = 24 bytes
        byte[] data = readExact(24);
        ByteBuffer buf = ByteBuffer.wrap(data);

        int x = buf.getInt();
        int y = buf.getInt();
        int clientWidth = buf.getShort() & 0xFFFF;
        int clientHeight = buf.getShort() & 0xFFFF;
        int hScroll = buf.getInt();
        int vScroll = buf.getInt();
        int buttons = buf.getInt();

        // Ensure we scale to the real physical display digitizer dimensions
        int targetWidth = screenWidth;
        int targetHeight = screenHeight;
        try {
            android.graphics.Point phys = device.getLogicalDimensions();
            if (phys != null && phys.x > 0 && phys.y > 0) {
                targetWidth = phys.x;
                targetHeight = phys.y;
            }
        } catch (Throwable ignored) {}

        // Scale coordinates to actual device digitizer
        if (clientWidth > 0 && clientHeight > 0) {
            x = (int) Math.round((double) x * targetWidth / clientWidth);
            y = (int) Math.round((double) y * targetHeight / clientHeight);
        }

        // Clamp coordinates within active screen
        x = Math.max(0, Math.min(x, targetWidth - 1));
        y = Math.max(0, Math.min(y, targetHeight - 1));

        // Convert fixed-point 16.16 to float
        float hScrollFloat = hScroll / 65536.0f;
        float vScrollFloat = vScroll / 65536.0f;

        if (Math.abs(vScrollFloat) < 0.01f && Math.abs(hScrollFloat) < 0.01f) {
            return;
        }

        long now = SystemClock.uptimeMillis();

        // Native ACTION_SCROLL with SOURCE_MOUSE (scrcpy-compatible)
        // Never injects touch down/up, completely preventing false clicks on screen elements.
        try {
            MotionEvent.PointerProperties[] props = new MotionEvent.PointerProperties[1];
            props[0] = new MotionEvent.PointerProperties();
            props[0].id = 0;
            props[0].toolType = MotionEvent.TOOL_TYPE_MOUSE;

            MotionEvent.PointerCoords[] coords = new MotionEvent.PointerCoords[1];
            coords[0] = new MotionEvent.PointerCoords();
            coords[0].x = x;
            coords[0].y = y;
            coords[0].pressure = 1.0f;
            coords[0].size = 1.0f;
            coords[0].setAxisValue(MotionEvent.AXIS_HSCROLL, hScrollFloat);
            coords[0].setAxisValue(MotionEvent.AXIS_VSCROLL, vScrollFloat);

            MotionEvent event = MotionEvent.obtain(
                    lastTouchDown, now, MotionEvent.ACTION_SCROLL, 1, props, coords,
                    0, buttons, 1.0f, 1.0f,
                    0, 0, InputDevice.SOURCE_MOUSE, 0);

            device.injectInputEvent(event);
            event.recycle();
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] Failed to inject scroll: " + t.getMessage());
        }
    }

    private void injectSwipe(int startX, int startY, int endX, int endY, int steps) {
        long downTime = SystemClock.uptimeMillis();
        long now = downTime;

        MotionEvent.PointerProperties[] props = new MotionEvent.PointerProperties[1];
        props[0] = new MotionEvent.PointerProperties();
        props[0].id = 0;
        props[0].toolType = MotionEvent.TOOL_TYPE_FINGER;

        MotionEvent.PointerCoords[] coords = new MotionEvent.PointerCoords[1];
        coords[0] = new MotionEvent.PointerCoords();
        coords[0].x = startX;
        coords[0].y = startY;
        coords[0].pressure = 1.0f;
        coords[0].size = 1.0f;

        // ACTION_DOWN
        MotionEvent downEvent = MotionEvent.obtain(
                downTime, now, MotionEvent.ACTION_DOWN, 1, props, coords,
                0, 0, 1.0f, 1.0f, 0, 0, InputDevice.SOURCE_TOUCHSCREEN, 0);
        device.injectInputEvent(downEvent);
        downEvent.recycle();

        // 8 to 10 interpolation steps with 15ms sleep = 120-150ms total duration.
        // Exceeds ViewConfiguration.getTapTimeout() (100ms) and provides genuine fling velocity!
        if (steps < 8) steps = 8;
        for (int i = 1; i <= steps; i++) {
            SystemClock.sleep(15);
            now = SystemClock.uptimeMillis();
            // Ease-out curve for natural finger flick physics
            float t = (float) i / steps;
            float progress = (float) Math.sin(t * (Math.PI / 2.0));
            coords[0].x = startX + (int) ((endX - startX) * progress);
            coords[0].y = startY + (int) ((endY - startY) * progress);

            MotionEvent moveEvent = MotionEvent.obtain(
                    downTime, now, MotionEvent.ACTION_MOVE, 1, props, coords,
                    0, 0, 1.0f, 1.0f, 0, 0, InputDevice.SOURCE_TOUCHSCREEN, 0);
            device.injectInputEvent(moveEvent);
            moveEvent.recycle();
        }

        // ACTION_UP
        SystemClock.sleep(15);
        now = SystemClock.uptimeMillis();
        MotionEvent upEvent = MotionEvent.obtain(
                downTime, now, MotionEvent.ACTION_UP, 1, props, coords,
                0, 0, 1.0f, 1.0f, 0, 0, InputDevice.SOURCE_TOUCHSCREEN, 0);
        device.injectInputEvent(upEvent);
        upEvent.recycle();
    }

    private void handleBackOrScreenOn() throws IOException {
        byte[] data = readExact(1);
        int action = data[0] & 0xFF;
        // Inject BACK key
        long now = SystemClock.uptimeMillis();
        KeyEvent event = new KeyEvent(now, now, action, KeyEvent.KEYCODE_BACK, 0, 0,
                KeyCharacterMap.VIRTUAL_KEYBOARD, 0, 0,
                InputDevice.SOURCE_KEYBOARD);
        device.injectInputEvent(event);
    }

    private void handleExpandNotificationPanel() {
        // Use StatusBarManager via reflection
        try {
            Class<?> sbmClass = Class.forName("android.app.StatusBarManager");
            // Get the service
            Object statusBarManager = Class.forName("android.os.ServiceManager")
                    .getMethod("getService", String.class)
                    .invoke(null, "statusbar");
            if (statusBarManager != null) {
                Class<?> stubClass = Class.forName(
                        "com.android.internal.statusbar.IStatusBarService$Stub");
                Object service = stubClass.getMethod("asInterface",
                        android.os.IBinder.class).invoke(null, statusBarManager);
                service.getClass().getMethod("expandNotificationsPanel")
                        .invoke(service);
            }
        } catch (Exception e) {
            System.err.println("[MirrorDroid] Failed to expand notifications: " + e);
        }
    }

    private void handleCollapseNotificationPanel() {
        try {
            Object statusBarManager = Class.forName("android.os.ServiceManager")
                    .getMethod("getService", String.class)
                    .invoke(null, "statusbar");
            if (statusBarManager != null) {
                Class<?> stubClass = Class.forName(
                        "com.android.internal.statusbar.IStatusBarService$Stub");
                Object service = stubClass.getMethod("asInterface",
                        android.os.IBinder.class).invoke(null, statusBarManager);
                service.getClass().getMethod("collapsePanels").invoke(service);
            }
        } catch (Exception e) {
            System.err.println("[MirrorDroid] Failed to collapse notifications: " + e);
        }
    }

    private void handleSetClipboard() throws IOException {
        byte[] header = readExact(5); // 1 paste + 4 length
        ByteBuffer buf = ByteBuffer.wrap(header);
        boolean paste = buf.get() != 0;
        int length = buf.getInt();

        if (length < 0 || length > MAX_CLIPBOARD_SIZE) {
            if (length > 0 && length <= MAX_CLIPBOARD_SIZE * 2) {
                readExact(length); // consume and discard
            }
            return;
        }

        if (length > 0) {
            byte[] textData = readExact(length);
            String text = new String(textData, StandardCharsets.UTF_8);
            Clipboard.setClipboard(text, paste);
        }
    }

    private void handleSetScreenPowerMode() throws IOException {
        byte[] data = readExact(1);
        final int mode = data[0] & 0xFF;
        Thread worker = new Thread(() -> device.setScreenPowerMode(mode), "screen-power-worker");
        worker.setDaemon(true);
        worker.start();
    }

    private void handleRotateDevice() {
        System.out.println("[MirrorDroid] Rotate device requested.");
        device.rotateDevice();
    }

    public void setScreenDimensions(int width, int height) {
        this.screenWidth = width;
        this.screenHeight = height;
    }

    // --- Reverse channel (server → client) ---


    public void sendScreenPowerState(int mode) {
        try {
            byte[] payload = new byte[]{(byte) REVERSE_TYPE_SCREEN_POWER_STATE, (byte) mode};
            synchronized (output) {
                output.write(payload);
                output.flush();
            }
        } catch (IOException e) {
            System.err.println("[MirrorDroid] Failed to send screen power state: " + e);
        }
    }

    /**
     * Sends a DEVICE_ROTATED message to the client.
     */
    public void sendDeviceRotated(int width, int height) {
        try {
            ByteBuffer buf = ByteBuffer.allocate(5);
            buf.put((byte) REVERSE_TYPE_DEVICE_ROTATED);
            buf.putShort((short) width);
            buf.putShort((short) height);

            synchronized (output) {
                output.write(buf.array());
                output.flush();
            }
        } catch (IOException e) {
            System.err.println("[MirrorDroid] Failed to send rotation: " + e);
        }
    }

    /**
     * Sends a CLIPBOARD message to the client.
     */
    public void sendClipboard(String text) {
        try {
            byte[] textBytes = text.getBytes(StandardCharsets.UTF_8);
            int length = Math.min(textBytes.length, MAX_CLIPBOARD_SIZE);

            ByteBuffer buf = ByteBuffer.allocate(5 + length);
            buf.put((byte) REVERSE_TYPE_CLIPBOARD);
            buf.putInt(length);
            buf.put(textBytes, 0, length);

            synchronized (output) {
                output.write(buf.array());
                output.flush();
            }
        } catch (IOException e) {
            System.err.println("[MirrorDroid] Failed to send clipboard: " + e);
        }
    }

    // --- I/O helpers ---

    private int readByte() throws IOException {
        return input.read();
    }

    /**
     * Reads exactly `n` bytes from the input stream.
     * Handles partial reads (TCP fragmentation).
     */
    private byte[] readExact(int n) throws IOException {
        byte[] data = new byte[n];
        int offset = 0;
        while (offset < n) {
            int read = input.read(data, offset, n - offset);
            if (read < 0) {
                throw new IOException("Unexpected end of stream (needed "
                        + n + " bytes, got " + offset + ")");
            }
            offset += read;
        }
        return data;
    }

    public void stop() {
        running = false;
        try {
            socket.close();
        } catch (IOException e) {
            // Ignore
        }
    }
}
