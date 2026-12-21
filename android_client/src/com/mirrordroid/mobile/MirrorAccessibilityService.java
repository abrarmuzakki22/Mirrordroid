package com.mirrordroid.mobile;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.graphics.Path;
import android.media.AudioManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.util.DisplayMetrics;
import android.util.Log;
import android.view.Surface;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

public class MirrorAccessibilityService extends AccessibilityService {
    private static final String TAG = "MirrorDroidAcc";
    private static volatile MirrorAccessibilityService instance;

    private static final int AMETA_SHIFT_ON = 0x01;
    private static final int AMETA_CTRL_ON = 0x1000;

    // Known placeholder strings that some apps (notably WhatsApp) expose via getText()
    // without setting isShowingHintText() == true.
    private static final Set<String> KNOWN_PLACEHOLDERS = new HashSet<>(Arrays.asList(
        "ketik pesan",
        "tulis pesan",
        "pesan",
        "type a message",
        "write a message",
        "message",
        "add a comment",
        "add a comment...",
        "tambahkan komentar",
        "tambahkan komentar...",
        "search",
        "search...",
        "cari",
        "cari...",
        "write something",
        "tulis sesuatu",
        "ketik di sini",
        "type here"
    ));

    private static class PointerState {
        float downX;
        float downY;
        float lastX;
        float lastY;
        long downTimeMs;
        Path path;
    }

    private final Map<Long, PointerState> pointers = new HashMap<>();
    private final Object inputLock = new Object();
    private final Handler mainHandler = new Handler(Looper.getMainLooper());

    // Real-time streamed gesture state (Android 8+ continueStroke) for zero-delay drag/scrub/swipe
    private final Object gestureLock = new Object();
    private GestureDescription.StrokeDescription activeStroke = null;
    private boolean gestureInFlight = false;
    private float streamLastX = 0f;
    private float streamLastY = 0f;
    private float pendingMoveX = 0f;
    private float pendingMoveY = 0f;
    private boolean hasPendingMove = false;
    private boolean pendingUp = false;
    private float pendingUpX = 0f;
    private float pendingUpY = 0f;
    private long pendingScrollMs = 0L;
    private float pendingScrollDx = 0f;
    private float pendingScrollDy = 0f;
    private float pendingScrollStartX = 0f;
    private float pendingScrollStartY = 0f;
    private boolean hasPendingScroll = false;

    private int cachedRealW = 0;
    private int cachedRealH = 0;
    private long lastMetricsMs = 0L;

    private String lastKnownText = "";
    private int lastNodeHash = 0;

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
        refreshMetrics();
        Log.i(TAG, "MirrorAccessibilityService connected");
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        // Events are enabled only so Android keeps window focus/input tracking fresh.
    }

    @Override
    public void onInterrupt() {
        synchronized (pointers) {
            pointers.clear();
        }
    }

    @Override
    public void onDestroy() {
        if (instance == this) {
            instance = null;
        }
        synchronized (pointers) {
            pointers.clear();
        }
        super.onDestroy();
    }

    private void refreshMetrics() {
        try {
            DisplayMetrics dm = new DisplayMetrics();
            WindowManager wm = (WindowManager) getSystemService(WINDOW_SERVICE);
            if (wm != null) {
                wm.getDefaultDisplay().getRealMetrics(dm);
            }
            if (dm.widthPixels > 0 && dm.heightPixels > 0) {
                cachedRealW = dm.widthPixels;
                cachedRealH = dm.heightPixels;
                lastMetricsMs = System.currentTimeMillis();
            }
        } catch (Exception ignored) {}
    }

    private int[] getRealDimensions(int fallbackW, int fallbackH) {
        long now = System.currentTimeMillis();
        if (cachedRealW <= 0 || cachedRealH <= 0 || (now - lastMetricsMs) > 1000L) {
            refreshMetrics();
        }
        int w = cachedRealW > 0 ? cachedRealW : Math.max(1, fallbackW);
        int h = cachedRealH > 0 ? cachedRealH : Math.max(1, fallbackH);
        return new int[] { w, h };
    }

    // -------------------------------------------------------------------------
    // Touch & Gesture Controls (Real-time API 26+ continueStroke streaming)
    // -------------------------------------------------------------------------

    private void resetStreamStateLocked() {
        activeStroke = null;
        gestureInFlight = false;
        hasPendingMove = false;
        pendingUp = false;
    }

    private void dispatchStreamStepLocked(Path path, long durationMs, boolean willContinue) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        try {
            long safeDur = Math.max(8L, Math.min(500L, durationMs));
            GestureDescription.StrokeDescription next;
            if (activeStroke == null) {
                next = new GestureDescription.StrokeDescription(path, 0L, safeDur, willContinue);
            } else {
                next = activeStroke.continueStroke(path, 0L, safeDur, willContinue);
            }
            activeStroke = willContinue ? next : null;
            gestureInFlight = true;

            GestureDescription gesture = new GestureDescription.Builder().addStroke(next).build();
            boolean accepted = dispatchGesture(gesture, new GestureResultCallback() {
                @Override
                public void onCompleted(GestureDescription gestureDescription) {
                    onStreamGestureDone();
                }

                @Override
                public void onCancelled(GestureDescription gestureDescription) {
                    onStreamGestureCancelled();
                }
            }, mainHandler);
            if (!accepted) {
                resetStreamStateLocked();
            }
        } catch (Exception e) {
            Log.w(TAG, "stream dispatchGesture failed: " + e.getMessage());
            resetStreamStateLocked();
        }
    }

    private void onStreamGestureDone() {
        synchronized (gestureLock) {
            gestureInFlight = false;
            if (activeStroke != null) {
                if (pendingUp) {
                    Path p = new Path();
                    p.moveTo(streamLastX, streamLastY);
                    if (Math.hypot(pendingUpX - streamLastX, pendingUpY - streamLastY) >= 1.0f) {
                        p.lineTo(pendingUpX, pendingUpY);
                    }
                    streamLastX = pendingUpX;
                    streamLastY = pendingUpY;
                    pendingUp = false;
                    hasPendingMove = false;
                    dispatchStreamStepLocked(p, 12L, false);
                    return;
                }
                if (hasPendingMove) {
                    Path p = new Path();
                    p.moveTo(streamLastX, streamLastY);
                    p.lineTo(pendingMoveX, pendingMoveY);
                    streamLastX = pendingMoveX;
                    streamLastY = pendingMoveY;
                    hasPendingMove = false;
                    dispatchStreamStepLocked(p, 14L, true);
                    return;
                }
                // Keep touch held with minimal heartbeat? No — only step on real move/up
                return;
            }
            flushPendingScrollLocked();
        }
    }

    private void onStreamGestureCancelled() {
        synchronized (gestureLock) {
            resetStreamStateLocked();
            flushPendingScrollLocked();
        }
    }

    private void flushPendingScrollLocked() {
        if (!hasPendingScroll || activeStroke != null || gestureInFlight) return;
        hasPendingScroll = false;
        int[] dims = getRealDimensions(1080, 1920);
        int realW = dims[0];
        int realH = dims[1];
        float sx = pendingScrollStartX;
        float sy = pendingScrollStartY;
        float ex = Math.max(12f, Math.min(realW - 12f, sx + pendingScrollDx));
        float ey = Math.max(12f, Math.min(realH - 12f, sy + pendingScrollDy));
        pendingScrollDx = 0f;
        pendingScrollDy = 0f;
        Path p = new Path();
        p.moveTo(sx, sy);
        p.lineTo(ex, ey);
        dispatchSimpleGestureLocked(p, 90L);
    }

    private void dispatchSimpleGestureLocked(Path path, long durationMs) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return;
        try {
            long safeDur = Math.max(15L, Math.min(400L, durationMs));
            GestureDescription.StrokeDescription stroke =
                new GestureDescription.StrokeDescription(path, 0L, safeDur);
            GestureDescription gesture = new GestureDescription.Builder().addStroke(stroke).build();
            gestureInFlight = true;
            boolean ok = dispatchGesture(gesture, new GestureResultCallback() {
                @Override
                public void onCompleted(GestureDescription gestureDescription) {
                    synchronized (gestureLock) {
                        gestureInFlight = false;
                        flushPendingScrollLocked();
                    }
                }

                @Override
                public void onCancelled(GestureDescription gestureDescription) {
                    synchronized (gestureLock) {
                        gestureInFlight = false;
                        flushPendingScrollLocked();
                    }
                }
            }, mainHandler);
            if (!ok) {
                gestureInFlight = false;
            }
        } catch (Exception e) {
            gestureInFlight = false;
            Log.w(TAG, "dispatchGesture failed: " + e.getMessage());
        }
    }

    public void handleTouch(int action, long pointerId, int videoX, int videoY, int videoW, int videoH) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return;
        int[] dims = getRealDimensions(videoW, videoH);
        int realW = dims[0];
        int realH = dims[1];

        float x = Math.max(0f, Math.min(realW - 1f, (videoX / (float) Math.max(1, videoW)) * realW));
        float y = Math.max(0f, Math.min(realH - 1f, (videoY / (float) Math.max(1, videoH)) * realH));

        // Real-time streaming path for primary pointer on Android 8+ (API 26+)
        if (pointerId == 0 && Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            synchronized (gestureLock) {
                if (action == 0) { // ACTION_DOWN -> start immediately!
                    hasPendingScroll = false;
                    pendingScrollDx = 0f;
                    pendingScrollDy = 0f;
                    resetStreamStateLocked();
                    streamLastX = x;
                    streamLastY = y;
                    Path p = new Path();
                    p.moveTo(x, y);
                    dispatchStreamStepLocked(p, 16L, true);
                } else if (action == 2) { // ACTION_MOVE -> stream live or coalesce
                    if (activeStroke == null) return;
                    if (Math.hypot(x - streamLastX, y - streamLastY) < 2.0f) return;
                    if (gestureInFlight) {
                        pendingMoveX = x;
                        pendingMoveY = y;
                        hasPendingMove = true;
                    } else {
                        Path p = new Path();
                        p.moveTo(streamLastX, streamLastY);
                        p.lineTo(x, y);
                        streamLastX = x;
                        streamLastY = y;
                        dispatchStreamStepLocked(p, 14L, true);
                    }
                } else if (action == 1) { // ACTION_UP -> release cleanly!
                    if (activeStroke == null) {
                        Path tap = new Path();
                        tap.moveTo(x, y);
                        dispatchSimpleGestureLocked(tap, 25L);
                        return;
                    }
                    if (gestureInFlight) {
                        pendingUp = true;
                        pendingUpX = x;
                        pendingUpY = y;
                    } else {
                        Path p = new Path();
                        p.moveTo(streamLastX, streamLastY);
                        if (Math.hypot(x - streamLastX, y - streamLastY) >= 1.5f) {
                            p.lineTo(x, y);
                        }
                        streamLastX = x;
                        streamLastY = y;
                        dispatchStreamStepLocked(p, 12L, false);
                    }
                }
            }
            return;
        }

        // Fallback for secondary multi-touch pointers or Android 7 (API 24-25)
        synchronized (pointers) {
            if (action == 0) {
                PointerState st = new PointerState();
                st.downX = x;
                st.downY = y;
                st.lastX = x;
                st.lastY = y;
                st.downTimeMs = System.currentTimeMillis();
                st.path = new Path();
                st.path.moveTo(x, y);
                pointers.put(pointerId, st);
            } else if (action == 2) {
                PointerState st = pointers.get(pointerId);
                if (st != null && st.path != null) {
                    if (Math.hypot(x - st.lastX, y - st.lastY) >= 2.0f) {
                        st.path.lineTo(x, y);
                        st.lastX = x;
                        st.lastY = y;
                    }
                }
            } else if (action == 1) {
                PointerState st = pointers.remove(pointerId);
                if (st == null || st.path == null) {
                    Path tap = new Path();
                    tap.moveTo(x, y);
                    dispatchStroke(tap, 25L);
                    return;
                }
                if (Math.hypot(x - st.lastX, y - st.lastY) >= 1.5f) {
                    st.path.lineTo(x, y);
                }
                long elapsed = Math.max(20L, Math.min(220L, System.currentTimeMillis() - st.downTimeMs));
                if (Math.hypot(x - st.downX, y - st.downY) < 10f) {
                    elapsed = Math.min(elapsed, 40L);
                }
                dispatchStroke(st.path, elapsed);
            }
        }
    }

    private void dispatchStroke(Path path, long durationMs) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return;
        synchronized (gestureLock) {
            dispatchSimpleGestureLocked(path, durationMs);
        }
    }

    public void handleScroll(int videoX, int videoY, int videoW, int videoH, float hScroll, float vScroll) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return;
        int[] dims = getRealDimensions(videoW, videoH);
        int realW = dims[0];
        int realH = dims[1];

        float startX = Math.max(12f, Math.min(realW - 12f, (videoX / (float) Math.max(1, videoW)) * realW));
        float startY = Math.max(realH * 0.15f, Math.min(realH * 0.85f, (videoY / (float) Math.max(1, videoH)) * realH));
        // Meaningful swipe distance per mouse wheel notch so TikTok/Reels/Shorts flip cleanly
        float dx = hScroll * Math.max(200f, realW * 0.35f);
        float dy = vScroll * Math.max(300f, realH * 0.28f);

        synchronized (gestureLock) {
            if (activeStroke != null || gestureInFlight) {
                pendingScrollStartX = startX;
                pendingScrollStartY = startY;
                pendingScrollDx = Math.max(-realW * 0.75f, Math.min(realW * 0.75f, pendingScrollDx + dx));
                pendingScrollDy = Math.max(-realH * 0.65f, Math.min(realH * 0.65f, pendingScrollDy + dy));
                pendingScrollMs = System.currentTimeMillis();
                hasPendingScroll = true;
                return;
            }
            float endX = Math.max(12f, Math.min(realW - 12f, startX + dx));
            float endY = Math.max(12f, Math.min(realH - 12f, startY + dy));
            Path p = new Path();
            p.moveTo(startX, startY);
            p.lineTo(endX, endY);
            dispatchSimpleGestureLocked(p, 90L);
        }
    }

    // -------------------------------------------------------------------------
    // Keyboard, Text, Clipboard & System Controls
    // -------------------------------------------------------------------------

    private AccessibilityNodeInfo findFocusedEditableNode() {
        try {
            AccessibilityNodeInfo focused = findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
            if (focused != null && focused.isEditable()) {
                return focused;
            }
            AccessibilityNodeInfo root = getRootInActiveWindow();
            if (root == null) return focused;
            AccessibilityNodeInfo found = findFocusedEditableRecursive(root, 0);
            if (found != null) return found;
            return focused;
        } catch (Exception e) {
            Log.w(TAG, "findFocusedEditableNode failed: " + e.getMessage());
            return null;
        }
    }

    private AccessibilityNodeInfo findFocusedEditableRecursive(AccessibilityNodeInfo node, int depth) {
        if (node == null || depth > 16) return null;
        if (node.isEditable() && (node.isFocused() || node.isAccessibilityFocused())) {
            return node;
        }
        int count = node.getChildCount();
        for (int i = 0; i < count; i++) {
            AccessibilityNodeInfo child = node.getChild(i);
            if (child != null) {
                AccessibilityNodeInfo match = findFocusedEditableRecursive(child, depth + 1);
                if (match != null) return match;
            }
        }
        return null;
    }

    private int nodeKey(AccessibilityNodeInfo node) {
        if (node == null) return 0;
        return System.identityHashCode(node.getClassName()) ^ node.hashCode();
    }

    private boolean isLikelyPlaceholder(AccessibilityNodeInfo node, String raw) {
        if (raw.isEmpty()) return true;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            if (node.isShowingHintText()) {
                return true;
            }
            CharSequence hint = node.getHintText();
            if (hint != null && hint.length() > 0 && raw.equals(hint.toString())) {
                // Only consider identical-to-hint text real if we explicitly typed it here
                if (!raw.equals(lastKnownText)) {
                    return true;
                }
            }
        }
        String norm = raw.trim().toLowerCase(Locale.ROOT);
        if (KNOWN_PLACEHOLDERS.contains(norm) && !raw.equals(lastKnownText)) {
            int selStart = node.getTextSelectionStart();
            int selEnd = node.getTextSelectionEnd();
            int curKey = nodeKey(node);
            // If we haven't typed this exact phrase into this node, and either cursor is at start,
            // selection is unset (-1), or our last known text was empty, treat it as hint text.
            if (lastKnownText.isEmpty() || curKey != lastNodeHash || (selStart <= 0 && selEnd <= 0)) {
                return true;
            }
        }
        return false;
    }

    private String getCurrentEditableText(AccessibilityNodeInfo node) {
        if (node == null) return "";
        CharSequence cs = node.getText();
        if (cs == null) return "";
        String raw = cs.toString();
        if (isLikelyPlaceholder(node, raw)) {
            return "";
        }
        return raw;
    }

    private int[] getSelectionRange(AccessibilityNodeInfo node, int textLen) {
        int start = node.getTextSelectionStart();
        int end = node.getTextSelectionEnd();
        if (start < 0 || start > textLen) start = textLen;
        if (end < 0 || end > textLen) end = start;
        if (start > end) {
            int tmp = start;
            start = end;
            end = tmp;
        }
        return new int[] { start, end };
    }

    private boolean setNodeTextAndCursor(AccessibilityNodeInfo node, String newText, int cursorPos) {
        Bundle args = new Bundle();
        args.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, newText);
        boolean ok = node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args);
        if (ok) {
            lastKnownText = newText;
            lastNodeHash = nodeKey(node);
            int safePos = Math.max(0, Math.min(newText.length(), cursorPos));
            Bundle sel = new Bundle();
            sel.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, safePos);
            sel.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, safePos);
            node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, sel);
        }
        return ok;
    }

    private void pasteViaClipboard(AccessibilityNodeInfo node, String text) {
        mainHandler.post(() -> {
            try {
                ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                if (cm != null) {
                    cm.setPrimaryClip(ClipData.newPlainText("MirrorDroid", text));
                }
                if (node != null) {
                    node.performAction(AccessibilityNodeInfo.ACTION_PASTE);
                }
            } catch (Exception e) {
                Log.w(TAG, "pasteViaClipboard failed: " + e.getMessage());
            }
        });
    }

    public void handleText(String text) {
        if (text == null || text.isEmpty()) return;
        synchronized (inputLock) {
            AccessibilityNodeInfo node = findFocusedEditableNode();
            if (node == null) {
                Log.d(TAG, "handleText: no focused editable node");
                return;
            }
            try { node.refresh(); } catch (Exception ignored) {}
            String current = getCurrentEditableText(node);
            int[] range = getSelectionRange(node, current.length());
            String updated = current.substring(0, range[0]) + text + current.substring(range[1]);
            int nextCursor = range[0] + text.length();
            boolean ok = setNodeTextAndCursor(node, updated, nextCursor);
            if (!ok) {
                pasteViaClipboard(node, text);
            }
        }
    }

    public void handleClipboard(String text, boolean paste) {
        if (text == null) return;
        mainHandler.post(() -> {
            try {
                ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                if (cm != null) {
                    cm.setPrimaryClip(ClipData.newPlainText("MirrorDroid", text));
                }
                if (paste) {
                    AccessibilityNodeInfo node = findFocusedEditableNode();
                    if (node != null) {
                        boolean ok = node.performAction(AccessibilityNodeInfo.ACTION_PASTE);
                        if (!ok) {
                            handleText(text);
                        }
                    }
                }
            } catch (Exception e) {
                Log.w(TAG, "handleClipboard failed: " + e.getMessage());
            }
        });
    }

    private void deleteBackward() {
        synchronized (inputLock) {
            AccessibilityNodeInfo node = findFocusedEditableNode();
            if (node == null) return;
            try { node.refresh(); } catch (Exception ignored) {}
            String current = getCurrentEditableText(node);
            if (current.isEmpty()) {
                lastKnownText = "";
                return;
            }
            int[] range = getSelectionRange(node, current.length());
            if (range[0] != range[1]) {
                String updated = current.substring(0, range[0]) + current.substring(range[1]);
                setNodeTextAndCursor(node, updated, range[0]);
            } else if (range[0] > 0) {
                int delStart = Character.offsetByCodePoints(current, range[0], -1);
                String updated = current.substring(0, delStart) + current.substring(range[0]);
                setNodeTextAndCursor(node, updated, delStart);
            }
        }
    }

    private void deleteForward() {
        synchronized (inputLock) {
            AccessibilityNodeInfo node = findFocusedEditableNode();
            if (node == null) return;
            try { node.refresh(); } catch (Exception ignored) {}
            String current = getCurrentEditableText(node);
            if (current.isEmpty()) {
                lastKnownText = "";
                return;
            }
            int[] range = getSelectionRange(node, current.length());
            if (range[0] != range[1]) {
                String updated = current.substring(0, range[0]) + current.substring(range[1]);
                setNodeTextAndCursor(node, updated, range[0]);
            } else if (range[0] < current.length()) {
                int delEnd = Character.offsetByCodePoints(current, range[0], 1);
                String updated = current.substring(0, range[0]) + current.substring(delEnd);
                setNodeTextAndCursor(node, updated, range[0]);
            }
        }
    }

    private void moveCursor(int delta, boolean extendSelection) {
        synchronized (inputLock) {
            AccessibilityNodeInfo node = findFocusedEditableNode();
            if (node == null) return;
            try { node.refresh(); } catch (Exception ignored) {}
            String current = getCurrentEditableText(node);
            int[] range = getSelectionRange(node, current.length());
            int newStart;
            int newEnd;
            if (delta == Integer.MIN_VALUE) {
                newEnd = 0;
                newStart = extendSelection ? range[1] : 0;
            } else if (delta == Integer.MAX_VALUE) {
                newEnd = current.length();
                newStart = extendSelection ? range[0] : current.length();
            } else {
                int target = Math.max(0, Math.min(current.length(), (delta < 0 ? range[0] : range[1]) + delta));
                newStart = extendSelection ? range[0] : target;
                newEnd = target;
            }
            if (newStart > newEnd) {
                int t = newStart;
                newStart = newEnd;
                newEnd = t;
            }
            Bundle sel = new Bundle();
            sel.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, newStart);
            sel.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, newEnd);
            node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, sel);
        }
    }

    private void triggerEnter() {
        synchronized (inputLock) {
            AccessibilityNodeInfo node = findFocusedEditableNode();
            if (node == null) return;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                boolean imeOk = node.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.getId());
                if (imeOk) {
                    lastKnownText = "";
                    return;
                }
            }
            if (node.isMultiLine()) {
                handleText("\n");
            } else {
                node.performAction(AccessibilityNodeInfo.ACTION_CLICK);
            }
        }
    }

    private void adjustDeviceVolume(int direction) {
        try {
            AudioManager am = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
            if (am != null) {
                am.adjustVolume(direction, AudioManager.FLAG_SHOW_UI);
            }
        } catch (Exception e) {
            Log.w(TAG, "adjustDeviceVolume failed: " + e.getMessage());
        }
    }

    public void handleKeyCode(int keyCode, int metastate) {
        boolean ctrl = (metastate & AMETA_CTRL_ON) != 0;
        boolean shift = (metastate & AMETA_SHIFT_ON) != 0;

        // 1. Ctrl shortcuts
        if (ctrl) {
            AccessibilityNodeInfo node = findFocusedEditableNode();
            if (keyCode == 29) { // Ctrl+A: Select all
                if (node != null) {
                    int len = getCurrentEditableText(node).length();
                    Bundle sel = new Bundle();
                    sel.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, 0);
                    sel.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, len);
                    node.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, sel);
                }
                return;
            } else if (keyCode == 31) { // Ctrl+C: Copy
                if (node != null) node.performAction(AccessibilityNodeInfo.ACTION_COPY);
                return;
            } else if (keyCode == 52) { // Ctrl+X: Cut
                if (node != null) {
                    node.performAction(AccessibilityNodeInfo.ACTION_CUT);
                    lastKnownText = "";
                }
                return;
            } else if (keyCode == 50) { // Ctrl+V: Paste
                if (node != null) node.performAction(AccessibilityNodeInfo.ACTION_PASTE);
                return;
            }
        }

        // 2. Navigation / System actions
        if (keyCode == 4 || keyCode == 111) { // BACK or ESCAPE
            performGlobalAction(GLOBAL_ACTION_BACK);
            return;
        } else if (keyCode == 3) { // HOME
            performGlobalAction(GLOBAL_ACTION_HOME);
            return;
        } else if (keyCode == 187) { // RECENTS
            performGlobalAction(GLOBAL_ACTION_RECENTS);
            return;
        } else if (keyCode == 26 && Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) { // POWER
            performGlobalAction(GLOBAL_ACTION_LOCK_SCREEN);
            return;
        } else if (keyCode == 24) { // VOLUME_UP
            adjustDeviceVolume(AudioManager.ADJUST_RAISE);
            return;
        } else if (keyCode == 25) { // VOLUME_DOWN
            adjustDeviceVolume(AudioManager.ADJUST_LOWER);
            return;
        } else if (keyCode == 164) { // VOLUME_MUTE
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                adjustDeviceVolume(AudioManager.ADJUST_TOGGLE_MUTE);
            }
            return;
        } else if (keyCode == 278) { // KEYCODE_COPY
            AccessibilityNodeInfo node = findFocusedEditableNode();
            if (node != null) node.performAction(AccessibilityNodeInfo.ACTION_COPY);
            return;
        } else if (keyCode == 277) { // KEYCODE_CUT
            AccessibilityNodeInfo node = findFocusedEditableNode();
            if (node != null) {
                node.performAction(AccessibilityNodeInfo.ACTION_CUT);
                lastKnownText = "";
            }
            return;
        } else if (keyCode == 279) { // KEYCODE_PASTE
            AccessibilityNodeInfo node = findFocusedEditableNode();
            if (node != null) node.performAction(AccessibilityNodeInfo.ACTION_PASTE);
            return;
        }

        // 3. Editing & cursor movement
        if (keyCode == 67) { // KEYCODE_DEL (Backspace)
            deleteBackward();
            return;
        } else if (keyCode == 112) { // KEYCODE_FORWARD_DEL (Delete)
            deleteForward();
            return;
        } else if (keyCode == 66) { // KEYCODE_ENTER
            triggerEnter();
            return;
        } else if (keyCode == 62) { // KEYCODE_SPACE
            handleText(" ");
            return;
        } else if (keyCode == 61) { // KEYCODE_TAB
            handleText("\t");
            return;
        } else if (keyCode == 21) { // DPAD_LEFT
            moveCursor(-1, shift);
            return;
        } else if (keyCode == 22) { // DPAD_RIGHT
            moveCursor(1, shift);
            return;
        } else if (keyCode == 122) { // MOVE_HOME
            moveCursor(Integer.MIN_VALUE, shift);
            return;
        } else if (keyCode == 123) { // MOVE_END
            moveCursor(Integer.MAX_VALUE, shift);
            return;
        }

        // 4. Fallback for printable keycodes (A-Z, 0-9, punctuation)
        String ch = mapKeyCodeToChar(keyCode, shift);
        if (ch != null) {
            handleText(ch);
        }
    }

    private String mapKeyCodeToChar(int keyCode, boolean shift) {
        if (keyCode >= 29 && keyCode <= 54) { // A-Z
            char c = (char) ((shift ? 'A' : 'a') + (keyCode - 29));
            return String.valueOf(c);
        }
        if (keyCode >= 7 && keyCode <= 16) { // 0-9
            String unshifted = "0123456789";
            String shifted = ")!@#$%^&*(";
            int idx = keyCode - 7;
            return String.valueOf((shift ? shifted : unshifted).charAt(idx));
        }
        switch (keyCode) {
            case 55: return shift ? "<" : ",";
            case 56: return shift ? ">" : ".";
            case 69: return shift ? "_" : "-";
            case 70: return shift ? "+" : "=";
            case 71: return shift ? "{" : "[";
            case 72: return shift ? "}" : "]";
            case 73: return shift ? "|" : "\\";
            case 74: return shift ? ":" : ";";
            case 75: return shift ? "\"" : "'";
            case 76: return shift ? "?" : "/";
            case 68: return shift ? "~" : "`";
            case 77: return "@";
            case 17: return "*";
            case 18: return "#";
            default: return null;
        }
    }

    public void rotateDevice() {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && !Settings.System.canWrite(this)) {
                Log.w(TAG, "rotateDevice requires WRITE_SETTINGS permission");
                return;
            }
            Settings.System.putInt(getContentResolver(), Settings.System.ACCELEROMETER_ROTATION, 0);
            int cur = Settings.System.getInt(getContentResolver(), Settings.System.USER_ROTATION, Surface.ROTATION_0);
            int next = (cur == Surface.ROTATION_0 || cur == Surface.ROTATION_180)
                ? Surface.ROTATION_90
                : Surface.ROTATION_0;
            Settings.System.putInt(getContentResolver(), Settings.System.USER_ROTATION, next);
        } catch (Exception e) {
            Log.w(TAG, "rotateDevice failed: " + e.getMessage());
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
