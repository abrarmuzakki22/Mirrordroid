package com.mirrordroid.mobile;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.graphics.Path;
import android.os.Build;
import android.util.DisplayMetrics;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;

public class MirrorAccessibilityService extends AccessibilityService {
    private static volatile MirrorAccessibilityService instance;

    private float downX = -1f;
    private float downY = -1f;
    private long downTimeMs = 0L;
    private Path activePath = null;

    public static boolean isServiceEnabled() {
        return instance != null;
    }

    public static MirrorAccessibilityService getInstance() {
        return instance;
    }

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        instance = this;
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        // Not needed; we only use gesture injection and global actions.
    }

    @Override
    public void onInterrupt() {
        // No-op
    }

    @Override
    public void onDestroy() {
        if (instance == this) {
            instance = null;
        }
        super.onDestroy();
    }

    public void handleTouch(int action, int videoX, int videoY, int videoW, int videoH) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return;
        DisplayMetrics dm = new DisplayMetrics();
        WindowManager wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        if (wm != null) {
            wm.getDefaultDisplay().getRealMetrics(dm);
        }
        int realW = dm.widthPixels > 0 ? dm.widthPixels : Math.max(1, videoW);
        int realH = dm.heightPixels > 0 ? dm.heightPixels : Math.max(1, videoH);

        float x = Math.max(0f, Math.min(realW - 1f, (videoX / (float) Math.max(1, videoW)) * realW));
        float y = Math.max(0f, Math.min(realH - 1f, (videoY / (float) Math.max(1, videoH)) * realH));

        if (action == 0) { // ACTION_DOWN
            downX = x;
            downY = y;
            downTimeMs = System.currentTimeMillis();
            activePath = new Path();
            activePath.moveTo(x, y);
        } else if (action == 2) { // ACTION_MOVE
            if (activePath != null) {
                activePath.lineTo(x, y);
            }
        } else if (action == 1) { // ACTION_UP
            if (downX < 0f || activePath == null) {
                Path tap = new Path();
                tap.moveTo(x, y);
                dispatchStroke(tap, 30L);
                return;
            }
            activePath.lineTo(x, y);
            long elapsed = Math.max(30L, Math.min(800L, System.currentTimeMillis() - downTimeMs));
            dispatchStroke(activePath, elapsed);
            downX = -1f;
            downY = -1f;
            activePath = null;
        }
    }

    private void dispatchStroke(Path path, long durationMs) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return;
        try {
            GestureDescription.StrokeDescription stroke =
                new GestureDescription.StrokeDescription(path, 0L, durationMs);
            GestureDescription gesture = new GestureDescription.Builder().addStroke(stroke).build();
            dispatchGesture(gesture, null, null);
        } catch (Exception ignored) {
        }
    }

    public void handleScroll(int videoX, int videoY, int videoW, int videoH, float hScroll, float vScroll) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return;
        DisplayMetrics dm = new DisplayMetrics();
        WindowManager wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        if (wm != null) {
            wm.getDefaultDisplay().getRealMetrics(dm);
        }
        int realW = dm.widthPixels > 0 ? dm.widthPixels : Math.max(1, videoW);
        int realH = dm.heightPixels > 0 ? dm.heightPixels : Math.max(1, videoH);

        float startX = Math.max(10f, Math.min(realW - 10f, (videoX / (float) Math.max(1, videoW)) * realW));
        float startY = Math.max(10f, Math.min(realH - 10f, (videoY / (float) Math.max(1, videoH)) * realH));
        float dx = hScroll * 180f;
        float dy = vScroll * 220f;
        float endX = Math.max(5f, Math.min(realW - 5f, startX + dx));
        float endY = Math.max(5f, Math.min(realH - 5f, startY + dy));

        Path p = new Path();
        p.moveTo(startX, startY);
        p.lineTo(endX, endY);
        dispatchStroke(p, 160L);
    }

    public void handleKeyCode(int keyCode) {
        if (keyCode == 4) {
            performGlobalAction(GLOBAL_ACTION_BACK);
        } else if (keyCode == 3) {
            performGlobalAction(GLOBAL_ACTION_HOME);
        } else if (keyCode == 187) {
            performGlobalAction(GLOBAL_ACTION_RECENTS);
        } else if (keyCode == 26 && Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            performGlobalAction(GLOBAL_ACTION_LOCK_SCREEN);
        }
    }

    public void expandNotifications() {
        performGlobalAction(GLOBAL_ACTION_NOTIFICATIONS);
    }

    public void collapsePanels() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            performGlobalAction(GLOBAL_ACTION_DISMISS_NOTIFICATION_SHADE);
        }
    }
}
