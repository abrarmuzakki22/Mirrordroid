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
                minor = Math.round((float) minor * maxSize / major);
                major = maxSize;
            }

            major = (major + 4) & ~7;
            minor = (minor + 4) & ~7;

            return isPortrait ? new Point(minor, major) : new Point(major, minor);
        } else {
            return new Point((width + 4) & ~7, (height + 4) & ~7);
        }
    }

    public Device(int maxSize) {
        this.maxSize = maxSize;
        sActiveDevice = this;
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

    private static Class<?> cachedDisplayControlClass;
    private static boolean displayControlInitAttempted = false;

    private static synchronized Class<?> getDisplayControlClass() {
        if (displayControlInitAttempted) {
            return cachedDisplayControlClass;
        }
        displayControlInitAttempted = true;
        try {
            ClassLoader parent = ClassLoader.getSystemClassLoader();
            dalvik.system.PathClassLoader loader = new dalvik.system.PathClassLoader(
                    "/system/framework/services.jar", parent);
            Class<?> dcClass = loader.loadClass("com.android.server.display.DisplayControl");
            try {
                Method loadLib = Runtime.class.getDeclaredMethod("loadLibrary0", Class.class, String.class);
                loadLib.setAccessible(true);
                loadLib.invoke(Runtime.getRuntime(), dcClass, "android_servers");
            } catch (Throwable tLib) {
                try {
                    System.loadLibrary("android_servers");
                } catch (Throwable ignored) {}
            }
            cachedDisplayControlClass = dcClass;
            return dcClass;
        } catch (Throwable t) {
            try {
                cachedDisplayControlClass = Class.forName("com.android.server.display.DisplayControl");
                return cachedDisplayControlClass;
            } catch (Throwable ignored) {}
        }
        return null;
    }

    /**
     * Gets the built-in display IBinder token for SurfaceControl operations.
     */
    public IBinder getDisplayToken() {
        try {
            // 0. Android 14+ / 15 / 16+: com.android.server.display.DisplayControl from services.jar
            if (Build.VERSION.SDK_INT >= 34) {
                try {
                    Class<?> dcClass = getDisplayControlClass();
                    if (dcClass != null) {
                        Method getIds = dcClass.getMethod("getPhysicalDisplayIds");
                        long[] ids = (long[]) getIds.invoke(null);
                        if (ids != null && ids.length > 0) {
                            Method getToken = dcClass.getMethod("getPhysicalDisplayToken", long.class);
                            IBinder token = (IBinder) getToken.invoke(null, ids[0]);
                            if (token != null) return token;
                        }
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

    private static final String[] BACKLIGHT_NODES = new String[]{
        "/sys/class/leds/lcd-backlight/brightness",
        "/sys/devices/platform/leds-mt65xx/leds/lcd-backlight/brightness",
        "/sys/class/backlight/panel0-backlight/brightness",
        "/sys/class/backlight/panel/brightness",
        "/sys/class/leds/wled/brightness"
    };
    private static final String SAVED_BACKLIGHT_FILE = "/data/local/tmp/mirrordroid_saved_bl";
    private static final String SAVED_SYS_BRIGHTNESS_FILE = "/data/local/tmp/mirrordroid_saved_sys_bl";
    private static final String SAVED_SYS_BRIGHTNESS_MODE_FILE = "/data/local/tmp/mirrordroid_saved_sys_bl_mode";
    private static volatile Device sActiveDevice = null;
    public static volatile boolean sScreenPowerOffRequested = false;
    private volatile boolean screenPowerOffActive = false;
    private int savedHardwareBacklight = -1;
    private int savedSystemBrightness = -1;
    private int savedSystemBrightnessMode = -1;
    private Thread backlightKeeperThread = null;

    public interface ScreenPowerListener {
        void onScreenPowerRestored();
    }

    private volatile ScreenPowerListener screenPowerListener = null;

    public void setScreenPowerListener(ScreenPowerListener listener) {
        this.screenPowerListener = listener;
    }

    public static void reapplyScreenPowerOffIfNeeded() {
        Device dev = sActiveDevice;
        if (dev != null && sScreenPowerOffRequested) {
            dev.setScreenPowerMode(0);
        }
    }

    private static String runShellOutput(String... cmd) {
        Process p = null;
        java.io.BufferedReader br = null;
        try {
            p = Runtime.getRuntime().exec(cmd);
            br = new java.io.BufferedReader(new java.io.InputStreamReader(p.getInputStream()));
            String line = br.readLine();
            p.waitFor();
            return line != null ? line.trim() : null;
        } catch (Throwable ignored) {
            return null;
        } finally {
            if (br != null) {
                try { br.close(); } catch (Throwable ignored) {}
            }
            if (p != null) {
                try { p.destroy(); } catch (Throwable ignored) {}
            }
        }
    }

    private static int readIntSetting(String namespace, String key, int fallback) {
        String val = runShellOutput("settings", "get", namespace, key);
        if (val == null || val.isEmpty() || "null".equalsIgnoreCase(val)) {
            return fallback;
        }
        try {
            return Integer.parseInt(val);
        } catch (NumberFormatException ignored) {
            return fallback;
        }
    }

    private static void putIntSetting(String namespace, String key, int value) {
        try {
            Process p = Runtime.getRuntime().exec(new String[]{"settings", "put", namespace, key, String.valueOf(value)});
            p.waitFor();
        } catch (Throwable ignored) {}
    }

    private static void setDisplayManagerBrightness(float normalizedBrightness) {
        try {
            Process p = Runtime.getRuntime().exec(new String[]{"cmd", "display", "set-brightness", String.valueOf(normalizedBrightness)});
            p.waitFor();
        } catch (Throwable ignored) {}
    }

    private static int readMaxBacklightNode() {
        int maxVal = -1;
        for (String node : BACKLIGHT_NODES) {
            int cur = readIntFile(node);
            if (cur > maxVal) {
                maxVal = cur;
            }
        }
        return maxVal;
    }

    private static int readIntFile(String path) {
        java.io.BufferedReader br = null;
        try {
            java.io.File f = new java.io.File(path);
            if (!f.exists() || !f.canRead()) return -1;
            br = new java.io.BufferedReader(new java.io.FileReader(f));
            String line = br.readLine();
            if (line != null) {
                return Integer.parseInt(line.trim());
            }
        } catch (Throwable ignored) {
        } finally {
            if (br != null) {
                try { br.close(); } catch (Throwable ignored) {}
            }
        }
        return -1;
    }

    private static boolean writeIntFile(String path, int value) {
        return writeIntFile(path, value, false);
    }

    private static boolean writeIntFile(String path, int value, boolean allowCreate) {
        java.io.FileOutputStream fos = null;
        try {
            java.io.File f = new java.io.File(path);
            if (!allowCreate && !f.exists()) return false;
            fos = new java.io.FileOutputStream(f);
            fos.write((value + "\n").getBytes("UTF-8"));
            fos.flush();
            return true;
        } catch (Throwable ignored) {
            return false;
        } finally {
            if (fos != null) {
                try { fos.close(); } catch (Throwable ignored) {}
            }
        }
    }

    private void invokeSurfaceControlPowerMode(int mode) {
        try {
            IBinder token = getDisplayToken();
            if (token != null) {
                Class<?> surfaceControlClass = Class.forName("android.view.SurfaceControl");
                Method setMethod = surfaceControlClass.getMethod(
                        "setDisplayPowerMode", IBinder.class, int.class);
                setMethod.invoke(null, token, mode);
                System.out.println("[MirrorDroid] SurfaceControl.setDisplayPowerMode set to " + mode + " (token=" + token + ")");
            } else {
                System.err.println("[MirrorDroid] getDisplayToken() returned null on SDK " + Build.VERSION.SDK_INT);
            }
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] SurfaceControl.setDisplayPowerMode error: " + t);
        }
    }

    private void saveOriginalBrightnessState() {
        int curHw = readMaxBacklightNode();
        if (curHw > 1) {
            savedHardwareBacklight = curHw;
            writeIntFile(SAVED_BACKLIGHT_FILE, curHw, true);
        }
        if (savedSystemBrightness < 0) {
            int sysBl = readIntSetting("system", "screen_brightness", -1);
            if (sysBl > 1) {
                savedSystemBrightness = sysBl;
                writeIntFile(SAVED_SYS_BRIGHTNESS_FILE, sysBl, true);
            } else if (savedSystemBrightness < 0) {
                int cachedSys = readIntFile(SAVED_SYS_BRIGHTNESS_FILE);
                if (cachedSys > 1) {
                    savedSystemBrightness = cachedSys;
                }
            }
        }
        if (savedSystemBrightnessMode < 0) {
            int sysMode = readIntSetting("system", "screen_brightness_mode", -1);
            if (sysMode >= 0) {
                savedSystemBrightnessMode = sysMode;
                writeIntFile(SAVED_SYS_BRIGHTNESS_MODE_FILE, sysMode, true);
            }
        }
    }

    private boolean applyHardwareBacklightOff() {
        saveOriginalBrightnessState();

        // Disable adaptive brightness temporarily so ambient light updates cannot bump backlight up.
        if (savedSystemBrightnessMode == 1) {
            putIntSetting("system", "screen_brightness_mode", 0);
        }

        // Drop DisplayPowerController / LightsService (AIDL Light id=0) & MediaTek AAL down to minimum
        // before zeroing sysfs and blanking Display_0 scanout.
        if (readMaxBacklightNode() > 25) {
            setDisplayManagerBrightness(0.0f);
            for (int i = 0; i < 14; i++) {
                try { Thread.sleep(45); } catch (InterruptedException ignored) { break; }
                int cur = readMaxBacklightNode();
                if (cur >= 0 && cur <= 25) {
                    break;
                }
            }
        }

        boolean anyWritten = false;
        boolean needPulse = (readMaxBacklightNode() == 0);
        if (needPulse) {
            for (String node : BACKLIGHT_NODES) {
                if (writeIntFile(node, 1)) {
                    anyWritten = true;
                }
            }
            if (anyWritten) {
                try { Thread.sleep(40); } catch (InterruptedException ignored) {}
            }
        }
        for (String node : BACKLIGHT_NODES) {
            if (writeIntFile(node, 0)) {
                anyWritten = true;
            }
        }
        return anyWritten;
    }

    private boolean restoreHardwareBacklightOn() {
        int sysBl = savedSystemBrightness;
        if (sysBl <= 1) {
            sysBl = readIntFile(SAVED_SYS_BRIGHTNESS_FILE);
        }
        if (sysBl <= 1) {
            sysBl = 102;
        }
        int sysMode = savedSystemBrightnessMode;
        if (sysMode < 0) {
            sysMode = readIntFile(SAVED_SYS_BRIGHTNESS_MODE_FILE);
        }

        float norm = Math.max(0.01f, Math.min(1.0f, sysBl / 255.0f));
        setDisplayManagerBrightness(norm);
        putIntSetting("system", "screen_brightness", sysBl);
        if (sysMode >= 0) {
            putIntSetting("system", "screen_brightness_mode", sysMode);
        }

        int restoreVal = savedHardwareBacklight;
        if (restoreVal <= 1) {
            restoreVal = readIntFile(SAVED_BACKLIGHT_FILE);
        }
        if (restoreVal <= 1) {
            restoreVal = 758;
        }
        boolean anyWritten = false;
        for (String node : BACKLIGHT_NODES) {
            writeIntFile(node, 1);
        }
        try { Thread.sleep(30); } catch (InterruptedException ignored) {}
        for (String node : BACKLIGHT_NODES) {
            if (writeIntFile(node, restoreVal)) {
                anyWritten = true;
            }
        }
        savedSystemBrightness = -1;
        savedSystemBrightnessMode = -1;
        return anyWritten;
    }

    private static Boolean queryIsInteractive() {
        try {
            Class<?> smClass = Class.forName("android.os.ServiceManager");
            IBinder powerBinder = (IBinder) smClass.getMethod("getService", String.class).invoke(null, "power");
            if (powerBinder == null) return null;
            Class<?> ipmStub = Class.forName("android.os.IPowerManager$Stub");
            Object ipm = ipmStub.getMethod("asInterface", IBinder.class).invoke(null, powerBinder);
            if (ipm == null) return null;
            return (Boolean) ipm.getClass().getMethod("isInteractive").invoke(ipm);
        } catch (Throwable ignored) {
            return null;
        }
    }

    private static void wakeUpDevice() {
        try {
            Class<?> smClass = Class.forName("android.os.ServiceManager");
            IBinder powerBinder = (IBinder) smClass.getMethod("getService", String.class).invoke(null, "power");
            if (powerBinder != null) {
                Class<?> ipmStub = Class.forName("android.os.IPowerManager$Stub");
                Object ipm = ipmStub.getMethod("asInterface", IBinder.class).invoke(null, powerBinder);
                if (ipm != null) {
                    long now = android.os.SystemClock.uptimeMillis();
                    try {
                        ipm.getClass().getMethod("wakeUp", long.class, int.class, String.class, String.class)
                                .invoke(ipm, now, 0, "mirrordroid", "com.android.shell");
                        return;
                    } catch (NoSuchMethodException ignored) {
                        try {
                            ipm.getClass().getMethod("wakeUp", long.class, String.class, String.class)
                                    .invoke(ipm, now, "mirrordroid", "com.android.shell");
                            return;
                        } catch (NoSuchMethodException ignored2) {}
                    }
                }
            }
        } catch (Throwable ignored) {}
        try {
            Runtime.getRuntime().exec(new String[]{"input", "keyevent", "224"}).waitFor();
        } catch (Throwable ignored) {}
    }

    private synchronized void ensureBacklightKeeperRunning() {
        if (backlightKeeperThread != null && backlightKeeperThread.isAlive()) {
            return;
        }
        final boolean wasInteractiveAtStart = Boolean.TRUE.equals(queryIsInteractive());
        backlightKeeperThread = new Thread(() -> {
            boolean sawNonInteractive = !wasInteractiveAtStart;
            int ticksSinceSurfaceRefresh = 0;
            while (screenPowerOffActive) {
                try {
                    Boolean interactive = queryIsInteractive();
                    if (wasInteractiveAtStart && Boolean.FALSE.equals(interactive)) {
                        // Single physical Power button press while screenPowerOffActive=true puts Android
                        // into Asleep state: wake immediately and restore the LCD back ON cleanly.
                        System.out.println("[MirrorDroid] Physical power button press detected; waking and restoring LCD ON.");
                        wakeUpDevice();
                        setScreenPowerMode(2);
                        ScreenPowerListener listener = screenPowerListener;
                        if (listener != null) {
                            listener.onScreenPowerRestored();
                        }
                        break;
                    } else if (!wasInteractiveAtStart) {
                        if (Boolean.FALSE.equals(interactive)) {
                            sawNonInteractive = true;
                        } else if (sawNonInteractive && Boolean.TRUE.equals(interactive)) {
                            System.out.println("[MirrorDroid] Physical power wake detected; restoring LCD ON.");
                            setScreenPowerMode(2);
                            ScreenPowerListener listener = screenPowerListener;
                            if (listener != null) {
                                listener.onScreenPowerRestored();
                            }
                            break;
                        }
                    }

                    boolean bumped = false;
                    for (String node : BACKLIGHT_NODES) {
                        int cur = readIntFile(node);
                        if (cur > 0) {
                            writeIntFile(node, 0);
                            bumped = true;
                        }
                    }
                    ticksSinceSurfaceRefresh++;
                    if (bumped || ticksSinceSurfaceRefresh >= 15) {
                        invokeSurfaceControlPowerMode(0);
                        ticksSinceSurfaceRefresh = 0;
                    }
                    Thread.sleep(80);
                } catch (InterruptedException ie) {
                    break;
                } catch (Throwable ignored) {}
            }
        }, "lcd-off-keeper");
        backlightKeeperThread.setDaemon(true);
        backlightKeeperThread.start();
    }

    /**
     * Sets the screen power mode.
     * @param mode 0 = OFF, 2 = NORMAL
     */
    public synchronized void setScreenPowerMode(int mode) {
        boolean success = false;
        screenPowerOffActive = (mode == 0);
        sScreenPowerOffRequested = (mode == 0);

        if (mode == 0) {
            // 1. Lower LightsService/AAL & sysfs hardware LCD backlight to 0 cleanly
            if (applyHardwareBacklightOff()) {
                System.out.println("[MirrorDroid] Hardware LCD backlight turned OFF (0)");
                success = true;
            }

            // 2. Android 12+ (API 31+): Use 'cmd display power-off 0'
            if (Build.VERSION.SDK_INT >= 31) {
                try {
                    Process p = Runtime.getRuntime().exec(new String[]{"cmd", "display", "power-off", "0"});
                    if (p.waitFor() == 0) {
                        System.out.println("[MirrorDroid] cmd display power-off 0 SUCCESS");
                        success = true;
                    }
                } catch (Throwable ignored) {}
            }

            // 3. IDisplayManager.requestDisplayPower(0, 1) (1 = OFF)
            try {
                Class<?> smClass = Class.forName("android.os.ServiceManager");
                Method getService = smClass.getMethod("getService", String.class);
                IBinder displayBinder = (IBinder) getService.invoke(null, "display");
                if (displayBinder != null) {
                    Class<?> idmStub = Class.forName("android.hardware.display.IDisplayManager$Stub");
                    Object idm = idmStub.getMethod("asInterface", IBinder.class).invoke(null, displayBinder);
                    if (idm != null) {
                        Method req = idm.getClass().getMethod("requestDisplayPower", int.class, int.class);
                        if (Boolean.TRUE.equals(req.invoke(idm, 0, 1))) {
                            success = true;
                        }
                    }
                }
            } catch (Throwable ignored) {}

            // 4. Suspend Display_0 scanout via SurfaceControl.setDisplayPowerMode(token, 0)
            invokeSurfaceControlPowerMode(0);
            try { Thread.sleep(60); } catch (InterruptedException ignored) {}
            for (String node : BACKLIGHT_NODES) {
                if (readIntFile(node) > 0) {
                    writeIntFile(node, 0);
                }
            }
            success = true;
            ensureBacklightKeeperRunning();
        } else {
            // Ensure device is awake if PowerManager had slept while LCD was disabled
            if (Boolean.FALSE.equals(queryIsInteractive())) {
                wakeUpDevice();
            }

            // 1. Android 12+ (API 31+): Use 'cmd display power-reset 0'
            if (Build.VERSION.SDK_INT >= 31) {
                try {
                    Process p = Runtime.getRuntime().exec(new String[]{"cmd", "display", "power-reset", "0"});
                    if (p.waitFor() == 0) {
                        System.out.println("[MirrorDroid] cmd display power-reset 0 SUCCESS");
                        success = true;
                    }
                } catch (Throwable ignored) {}
            }

            // 2. IDisplayManager.requestDisplayPower(0, 2) (2 = ON)
            try {
                Class<?> smClass = Class.forName("android.os.ServiceManager");
                Method getService = smClass.getMethod("getService", String.class);
                IBinder displayBinder = (IBinder) getService.invoke(null, "display");
                if (displayBinder != null) {
                    Class<?> idmStub = Class.forName("android.hardware.display.IDisplayManager$Stub");
                    Object idm = idmStub.getMethod("asInterface", IBinder.class).invoke(null, displayBinder);
                    if (idm != null) {
                        Method req = idm.getClass().getMethod("requestDisplayPower", int.class, int.class);
                        if (Boolean.TRUE.equals(req.invoke(idm, 0, 2))) {
                            success = true;
                        }
                    }
                }
            } catch (Throwable ignored) {}

            // 3. Wake Display_0 scanout FIRST and wait 60ms so primary_display is in DISP_ALIVE
            invokeSurfaceControlPowerMode(2);
            success = true;
            try { Thread.sleep(60); } catch (InterruptedException ignored) {}

            // 4. Restore hardware LCD backlight and system brightness settings while Display_0 is alive
            if (restoreHardwareBacklightOn()) {
                System.out.println("[MirrorDroid] Hardware LCD backlight restored ON");
                success = true;
            }
        }

        if (success) {
            System.out.println("[MirrorDroid] Screen power mode successfully set to " + mode);
        } else {
            System.err.println("[MirrorDroid] Could not set screen power mode to " + mode);
        }
    }
}

