package com.mirrordroid.mobile;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.util.Log;
import android.view.Surface;
import android.view.WindowManager;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;

public class ScreenShareService extends Service {
    private static final String TAG = "MirrorDroidCast";

    public static final String ACTION_START = "com.mirrordroid.ACTION_START_CAST";
    public static final String ACTION_STOP = "com.mirrordroid.ACTION_STOP_CAST";
    public static final String EXTRA_RESULT_CODE = "result_code";
    public static final String EXTRA_RESULT_DATA = "result_data";
    public static final String EXTRA_DESKTOP_IP = "desktop_ip";
    public static final String EXTRA_VIDEO_PORT = "video_port";
    public static final String EXTRA_CONTROL_PORT = "control_port";

    private static final String CHANNEL_ID = "mirrordroid_cast_channel";
    private static final int NOTIF_ID = 27190;
    private static final long PTS_FLAG_CONFIG = 1L << 63;
    private static final long PTS_FLAG_KEYFRAME = 1L << 62;
    private static final long PTS_MASK = (1L << 62) - 1L;
    private static final int I_FRAME_INTERVAL = 1;

    private static volatile boolean running = false;
    private static volatile int activeSessionId = 0;
    private static volatile String lastError = "";
    private static volatile String lastStatus = "";

    private MediaProjection mediaProjection;
    private MediaProjection.Callback projectionCallback;
    private VirtualDisplay virtualDisplay;
    private MediaCodec encoder;
    private Surface inputSurface;
    private Socket videoSocket;
    private Socket controlSocket;
    private Thread videoThread;
    private Thread controlThread;

    public static boolean isRunning() {
        return running;
    }

    public static String getLastError() {
        return lastError;
    }

    public static String getLastStatus() {
        return lastStatus;
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null || ACTION_STOP.equals(intent.getAction())) {
            lastError = "";
            lastStatus = "Mirroring dihentikan.";
            stopCasting();
            stopSelf();
            return START_NOT_STICKY;
        }

        if (ACTION_START.equals(intent.getAction())) {
            int resultCode = intent.getIntExtra(EXTRA_RESULT_CODE, 0);
            Intent resultData = intent.getParcelableExtra(EXTRA_RESULT_DATA);
            String desktopIp = intent.getStringExtra(EXTRA_DESKTOP_IP);
            int videoPort = intent.getIntExtra(EXTRA_VIDEO_PORT, 27190);
            int controlPort = intent.getIntExtra(EXTRA_CONTROL_PORT, 27191);

            if (resultCode == 0 || resultData == null || desktopIp == null || desktopIp.trim().isEmpty()) {
                lastError = "Data izin rekam layar atau IP laptop tidak valid.";
                lastStatus = lastError;
                stopSelf();
                return START_NOT_STICKY;
            }

            startInForeground();
            startCasting(resultCode, resultData, desktopIp.trim(), videoPort, controlPort);
        }

        return START_NOT_STICKY;
    }

    private void startInForeground() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel ch = new NotificationChannel(
                CHANNEL_ID,
                "MirrorDroid Screen Cast",
                NotificationManager.IMPORTANCE_LOW
            );
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            if (nm != null) nm.createNotificationChannel(ch);
        }
        Notification.Builder builder = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
            ? new Notification.Builder(this, CHANNEL_ID)
            : new Notification.Builder(this);
        Notification notif = builder
            .setContentTitle("MirrorDroid Mobile")
            .setContentText("Sedang mengirim layar HP ke Laptop...")
            .setSmallIcon(android.R.drawable.presence_video_online)
            .setOngoing(true)
            .build();

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
        } else {
            startForeground(NOTIF_ID, notif);
        }
    }

    private static int align16(int v) {
        int aligned = (v + 15) & ~15;
        return Math.max(256, aligned);
    }

    private MediaCodec createConfiguredEncoder(int[] dimsOut) throws Exception {
        int baseW = dimsOut[0];
        int baseH = dimsOut[1];
        int alignedW = align16(baseW);
        int alignedH = align16(baseH);

        int[][] attempts = new int[][] {
            { baseW, baseH, 3_000_000, 60, MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_VBR },
            { alignedW, alignedH, 2_500_000, 30, MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR },
            { alignedW, alignedH, 2_000_000, 30, -1 },
        };

        Exception lastEx = null;
        for (int i = 0; i < attempts.length; i++) {
            int w = attempts[i][0];
            int h = attempts[i][1];
            int bitrate = attempts[i][2];
            int fps = attempts[i][3];
            int bitrateMode = attempts[i][4];
            MediaCodec codec = null;
            try {
                MediaFormat format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, w, h);
                format.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
                format.setInteger(MediaFormat.KEY_BIT_RATE, bitrate);
                format.setInteger(MediaFormat.KEY_FRAME_RATE, fps);
                format.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, I_FRAME_INTERVAL);
                if (bitrateMode >= 0) {
                    try {
                        format.setInteger(MediaFormat.KEY_BITRATE_MODE, bitrateMode);
                    } catch (Throwable ignored) {}
                }
                if (i == 0) {
                    try {
                        format.setInteger(MediaFormat.KEY_PRIORITY, 0);
                    } catch (Throwable ignored) {}
                    try {
                        format.setInteger(MediaFormat.KEY_LATENCY, 0);
                    } catch (Throwable ignored) {}
                    try {
                        format.setInteger("low-latency", 1);
                    } catch (Throwable ignored) {}
                    try {
                        format.setInteger(MediaFormat.KEY_INTRA_REFRESH_PERIOD, 30);
                    } catch (Throwable ignored) {}
                    if (Build.VERSION.SDK_INT >= 29) {
                        try {
                            format.setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0);
                        } catch (Throwable ignored) {}
                    }
                    if (Build.VERSION.SDK_INT >= 30) {
                        try {
                            format.setInteger(MediaFormat.KEY_LOW_LATENCY, 1);
                        } catch (Throwable ignored) {}
                    }
                }
                codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
                codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
                dimsOut[0] = w;
                dimsOut[1] = h;
                Log.i(TAG, "Configured H.264 encoder (attempt " + (i + 1) + "): " + w + "x" + h + " @" + fps + "fps " + bitrate + "bps");
                return codec;
            } catch (Exception ex) {
                lastEx = ex;
                Log.w(TAG, "Encoder configure attempt " + (i + 1) + " failed: " + ex.getMessage());
                if (codec != null) {
                    try { codec.release(); } catch (Exception ignored) {}
                }
            }
        }
        throw lastEx != null ? lastEx : new IllegalStateException("Gagal menginisialisasi encoder H.264");
    }

    private void startCasting(int resultCode, Intent resultData, String desktopIp, int videoPort, int controlPort) {
        stopCasting();
        final int sessionId = ++activeSessionId;
        lastError = "";
        lastStatus = "Menyiapkan perekaman layar...";
        running = true;

        MediaProjectionManager mpm = (MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE);
        if (mpm == null) {
            lastError = "MediaProjection tidak didukung di perangkat ini.";
            lastStatus = lastError;
            stopCasting();
            stopSelf();
            return;
        }
        try {
            mediaProjection = mpm.getMediaProjection(resultCode, resultData);
        } catch (Exception e) {
            lastError = "Gagal membuka MediaProjection: " + e.getMessage();
            lastStatus = lastError;
            Log.e(TAG, lastError, e);
            stopCasting();
            stopSelf();
            return;
        }
        if (mediaProjection == null) {
            lastError = "Izin MediaProjection ditolak atau kadaluarsa.";
            lastStatus = lastError;
            stopCasting();
            stopSelf();
            return;
        }

        // Android 14+ (API 34) REQUIRES registering a MediaProjection.Callback BEFORE createVirtualDisplay()
        projectionCallback = new MediaProjection.Callback() {
            @Override
            public void onStop() {
                if (sessionId == activeSessionId) {
                    Log.i(TAG, "MediaProjection stopped by system");
                    if (lastError.isEmpty()) {
                        lastStatus = "Perekaman layar dihentikan oleh sistem.";
                    }
                    stopCasting();
                    stopSelf();
                }
            }
        };
        try {
            mediaProjection.registerCallback(projectionCallback, new Handler(Looper.getMainLooper()));
        } catch (Throwable t) {
            Log.w(TAG, "registerCallback warning: " + t.getMessage());
        }

        DisplayMetrics dm = new DisplayMetrics();
        WindowManager wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        if (wm != null) {
            wm.getDefaultDisplay().getRealMetrics(dm);
        }
        int rawW = dm.widthPixels > 0 ? dm.widthPixels : 1080;
        int rawH = dm.heightPixels > 0 ? dm.heightPixels : 1920;
        int dpi = dm.densityDpi > 0 ? dm.densityDpi : 320;

        // Scale down gently so hardware H.264 encoder stays fast with low latency
        int maxDim = 1280;
        int major = Math.max(rawW, rawH);
        int minor = Math.min(rawW, rawH);
        if (major > maxDim) {
            minor = Math.round(minor * (maxDim / (float) major));
            major = maxDim;
        }
        major = align16(major);
        minor = align16(minor);
        final int targetW = (rawH > rawW) ? minor : major;
        final int targetH = (rawH > rawW) ? major : minor;

        videoThread = new Thread(() -> {
            try {
                // 1. Configure MediaCodec + VirtualDisplay FIRST so we never send a handshake
                //    followed immediately by EOF if the encoder/display fails on this device.
                int[] actualDims = new int[] { targetW, targetH };
                encoder = createConfiguredEncoder(actualDims);
                final int encW = actualDims[0];
                final int encH = actualDims[1];

                inputSurface = encoder.createInputSurface();
                virtualDisplay = mediaProjection.createVirtualDisplay(
                    "MirrorDroidCast",
                    encW, encH, dpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    inputSurface, null, null
                );
                encoder.start();

                try {
                    Bundle b = new Bundle();
                    b.putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0);
                    encoder.setParameters(b);
                } catch (Throwable ignored) {}

                // 2. Connect video socket and send 69-byte MirrorDroid VideoHandshake
                lastStatus = "Menghubungkan ke Laptop " + desktopIp + "...";
                videoSocket = new Socket();
                videoSocket.connect(new InetSocketAddress(desktopIp, videoPort), 5000);
                videoSocket.setTcpNoDelay(true);
                try {
                    videoSocket.setSendBufferSize(128 * 1024);
                } catch (Throwable ignored) {}
                java.io.OutputStream rawOut = videoSocket.getOutputStream();

                byte[] nameBuf = new byte[64];
                String devName = (Build.MANUFACTURER + " " + Build.MODEL).trim();
                byte[] rawName = devName.getBytes(StandardCharsets.UTF_8);
                System.arraycopy(rawName, 0, nameBuf, 0, Math.min(rawName.length, 63));
                byte[] hsBuf = new byte[69];
                System.arraycopy(nameBuf, 0, hsBuf, 0, 64);
                hsBuf[64] = (byte) ((encW >> 8) & 0xFF);
                hsBuf[65] = (byte) (encW & 0xFF);
                hsBuf[66] = (byte) ((encH >> 8) & 0xFF);
                hsBuf[67] = (byte) (encH & 0xFF);
                hsBuf[68] = 1; // CODEC_H264
                rawOut.write(hsBuf);
                rawOut.flush();

                lastStatus = "● Terhubung ke Laptop " + desktopIp + " (" + encW + "x" + encH + ")";
                Log.i(TAG, "Streaming started to " + desktopIp + ":" + videoPort + " (" + encW + "x" + encH + ")");

                MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
                byte[] packetBuf = new byte[128 * 1024];
                ByteBuffer headerWrap = ByteBuffer.wrap(packetBuf, 0, 12);
                long lastSentMs = System.currentTimeMillis();

                while (running && sessionId == activeSessionId) {
                    int outIdx = encoder.dequeueOutputBuffer(info, 5000);
                    if (outIdx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                        MediaFormat outFmt = encoder.getOutputFormat();
                        ByteBuffer csd0 = outFmt.getByteBuffer("csd-0");
                        ByteBuffer csd1 = outFmt.getByteBuffer("csd-1");
                        if (csd0 != null && csd0.remaining() > 0) {
                            int len0 = csd0.remaining();
                            int len1 = (csd1 != null) ? csd1.remaining() : 0;
                            int total = len0 + len1;
                            if (packetBuf.length < 12 + total) {
                                packetBuf = new byte[Math.max(12 + total, packetBuf.length * 2)];
                                headerWrap = ByteBuffer.wrap(packetBuf, 0, 12);
                            }
                            headerWrap.clear();
                            headerWrap.putLong(PTS_FLAG_CONFIG);
                            headerWrap.putInt(total);
                            csd0.get(packetBuf, 12, len0);
                            if (csd1 != null && len1 > 0) {
                                csd1.get(packetBuf, 12 + len0, len1);
                            }
                            rawOut.write(packetBuf, 0, 12 + total);
                            rawOut.flush();
                            lastSentMs = System.currentTimeMillis();
                        }
                        continue;
                    }
                    if (outIdx == MediaCodec.INFO_TRY_AGAIN_LATER) {
                        long nowMs = System.currentTimeMillis();
                        if (nowMs - lastSentMs > 1000) {
                            long hbPts = (System.nanoTime() / 1000L) & PTS_MASK;
                            headerWrap.clear();
                            headerWrap.putLong(hbPts);
                            headerWrap.putInt(0);
                            rawOut.write(packetBuf, 0, 12);
                            rawOut.flush();
                            lastSentMs = nowMs;
                            try {
                                Bundle sync = new Bundle();
                                sync.putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0);
                                encoder.setParameters(sync);
                            } catch (Throwable ignored) {}
                        }
                        continue;
                    }
                    // Drain this output buffer and any immediately ready subsequent buffers in one burst
                    while (outIdx >= 0 && running && sessionId == activeSessionId) {
                        try {
                            ByteBuffer buf = encoder.getOutputBuffer(outIdx);
                            if (buf != null && info.size > 0) {
                                if (packetBuf.length < 12 + info.size) {
                                    packetBuf = new byte[Math.max(12 + info.size, packetBuf.length * 2)];
                                    headerWrap = ByteBuffer.wrap(packetBuf, 0, 12);
                                }
                                long pts = info.presentationTimeUs & PTS_MASK;
                                if ((info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) {
                                    pts = PTS_FLAG_CONFIG;
                                } else if ((info.flags & MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0) {
                                    pts |= PTS_FLAG_KEYFRAME;
                                }
                                headerWrap.clear();
                                headerWrap.putLong(pts);
                                headerWrap.putInt(info.size);
                                buf.position(info.offset);
                                buf.limit(info.offset + info.size);
                                buf.get(packetBuf, 12, info.size);
                                rawOut.write(packetBuf, 0, 12 + info.size);
                                rawOut.flush();
                                lastSentMs = System.currentTimeMillis();
                            }
                        } finally {
                            encoder.releaseOutputBuffer(outIdx, false);
                        }
                        outIdx = encoder.dequeueOutputBuffer(info, 0);
                    }
                }
            } catch (Exception e) {
                if (sessionId == activeSessionId && running) {
                    String msg = e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName();
                    lastError = "Gagal streaming: " + msg;
                    lastStatus = lastError;
                    Log.e(TAG, lastError, e);
                }
            } finally {
                if (sessionId == activeSessionId) {
                    stopCasting();
                    stopSelf();
                }
            }
        }, "MD-ScreenCast-Video");
        videoThread.start();

        controlThread = new Thread(() -> {
            try {
                controlSocket = new Socket();
                controlSocket.connect(new InetSocketAddress(desktopIp, controlPort), 5000);
                controlSocket.setTcpNoDelay(true);
                DataInputStream in = new DataInputStream(controlSocket.getInputStream());

                while (running && sessionId == activeSessionId) {
                    int type = in.readUnsignedByte();
                    MirrorAccessibilityService acc = MirrorAccessibilityService.getInstance();
                    if (type == 0) { // TYPE_INJECT_KEYCODE
                        int action = in.readUnsignedByte();
                        int keyCode = in.readInt();
                        in.readInt(); // repeat
                        int metastate = in.readInt();
                        if (action == 0 && acc != null) {
                            acc.handleKeyCode(keyCode, metastate);
                        }
                    } else if (type == 1) { // TYPE_INJECT_TEXT
                        int len = in.readInt();
                        if (len > 0 && len < 65536) {
                            byte[] buf = new byte[len];
                            in.readFully(buf);
                            if (acc != null) {
                                acc.handleText(new String(buf, StandardCharsets.UTF_8));
                            }
                        }
                    } else if (type == 2) { // TYPE_INJECT_TOUCH
                        int action = in.readUnsignedByte();
                        long pointerId = in.readLong();
                        int x = in.readInt();
                        int y = in.readInt();
                        int w = in.readUnsignedShort();
                        int h = in.readUnsignedShort();
                        in.readUnsignedShort(); // pressure
                        in.readInt(); // buttons
                        if (acc != null) {
                            acc.handleTouch(action, pointerId, x, y, w, h);
                        }
                    } else if (type == 3) { // TYPE_INJECT_SCROLL
                        int x = in.readInt();
                        int y = in.readInt();
                        int w = in.readUnsignedShort();
                        int h = in.readUnsignedShort();
                        float hScroll = in.readInt() / 65536.0f;
                        float vScroll = in.readInt() / 65536.0f;
                        in.readInt(); // buttons
                        if (acc != null) {
                            acc.handleScroll(x, y, w, h, hScroll, vScroll);
                        }
                    } else if (type == 4) { // TYPE_BACK_OR_SCREEN_ON
                        int action = in.readUnsignedByte();
                        if (action == 0 && acc != null) {
                            acc.handleKeyCode(4, 0);
                        }
                    } else if (type == 5) { // TYPE_EXPAND_NOTIFICATION_PANEL
                        if (acc != null) acc.expandNotifications();
                    } else if (type == 6) { // TYPE_COLLAPSE_NOTIFICATION_PANEL
                        if (acc != null) acc.collapsePanels();
                    } else if (type == 7) { // TYPE_SET_CLIPBOARD (format: >BBI = type + paste + len)
                        boolean paste = in.readUnsignedByte() != 0;
                        int len = in.readInt();
                        if (len > 0 && len < 1048576) {
                            byte[] buf = new byte[len];
                            in.readFully(buf);
                            if (acc != null) {
                                acc.handleClipboard(new String(buf, StandardCharsets.UTF_8), paste);
                            }
                        }
                    } else if (type == 8) { // TYPE_SET_SCREEN_POWER_MODE
                        in.readByte();
                    } else if (type == 9) { // TYPE_ROTATE_DEVICE
                        if (acc != null) acc.rotateDevice();
                    }
                }
            } catch (Exception e) {
                if (sessionId == activeSessionId && running) {
                    Log.w(TAG, "Control channel ended: " + e.getMessage());
                }
            }
        }, "MD-ScreenCast-Control");
        controlThread.start();
    }

    private synchronized void stopCasting() {
        running = false;
        if (virtualDisplay != null) {
            try { virtualDisplay.release(); } catch (Exception ignored) {}
            virtualDisplay = null;
        }
        if (encoder != null) {
            try { encoder.stop(); } catch (Exception ignored) {}
            try { encoder.release(); } catch (Exception ignored) {}
            encoder = null;
        }
        if (inputSurface != null) {
            try { inputSurface.release(); } catch (Exception ignored) {}
            inputSurface = null;
        }
        if (mediaProjection != null) {
            if (projectionCallback != null) {
                try { mediaProjection.unregisterCallback(projectionCallback); } catch (Exception ignored) {}
                projectionCallback = null;
            }
            try { mediaProjection.stop(); } catch (Exception ignored) {}
            mediaProjection = null;
        }
        if (videoSocket != null) {
            try { videoSocket.close(); } catch (Exception ignored) {}
            videoSocket = null;
        }
        if (controlSocket != null) {
            try { controlSocket.close(); } catch (Exception ignored) {}
            controlSocket = null;
        }
    }

    @Override
    public void onDestroy() {
        stopCasting();
        super.onDestroy();
    }
}
