// server/src/com/mirrordroid/Server.java
// Entry point for the MirrorDroid Android-side server.
// Launched via: adb shell CLASSPATH=/data/local/tmp/mirrordroid-server.jar \
//   app_process / com.mirrordroid.Server [options]

package com.mirrordroid;

import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.os.Build;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.ByteBuffer;

/**
 * MirrorDroid Server — Main entry point.
 *
 * Runs as a shell-user process via app_process. Sets up two local abstract
 * sockets (video + control), captures the display, encodes to H.264, and
 * streams to the connected desktop client.
 */
public class Server {

    // Default settings (tuned for potato-laptop performance)
    private static int maxSize = 1280;     // 1280px max dimension
    private static int bitRate = 4_000_000; // 4 Mbps (lower CPU load on client)
    private static int maxFps = 30;         // 30 FPS (halves decode workload)
    private static int codecId = 1;       // 1=H.264
    private static boolean sendDummyByte = false;
    private static boolean control = true;

    private static final String SOCKET_NAME_VIDEO = "mirrordroid_video";
    private static final String SOCKET_NAME_CONTROL = "mirrordroid_control";
    private static final String SOCKET_NAME_AUDIO = "mirrordroid_audio";

    // Direct LAN / Wi-Fi ports for zero-overhead local network streaming
    private static final int TCP_PORT_VIDEO = 27183;
    private static final int TCP_PORT_CONTROL = 27184;
    private static final int TCP_PORT_AUDIO = 27185;

    private static boolean audioEnabled = true;
    private static int audioCodecId = 1; // 1=Opus, 2=PCM
    private static int audioBitRate = 128_000;
    private static boolean audioDup = true; // Duplicate audio: play on PC AND keep playing on device
    private static int audioSource = 0; // 0=internal/auto, 1=mic
    private static int oneShotScreenPower = -1;

    public static void main(String[] args) {
        parseArgs(args);
        if (oneShotScreenPower >= 0) {
            try {
                Device d = new Device(0);
                d.setScreenPowerMode(oneShotScreenPower);
            } catch (Throwable t) {
                System.err.println("[MirrorDroid] One-shot screen power error: " + t);
            }
            return;
        }
        Device device = null;
        try {
            AudioEncoder.prepareSystemContext();
            System.out.println("[MirrorDroid] Server starting...");
            System.out.println("[MirrorDroid] Build.DEVICE=" + Build.DEVICE
                    + " Build.MODEL=" + Build.MODEL
                    + " SDK=" + Build.VERSION.SDK_INT);
            System.out.println("[MirrorDroid] maxSize=" + maxSize
                    + " bitRate=" + bitRate
                    + " maxFps=" + maxFps
                    + " codec=" + codecId
                    + " audio=" + audioEnabled);

            // Get device info
            device = new Device(maxSize);
            int width = device.getScreenWidth();
            int height = device.getScreenHeight();
            String deviceName = device.getDeviceName();

            System.out.println("[MirrorDroid] Screen: " + width + "x" + height
                    + " device=" + deviceName);

            // Create dual-mode server sockets: LocalSocket (for USB ADB forward) + Direct LAN TCP
            DualServer videoServer = new DualServer(SOCKET_NAME_VIDEO, TCP_PORT_VIDEO, true);
            DualServer controlServer = new DualServer(SOCKET_NAME_CONTROL, TCP_PORT_CONTROL, true);
            DualServer audioServer = null;

            // Create audio socket (always listen so client can toggle audio at any time)
            try {
                audioServer = new DualServer(SOCKET_NAME_AUDIO, TCP_PORT_AUDIO, true);
                final DualServer finalAudioServer = audioServer;
                Thread audioThread = new Thread(() -> {
                    System.out.println("[MirrorDroid] Audio server listening on port " + TCP_PORT_AUDIO + " (LocalSocket + Direct LAN)...");
                    while (true) {
                        try (StreamConnection audioConn = finalAudioServer.accept(30000)) {
                            if (audioConn != null) {
                                System.out.println("[MirrorDroid] Audio client connected.");
                                AudioEncoder audioEncoder = new AudioEncoder(
                                        audioConn.getOutputStream(), audioCodecId, audioBitRate, audioDup, audioSource);
                                audioEncoder.run();
                            }
                        } catch (Exception e) {
                            System.err.println("[MirrorDroid] Audio connection cycle ended: " + e.getMessage());
                        }
                        try {
                            Thread.sleep(300);
                        } catch (InterruptedException ignored) {
                            break;
                        }
                    }
                }, "audio");
                audioThread.setDaemon(true);
                audioThread.start();
            } catch (Exception e) {
                System.err.println("[MirrorDroid] Could not start audio socket: " + e.getMessage());
            }

            final DualServer finalAudioServerForHook = audioServer;
            final Device finalDeviceForHook = device;
            // Shutdown hook to guarantee immediate socket, AudioRecord, and screen power release on process termination
            Runtime.getRuntime().addShutdownHook(new Thread(() -> {
                AudioEncoder.releaseActiveRecorder();
                if (finalDeviceForHook != null && Device.sScreenPowerOffRequested) {
                    try {
                        finalDeviceForHook.setScreenPowerMode(2);
                    } catch (Throwable ignored) {}
                }
                videoServer.close();
                controlServer.close();
                if (finalAudioServerForHook != null) {
                    finalAudioServerForHook.close();
                }
            }));

            // Wait for client to connect to the video socket (USB forward or Direct LAN)
            StreamConnection videoConn = null;
            long videoDeadline = System.currentTimeMillis() + 30000;
            while (System.currentTimeMillis() < videoDeadline) {
                System.out.println("[MirrorDroid] Waiting for video connection (USB or Direct LAN)...");
                videoConn = videoServer.accept(Math.max(1000, videoDeadline - System.currentTimeMillis()));
                if (videoConn == null) {
                    continue;
                }
                System.out.println("[MirrorDroid] Video client connected.");

                try {
                    if (sendDummyByte) {
                        videoConn.getOutputStream().write(0);
                    }
                    sendHandshake(videoConn.getOutputStream(), deviceName,
                            width, height, codecId);
                    System.out.println("[MirrorDroid] Handshake sent.");
                    break;
                } catch (IOException e) {
                    System.out.println("[MirrorDroid] Client disconnected during handshake (" + e.getMessage() + "), waiting for reconnect...");
                    try { videoConn.close(); } catch (Exception ignored) {}
                    videoConn = null;
                }
            }

            if (videoConn == null) {
                System.err.println("[MirrorDroid] No video client connected within 30s, exiting.");
                System.exit(1);
            }

            // Wait for control connection (up to 4s, proceed without control if absent)
            Controller controller = null;
            if (control) {
                System.out.println("[MirrorDroid] Waiting for control connection...");
                StreamConnection controlConn = controlServer.accept(4000);
                if (controlConn != null) {
                    System.out.println("[MirrorDroid] Control client connected.");
                    android.graphics.Point phys = device.getLogicalDimensions();
                    int physW = (phys != null && phys.x > 0) ? phys.x : width;
                    int physH = (phys != null && phys.y > 0) ? phys.y : height;
                    controller = new Controller(controlConn, device, physW, physH);
                    Thread controlThread = new Thread(controller, "control");
                    controlThread.setDaemon(true);
                    controlThread.start();
                } else {
                    System.out.println("[MirrorDroid] Control connection omitted or timed out, proceeding with video-only.");
                }
            }

            // Start encoding — blocks until connection drops or error
            ScreenEncoder encoder = new ScreenEncoder(
                    device, bitRate, maxFps, codecId);
            if (controller != null) {
                encoder.setController(controller);
            }

            // Resilient stream loop: keep the server process and video socket alive!
            while (encoder.isRunning()) {
                try {
                    encoder.streamScreen(videoConn.getOutputStream(), width, height);
                } catch (IOException e) {
                    System.out.println("[MirrorDroid] Video socket disconnected: " + e.getMessage());
                    break;
                } catch (Throwable t) {
                    System.err.println("[MirrorDroid] Stream recovered from transient error: " + t.getMessage());
                }

                if (!encoder.isRunning()) {
                    break;
                }

                try {
                    Thread.sleep(200);
                } catch (InterruptedException ignored) {}
            }

            System.out.println("[MirrorDroid] Streaming ended.");

        } catch (Throwable e) {
            System.err.println("[MirrorDroid] Fatal error: " + e.getMessage());
            e.printStackTrace();
        } finally {
            System.out.println("[MirrorDroid] Server cleaning up...");
            if (device != null && Device.sScreenPowerOffRequested) {
                try {
                    device.setScreenPowerMode(2); // Always restore screen ON on exit
                } catch (Throwable ignored) {}
            }
            // Brief delay for clean socket teardown before process exits
            try {
                Thread.sleep(500);
            } catch (InterruptedException ignored) {}
            System.out.println("[MirrorDroid] Server exiting.");
            System.exit(0);
        }
    }

    /**
     * Sends the 69-byte video handshake.
     * Format: 64-byte device name (UTF-8, null-padded) + u16 width + u16 height + u8 codec_id
     */
    private static void sendHandshake(OutputStream out, String deviceName,
                                       int width, int height, int codec)
            throws IOException {
        ByteBuffer buf = ByteBuffer.allocate(69);

        // Device name: 64 bytes, null-padded
        byte[] nameBytes = deviceName.getBytes("UTF-8");
        int nameLen = Math.min(nameBytes.length, 64);
        buf.put(nameBytes, 0, nameLen);
        buf.position(64);

        // Width and height as u16
        buf.putShort((short) width);
        buf.putShort((short) height);

        // Codec ID
        buf.put((byte) codec);

        out.write(buf.array());
        out.flush();
    }

    private static void parseArgs(String[] args) {
        for (int i = 0; i < args.length; i++) {
            switch (args[i]) {
                case "--max-size":
                    maxSize = Integer.parseInt(args[++i]);
                    break;
                case "--bit-rate":
                    bitRate = Integer.parseInt(args[++i]);
                    break;
                case "--max-fps":
                    maxFps = Integer.parseInt(args[++i]);
                    break;
                case "--codec":
                    codecId = Integer.parseInt(args[++i]);
                    break;
                case "--audio":
                    audioEnabled = true;
                    break;
                case "--no-audio":
                    audioEnabled = false;
                    break;
                case "--audio-codec":
                    audioCodecId = Integer.parseInt(args[++i]);
                    break;
                case "--audio-bit-rate":
                    audioBitRate = Integer.parseInt(args[++i]);
                    break;
                case "--audio-source":
                    // Always enforce internal system audio only (never open device microphone)
                    String srcVal = args[++i];
                    audioSource = 0;
                    break;
                case "--audio-dup":
                    audioDup = true;
                    break;
                case "--no-audio-dup":
                    audioDup = false;
                    break;
                case "--control":
                    control = true;
                    break;
                case "--no-control":
                    control = false;
                    break;
                case "--send-dummy-byte":
                    sendDummyByte = true;
                    break;
                case "--set-screen-power":
                    oneShotScreenPower = Integer.parseInt(args[++i]);
                    break;
                default:
                    System.err.println("[MirrorDroid] Unknown arg: " + args[i]);
                    break;
            }
        }
    }
}
