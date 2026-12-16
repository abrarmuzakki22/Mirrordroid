// server/src/com/mirrordroid/Clipboard.java
// Clipboard management for the MirrorDroid server.
// Uses reflection to access ClipboardManager from the shell process context.

package com.mirrordroid;

import android.os.Build;

import java.lang.reflect.Method;

/**
 * Clipboard operations using reflection to access the system clipboard service.
 * Since we run as the shell user via app_process, we can access the clipboard
 * manager through ServiceManager.
 */
public class Clipboard {

    private static Object clipboardService;
    private static Method setPrimaryClipMethod;
    private static Method getPrimaryClipMethod;

    static {
        try {
            initClipboard();
        } catch (Exception e) {
            System.err.println("[MirrorDroid] Clipboard init failed: " + e);
        }
    }

    private static void initClipboard() throws Exception {
        // Get IClipboard service
        Object binder = Class.forName("android.os.ServiceManager")
                .getMethod("getService", String.class)
                .invoke(null, "clipboard");

        if (binder == null) {
            System.err.println("[MirrorDroid] Clipboard service not available");
            return;
        }

        Class<?> stubClass = Class.forName(
                "android.content.IClipboard$Stub");
        clipboardService = stubClass.getMethod("asInterface",
                android.os.IBinder.class).invoke(null, binder);

        // Dynamically find setPrimaryClip and getPrimaryClip across Android 5-15
        for (Method m : clipboardService.getClass().getMethods()) {
            if ("setPrimaryClip".equals(m.getName())) {
                setPrimaryClipMethod = m;
            } else if ("getPrimaryClip".equals(m.getName())) {
                getPrimaryClipMethod = m;
            }
        }

        System.out.println("[MirrorDroid] Clipboard initialized (Android " + Build.VERSION.SDK_INT + ").");
    }

    /**
     * Sets the system clipboard text.
     * @param text The text to set
     * @param paste If true, also simulate a paste action
     */
    public static void setClipboard(String text, boolean paste) {
        if (clipboardService == null || setPrimaryClipMethod == null) {
            System.err.println("[MirrorDroid] Clipboard not available");
            return;
        }

        try {
            // Create ClipData
            Object clipData = Class.forName("android.content.ClipData")
                    .getMethod("newPlainText", CharSequence.class, CharSequence.class)
                    .invoke(null, "mirrordroid", text);

            // Adaptively invoke setPrimaryClip according to parameter types
            Class<?>[] paramTypes = setPrimaryClipMethod.getParameterTypes();
            Object[] args = new Object[paramTypes.length];
            args[0] = clipData;
            if (paramTypes.length > 1 && paramTypes[1] == String.class) {
                args[1] = "com.android.shell";
            }
            for (int i = 2; i < paramTypes.length; i++) {
                if (paramTypes[i] == int.class) {
                    args[i] = 0; // userId or deviceId
                } else if (paramTypes[i] == String.class) {
                    args[i] = null; // attributionTag
                }
            }

            setPrimaryClipMethod.invoke(clipboardService, args);
            System.out.println("[MirrorDroid] Clipboard set (" + text.length() + " chars)");

            if (paste) {
                System.out.println("[MirrorDroid] Paste requested (caller should inject Ctrl+V)");
            }

        } catch (Exception e) {
            System.err.println("[MirrorDroid] Failed to set clipboard: " + e);
        }
    }

    /**
     * Gets the current clipboard text.
     * @return The clipboard text, or null if unavailable
     */
    public static String getClipboard() {
        if (clipboardService == null || getPrimaryClipMethod == null) {
            return null;
        }

        try {
            Class<?>[] paramTypes = getPrimaryClipMethod.getParameterTypes();
            Object[] args = new Object[paramTypes.length];
            if (paramTypes.length > 0 && paramTypes[0] == String.class) {
                args[0] = "com.android.shell";
            }
            for (int i = 1; i < paramTypes.length; i++) {
                if (paramTypes[i] == int.class) {
                    args[i] = 0;
                } else if (paramTypes[i] == String.class) {
                    args[i] = null;
                }
            }

            Object clip = getPrimaryClipMethod.invoke(clipboardService, args);
            if (clip == null) {
                return null;
            }

            // ClipData.getItemAt(0).getText()
            Object item = clip.getClass().getMethod("getItemAt", int.class)
                    .invoke(clip, 0);
            if (item == null) {
                return null;
            }

            CharSequence text = (CharSequence) item.getClass()
                    .getMethod("getText").invoke(item);
            return text != null ? text.toString() : null;

        } catch (Exception e) {
            System.err.println("[MirrorDroid] Failed to get clipboard: " + e);
            return null;
        }
    }
}
