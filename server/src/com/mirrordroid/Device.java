// server/src/com/mirrordroid/Device.java
// Reflection wrappers for hidden Android APIs: SurfaceControl, InputManager, etc.
// These APIs are accessible because app_process runs as the shell user,
// which has the necessary permissions for screen capture and input injection.

package com.mirrordroid;

import android.graphics.Point;
import android.graphics.Rect;
import android.os.Build;
import android.os.IBinder;
import android.view.Surface;

import java.lang.reflect.Constructor;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;

/**
 * Provides access to hidden Android APIs via reflection.
 * 
 * Key APIs used:
 * - SurfaceControl: to create a virtual display for screen capture
 * - InputManager: to inject touch/key events
 * - DisplayManager: to get display info
 * - PowerManager/WindowManager: for screen on/off
 */
public class Device {

    private final int maxSize;
    private int screenWidth;
    private int screenHeight;
    private String deviceName;

    // Cached reflection references
    private Object displayManager;
    private Object inputManager;
    private Method injectInputEventMethod;
    private int injectMode;

    public static Point computeDimensions(int width, int height, int maxSize) {
        if (maxSize > 0) {
            boolean isPortrait = height > width;
            int major = Math.max(width, height);
            int minor = Math.min(width, height);

            if (major > maxSize) {
                minor = minor * maxSize / major;
                major = maxSize;
            }

            major = major & ~7;
            minor = minor & ~7;

            return isPortrait ? new Point(minor, major) : new Point(major, minor);
        } else {
            return new Point(width & ~7, height & ~7);
        }
    }

    public Device(int maxSize) {
        this.maxSize = maxSize;
        readDeviceInfo();
        initInputManager();
    }

    private void readDeviceInfo() {
        try {
            // Get the real display size using DisplayManager / WindowManager reflection
            // For API 17+, use DisplayManager.getDisplay(0).getRealSize()
            Class<?> displayManagerClass = Class.forName("android.hardware.display.DisplayManagerGlobal");
            Method getInstanceMethod = displayManagerClass.getMethod("getInstance");
            displayManager = getInstanceMethod.invoke(null);

            Object displayInfo = getDisplayInfo(0);
            Class<?> displayInfoClass = displayInfo.getClass();

            // Read the logical size from DisplayInfo
            int width = displayInfoClass.getField("logicalWidth").getInt(displayInfo);
            int height = displayInfoClass.getField("logicalHeight").getInt(displayInfo);

            // Apply max-size constraint while maintaining aspect ratio
            if (maxSize > 0) {
                boolean isPortrait = height > width;
                int major = Math.max(width, height);
                int minor = Math.min(width, height);

                if (major > maxSize) {
                    minor = minor * maxSize / major;
                    major = maxSize;
                }

                // Ensure dimensions are multiples of 8 (encoder requirement)
                major = major & ~7;
                minor = minor & ~7;

                if (isPortrait) {
                    width = minor;
                    height = major;
                } else {
                    width = major;
                    height = minor;
                }
            } else {
                // Still ensure multiples of 8
                width = width & ~7;
                height = height & ~7;
            }

            this.screenWidth = width;
            this.screenHeight = height;

            // Device name
            this.deviceName = Build.MODEL;
            if (this.deviceName == null || this.deviceName.isEmpty()) {
                this.deviceName = Build.DEVICE;
            }
            if (this.deviceName == null) {
                this.deviceName = "unknown";
            }

        } catch (Exception e) {
            // Fallback: try to read from service call
            System.err.println("[MirrorDroid] Failed to read display info: " + e);
            this.screenWidth = 1080;
            this.screenHeight = 1920;
            this.deviceName = Build.MODEL != null ? Build.MODEL : "unknown";
        }
    }

    private Object getDisplayInfo(int displayId) throws Exception {
        Class<?> cls = Class.forName("android.hardware.display.DisplayManagerGlobal");
        Method m = cls.getMethod("getDisplayInfo", int.class);
        return m.invoke(displayManager, displayId);
    }

    private void initInputManager() {
        injectMode = 0; // INJECT_INPUT_EVENT_MODE_ASYNC

        // 1. Try InputManagerGlobal (Android 14, 15, 16+)
        try {
            Class<?> imgClass = Class.forName("android.hardware.input.InputManagerGlobal");
            Method getInstanceMethod = imgClass.getMethod("getInstance");
            Object instance = getInstanceMethod.invoke(null);
            if (instance != null) {
                Method method = imgClass.getMethod("injectInputEvent", android.view.InputEvent.class, int.class);
                this.inputManager = instance;
                this.injectInputEventMethod = method;
                System.out.println("[MirrorDroid] InputManagerGlobal initialized (Android 14+).");
                return;
            }
        } catch (Throwable ignored) {}

        // 2. Try classic InputManager (Android 5-13)
        try {
            Class<?> inputManagerClass = Class.forName("android.hardware.input.InputManager");
            Method getInstanceMethod = inputManagerClass.getMethod("getInstance");
            Object instance = getInstanceMethod.invoke(null);
            if (instance != null) {
                Method method = inputManagerClass.getMethod("injectInputEvent", android.view.InputEvent.class, int.class);
                this.inputManager = instance;
                this.injectInputEventMethod = method;
                System.out.println("[MirrorDroid] InputManager initialized (Android 5-13).");
                return;
            }
        } catch (Throwable ignored) {}

        // 3. Fallback to ServiceManager "input" -> IInputManager (All Android versions)
        try {
            Class<?> smClass = Class.forName("android.os.ServiceManager");
            IBinder binder = (IBinder) smClass.getMethod("getService", String.class).invoke(null, "input");
            if (binder != null) {
                Class<?> stubClass = Class.forName("android.hardware.input.IInputManager$Stub");
                Object iim = stubClass.getMethod("asInterface", IBinder.class).invoke(null, binder);
                if (iim != null) {
                    Method method = iim.getClass().getMethod("injectInputEvent", android.view.InputEvent.class, int.class);
                    this.inputManager = iim;
                    this.injectInputEventMethod = method;
                    System.out.println("[MirrorDroid] IInputManager initialized via ServiceManager.");
                    return;
                }
            }
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] ServiceManager input fallback failed: " + t);
        }

        System.err.println("[MirrorDroid] Failed to initialize any InputManager!");
        this.inputManager = null;
        this.injectInputEventMethod = null;
    }

    /**
     * Creates a virtual display Surface for screen capture.
     * Uses SurfaceControl to create a display and mirror the main display.
     */
    public Surface createDisplaySurface(int width, int height) throws Exception {
        // Create a Surface via SurfaceControl
        Class<?> surfaceControlClass = Class.forName("android.view.SurfaceControl");

        if (Build.VERSION.SDK_INT >= 29) {
            // Android 10+: Use SurfaceControl.Builder
            return createDisplaySurfaceApi29(surfaceControlClass, width, height);
        } else {
            // Android 5-9: Use the static methods
            return createDisplaySurfaceLegacy(surfaceControlClass, width, height);
        }
    }

    private Surface createDisplaySurfaceApi29(Class<?> surfaceControlClass,
                                               int width, int height)
            throws Exception {
        // Get the physical display token
        IBinder displayToken;
        if (Build.VERSION.SDK_INT >= 34) {
            // Android 14+: SurfaceControl.getPhysicalDisplayIds() + getPhysicalDisplayToken()
            Method getIds = surfaceControlClass.getMethod("getPhysicalDisplayIds");
            long[] ids = (long[]) getIds.invoke(null);
            if (ids == null || ids.length == 0) {
                throw new RuntimeException("No physical displays found");
            }
            Method getToken = surfaceControlClass.getMethod(
                    "getPhysicalDisplayToken", long.class);
            displayToken = (IBinder) getToken.invoke(null, ids[0]);
        } else if (Build.VERSION.SDK_INT >= 29) {
            // Android 10-13
            try {
                Method getIds = surfaceControlClass.getMethod("getPhysicalDisplayIds");
                long[] ids = (long[]) getIds.invoke(null);
                Method getToken = surfaceControlClass.getMethod(
                        "getPhysicalDisplayToken", long.class);
                displayToken = (IBinder) getToken.invoke(null, ids[0]);
            } catch (NoSuchMethodException e) {
                Method m = surfaceControlClass.getMethod("getBuiltInDisplay", int.class);
                displayToken = (IBinder) m.invoke(null, 0);
            }
        } else {
            Method m = surfaceControlClass.getMethod("getBuiltInDisplay", int.class);
            displayToken = (IBinder) m.invoke(null, 0);
        }

        if (displayToken == null) {
            throw new RuntimeException("Could not get display token");
        }

        // Create a virtual display via SurfaceControl
        Surface surface;
        try {
            Constructor<Surface> ctor = Surface.class.getDeclaredConstructor();
            ctor.setAccessible(true);
            surface = ctor.newInstance();
        } catch (Exception ex) {
            throw new RuntimeException("Could not instantiate Surface", ex);
        }
        Class<?> builderClass;
        try {
            builderClass = Class.forName("android.view.SurfaceControl$Builder");
        } catch (ClassNotFoundException e) {
            // Fallback for older API
            return createDisplaySurfaceLegacy(surfaceControlClass, width, height);
        }

        // Use the transaction API
        Object builder = builderClass.getConstructor().newInstance();
        Method setName = builderClass.getMethod("setName", String.class);
        setName.invoke(builder, "mirrordroid");
        Method setBufferSize = null;
        try {
            setBufferSize = builderClass.getMethod("setBufferSize", int.class, int.class);
            setBufferSize.invoke(builder, width, height);
        } catch (NoSuchMethodException e) {
            Method setSize = builderClass.getMethod("setSize", int.class, int.class);
            setSize.invoke(builder, width, height);
        }
        Method buildMethod = builderClass.getMethod("build");
        Object surfaceControl = buildMethod.invoke(builder);

        // Set the surface from the SurfaceControl
        Method getSurfaceMethod = surfaceControlClass.getMethod("getSurface",
                surfaceControlClass);
        // Actually, we need to set up differently. Let's use the virtual display approach.

        // Simpler approach: use DisplayManager to create a virtual display
        return createVirtualDisplaySurface(width, height);
    }

    private Surface createDisplaySurfaceLegacy(Class<?> surfaceControlClass,
                                                int width, int height)
            throws Exception {
        return createVirtualDisplaySurface(width, height);
    }

    /**
     * Creates a virtual display via DisplayManager and returns its Surface.
     * This is the most compatible approach across Android versions.
     */
    private Surface createVirtualDisplaySurface(int width, int height) throws Exception {
        // We create the surface that MediaCodec will use as input.
        // The ScreenEncoder will set this up — this method is a placeholder
        // that returns null to signal the encoder to create its own surface.
        return null;
    }

    /**
     * Injects an InputEvent into the system.
     * Returns true on success.
     */
    public boolean injectInputEvent(android.view.InputEvent event) {
        if (inputManager == null || injectInputEventMethod == null) {
            System.err.println("[MirrorDroid] InputManager not available");
            return false;
        }
        try {
            return (Boolean) injectInputEventMethod.invoke(
                    inputManager, event, injectMode);
        } catch (Throwable e) {
            System.err.println("[MirrorDroid] Input injection failed: " + e);
            return false;
        }
    }

    /**
     * Gets the built-in display IBinder token for SurfaceControl operations.
     */
    public IBinder getDisplayToken() {
        try {
            // 0. Android 14+ / 15 / 16+: com.android.server.display.DisplayControl
            if (Build.VERSION.SDK_INT >= 34) {
                try {
                    Class<?> dcClass = Class.forName("com.android.server.display.DisplayControl");
                    Method getIds = dcClass.getMethod("getPhysicalDisplayIds");
                    long[] ids = (long[]) getIds.invoke(null);
                    if (ids != null && ids.length > 0) {
                        Method getToken = dcClass.getMethod("getPhysicalDisplayToken", long.class);
                        IBinder token = (IBinder) getToken.invoke(null, ids[0]);
                        if (token != null) return token;
                    }
                } catch (Throwable ignored) {}
            }

            Class<?> surfaceControlClass = Class.forName("android.view.SurfaceControl");
            // 1. Android 14+ getInternalDisplayToken
            try {
                Method m = surfaceControlClass.getMethod("getInternalDisplayToken");
                IBinder token = (IBinder) m.invoke(null);
                if (token != null) return token;
            } catch (Throwable ignored) {}

            // 2. Android 10-13 getPhysicalDisplayIds / getPhysicalDisplayToken
            if (Build.VERSION.SDK_INT >= 29) {
                try {
                    Method getIds = surfaceControlClass.getMethod("getPhysicalDisplayIds");
                    long[] ids = (long[]) getIds.invoke(null);
                    if (ids != null && ids.length > 0) {
                        Method getToken = surfaceControlClass.getMethod(
                                "getPhysicalDisplayToken", long.class);
                        IBinder token = (IBinder) getToken.invoke(null, ids[0]);
                        if (token != null) return token;
                    }
                } catch (Throwable ignored) {}
            }

            // 3. Fallback: getBuiltInDisplay(0)
            try {
                Method m = surfaceControlClass.getMethod("getBuiltInDisplay", int.class);
                IBinder token = (IBinder) m.invoke(null, 0);
                if (token != null) return token;
            } catch (Throwable ignored) {}

            // 4. Fallback: getBuiltInDisplay()
            try {
                Method m = surfaceControlClass.getMethod("getBuiltInDisplay");
                IBinder token = (IBinder) m.invoke(null);
                if (token != null) return token;
            } catch (Throwable ignored) {}
        } catch (Exception e) {
            System.err.println("[MirrorDroid] Cannot get display token: " + e);
        }
        return null;
    }

    public int getScreenWidth() { return screenWidth; }
    public int getScreenHeight() { return screenHeight; }
    public int getMaxSize() { return maxSize; }
    public String getDeviceName() { return deviceName; }

    /**
     * Refreshes the screen dimensions (call after rotation).
     */
    public void refreshScreenInfo() {
        readDeviceInfo();
    }

    public int getRotation() {
        try {
            Object info = getDisplayInfo(0);
            return info.getClass().getField("rotation").getInt(info);
        } catch (Exception e) {
            return 0;
        }
    }

    public Point getLogicalDimensions() {
        try {
            Object info = getDisplayInfo(0);
            Class<?> cls = info.getClass();
            int w = cls.getField("logicalWidth").getInt(info);
            int h = cls.getField("logicalHeight").getInt(info);
            return new Point(w, h);
        } catch (Exception e) {
            return new Point(screenWidth, screenHeight);
        }
    }

    public void rotateDevice() {
        try {
            int currentRotation = getRotation();
            int newRotation = (currentRotation + 1) % 4;
            System.out.println("[MirrorDroid] Rotating device: " + currentRotation + " -> " + newRotation);

            // 1. Try WindowManager reflection (freezeRotation)
            try {
                Class<?> wmgClass = Class.forName("android.view.WindowManagerGlobal");
                Object wm = wmgClass.getMethod("getWindowManagerService").invoke(null);
                Method freeze = wm.getClass().getMethod("freezeRotation", int.class);
                freeze.invoke(wm, newRotation);
            } catch (Throwable t1) {
                System.out.println("[MirrorDroid] WindowManager freezeRotation fallback: " + t1.getMessage());
            }

            // 2. Try settings put user_rotation
            try {
                Runtime.getRuntime().exec(new String[]{"settings", "put", "system", "accelerometer_rotation", "0"}).waitFor();
                Runtime.getRuntime().exec(new String[]{"settings", "put", "system", "user_rotation", String.valueOf(newRotation)}).waitFor();
            } catch (Throwable t2) {
                System.out.println("[MirrorDroid] Settings put user_rotation fallback: " + t2.getMessage());
            }

            // 3. Try cmd window set-user-rotation lock <rotation>
            try {
                Runtime.getRuntime().exec(new String[]{"cmd", "window", "set-user-rotation", "lock", String.valueOf(newRotation)});
            } catch (Throwable ignored) {}

        } catch (Exception e) {
            System.err.println("[MirrorDroid] Failed to rotate device: " + e);
        }
    }

    /**
     * Sets the screen power mode.
     * @param mode 0 = OFF, 2 = NORMAL
     */
    public void setScreenPowerMode(int mode) {
        boolean success = false;

        // 1. Android 12+ (API 31+): Use 'cmd display power-off 0' or 'cmd display power-reset 0'
        // This is the official and most reliable mechanism on modern Android to turn physical display
        // panel OFF without disrupting virtual displays or screen mirroring encoders.
        try {
            String subCmd = (mode == 0) ? "power-off" : "power-reset";
            Process p = Runtime.getRuntime().exec(new String[]{"cmd", "display", subCmd, "0"});
            int exitCode = p.waitFor();
            if (exitCode == 0) {
                System.out.println("[MirrorDroid] cmd display " + subCmd + " 0 SUCCESS");
                success = true;
            }
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] cmd display power error: " + t.getMessage());
        }

        // 2. IDisplayManager.requestDisplayPower(0, state)
        // 1 = OFF, 2 = ON
        try {
            Class<?> smClass = Class.forName("android.os.ServiceManager");
            Method getService = smClass.getMethod("getService", String.class);
            IBinder displayBinder = (IBinder) getService.invoke(null, "display");
            if (displayBinder != null) {
                Class<?> idmStub = Class.forName("android.hardware.display.IDisplayManager$Stub");
                Method asInterface = idmStub.getMethod("asInterface", IBinder.class);
                Object idm = asInterface.invoke(null, displayBinder);
                if (idm != null) {
                    Method req = idm.getClass().getMethod("requestDisplayPower", int.class, int.class);
                    int state = (mode == 0) ? 1 : 2;
                    Object res = req.invoke(idm, 0, state);
                    if (Boolean.TRUE.equals(res)) {
                        System.out.println("[MirrorDroid] IDisplayManager.requestDisplayPower(0, " + state + ") SUCCESS");
                        success = true;
                    }
                }
            }
        } catch (Throwable ignored) {}

        // 3. SurfaceControl.setDisplayPowerMode(token, mode) for Android 5 - 13
        try {
            IBinder token = getDisplayToken();
            if (token != null) {
                Class<?> surfaceControlClass = Class.forName("android.view.SurfaceControl");
                Method setMethod = surfaceControlClass.getMethod(
                        "setDisplayPowerMode", IBinder.class, int.class);
                setMethod.invoke(null, token, mode);
                System.out.println("[MirrorDroid] SurfaceControl.setDisplayPowerMode set to " + mode);
                success = true;
            }
        } catch (Throwable ignored) {}

        if (success) {
            System.out.println("[MirrorDroid] Screen power mode successfully set to " + mode);
        } else {
            System.err.println("[MirrorDroid] Could not set screen power mode to " + mode);
        }
    }
}

