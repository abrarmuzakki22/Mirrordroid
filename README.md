# MirrorDroid 🚀

**Ultra-low latency Android screen mirroring, audio streaming, and desktop control without root.**

MirrorDroid displays your Android device's screen on your desktop in real-time, streams device audio with low latency, and lets you control your phone seamlessly with mouse and keyboard. Works over USB and Wi-Fi, requires **no root**, and needs no permanent application installed on the phone.

---

## ✨ Features

- **⚡ Real-Time Video Mirroring**: Ultra-low latency (< 100 ms) H.264 video streaming at 60+ FPS via device hardware `MediaCodec` and desktop PyAV decoding.
- **🔊 Low-Latency Audio Mirroring**: Android 10+ internal audio capture (`AudioPlaybackCaptureConfiguration`) with Opus compression (48 kHz stereo) and smooth playback via `PySide6.QtMultimedia.QAudioSink`.
- **⏱️ Live A/V Synchronization**: Real-time PTS tracking calculating skew delta ($\Delta t = v_{\text{pts}} - a_{\text{pts}}$) displayed continuously in the HUD and status bar.
- **🖱️ Full Mouse & Touch Control**:
  - Left-click & drag: Tap, swipe, fling, and drag-and-drop.
  - Right-click / `Esc`: Android Back button.
  - Middle-click: Android Home button.
  - Mouse wheel: Vertical scrolling.
  - `Ctrl + Mouse wheel`: Multi-touch pinch-to-zoom simulation.
- **⌨️ Keyboard & Hotkeys**: Direct Unicode text injection, special navigation keys (Home, Back, Recents, Power, Volume, Screen Rotate), and customizable shortcuts.
- **📋 Bidirectional Clipboard Sync**: Seamlessly sync clipboard text from PC to phone (`Ctrl+V`) and from phone to PC (`Ctrl+Shift+C` and automatic broadcast).
- **🎛️ Settings & Preferences**: Persistent configuration via `QSettings` (bitrate, framerate, resolution, audio codec, window geometry, and device stay-awake mode).
- **📶 Wireless & USB**: Seamless operation over standard USB debugging or one-click wireless ADB (`adb tcpip 5555`).
- **🛡️ Clean & Non-Invasive**: Runs via `app_process` with shell permissions (`android.permission.INJECT_EVENTS`, `RETRIEVE_WINDOW_INFO`). No root or permanent APK install required.

---

## 🏗️ Architecture

```mermaid
flowchart LR
    subgraph Android Device [Android Device via app_process]
        SC[SurfaceControl VirtualDisplay] --> VE[MediaCodec H.264 Encoder]
        AP[AudioPlaybackCapture] --> AE[MediaCodec Opus Encoder]
        IM[InputManager / IWindowManager] <-- CM[Controller Input Injection]
        CB[IClipboard Service] <--> CBS[Clipboard Sync]

        VE --> VSock[Abstract Socket :mirrordroid]
        AE --> ASock[Abstract Socket :mirrordroid_audio]
        CM <-- CSock[Abstract Socket :mirrordroid_control]
        CBS <--> CSock
    end

    subgraph Host Client [MirrorDroid Desktop App]
        VSock -. ADB Forward 27183 .-> VDec[PyAV H.264 Decoder]
        ASock -. ADB Forward 27185 .-> ADec[PyAV Opus Decoder + QAudioSink]
        CSock .- ADB Forward 27184 .-. Ctrl[ControlManager & Input Bridge]

        VDec --> UI[PySide6 Live OpenGL Viewport]
        ADec --> SPK[Desktop Audio Output]
        UI --> Ctrl
    end
```

---

## 🚀 Quick Start & Run Commands

### Prerequisites
- **Python 3.10+** (Python 3.10, 3.11, 3.12, 3.13, and 3.14 supported)
- **Java 17+** (to compile the Android server JAR)
- **Android SDK** (`platforms;android-34` and `build-tools;34.0.0+`) or use our automated python builder
- Android device running Android 5.0+ (Lollipop) with **USB Debugging** enabled (Android 10+ required for internal audio capture)

### 1. Clone & Install Dependencies
```bash
git clone https://github.com/your-org/mirrordroid.git
cd mirrordroid

# Install required Python dependencies
pip install PySide6 av numpy
```

### 2. Build the Server JAR
*(If `mirrordroid-server.jar` is already present in the root folder, you can skip this step!)*

**Option A — Automated zero-dependency builder (recommended):**
```bash
python server/build_server.py
```

**Option B — Using Gradle:**
```bash
cd server
gradle assembleServer
cd ..
```
*Output: `server/build/libs/mirrordroid-server.jar` and copied to root.*

---

## 💻 How to Run MirrorDroid

### 🖱️ Option 1: Direct Double-Click (No CMD / Terminal Window Required)

You do **not** need to open a terminal or type any commands! You can launch MirrorDroid directly with a double-click:

- **Direct Executable**: Double-click [`dist/MirrorDroid/MirrorDroid.exe`](file:///d:/mirrordroid/dist/MirrorDroid/MirrorDroid.exe).
- **Desktop / Folder Shortcut**: Double-click [`MirrorDroid.lnk`](file:///d:/mirrordroid/MirrorDroid.lnk) in the root folder.
- **Silent VBS Launcher**: Double-click [`Launch_MirrorDroid.vbs`](file:///d:/mirrordroid/Launch_MirrorDroid.vbs) (launches with zero console window).
- **Batch Launcher**: Double-click [`Launch_MirrorDroid.bat`](file:///d:/mirrordroid/Launch_MirrorDroid.bat).

*The executable is compiled with `console=False`, meaning it opens directly into the smooth graphical interface with NO black command prompt panel.*

---

### ⌨️ Option 2: Command Line Run (Python or CLI)

#### 1. Standard Run (Real Device over USB)
Connect your Android phone via USB (with USB Debugging turned ON):
```bash
python mirrordroid_view.py
```
*If multiple devices are plugged in, an interactive Device Picker dialog will appear automatically.*


### 2. Demo / Simulation Mode (No Physical Device Required)
Test the entire UI, video rendering, audio playback, and control pipeline with a simulated 60 FPS feed:
```bash
python mirrordroid_view.py --demo
```

### 3. Connect to a Specific Device
Target a specific phone when multiple devices or emulators are connected:
```bash
python mirrordroid_view.py --serial <DEVICE_SERIAL>
# Or using the short flag:
python mirrordroid_view.py -s <DEVICE_SERIAL>
```

### 4. Wireless (Wi-Fi) Mirroring
Mirror your phone without any cable connected:
```bash
# Step 1: Connect phone with USB cable first, enable TCP/IP mode on port 5555
adb tcpip 5555

# Step 2: Unplug the USB cable, find your phone's Wi-Fi IP address, and connect
adb connect 192.168.1.100:5555

# Step 3: Run MirrorDroid targeting the Wi-Fi endpoint
python mirrordroid_view.py -s 192.168.1.100:5555
```

### 5. Custom Resolution, Bitrate & Framerate
Adjust streaming parameters to fit your network or display requirements:
```bash
# Limit resolution to 1080p (preserves aspect ratio, reduces bandwidth):
python mirrordroid_view.py -m 1080

# Low-latency Wi-Fi profile (720p, 30 FPS, 4 Mbps):
python mirrordroid_view.py -m 720 -f 30 -b 4000000

# Ultra high quality profile (Native resolution, 60 FPS, 16 Mbps):
python mirrordroid_view.py -b 16000000 -f 60
```

### 6. Audio & Input Control Options
```bash
# View and control without audio stream:
python mirrordroid_view.py --no-audio

# View-only mode (disable mouse and keyboard control):
python mirrordroid_view.py --no-control

# Use PCM raw audio instead of Opus compression:
python mirrordroid_view.py --audio-codec 2
```

### 7. Verbose Debug Mode
Print detailed connection, decoder, and input injection logs to the console:
```bash
python mirrordroid_view.py -v
```

---

### 📋 Command-Line Options Reference

| Option | Flag | Default | Description |
|:---|:---|:---|:---|
| `--demo` | | `False` | Run mock server with synthetic 60 FPS video & audio (no device needed) |
| `--serial` | `-s` | `None` | Device ADB serial number or `IP:port` (auto-detects if omitted) |
| `--max-size` | `-m` | `0` | Max screen dimension in pixels (`0` = native device resolution) |
| `--bit-rate` | `-b` | `8000000` | Video bitrate in bits/second (e.g., `8000000` = 8 Mbps) |
| `--max-fps` | `-f` | `60` | Maximum video frames per second |
| `--no-control` | | `False` | Disable mouse/keyboard control channel (view-only mode) |
| `--no-audio` | | `False` | Disable audio streaming |
| `--audio-codec` | | `1` | Audio codec: `1` = Opus (default), `2` = PCM |
| `--verbose` | `-v` | `False` | Enable verbose DEBUG logging |

---

### 🧪 Tests & Building Executable

#### Run Test Suite
```bash
python -m unittest discover -s tests -v
```

#### Build Standalone Windows Executable (.exe)
```bash
python scripts/build_executable.py
```

---

## ⌨️ Shortcuts & Gestures Reference

| Shortcut / Action | Function | Description |
|:---|:---|:---|
| **Left Click & Drag** | Tap & Swipe | Touch interaction with velocity and pressure |
| **Right Click** or **Esc** | Back | Injects Android `KEYCODE_BACK` |
| **Middle Click** | Home | Injects Android `KEYCODE_HOME` |
| **Mouse Wheel** | Vertical Scroll | Injects smooth scrolling motion events |
| **Ctrl + Mouse Wheel** | Pinch to Zoom | Dual-finger pinch-in / pinch-out simulation |
| **Ctrl + H** | Home Screen | Return to Android launcher |
| **Ctrl + B** | Back Button | Navigate back |
| **Ctrl + S** | Recent Apps | Open Android App Switcher / Overview |
| **Ctrl + P** | Power Toggle | Turn screen on/off |
| **Ctrl + R** | Rotate Display | Rotate device display 90° |
| **Ctrl + Shift + Up** | Volume Up | Increase device audio volume |
| **Ctrl + Shift + Down**| Volume Down | Decrease device audio volume |
| **Ctrl + M** | Mute Audio | Toggle client audio playback mute |
| **Ctrl + V** | Paste to Phone | Send computer clipboard text to device |
| **Ctrl + Shift + C** | Copy from Phone | Copy active device clipboard text to PC |
| **F11** or **Ctrl + F** | Fullscreen | Toggle borderless fullscreen view |
| **Ctrl + ,** | Preferences | Open Settings Dialog |
| **F1** | Shortcuts Cheat Sheet | Open Help & Keybindings Modal |
| **Ctrl + Q** | Quit | Disconnect session and exit |

---

## 📡 Protocol Specification

MirrorDroid multiplexes communication across 3 dedicated TCP sockets forwarded by ADB:

### 1. Video Stream (`localhost:27183` $\rightarrow$ `localabstract:mirrordroid`)
- **Handshake (69 bytes)**:
  - `codec_id` (4 bytes, uint32 big-endian): `0x68323634` (`h264`) or `0x68323635` (`h265`)
  - `width` (2 bytes, uint16 big-endian)
  - `height` (2 bytes, uint16 big-endian)
  - `device_name` (64 bytes, UTF-8 zero-padded)
- **Packets (12-byte header + H.264 NAL units)**:
  - `pts` (8 bytes, uint64 big-endian): Presentation timestamp with flag bit 63 (`CONFIG`) and bit 62 (`KEYFRAME`).
  - `size` (4 bytes, uint32 big-endian): Payload size in bytes (`0` = keep-alive heartbeat).
  - `payload` (`size` bytes): Raw H.264 byte stream.

### 2. Control Channel (`localhost:27184` $\rightarrow$ `localabstract:mirrordroid_control`)
- **Downstream Commands (PC $\rightarrow$ Phone)**:
  - `0x00`: `INJECT_TOUCH` (pointer_id, action, x, y, width, height, pressure, buttons)
  - `0x01`: `INJECT_KEYCODE` (action, keycode, repeat, metastate)
  - `0x02`: `INJECT_TEXT` (UTF-8 length + string)
  - `0x03`: `INJECT_SCROLL` (x, y, width, height, h_scroll, v_scroll)
  - `0x04`: `BACK_OR_SCREEN_ON`
  - `0x05`: `EXPAND_NOTIFICATION_PANEL`
  - `0x06`: `COLLAPSE_NOTIFICATION_PANEL`
  - `0x07`: `GET_CLIPBOARD`
  - `0x08`: `SET_CLIPBOARD` (paste_flag + text)
  - `0x09`: `SET_SCREEN_POWER_MODE` (mode)
  - `0x0A`: `ROTATE_DEVICE`
- **Upstream Events (Phone $\rightarrow$ PC)**:
  - `0x00`: `CLIPBOARD_TEXT` (length + UTF-8 payload)
  - `0x01`: `DEVICE_ROTATED` (width u16 + height u16)

### 3. Audio Stream (`localhost:27185` $\rightarrow$ `localabstract:mirrordroid_audio`)
- **Handshake (4 bytes)**:
  - `sample_rate` (2 bytes, uint16 big-endian): Typically `48000` Hz.
  - `channels` (1 byte, uint8): `2` (Stereo) or `1` (Mono).
  - `codec_id` (1 byte, uint8): `1` (Opus) or `2` (PCM).
- **Packets (12-byte header + encoded audio)**:
  - `pts` (8 bytes, uint64 big-endian): Microsecond audio PTS for A/V synchronization.
  - `size` (4 bytes, uint32 big-endian): Opus frame or PCM payload length.
  - `payload` (`size` bytes): Encoded Opus frame.

---

## 🧪 Testing & Verification

MirrorDroid comes with a test suite covering all subsystems:
```bash
python -m unittest discover -s tests -v
```

Test coverage includes:
- **`test_protocol.py`**: Handshake parsing, PTS flag bitwise masks, packet fragmentation, and control message framing.
- **`test_phase2.py`**: Letterboxing/pillarboxing coordinates math, H.264 PyAV decoding, and newest-frame-wins dropping.
- **`test_phase3.py`**: Mouse-to-touch mapping, keyboard translation, metastate handling, pinch-to-zoom dual touch, and bidirectional clipboard sync over sockets.
- **`test_phase4.py`**: Audio protocol, PyAV Opus decoding to 16-bit PCM, `AudioPlayer` volume and muting, A/V skew computation, and mock audio streaming.
- **`test_phase5.py`**: `SettingsManager` persistence, `SettingsDialog`, `HelpDialog`, and packaging sanity.

*Current Test Status: **67 / 67 tests passing** (100% pass rate).*

---

## 📦 Standalone Packaging

To build a standalone executable distribution:

```bash
pip install pyinstaller
python scripts/build_executable.py
```
The output directory will be located at `dist/MirrorDroid/` containing `MirrorDroid.exe` (or the Unix binary) with all dependencies, codecs, and bundled server assets.

---

## 🔧 Troubleshooting

### 1. Device Not Detected
- Ensure **USB Debugging** is turned on in *Developer Options*.
- Ensure your PC is authorized: unlock your phone and tap **Always allow from this computer**.
- Verify ADB detects your phone:
  ```bash
  adb devices
  ```

### 2. Audio Capture Restrictions
- Device audio capture via `AudioPlaybackCapture` requires **Android 10 (API 29)** or newer.
- Certain applications (e.g. phone dialers, protected media apps with DRM flags) may opt out of audio capture using `AudioAttributes.ALLOW_CAPTURE_BY_NONE`. In such cases, MirrorDroid will stream silent frames or fallback to microphone audio if configured.

### 3. Low Latency Performance Tuning
- **Bitrate**: Set to 8 Mbps for standard 1080p60 USB streaming. Reduce to 4 Mbps over Wi-Fi.
- **Max Resolution**: Set `--max-size 1280` or `--max-size 1920` to reduce encoder overhead on older phone processors.

---

## 📄 License
This project is licensed under the Apache License 2.0. See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for details on bundled third-party libraries (FFmpeg/PyAV, PySide6/Qt).
