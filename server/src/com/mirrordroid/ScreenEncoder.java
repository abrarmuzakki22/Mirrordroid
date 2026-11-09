// server/src/com/mirrordroid/ScreenEncoder.java
// Captures the Android display and encodes it to H.264 using MediaCodec.
// Writes length-prefixed packets to the output stream per the MirrorDroid protocol.

package com.mirrordroid;

import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.os.Build;
import android.os.IBinder;
import android.view.Surface;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.ByteBuffer;

/**
 * ScreenEncoder captures the device display and encodes it to H.264 video.
 *
 * Architecture:
 * 1. Creates a MediaCodec encoder configured for H.264 with low-latency settings.
 * 2. Creates a virtual display that renders to the encoder's input Surface.
 * 3. Reads encoded output buffers and writes them as protocol-formatted packets
 *    to the output stream (which goes over the ADB-forwarded socket to the client).
 *
 * Low-latency tuning:
 * - No B-frames (Baseline or Constrained Baseline profile)
 * - Short I-frame interval (every 10 frames)
 * - CBR rate control
 * - KEY_LOW_LATENCY where supported (API 30+)
 * - Output buffer timeout kept low (10ms)
 */
public class ScreenEncoder {

    private final Device device;
    private final int bitRate;
    private final int maxFps;
    private final int codecId;

    // Protocol constants
    private static final long PTS_FLAG_CONFIG = 1L << 63;
    private static final long PTS_FLAG_KEYFRAME = 1L << 62;
    private static final long PTS_MASK = (1L << 62) - 1;

    // Encoder settings
    private static final int I_FRAME_INTERVAL = 1; // 1 second keyframe interval: eliminates Wi-Fi delay/jitter & recovers instantly
    private static final long TIMEOUT_US = 10_000; // 10ms dequeue timeout for low phone CPU load

    // Reusable payload buffer to avoid large per-frame GC allocations
    private byte[] payloadBuffer = new byte[65536];

    private MediaCodec codec;
    private VirtualDisplay virtualDisplay;
    private IBinder fallbackDisplayToken;
    private Controller controller;
    private volatile boolean running = true;

    public ScreenEncoder(Device device, int bitRate, int maxFps, int codecId) {
        this.device = device;
        this.bitRate = bitRate;
        this.maxFps = maxFps;
        this.codecId = codecId;
    }

    public void setController(Controller controller) {
        this.controller = controller;
    }

    /**
     * Starts screen capture and streams encoded video to the output stream.
     * This method blocks until the connection is closed or an error occurs.
     */
    public void streamScreen(OutputStream output, int width, int height)
            throws IOException {
        int currentWidth = width;
        int currentHeight = height;
        int consecutiveRestarts = 0;
        android.graphics.Point initialDims = device.getLogicalDimensions();
        int lastSrcW = (initialDims != null && initialDims.x > 0) ? initialDims.x : width;
        int lastSrcH = (initialDims != null && initialDims.y > 0) ? initialDims.y : height;

        // Outer retry loop: persistently restarts the encoder on transient failures or app transitions
        while (running) {
            boolean needsRestart = false;
            boolean isRotationRestart = false;
            long lastDimCheckTime = System.currentTimeMillis();

            try {
                codec = createEncoder(currentWidth, currentHeight);
                Surface inputSurface = codec.createInputSurface();

                // Create the virtual display that mirrors the main screen
                virtualDisplay = createVirtualDisplay(inputSurface, currentWidth, currentHeight);

                codec.start();
                System.out.println("[MirrorDroid] Encoder started: " + currentWidth + "x" + currentHeight
                        + " (recovery cycle " + (consecutiveRestarts + 1) + ")");
                try {
                    android.os.Bundle b = new android.os.Bundle();
                    b.putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0);
                    codec.setParameters(b);
                } catch (Throwable ignored) {}

                // Reset restart counter on successful frame output
                boolean sentAnyFrame = false;

                // Main encode loop
                MediaCodec.BufferInfo bufferInfo = new MediaCodec.BufferInfo();
                boolean configSent = false;
                long lastPacketSentTime = System.currentTimeMillis();
                int consecutiveDequeueErrors = 0;

                while (running) {
                    long now = System.currentTimeMillis();
                    if (now - lastDimCheckTime > 250) {
                        lastDimCheckTime = now;
                        android.graphics.Point curDims = device.getLogicalDimensions();
                        if (curDims != null && (curDims.x != lastSrcW || curDims.y != lastSrcH)) {
                            System.out.println("[MirrorDroid] Screen orientation / dimension changed: " + curDims.x + "x" + curDims.y
                                    + " (was " + lastSrcW + "x" + lastSrcH + ")");
                            lastSrcW = curDims.x;
                            lastSrcH = curDims.y;
                            android.graphics.Point targetDim = Device.computeDimensions(curDims.x, curDims.y, device.getMaxSize());
                            if (targetDim.x != currentWidth || targetDim.y != currentHeight) {
                                System.out.println("[MirrorDroid] Recreating encoder for new resolution: "
                                        + targetDim.x + "x" + targetDim.y);
                                currentWidth = targetDim.x;
                                currentHeight = targetDim.y;
                                if (controller != null) {
                                    controller.setScreenDimensions(curDims.x, curDims.y);
                                    controller.sendDeviceRotated(curDims.x, curDims.y);
                                }
                                isRotationRestart = true;
                                needsRestart = true;
                                break;
                            } else {
                                updateDisplayProjection(curDims.x, curDims.y, currentWidth, currentHeight);
                            }
                        }
                    }

                    int outputIndex;
                    try {
                        outputIndex = codec.dequeueOutputBuffer(bufferInfo, TIMEOUT_US);
                        consecutiveDequeueErrors = 0;
                    } catch (IllegalStateException | IllegalArgumentException e) {
                        consecutiveDequeueErrors++;
                        if (consecutiveDequeueErrors <= 3) {
                            System.err.println("[MirrorDroid] Codec dequeue warning (" + consecutiveDequeueErrors + "): " + e.getMessage());
                        }
                        // Allow up to 25 consecutive retries (~500ms) during Android app launch / window animation
                        if (consecutiveDequeueErrors >= 25) {
                            System.err.println("[MirrorDroid] Codec entered unrecoverable state, recovering encoder...");
                            needsRestart = true;
                            break;
                        }
                        // Send heartbeat during transient dequeue errors so client connection does not stall
                        try {
                            long pts = (System.nanoTime() / 1000L) & PTS_MASK;
                            ByteBuffer header = ByteBuffer.allocate(12);
                            header.putLong(pts);
                            header.putInt(0);
                            output.write(header.array());
                            output.flush();
                        } catch (Throwable ignored) {}
                        try {
                            Thread.sleep(20);
                        } catch (InterruptedException ignored) {}
                        continue;
                    }

                    if (outputIndex == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                        // Output format changed: extract SPS/PPS from csd-0 and csd-1 and send immediately
                        MediaFormat format = codec.getOutputFormat();
                        System.out.println("[MirrorDroid] Output format changed: " + format);
                        try {
                            ByteBuffer csd0 = format.getByteBuffer("csd-0");
                            ByteBuffer csd1 = format.getByteBuffer("csd-1");
                            if (csd0 != null) {
                                int totalSize = csd0.remaining() + (csd1 != null ? csd1.remaining() : 0);
                                byte[] configData = new byte[totalSize];
                                int csd0Len = csd0.remaining();
                                csd0.get(configData, 0, csd0Len);
                                if (csd1 != null) {
                                    csd1.get(configData, csd0Len, csd1.remaining());
                                }
                                sendPacket(PTS_FLAG_CONFIG, configData, output);
                                configSent = true;
                                lastPacketSentTime = System.currentTimeMillis();
                                System.out.println("[MirrorDroid] Sent SPS/PPS from output format changed (" + configData.length + " bytes)");
                            }
                        } catch (IOException ioe) {
                            throw ioe;
                        } catch (Throwable t) {
                            System.err.println("[MirrorDroid] Error sending format SPS/PPS: " + t);
                        }
                        continue;
                    }

                    if (outputIndex == MediaCodec.INFO_TRY_AGAIN_LATER) {
                        // Screen is static — send a heartbeat packet every 1.0s to keep TCP connection & ADB tunnel alive
                        long staticNow = System.currentTimeMillis();
                        if (staticNow - lastPacketSentTime > 1000) {
                            try {
                                long pts = (System.nanoTime() / 1000L) & PTS_MASK;
                                ByteBuffer header = ByteBuffer.allocate(12);
                                header.putLong(pts);
                                header.putInt(0); // size = 0 indicates heartbeat
                                output.write(header.array());
                                output.flush();
                                lastPacketSentTime = staticNow;

                                // Request a sync frame to prompt MediaCodec to capture the latest screen state
                                android.os.Bundle b = new android.os.Bundle();
                                b.putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0);
                                codec.setParameters(b);

                                // Check if screen orientation or logical size changed
                                android.graphics.Point curDims = device.getLogicalDimensions();
                                if (curDims != null && (curDims.x != lastSrcW || curDims.y != lastSrcH)) {
                                    System.out.println("[MirrorDroid] Display dimensions changed: " + curDims.x + "x" + curDims.y);
                                    lastSrcW = curDims.x;
                                    lastSrcH = curDims.y;
                                    updateDisplayProjection(curDims.x, curDims.y, currentWidth, currentHeight);
                                }
                            } catch (IOException ioe) {
                                throw ioe; // rethrow to be handled by outer catch
                            } catch (Throwable ignored) {}
                        }
                        continue;
                    }

                    if (outputIndex < 0) {
                        // Other info change, skip
                        continue;
                    }

                    try {
                        ByteBuffer outputBuffer = codec.getOutputBuffer(outputIndex);
                        if (outputBuffer == null) {
                            continue;
                        }

                        boolean isConfig = (bufferInfo.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0;
                        boolean isKeyFrame = (bufferInfo.flags & MediaCodec.BUFFER_FLAG_KEY_FRAME) != 0;

                        if (isConfig) {
                            configSent = true;
                        }

                        // Build the PTS+flags u64
                        long pts = bufferInfo.presentationTimeUs & PTS_MASK;
                        if (isConfig) {
                            pts |= PTS_FLAG_CONFIG;
                        }
                        if (isKeyFrame) {
                            pts |= PTS_FLAG_KEYFRAME;
                        }

                        int size = bufferInfo.size;

                        // Write the packet header: u64 pts_and_flags + u32 size
                        ByteBuffer header = ByteBuffer.allocate(12);
                        header.putLong(pts);
                        header.putInt(size);
                        output.write(header.array());

                        // Write payload using reusable buffer (expands if ever needed)
                        if (payloadBuffer.length < size) {
                            payloadBuffer = new byte[Math.max(size, payloadBuffer.length * 2)];
                        }
                        outputBuffer.position(bufferInfo.offset);
                        outputBuffer.limit(bufferInfo.offset + size);
                        outputBuffer.get(payloadBuffer, 0, size);
                        output.write(payloadBuffer, 0, size);
                        output.flush();

                        lastPacketSentTime = System.currentTimeMillis();

                        // Mark that we successfully sent at least one frame
                        if (!isConfig) {
                            sentAnyFrame = true;
                            consecutiveRestarts = 0;
                        }

                        if ((bufferInfo.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                            System.out.println("[MirrorDroid] END_OF_STREAM received from encoder, recovering encoder...");
                            needsRestart = true;
                            break;
                        }

                    } finally {
                        codec.releaseOutputBuffer(outputIndex, false);
                    }
                }

                // If we sent frames successfully, reset the restart counter
                if (sentAnyFrame) {
                    consecutiveRestarts = 0;
                }

            } catch (IOException e) {
                // Connection lost — expected when client disconnects. This is fatal.
                System.out.println("[MirrorDroid] Stream output error (client disconnected?): "
                        + e.getMessage());
                break; // Don't retry on IOException — client is gone
            } catch (Throwable t) {
                System.err.println("[MirrorDroid] Encoder error: " + t);
                t.printStackTrace();
                needsRestart = true;
            } finally {
                // Clean up current encoder/display before potential restart
                cleanupEncoder();
            }

            if (!running) {
                break;
            }

            if (needsRestart) {
                consecutiveRestarts = isRotationRestart ? 0 : (consecutiveRestarts + 1);
                long backoffMs = isRotationRestart ? 50 : Math.min(500, 100 + consecutiveRestarts * 50);
                System.out.println("[MirrorDroid] Recovering encoder (attempt " + consecutiveRestarts
                        + ", pausing " + backoffMs + "ms)...");

                // Send heartbeat during recovery cycle so client TCP socket stays alive
                try {
                    long pts = (System.nanoTime() / 1000L) & PTS_MASK;
                    ByteBuffer header = ByteBuffer.allocate(12);
                    header.putLong(pts);
                    header.putInt(0); // size = 0 indicates heartbeat
                    output.write(header.array());
                    output.flush();
                } catch (IOException ioe) {
                    System.out.println("[MirrorDroid] Client disconnected during encoder recovery.");
                    break;
                } catch (Throwable ignored) {}

                try {
                    Thread.sleep(backoffMs);
                } catch (InterruptedException ignored) {}
            }
        }

        System.out.println("[MirrorDroid] streamScreen() finished.");
    }

    /**
     * Creates and configures the MediaCodec H.264 encoder with low-latency settings.
     */
    private MediaCodec createEncoder(int width, int height) throws IOException {
        String mimeType;
        switch (codecId) {
            case 2:
                mimeType = MediaFormat.MIMETYPE_VIDEO_HEVC;
                break;
            case 3:
                mimeType = MediaFormat.MIMETYPE_VIDEO_AV1;
                break;
            default:
                mimeType = MediaFormat.MIMETYPE_VIDEO_AVC;
                break;
        }

        MediaFormat format = MediaFormat.createVideoFormat(mimeType, width, height);

        // Color format for Surface input
        format.setInteger(MediaFormat.KEY_COLOR_FORMAT,
                MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);

        // Bit rate
        format.setInteger(MediaFormat.KEY_BIT_RATE, bitRate);

        // Frame rate
        format.setInteger(MediaFormat.KEY_FRAME_RATE, maxFps);

        // I-frame interval (in seconds)
        format.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, I_FRAME_INTERVAL);

        // Low-latency encoder settings: Prefer VBR for smooth motion and to avoid MediaTek encoder crashes
        try {
            format.setInteger(MediaFormat.KEY_BITRATE_MODE,
                    MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_VBR);
        } catch (Throwable ignored) {}

        // Realtime priority
        try {
            format.setInteger(MediaFormat.KEY_PRIORITY, 0);
        } catch (Throwable ignored) {}

        // Low latency encoding flags (standard Android APIs only)
        try {
            format.setInteger(MediaFormat.KEY_LATENCY, 0);
        } catch (Throwable ignored) {}
        try {
            format.setInteger("low-latency", 1);
        } catch (Throwable ignored) {}
        try {
            format.setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0);
        } catch (Throwable ignored) {}
        try {
            // Intra-refresh period for smooth, low-latency Wi-Fi streaming
            format.setInteger(MediaFormat.KEY_INTRA_REFRESH_PERIOD, maxFps);
        } catch (Throwable ignored) {}

        // Baseline profile with low-latency settings

        // Use Baseline profile with zero B-frames for lowest possible encoding latency
        if (MediaFormat.MIMETYPE_VIDEO_AVC.equals(mimeType)) {
            try {
                format.setInteger(MediaFormat.KEY_PROFILE,
                        MediaCodecInfo.CodecProfileLevel.AVCProfileBaseline);
                format.setInteger(MediaFormat.KEY_LEVEL,
                        MediaCodecInfo.CodecProfileLevel.AVCLevel4);
            } catch (Throwable ignored) {}
        }

        // Create the encoder
        MediaCodec codec = MediaCodec.createEncoderByType(mimeType);
        try {
            codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        } catch (Throwable e) {
            System.out.println("[MirrorDroid] Initial configure failed (" + e.getMessage() + "), retrying with safe standard format...");
            int alignedWidth = (width + 15) & ~15;
            int alignedHeight = (height + 15) & ~15;
            MediaFormat safe = MediaFormat.createVideoFormat(mimeType, alignedWidth, alignedHeight);
            safe.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
            safe.setInteger(MediaFormat.KEY_BIT_RATE, bitRate);
            safe.setInteger(MediaFormat.KEY_FRAME_RATE, maxFps);
            safe.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, I_FRAME_INTERVAL);
            try {
                safe.setInteger(MediaFormat.KEY_BITRATE_MODE, MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR);
            } catch (Throwable ignored) {}
            codec.configure(safe, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        }

        System.out.println("[MirrorDroid] Encoder created: " + codec.getName()
                + " (" + mimeType + ")");

        return codec;
    }

    /**
     * Creates a VirtualDisplay that mirrors the main display onto the encoder's surface.
     * Uses reflection to access the hidden DisplayManager API.
     */
    private VirtualDisplay createVirtualDisplay(Surface surface, int width, int height)
            throws Exception {

        // 1. Android 14+ / 15 / 16+: VirtualDisplayConfig via DisplayManagerGlobal / IDisplayManager
        // This is the official, stable path on Android 14, 15, and 16+ (SurfaceControl.createDisplay was removed in API 35+)
        if (Build.VERSION.SDK_INT >= 34) {
            try {
                VirtualDisplay vd = createVirtualDisplayApi34(surface, width, height);
                if (vd != null) {
                    return vd;
                }
            } catch (Throwable t) {
                System.out.println("[MirrorDroid] Api34 VirtualDisplay notice: " + t.getMessage());
            }
        }

        // 2. SurfaceControl mirror display (for Android 5-13, and Android 14 fallback)
        try {
            VirtualDisplay vd = createVirtualDisplayFallback(surface, width, height, 0);
            return vd;
        } catch (Throwable t) {
            System.out.println("[MirrorDroid] SurfaceControl display creation notice: " + t.getMessage());
        }

        // 3. DisplayManagerGlobal reflection fallback
        return createVirtualDisplayReflection(surface, width, height);
    }

    /**
     * Android 14+ virtual display creation.
     */
    private VirtualDisplay createVirtualDisplayApi34(Surface surface, int width, int height)
            throws Exception {
        try {
            Class<?> dmgClass = Class.forName("android.hardware.display.DisplayManagerGlobal");
            Object dmg = dmgClass.getMethod("getInstance").invoke(null);
            java.lang.reflect.Field mDmField = dmgClass.getDeclaredField("mDm");
            mDmField.setAccessible(true);
            Object mDm = mDmField.get(dmg);

            Class<?> vdcBuilderClass = Class.forName("android.hardware.display.VirtualDisplayConfig$Builder");
            java.lang.reflect.Constructor<?> ctor = vdcBuilderClass.getConstructor(String.class, int.class, int.class, int.class);
            Object vdcBuilder = ctor.newInstance("mirrordroid", width, height, 1);
            vdcBuilderClass.getMethod("setSurface", Surface.class).invoke(vdcBuilder, surface);
            // VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR (16) | VIRTUAL_DISPLAY_FLAG_PUBLIC (1)
            vdcBuilderClass.getMethod("setFlags", int.class).invoke(vdcBuilder, 16 | 1);
            try {
                vdcBuilderClass.getMethod("setDisplayIdToMirror", int.class).invoke(vdcBuilder, 0);
            } catch (Throwable ignored) {}
            Object config = vdcBuilderClass.getMethod("build").invoke(vdcBuilder);

            Class<?> callbackClass = Class.forName("android.hardware.display.IVirtualDisplayCallback");
            final android.os.Binder token = new android.os.Binder();
            Object callback = java.lang.reflect.Proxy.newProxyInstance(
                    Thread.currentThread().getContextClassLoader(),
                    new Class<?>[]{callbackClass},
                    (proxy, method, args) -> {
                        if ("asBinder".equals(method.getName())) {
                            return token;
                        }
                        return null;
                    }
            );

            java.lang.reflect.Method createMethod = mDm.getClass().getMethod("createVirtualDisplay",
                    Class.forName("android.hardware.display.VirtualDisplayConfig"),
                    callbackClass,
                    Class.forName("android.media.projection.IMediaProjection"),
                    String.class);

            int displayId = (Integer) createMethod.invoke(mDm, config, callback, null, "com.android.shell");
            System.out.println("[MirrorDroid] Android 14+ IDisplayManager.createVirtualDisplay displayId=" + displayId);

            if (displayId >= 0) {
                java.lang.reflect.Method wrapMethod = dmgClass.getMethod("createVirtualDisplayWrapper",
                        Class.forName("android.hardware.display.VirtualDisplayConfig"),
                        callbackClass,
                        int.class);
                VirtualDisplay vd = (VirtualDisplay) wrapMethod.invoke(dmg, config, callback, displayId);
                if (vd != null) {
                    System.out.println("[MirrorDroid] Android 14+ VirtualDisplay created successfully!");
                    return vd;
                }
            }
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] Android 14+ VirtualDisplay creation error: " + t);
            t.printStackTrace();
        }

        return createVirtualDisplayReflection(surface, width, height);
    }

    /**
     * Creates a virtual display using reflection on hidden APIs.
     * This mirrors the main display content to our encoder surface.
     */
    private VirtualDisplay createVirtualDisplayReflection(Surface surface,
                                                           int width, int height)
            throws Exception {
        // Get DisplayManager instance via reflection
        Class<?> dmgClass = Class.forName("android.hardware.display.DisplayManagerGlobal");
        Object dmg = dmgClass.getMethod("getInstance").invoke(null);

        // VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR (0x10) | VIRTUAL_DISPLAY_FLAG_PUBLIC (0x01)
        // Omit SECURE flag (0x04) which requires privileged system signature on Android 11+ and causes crash on animated system menus
        int flags = 0x10 | 0x01;

        // Try the createVirtualDisplay method
        try {
            java.lang.reflect.Method createMethod = dmgClass.getMethod(
                    "createVirtualDisplay",
                    /* IVirtualDisplayCallback */ Class.forName(
                            "android.hardware.display.IVirtualDisplayCallback"),
                    /* projection */ android.media.projection.MediaProjection.class,
                    /* String packageName */ String.class,
                    /* String name */ String.class,
                    /* int width */ int.class,
                    /* int height */ int.class,
                    /* int densityDpi */ int.class,
                    /* Surface surface */ Surface.class,
                    /* int flags */ int.class,
                    /* String uniqueId */ String.class
            );

            // Create a stub callback
            Object callback = java.lang.reflect.Proxy.newProxyInstance(
                    Thread.currentThread().getContextClassLoader(),
                    new Class<?>[]{Class.forName(
                            "android.hardware.display.IVirtualDisplayCallback")},
                    (proxy, method, args) -> {
                        if ("asBinder".equals(method.getName())) {
                            return null;
                        }
                        return null;
                    }
            );

            Object result = createMethod.invoke(dmg,
                    callback,           // callback
                    null,               // projection (null = use shell permissions)
                    "com.android.shell", // package name: must match shell UID (2000) on Android 14+
                    "mirrordroid",      // display name
                    width,              // width
                    height,             // height
                    1,                  // density DPI (1 = don't care)
                    surface,            // surface
                    flags,              // flags
                    null                // unique ID
            );

            if (result == null) {
                throw new RuntimeException("createVirtualDisplay returned null");
            }

            System.out.println("[MirrorDroid] Virtual display created (reflection method)");
            return (VirtualDisplay) result;

        } catch (Throwable e) {
            System.out.println("[MirrorDroid] Trying alternative virtual display creation (" + e.getMessage() + ")...");
            return createVirtualDisplayFallback(surface, width, height, flags);
        }
    }

    /**
     * Fallback method: use SurfaceControl directly to create a mirror display.
     * Compatible across Android 5 through Android 14+.
     */
    private VirtualDisplay createVirtualDisplayFallback(Surface surface,
                                                         int width, int height,
                                                         int flags)
            throws Exception {
        Class<?> scClass = Class.forName("android.view.SurfaceControl");

        // Destroy any previously active fallback display token to prevent leaks and conflicting projections
        destroyFallbackDisplay();

        // Create a new display via SurfaceControl.createDisplay(name, secure)
        // On Android 15/16+, SurfaceControl.createDisplay is removed; fallback to DisplayControl.createVirtualDisplay
        IBinder displayToken = null;
        try {
            java.lang.reflect.Method createDisplay = scClass.getMethod(
                    "createDisplay", String.class, boolean.class);
            displayToken = (IBinder) createDisplay.invoke(null, "mirrordroid", false);
        } catch (NoSuchMethodException nsme) {
            try {
                Class<?> dcClass = Class.forName("com.android.server.display.DisplayControl");
                try {
                    java.lang.reflect.Method m = dcClass.getMethod(
                            "createVirtualDisplay", String.class, boolean.class, String.class, float.class);
                    displayToken = (IBinder) m.invoke(null, "mirrordroid", false, "mirrordroid", 60.0f);
                } catch (NoSuchMethodException e2) {
                    java.lang.reflect.Method m = dcClass.getMethod(
                            "createVirtualDisplay", String.class, boolean.class);
                    displayToken = (IBinder) m.invoke(null, "mirrordroid", false);
                }
            } catch (Throwable t2) {
                throw nsme;
            }
        }

        if (displayToken == null) {
            throw new RuntimeException("Could not create display token via SurfaceControl or DisplayControl");
        }
        this.fallbackDisplayToken = displayToken;

        // Dynamically get current logical screen orientation and dimensions so full screen is captured without cropping
        android.graphics.Point dims = device.getLogicalDimensions();
        int srcW = (dims != null && dims.x > 0) ? dims.x : width;
        int srcH = (dims != null && dims.y > 0) ? dims.y : height;
        android.graphics.Rect sourceRect = new android.graphics.Rect(0, 0, srcW, srcH);
        android.graphics.Rect displayRect = new android.graphics.Rect(0, 0, width, height);

        boolean configured = false;
        if (Build.VERSION.SDK_INT >= 29) {
            try {
                Class<?> transactionClass = Class.forName("android.view.SurfaceControl$Transaction");
                Object transaction = transactionClass.getConstructor().newInstance();

                java.lang.reflect.Method setDisplaySurface = transactionClass.getMethod(
                        "setDisplaySurface", IBinder.class, Surface.class);
                java.lang.reflect.Method setDisplayProjection = transactionClass.getMethod(
                        "setDisplayProjection", IBinder.class, int.class,
                        android.graphics.Rect.class, android.graphics.Rect.class);
                java.lang.reflect.Method setDisplayLayerStack = transactionClass.getMethod(
                        "setDisplayLayerStack", IBinder.class, int.class);
                java.lang.reflect.Method apply = transactionClass.getMethod("apply");

                setDisplaySurface.invoke(transaction, displayToken, surface);
                setDisplayProjection.invoke(transaction, displayToken, 0, sourceRect, displayRect);
                setDisplayLayerStack.invoke(transaction, displayToken, 0);
                apply.invoke(transaction);
                configured = true;

                System.out.println("[MirrorDroid] Virtual display configured (SurfaceControl.Transaction API 29-34+, source="
                        + srcW + "x" + srcH + " -> display=" + width + "x" + height + ")");
            } catch (Throwable t) {
                System.out.println("[MirrorDroid] SurfaceControl.Transaction fallback: " + t.getMessage());
            }
        }

        if (!configured) {
            // Android 5-11: Legacy openTransaction / closeTransaction
            java.lang.reflect.Method openTransaction = scClass.getMethod("openTransaction");
            java.lang.reflect.Method closeTransaction = scClass.getMethod("closeTransaction");
            java.lang.reflect.Method setDisplaySurface = scClass.getMethod(
                    "setDisplaySurface", IBinder.class, Surface.class);
            java.lang.reflect.Method setDisplayProjection = scClass.getMethod(
                    "setDisplayProjection", IBinder.class, int.class,
                    android.graphics.Rect.class, android.graphics.Rect.class);
            java.lang.reflect.Method setDisplayLayerStack = scClass.getMethod(
                    "setDisplayLayerStack", IBinder.class, int.class);

            openTransaction.invoke(null);
            try {
                setDisplaySurface.invoke(null, displayToken, surface);
                setDisplayProjection.invoke(null, displayToken, 0, sourceRect, displayRect);
                setDisplayLayerStack.invoke(null, displayToken, 0);
            } finally {
                closeTransaction.invoke(null);
            }

            System.out.println("[MirrorDroid] Virtual display configured (Legacy SurfaceControl, source="
                    + srcW + "x" + srcH + " -> display=" + width + "x" + height + ")");
        }
        return null;
    }

    private void destroyFallbackDisplay() {
        if (fallbackDisplayToken != null) {
            try {
                Class<?> scClass = Class.forName("android.view.SurfaceControl");
                java.lang.reflect.Method destroyDisplay = scClass.getMethod("destroyDisplay", IBinder.class);
                destroyDisplay.invoke(null, fallbackDisplayToken);
                System.out.println("[MirrorDroid] Old SurfaceControl display destroyed");
            } catch (Throwable ignored) {}
            fallbackDisplayToken = null;
        }
    }

    /**
     * Dynamically updates display projection on orientation or size change without restarting the encoder.
     */
    private void updateDisplayProjection(int srcW, int srcH, int dstW, int dstH) {
        if (fallbackDisplayToken == null) {
            return;
        }
        try {
            Class<?> scClass = Class.forName("android.view.SurfaceControl");
            android.graphics.Rect sourceRect = new android.graphics.Rect(0, 0, srcW, srcH);
            android.graphics.Rect displayRect = new android.graphics.Rect(0, 0, dstW, dstH);

            if (Build.VERSION.SDK_INT >= 29) {
                try {
                    Class<?> transactionClass = Class.forName("android.view.SurfaceControl$Transaction");
                    Object transaction = transactionClass.getConstructor().newInstance();
                    java.lang.reflect.Method setDisplayProjection = transactionClass.getMethod(
                            "setDisplayProjection", IBinder.class, int.class,
                            android.graphics.Rect.class, android.graphics.Rect.class);
                    java.lang.reflect.Method apply = transactionClass.getMethod("apply");
                    setDisplayProjection.invoke(transaction, fallbackDisplayToken, 0, sourceRect, displayRect);
                    apply.invoke(transaction);
                    System.out.println("[MirrorDroid] Display projection updated dynamically (Transaction): "
                            + srcW + "x" + srcH + " -> " + dstW + "x" + dstH);
                    return;
                } catch (Throwable ignored) {}
            }

            java.lang.reflect.Method openTransaction = scClass.getMethod("openTransaction");
            java.lang.reflect.Method closeTransaction = scClass.getMethod("closeTransaction");
            java.lang.reflect.Method setDisplayProjection = scClass.getMethod(
                    "setDisplayProjection", IBinder.class, int.class,
                    android.graphics.Rect.class, android.graphics.Rect.class);

            openTransaction.invoke(null);
            try {
                setDisplayProjection.invoke(null, fallbackDisplayToken, 0, sourceRect, displayRect);
            } finally {
                closeTransaction.invoke(null);
            }
            System.out.println("[MirrorDroid] Display projection updated dynamically (Legacy): "
                    + srcW + "x" + srcH + " -> " + dstW + "x" + dstH);
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] Failed to update display projection: " + t.getMessage());
        }
    }

    private void sendPacket(long ptsAndFlags, byte[] data, OutputStream output) throws IOException {
        ByteBuffer header = ByteBuffer.allocate(12);
        header.putLong(ptsAndFlags);
        header.putInt(data.length);
        output.write(header.array());
        output.write(data);
        output.flush();
    }

    /**
     * Stops the encoder and releases resources.
     */
    /**
     * Cleans up the current encoder and virtual display without stopping the running flag.
     * Used during encoder restart cycles.
     */
    private void cleanupEncoder() {
        if (codec != null) {
            try {
                codec.stop();
                codec.release();
            } catch (Exception ignored) {}
            codec = null;
        }
        if (virtualDisplay != null) {
            try {
                virtualDisplay.release();
            } catch (Exception ignored) {}
            virtualDisplay = null;
        }
        destroyFallbackDisplay();
    }

    public boolean isRunning() {
        return running;
    }

    public void stop() {
        running = false;
        cleanupEncoder();
        System.out.println("[MirrorDroid] Encoder stopped.");
    }

    /**
     * Requests a keyframe from the encoder.
     * Useful after rotation or when the client requests a sync.
     */
    public void requestKeyFrame() {
        if (codec != null && Build.VERSION.SDK_INT >= 19) {
            try {
                android.os.Bundle params = new android.os.Bundle();
                params.putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0);
                codec.setParameters(params);
                System.out.println("[MirrorDroid] Keyframe requested.");
            } catch (Exception e) {
                System.err.println("[MirrorDroid] Failed to request keyframe: " + e);
            }
        }
    }
}
