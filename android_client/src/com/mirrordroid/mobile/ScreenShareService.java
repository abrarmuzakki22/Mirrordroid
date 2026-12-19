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
import android.os.IBinder;
import android.util.DisplayMetrics;
import android.view.Surface;
import android.view.WindowManager;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;

public class ScreenShareService extends Service {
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

    private static volatile boolean running = false;

    private MediaProjection mediaProjection;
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

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null || ACTION_STOP.equals(intent.getAction())) {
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

    private void startCasting(int resultCode, Intent resultData, String desktopIp, int videoPort, int controlPort) {
        stopCasting();
        running = true;

        MediaProjectionManager mpm = (MediaProjectionManager) getSystemService(MEDIA_PROJECTION_SERVICE);
        if (mpm == null) {
            stopSelf();
            return;
        }
        mediaProjection = mpm.getMediaProjection(resultCode, resultData);
        if (mediaProjection == null) {
            stopSelf();
            return;
        }

        DisplayMetrics dm = new DisplayMetrics();
        WindowManager wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        if (wm != null) {
            wm.getDefaultDisplay().getRealMetrics(dm);
        }
        int rawW = dm.widthPixels > 0 ? dm.widthPixels : 1080;
        int rawH = dm.heightPixels > 0 ? dm.heightPixels : 1920;
        int dpi = dm.densityDpi > 0 ? dm.densityDpi : 320;

        // Scale down gently so hardware H.264 encoder keeps 60 FPS with low latency
        int maxDim = 1280;
        int major = Math.max(rawW, rawH);
        int minor = Math.min(rawW, rawH);
        if (major > maxDim) {
            minor = Math.round(minor * (maxDim / (float) major));
            major = maxDim;
        }
        major = (major + 4) & ~7;
        minor = (minor + 4) & ~7;
        final int encW = (rawH > rawW) ? minor : major;
        final int encH = (rawH > rawW) ? major : minor;

        videoThread = new Thread(() -> {
            try {
                videoSocket = new Socket();
                videoSocket.connect(new InetSocketAddress(desktopIp, videoPort), 5000);
                videoSocket.setTcpNoDelay(true);
                DataOutputStream out = new DataOutputStream(videoSocket.getOutputStream());

                // Send 69-byte MirrorDroid VideoHandshake
                byte[] nameBuf = new byte[64];
                String devName = (Build.MANUFACTURER + " " + Build.MODEL).trim();
                byte[] rawName = devName.getBytes(StandardCharsets.UTF_8);
                System.arraycopy(rawName, 0, nameBuf, 0, Math.min(rawName.length, 63));
                out.write(nameBuf);
                out.writeShort(encW);
                out.writeShort(encH);
                out.writeByte(1); // CODEC_H264
                out.flush();

                MediaFormat format = MediaFormat.createVideoFormat("video/avc", encW, encH);
                format.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
                format.setInteger(MediaFormat.KEY_BIT_RATE, 6_000_000);
                format.setInteger(MediaFormat.KEY_FRAME_RATE, 60);
                format.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1);

                encoder = MediaCodec.createEncoderByType("video/avc");
                encoder.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
                inputSurface = encoder.createInputSurface();
                encoder.start();

                virtualDisplay = mediaProjection.createVirtualDisplay(
                    "MirrorDroidCast",
                    encW, encH, dpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    inputSurface, null, null
                );

                MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
                while (running) {
                    int outIdx = encoder.dequeueOutputBuffer(info, 25000);
                    if (outIdx >= 0) {
                        ByteBuffer buf = encoder.getOutputBuffer(outIdx);
                        if (buf != null && info.size > 0) {
                            byte[] data = new byte[info.size];
                            buf.position(info.offset);
                            buf.limit(info.offset + info.size);
                            buf.get(data);

                            long pts = info.presentationTimeUs;
                            if ((info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0) {
                                pts = PTS_FLAG_CONFIG;
                            } else if ((info.flags & MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0) {
                                pts |= PTS_FLAG_KEYFRAME;
                            }
                            out.writeLong(pts);
                            out.writeInt(data.length);
                            out.write(data);
                            out.flush();
                        }
                        encoder.releaseOutputBuffer(outIdx, false);
                    }
                }
            } catch (Exception ignored) {
            } finally {
                stopCasting();
                stopSelf();
            }
        }, "MD-ScreenCast-Video");
        videoThread.start();

        controlThread = new Thread(() -> {
            try {
                controlSocket = new Socket();
                controlSocket.connect(new InetSocketAddress(desktopIp, controlPort), 5000);
                controlSocket.setTcpNoDelay(true);
                DataInputStream in = new DataInputStream(controlSocket.getInputStream());

                while (running) {
                    int type = in.readUnsignedByte();
                    MirrorAccessibilityService acc = MirrorAccessibilityService.getInstance();
                    if (type == 0) { // TYPE_INJECT_KEYCODE
                        int action = in.readUnsignedByte();
                        int keyCode = in.readInt();
                        in.readInt(); // repeat
                        in.readInt(); // metastate
                        if (action == 0 && acc != null) {
                            acc.handleKeyCode(keyCode);
                        }
                    } else if (type == 1) { // TYPE_INJECT_TEXT
                        int len = in.readInt();
                        if (len > 0 && len < 65536) {
                            in.skipBytes(len);
                        }
                    } else if (type == 2) { // TYPE_INJECT_TOUCH
                        int action = in.readUnsignedByte();
                        in.readLong(); // pointerId
                        int x = in.readInt();
                        int y = in.readInt();
                        int w = in.readUnsignedShort();
                        int h = in.readUnsignedShort();
                        in.readUnsignedShort(); // pressure
                        in.readInt(); // buttons
                        if (acc != null) {
                            acc.handleTouch(action, x, y, w, h);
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
                            acc.handleKeyCode(4);
                        }
                    } else if (type == 5) { // TYPE_EXPAND_NOTIFICATION_PANEL
                        if (acc != null) acc.expandNotifications();
                    } else if (type == 6) { // TYPE_COLLAPSE_NOTIFICATION_PANEL
                        if (acc != null) acc.collapsePanels();
                    } else if (type == 7) { // TYPE_SET_CLIPBOARD
                        in.readLong(); // seq
                        in.readByte(); // paste
                        int len = in.readInt();
                        if (len > 0 && len < 1048576) {
                            in.skipBytes(len);
                        }
                    } else if (type == 8) { // TYPE_SET_SCREEN_POWER_MODE
                        in.readByte();
                    }
                }
            } catch (Exception ignored) {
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
