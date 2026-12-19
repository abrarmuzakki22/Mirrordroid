// server/src/com/mirrordroid/AudioEncoder.java
// Captures device audio and streams Opus or raw PCM packets to the client.

package com.mirrordroid;

import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioPlaybackCaptureConfiguration;
import android.media.AudioRecord;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.os.Build;

import java.io.IOException;
import java.io.OutputStream;
import java.lang.reflect.Constructor;
import java.lang.reflect.Method;
import java.nio.ByteBuffer;

public class AudioEncoder implements Runnable {

    public static final int CODEC_OPUS = 1;
    public static final int CODEC_PCM = 2;
    public static final int CODEC_AAC = 3;

    private static final int SAMPLE_RATE = 48000;
    private static final int CHANNELS = 2;
    private static final int CHANNEL_CONFIG = AudioFormat.CHANNEL_IN_STEREO;
    private static final int AUDIO_FORMAT = AudioFormat.ENCODING_PCM_16BIT;

    private final OutputStream out;
    private final int codecId;
    private final int bitRate;
    private final boolean audioDup;
    private final int audioSource;
    private volatile boolean running = true;

    public AudioEncoder(OutputStream out, int codecId, int bitRate) {
        this(out, codecId, bitRate, true, 0);
    }

    public AudioEncoder(OutputStream out, int codecId, int bitRate, boolean audioDup) {
        this(out, codecId, bitRate, audioDup, 0);
    }

    public AudioEncoder(OutputStream out, int codecId, int bitRate, boolean audioDup, int audioSource) {
        this.out = out;
        this.codecId = codecId;
        this.bitRate = bitRate;
        this.audioDup = audioDup;
        this.audioSource = audioSource;
    }

    @Override
    public void run() {
        AudioRecord recorder = null;
        MediaCodec codec = null;
        try {
            System.out.println("[MirrorDroid] AudioEncoder starting (codec=" + codecId + ", rate=" + bitRate + ", source=" + audioSource + ")");

            // 1. Send 4-byte audio handshake
            sendHandshake(SAMPLE_RATE, CHANNELS, codecId);

            // 2. Initialize AudioRecord
            recorder = createAudioRecord();
            if (recorder == null || recorder.getRecordingState() != AudioRecord.RECORDSTATE_RECORDING) {
                System.err.println("[MirrorDroid] Audio capture unavailable on this device. Keeping stream alive in silent mode.");
                ByteBuffer silentHeader = ByteBuffer.allocate(12);
                while (running) {
                    try {
                        Thread.sleep(1000);
                        silentHeader.clear();
                        silentHeader.putLong(System.nanoTime() / 1000L);
                        silentHeader.putInt(0);
                        out.write(silentHeader.array());
                        out.flush();
                    } catch (IOException e) {
                        break;
                    } catch (InterruptedException ignored) {
                        break;
                    }
                }
                return;
            }

            System.out.println("[MirrorDroid] Audio recording active.");
            sActiveRecorder = recorder;

            if (codecId == CODEC_OPUS) {
                streamOpus(recorder);
            } else {
                streamPcm(recorder);
            }

        } catch (Throwable e) {
            System.err.println("[MirrorDroid] Audio stream stopped: " + e.getMessage());
        } finally {
            if (sActiveRecorder == recorder) {
                sActiveRecorder = null;
            }
            if (recorder != null) {
                try {
                    recorder.stop();
                    recorder.release();
                } catch (Exception ignored) {}
                recorder = null;
            }
            if (codec != null) {
                try {
                    codec.stop();
                    codec.release();
                } catch (Exception ignored) {}
                codec = null;
            }
            System.out.println("[MirrorDroid] AudioEncoder stopped.");
        }
    }

    private void sendHandshake(int sampleRate, int channels, int codec) throws IOException {
        ByteBuffer buf = ByteBuffer.allocate(4);
        buf.putShort((short) sampleRate);
        buf.put((byte) channels);
        buf.put((byte) codec);
        out.write(buf.array());
        out.flush();
    }

    public static class FakeContext extends android.app.Application {
        private final android.content.Context base;

        public FakeContext(android.content.Context base) {
            this.base = base;
            try {
                attachBaseContext(base);
            } catch (Throwable ignored) {}
        }

        @Override
        public String getPackageName() {
            return "com.android.shell";
        }

        @Override
        public String getOpPackageName() {
            return "com.android.shell";
        }

        public String getBasePackageName() {
            return "com.android.shell";
        }

        @Override
        public android.content.Context getApplicationContext() {
            return this;
        }

        @Override
        public Object getSystemService(String name) {
            if (base != null) {
                try {
                    Object svc = base.getSystemService(name);
                    if (svc != null) return svc;
                } catch (Throwable ignored) {}
            }
            if (AUDIO_SERVICE.equals(name)) {
                try {
                    Constructor<android.media.AudioManager> ctor = android.media.AudioManager.class.getDeclaredConstructor(android.content.Context.class);
                    ctor.setAccessible(true);
                    return ctor.newInstance(this);
                } catch (Throwable t) {
                    try {
                        Constructor<android.media.AudioManager> ctor = android.media.AudioManager.class.getDeclaredConstructor();
                        ctor.setAccessible(true);
                        return ctor.newInstance();
                    } catch (Throwable ignored) {}
                }
            }
            return null;
        }

        @Override
        public String getSystemServiceName(Class<?> serviceClass) {
            if (android.media.AudioManager.class.equals(serviceClass)) {
                return AUDIO_SERVICE;
            }
            return null;
        }

        public android.content.AttributionSource getAttributionSource() {
            if (Build.VERSION.SDK_INT >= 31) {
                return new android.content.AttributionSource.Builder(android.os.Process.myUid())
                        .setPackageName("com.android.shell")
                        .build();
            }
            return null;
        }
    }

    private static volatile android.content.Context sSystemContext = null;
    private static volatile AudioRecord sActiveRecorder = null;

    public static synchronized void releaseActiveRecorder() {
        AudioRecord rec = sActiveRecorder;
        sActiveRecorder = null;
        if (rec != null) {
            try {
                rec.stop();
            } catch (Throwable ignored) {}
            try {
                rec.release();
            } catch (Throwable ignored) {}
        }
    }

    public static synchronized android.content.Context prepareSystemContext() {
        if (sSystemContext != null) {
            return sSystemContext;
        }
        try {
            if (android.os.Looper.myLooper() == null) {
                try {
                    android.os.Looper.prepareMainLooper();
                } catch (Throwable ignored) {}
            }
            Class<?> activityThreadClass = Class.forName("android.app.ActivityThread");
            Object activityThread = null;
            try {
                Method currentActivityThreadMethod = activityThreadClass.getMethod("currentActivityThread");
                activityThread = currentActivityThreadMethod.invoke(null);
            } catch (Throwable ignored) {}

            if (activityThread == null) {
                try {
                    Method systemMainMethod = activityThreadClass.getMethod("systemMain");
                    activityThread = systemMainMethod.invoke(null);
                } catch (Throwable t1) {
                    try {
                        Constructor<?> ctor = activityThreadClass.getDeclaredConstructor();
                        ctor.setAccessible(true);
                        activityThread = ctor.newInstance();

                        java.lang.reflect.Field sCurrentField = activityThreadClass.getDeclaredField("sCurrentActivityThread");
                        sCurrentField.setAccessible(true);
                        sCurrentField.set(null, activityThread);
                    } catch (Throwable ignored) {}
                }
            }

            android.content.Context systemContext = null;
            if (activityThread != null) {
                try {
                    Method getContextMethod = activityThreadClass.getMethod("getSystemContext");
                    systemContext = (android.content.Context) getContextMethod.invoke(activityThread);
                    if (systemContext != null) {
                        try {
                            java.lang.reflect.Field opField = systemContext.getClass().getDeclaredField("mOpPackageName");
                            opField.setAccessible(true);
                            opField.set(systemContext, "com.android.shell");
                        } catch (Throwable ignored) {}
                        try {
                            java.lang.reflect.Field baseField = systemContext.getClass().getDeclaredField("mBasePackageName");
                            baseField.setAccessible(true);
                            baseField.set(systemContext, "com.android.shell");
                        } catch (Throwable ignored) {}
                    }
                } catch (Throwable ignored) {}
            }

            FakeContext fakeContext = new FakeContext(systemContext);
            if (activityThread != null) {
                try {
                    java.lang.reflect.Field mInitialAppField = activityThreadClass.getDeclaredField("mInitialApplication");
                    mInitialAppField.setAccessible(true);
                    mInitialAppField.set(activityThread, fakeContext);
                } catch (Throwable t) {
                    System.err.println("[MirrorDroid] Could not set mInitialApplication: " + t);
                }

                try {
                    java.lang.reflect.Field mAllAppsField = activityThreadClass.getDeclaredField("mAllApplications");
                    mAllAppsField.setAccessible(true);
                    Object allApps = mAllAppsField.get(activityThread);
                    if (allApps instanceof java.util.List) {
                        ((java.util.List) allApps).add(fakeContext);
                    }
                } catch (Throwable ignored) {}

                try {
                    java.lang.reflect.Field boundField = activityThreadClass.getDeclaredField("mBoundApplication");
                    boundField.setAccessible(true);
                    Object boundApp = boundField.get(activityThread);
                    if (boundApp != null) {
                        try {
                            java.lang.reflect.Field procField = boundApp.getClass().getDeclaredField("processName");
                            procField.setAccessible(true);
                            procField.set(boundApp, "com.android.shell");
                        } catch (Throwable ignored) {}
                        try {
                            java.lang.reflect.Field appInfoField = boundApp.getClass().getDeclaredField("appInfo");
                            appInfoField.setAccessible(true);
                            android.content.pm.ApplicationInfo appInfo = (android.content.pm.ApplicationInfo) appInfoField.get(boundApp);
                            if (appInfo != null) {
                                appInfo.packageName = "com.android.shell";
                            }
                        } catch (Throwable ignored) {}
                    }
                } catch (Throwable ignored) {}
            }

            sSystemContext = fakeContext;
            try {
                Method m = activityThreadClass.getMethod("currentOpPackageName");
                System.out.println("[MirrorDroid] ActivityThread.currentOpPackageName() = " + m.invoke(null));
            } catch (Throwable t) {
                System.err.println("[MirrorDroid] currentOpPackageName check error: " + t);
            }
            return fakeContext;
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] prepareSystemContext failed: " + t);
            t.printStackTrace();
            return null;
        }
    }

    private static void startWorkaroundAndroid11() {
        if (Build.VERSION.SDK_INT == 30) {
            try {
                System.out.println("[MirrorDroid] Android 11: Activating transient shell foreground workaround...");
                Process p = Runtime.getRuntime().exec(new String[]{
                        "am", "start", "-n", "com.android.shell/.HeapDumpActivity", "--activity-no-animation"
                });
                p.waitFor();
            } catch (Throwable t) {
                System.err.println("[MirrorDroid] Android 11 workaround start failed: " + t.getMessage());
            }
        }
    }

    private static void stopWorkaroundAndroid11() {
        if (Build.VERSION.SDK_INT == 30) {
            try {
                Process p = Runtime.getRuntime().exec(new String[]{"am", "force-stop", "com.android.shell"});
                p.waitFor();
                System.out.println("[MirrorDroid] Android 11: Dismissed shell foreground window cleanly.");
            } catch (Throwable t) {
                System.err.println("[MirrorDroid] Android 11 workaround cleanup failed: " + t.getMessage());
            }
        }
    }

    private boolean startAudioRecording(AudioRecord record) {
        if (record == null) return false;

        for (int attempt = 0; attempt < 10; attempt++) {
            try {
                record.startRecording();
                if (record.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) {
                    System.out.println("[MirrorDroid] startRecording SUCCESS (attempt " + (attempt + 1) + ")");
                    return true;
                }
            } catch (Throwable t) {
                System.err.println("[MirrorDroid] startRecording attempt " + (attempt + 1) + " error: " + t.getMessage());
            }
            try {
                Thread.sleep(150);
            } catch (InterruptedException ignored) {
                break;
            }
        }

        return record.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING;
    }

    /**
     * Creates an AudioRecord via Android AudioPolicy API.
     * When duplicateOnDevice is true, uses ROUTE_FLAG_LOOP_BACK_RENDER so audio
     * continues playing through the device speakers while being streamed to PC.
     */
    private AudioRecord createAudioPolicyRecord(boolean duplicateOnDevice) {
        if (Build.VERSION.SDK_INT < 26) {
            return null;
        }
        try {
            Class<?> audioMixingRuleClass = Class.forName("android.media.audiopolicy.AudioMixingRule");
            Class<?> audioMixingRuleBuilderClass = Class.forName("android.media.audiopolicy.AudioMixingRule$Builder");

            Object audioMixingRuleBuilder = audioMixingRuleBuilderClass.getConstructor().newInstance();

            try {
                int mixRolePlayersConstant = audioMixingRuleClass.getField("MIX_ROLE_PLAYERS").getInt(null);
                Method setTargetMixRoleMethod = audioMixingRuleBuilderClass.getMethod("setTargetMixRole", int.class);
                setTargetMixRoleMethod.invoke(audioMixingRuleBuilder, mixRolePlayersConstant);
            } catch (Throwable ignored) {}

            int[] usages = {
                    AudioAttributes.USAGE_ALARM,
                    AudioAttributes.USAGE_ASSISTANCE_ACCESSIBILITY,
                    AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE,
                    AudioAttributes.USAGE_ASSISTANCE_SONIFICATION,
                    AudioAttributes.USAGE_ASSISTANT,
                    AudioAttributes.USAGE_GAME,
                    AudioAttributes.USAGE_MEDIA,
                    AudioAttributes.USAGE_NOTIFICATION,
                    AudioAttributes.USAGE_NOTIFICATION_EVENT,
                    AudioAttributes.USAGE_NOTIFICATION_RINGTONE,
                    AudioAttributes.USAGE_UNKNOWN,
            };

            int ruleMatchAttributeUsageConstant = audioMixingRuleClass.getField("RULE_MATCH_ATTRIBUTE_USAGE").getInt(null);
            Method addMixRuleMethod = audioMixingRuleBuilderClass.getMethod("addMixRule", int.class, Object.class);

            for (int usage : usages) {
                try {
                    AudioAttributes attributes = new AudioAttributes.Builder().setUsage(usage).build();
                    addMixRuleMethod.invoke(audioMixingRuleBuilder, ruleMatchAttributeUsageConstant, attributes);
                } catch (Throwable ignored) {}
            }

            Object audioMixingRule = audioMixingRuleBuilderClass.getMethod("build").invoke(audioMixingRuleBuilder);

            Class<?> audioMixClass = Class.forName("android.media.audiopolicy.AudioMix");
            Class<?> audioMixBuilderClass = Class.forName("android.media.audiopolicy.AudioMix$Builder");

            Object audioMixBuilder = audioMixBuilderClass.getConstructor(audioMixingRuleClass).newInstance(audioMixingRule);

            try {
                Method setMixType = audioMixBuilder.getClass().getMethod("setMixType", int.class);
                int mixTypePlayers = audioMixClass.getField("MIX_TYPE_PLAYERS").getInt(null);
                setMixType.invoke(audioMixBuilder, mixTypePlayers);
            } catch (Throwable ignored) {}

            AudioFormat format = new AudioFormat.Builder()
                    .setEncoding(AUDIO_FORMAT)
                    .setSampleRate(SAMPLE_RATE)
                    .setChannelMask(CHANNEL_CONFIG)
                    .build();

            Method setFormat = audioMixBuilder.getClass().getMethod("setFormat", AudioFormat.class);
            setFormat.invoke(audioMixBuilder, format);

            String flagName = duplicateOnDevice ? "ROUTE_FLAG_LOOP_BACK_RENDER" : "ROUTE_FLAG_LOOP_BACK";
            int routeFlags;
            try {
                routeFlags = audioMixClass.getField(flagName).getInt(null);
            } catch (Throwable t) {
                routeFlags = audioMixClass.getField("ROUTE_FLAG_LOOP_BACK").getInt(null);
            }

            Method setRouteFlags = audioMixBuilder.getClass().getMethod("setRouteFlags", int.class);
            setRouteFlags.invoke(audioMixBuilder, routeFlags);

            Object audioMix = audioMixBuilderClass.getMethod("build").invoke(audioMixBuilder);

            Class<?> audioPolicyClass = Class.forName("android.media.audiopolicy.AudioPolicy");
            Class<?> audioPolicyBuilderClass = Class.forName("android.media.audiopolicy.AudioPolicy$Builder");

            android.content.Context ctx = prepareSystemContext();
            if (ctx == null) {
                return null;
            }
            Object audioPolicyBuilder = audioPolicyBuilderClass.getConstructor(android.content.Context.class).newInstance(ctx);

            Method addMixMethod = audioPolicyBuilderClass.getMethod("addMix", audioMixClass);
            addMixMethod.invoke(audioPolicyBuilder, audioMix);

            Object audioPolicy = audioPolicyBuilderClass.getMethod("build").invoke(audioPolicyBuilder);

            android.media.AudioManager audioManager = (android.media.AudioManager) ctx.getSystemService(android.content.Context.AUDIO_SERVICE);
            if (audioManager == null) {
                System.err.println("[MirrorDroid] Could not obtain AudioManager");
                return null;
            }

            int res;
            try {
                Method registerMethod = android.media.AudioManager.class.getDeclaredMethod("registerAudioPolicy", audioPolicyClass);
                registerMethod.setAccessible(true);
                res = (Integer) registerMethod.invoke(audioManager, audioPolicy);
            } catch (Throwable t2) {
                try {
                    Method staticMethod = android.media.AudioManager.class.getDeclaredMethod("registerAudioPolicyStatic", audioPolicyClass);
                    staticMethod.setAccessible(true);
                    res = (Integer) staticMethod.invoke(null, audioPolicy);
                } catch (Throwable t3) {
                    System.err.println("[MirrorDroid] No registerAudioPolicy method available: " + t3.getMessage());
                    return null;
                }
            }
            if (res != 0) {
                System.err.println("[MirrorDroid] registerAudioPolicy returned " + res);
                return null;
            }

            Method createSink = audioPolicyClass.getMethod("createAudioRecordSink", audioMixClass);
            AudioRecord record = (AudioRecord) createSink.invoke(audioPolicy, audioMix);
            if (record != null && record.getState() == AudioRecord.STATE_INITIALIZED) {
                if (startAudioRecording(record)) {
                    System.out.println("[MirrorDroid] AudioPolicy record sink active (duplicateOnDevice=" + duplicateOnDevice + ")");
                    return record;
                }
                record.release();
            }
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] AudioPolicy setup failed: " + t.getMessage());
        }
        return null;
    }

    private AudioRecord createPlaybackCaptureRecord() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            return null;
        }
        try {
            Class<?> builderClass = Class.forName("android.media.AudioPlaybackCaptureConfiguration$Builder");
            Object configBuilder = null;
            try {
                Constructor<?> ctor = builderClass.getDeclaredConstructor();
                ctor.setAccessible(true);
                configBuilder = ctor.newInstance();
            } catch (Throwable t) {
                try {
                    Constructor<?> ctor = builderClass.getDeclaredConstructor(Class.forName("android.media.projection.MediaProjection"));
                    ctor.setAccessible(true);
                    configBuilder = ctor.newInstance((Object) null);
                } catch (Throwable ignored) {}
            }
            if (configBuilder == null) {
                return null;
            }

            Method addUsage = builderClass.getMethod("addMatchingUsage", int.class);
            addUsage.invoke(configBuilder, AudioAttributes.USAGE_MEDIA);
            addUsage.invoke(configBuilder, AudioAttributes.USAGE_GAME);
            addUsage.invoke(configBuilder, AudioAttributes.USAGE_UNKNOWN);

            Object captureConfig = builderClass.getMethod("build").invoke(configBuilder);

            int minBufSize = AudioRecord.getMinBufferSize(SAMPLE_RATE, CHANNEL_CONFIG, AUDIO_FORMAT);
            int bufferSize = Math.max(minBufSize * 2, 8192);

            AudioFormat format = new AudioFormat.Builder()
                    .setEncoding(AUDIO_FORMAT)
                    .setSampleRate(SAMPLE_RATE)
                    .setChannelMask(CHANNEL_CONFIG)
                    .build();

            AudioRecord.Builder recordBuilder = new AudioRecord.Builder()
                    .setAudioFormat(format)
                    .setBufferSizeInBytes(bufferSize);

            if (sSystemContext != null) {
                try {
                    Method setContextMethod = AudioRecord.Builder.class.getMethod("setContext", android.content.Context.class);
                    setContextMethod.invoke(recordBuilder, sSystemContext);
                } catch (Throwable ignored) {}
            }

            Method setConfig = AudioRecord.Builder.class.getMethod("setAudioPlaybackCaptureConfig",
                    Class.forName("android.media.AudioPlaybackCaptureConfiguration"));
            setConfig.invoke(recordBuilder, captureConfig);

            AudioRecord record = recordBuilder.build();
            if (record != null && record.getState() == AudioRecord.STATE_INITIALIZED) {
                if (startAudioRecording(record)) {
                    System.out.println("[MirrorDroid] AudioPlaybackCapture record active.");
                    return record;
                }
                record.release();
            }
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] Playback capture fallback: " + t.getMessage());
        }
        return null;
    }

    private AudioRecord createAudioRecord() {
        // Release any previous leaked AudioRecord in this process before creating a new one
        releaseActiveRecorder();

        // Guarantee system context and shell package identity before constructing AudioRecord
        prepareSystemContext();

        try {
            int minBufSize = AudioRecord.getMinBufferSize(SAMPLE_RATE, CHANNEL_CONFIG, AUDIO_FORMAT);
            int bufferSize = Math.max(minBufSize * 2, 8192);

            // --- Internal Audio Capture Only ---
            // Under NO circumstance should audio capture ever open the physical microphone (MIC / DEFAULT)!

            // 1. Android 13+ (API >= 33): AudioPolicy supports digital loopback and duplication
            if (Build.VERSION.SDK_INT >= 33) {
                AudioRecord record = createAudioPolicyRecord(audioDup);
                if (record != null && record.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) {
                    System.out.println("[MirrorDroid] AudioPolicy record active (duplicateOnDevice=" + audioDup + ")");
                    return record;
                }
                if (!audioDup) {
                    // Some OEM ROMs (ColorOS/HyperOS) reject ROUTE_FLAG_LOOP_BACK without render; try render loopback
                    record = createAudioPolicyRecord(true);
                    if (record != null && record.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) {
                        System.out.println("[MirrorDroid] AudioPolicy record active with LOOP_BACK_RENDER fallback.");
                        return record;
                    }
                } else {
                    record = createAudioPolicyRecord(false);
                    if (record != null && record.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) {
                        System.out.println("[MirrorDroid] AudioPolicy record active with LOOP_BACK fallback.");
                        return record;
                    }
                }
                System.out.println("[MirrorDroid] AudioPolicy unavailable; trying REMOTE_SUBMIX internal capture.");
            }

            // 2. REMOTE_SUBMIX: Standard internal system audio capture (scrcpy mechanism)
            // AudioFlinger routes internal media/video/game audio to the submix without any microphone input.
            int maxSubmixAttempts = (Build.VERSION.SDK_INT == 30) ? 1 : 3;
            for (int attempt = 1; attempt <= maxSubmixAttempts; attempt++) {
                System.out.println("[MirrorDroid] Capturing internal media audio via REMOTE_SUBMIX (attempt " + attempt + "/" + maxSubmixAttempts + ")...");
                AudioRecord submixRecord = tryAudioRecord(
                        android.media.MediaRecorder.AudioSource.REMOTE_SUBMIX,
                        bufferSize,
                        "REMOTE_SUBMIX (System Playback)"
                );
                if (submixRecord != null) {
                    return submixRecord;
                }
                if (attempt < maxSubmixAttempts) {
                    try {
                        Thread.sleep(250);
                    } catch (InterruptedException ignored) {
                        break;
                    }
                }
            }

            // On Android 11 (API 30), AudioPolicyService rejects REMOTE_SUBMIX for uid 2000 unless
            // com.android.shell briefly enters foreground. Force-stopping com.android.shell immediately
            // after AudioRecord starts prevents any lingering dialog or click-blocking overlay.
            if (Build.VERSION.SDK_INT == 30) {
                startWorkaroundAndroid11();
                try {
                    for (int step = 0; step < 10; step++) {
                        try {
                            Thread.sleep(60);
                        } catch (InterruptedException ignored) {
                            break;
                        }
                        AudioRecord submixRecord = tryAudioRecord(
                                android.media.MediaRecorder.AudioSource.REMOTE_SUBMIX,
                                bufferSize,
                                "REMOTE_SUBMIX (Android 11)"
                        );
                        if (submixRecord != null) {
                            return submixRecord;
                        }
                    }
                } finally {
                    stopWorkaroundAndroid11();
                    Device.reapplyScreenPowerOffIfNeeded();
                }
            }

            // 3. Fallback: AudioPlaybackCapture (API 29+)
            System.out.println("[MirrorDroid] Attempting AudioPlaybackCapture internal fallback...");
            AudioRecord playbackRecord = createPlaybackCaptureRecord();
            if (playbackRecord != null && playbackRecord.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) {
                return playbackRecord;
            }

            System.err.println("[MirrorDroid] Internal audio capture blocked by OS/ROM (microphone never used).");
            return null;
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] createAudioRecord error: " + t.getMessage());
            return null;
        }
    }

    private AudioRecord tryAudioRecord(int source, int bufferSize, String name) {
        try {
            AudioRecord record = null;

            // On Android 12+ (API 31+), always prioritize AudioRecord.Builder with setContext
            // so AttributionSource is correctly tagged with uid 2000 and packageName "com.android.shell"
            if (Build.VERSION.SDK_INT >= 31) {
                try {
                    AudioFormat format = new AudioFormat.Builder()
                            .setEncoding(AUDIO_FORMAT)
                            .setSampleRate(SAMPLE_RATE)
                            .setChannelMask(CHANNEL_CONFIG)
                            .build();
                    AudioRecord.Builder builder = new AudioRecord.Builder()
                            .setAudioSource(source)
                            .setAudioFormat(format)
                            .setBufferSizeInBytes(bufferSize);
                    if (sSystemContext != null) {
                        try {
                            Method setContextMethod = AudioRecord.Builder.class.getMethod("setContext", android.content.Context.class);
                            setContextMethod.invoke(builder, sSystemContext);
                        } catch (Throwable ignored) {}
                    }
                    record = builder.build();
                } catch (Throwable t) {
                    System.err.println("[MirrorDroid] " + name + " builder error: " + t.getMessage());
                }
            }

            if (record == null || record.getState() != AudioRecord.STATE_INITIALIZED) {
                try {
                    record = new AudioRecord(
                            source,
                            SAMPLE_RATE,
                            CHANNEL_CONFIG,
                            AUDIO_FORMAT,
                            bufferSize
                    );
                } catch (Throwable t) {
                    System.err.println("[MirrorDroid] " + name + " constructor error: " + t.getMessage());
                }
            }

            if (record == null || record.getState() != AudioRecord.STATE_INITIALIZED) {
                if (record != null) {
                    try { record.release(); } catch (Throwable ignored) {}
                }
                try {
                    AudioFormat format = new AudioFormat.Builder()
                            .setEncoding(AUDIO_FORMAT)
                            .setSampleRate(SAMPLE_RATE)
                            .setChannelMask(CHANNEL_CONFIG)
                            .build();
                    AudioRecord.Builder builder = new AudioRecord.Builder()
                            .setAudioSource(source)
                            .setAudioFormat(format)
                            .setBufferSizeInBytes(bufferSize);
                    if (sSystemContext != null) {
                        try {
                            Method setContextMethod = AudioRecord.Builder.class.getMethod("setContext", android.content.Context.class);
                            setContextMethod.invoke(builder, sSystemContext);
                        } catch (Throwable ignored) {}
                    }
                    record = builder.build();
                } catch (Throwable t) {
                    System.err.println("[MirrorDroid] " + name + " fallback builder error: " + t.getMessage());
                }
            }

            int state = record != null ? record.getState() : -1;
            System.out.println("[MirrorDroid] " + name + " created, state=" + state);
            if (record != null && state == AudioRecord.STATE_INITIALIZED) {
                if (startAudioRecording(record)) {
                    System.out.println("[MirrorDroid] Using " + name + " audio record.");
                    return record;
                }
                record.release();
            }
        } catch (Throwable t) {
            System.err.println("[MirrorDroid] " + name + " error: " + t.getMessage());
        }
        return null;
    }

    private void streamPcm(AudioRecord recorder) throws IOException {
        // 20ms frames: 48000 samples/sec * 0.02 sec * 2 channels * 2 bytes/sample = 3840 bytes
        int frameBytes = (SAMPLE_RATE / 50) * CHANNELS * 2;
        byte[] pcmBuffer = new byte[frameBytes];
        ByteBuffer headerBuf = ByteBuffer.allocate(12);
        int consecutiveErrors = 0;

        while (running) {
            int read = recorder.read(pcmBuffer, 0, frameBytes);
            if (read > 0) {
                consecutiveErrors = 0;
                long pts = System.nanoTime() / 1000L;
                headerBuf.clear();
                headerBuf.putLong(pts);
                headerBuf.putInt(read);

                out.write(headerBuf.array());
                out.write(pcmBuffer, 0, read);
                out.flush();
            } else if (read == 0) {
                // Buffer momentarily empty or silence; wait briefly without aborting
                try {
                    Thread.sleep(10);
                } catch (InterruptedException ignored) {
                    break;
                }
            } else {
                consecutiveErrors++;
                if (consecutiveErrors >= 50) {
                    System.err.println("[MirrorDroid] AudioRecord read error " + read + " repeated " + consecutiveErrors + " times. Audio capture failed.");
                    break;
                }
                try {
                    Thread.sleep(50);
                } catch (InterruptedException ignored) {
                    break;
                }
            }
        }
    }

    private void streamOpus(AudioRecord recorder) throws Exception {
        MediaCodec codec = MediaCodec.createEncoderByType("audio/opus");
        MediaFormat format = MediaFormat.createAudioFormat("audio/opus", SAMPLE_RATE, CHANNELS);
        format.setInteger(MediaFormat.KEY_BIT_RATE, bitRate);
        format.setInteger(MediaFormat.KEY_COMPLEXITY, 10); // Maximum Opus quality
        codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        codec.start();

        int frameBytes = (SAMPLE_RATE / 50) * CHANNELS * 2; // 20ms PCM
        byte[] pcmBuffer = new byte[frameBytes];
        byte[] outData = new byte[4096];
        MediaCodec.BufferInfo bufferInfo = new MediaCodec.BufferInfo();
        ByteBuffer headerBuf = ByteBuffer.allocate(12);
        int consecutiveErrors = 0;

        try {
            while (running) {
                // Read PCM
                int read = recorder.read(pcmBuffer, 0, frameBytes);
                if (read > 0) {
                    consecutiveErrors = 0;
                    int inputIndex = codec.dequeueInputBuffer(10_000);
                    if (inputIndex >= 0) {
                        ByteBuffer inputBuf = codec.getInputBuffer(inputIndex);
                        inputBuf.clear();
                        inputBuf.put(pcmBuffer, 0, read);
                        long pts = System.nanoTime() / 1000L;
                        codec.queueInputBuffer(inputIndex, 0, read, pts, 0);
                    }
                } else if (read == 0) {
                    // Buffer momentarily empty or silence; wait briefly without aborting
                    try {
                        Thread.sleep(10);
                    } catch (InterruptedException ignored) {
                        break;
                    }
                } else {
                    consecutiveErrors++;
                    if (consecutiveErrors >= 50) {
                        System.err.println("[MirrorDroid] AudioRecord read error " + read + " repeated " + consecutiveErrors + " times. Audio capture failed.");
                        break;
                    }
                    try {
                        Thread.sleep(50);
                    } catch (InterruptedException ignored) {
                        break;
                    }
                }

                // Dequeue encoded Opus packets
                int outputIndex = codec.dequeueOutputBuffer(bufferInfo, 0);
                while (outputIndex >= 0) {
                    ByteBuffer outputBuf = codec.getOutputBuffer(outputIndex);
                    if ((bufferInfo.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0 && bufferInfo.size > 0) {
                        headerBuf.clear();
                        headerBuf.putLong(bufferInfo.presentationTimeUs);
                        headerBuf.putInt(bufferInfo.size);

                        out.write(headerBuf.array());
                        if (bufferInfo.size > outData.length) {
                            outData = new byte[bufferInfo.size];
                        }
                        outputBuf.position(bufferInfo.offset);
                        outputBuf.get(outData, 0, bufferInfo.size);
                        out.write(outData, 0, bufferInfo.size);
                        out.flush();
                    }
                    codec.releaseOutputBuffer(outputIndex, false);
                    outputIndex = codec.dequeueOutputBuffer(bufferInfo, 0);
                }
            }
        } finally {
            try {
                codec.stop();
            } catch (Exception ignored) {}
            try {
                codec.release();
            } catch (Exception ignored) {}
        }
    }

    public void stop() {
        running = false;
    }
}
