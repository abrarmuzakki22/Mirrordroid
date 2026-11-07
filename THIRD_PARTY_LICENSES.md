# Third-Party Licenses

MirrorDroid uses the following third-party libraries and tools:

## Python Dependencies

### PySide6
- License: LGPL-3.0 (dynamically linked)
- Website: https://doc.qt.io/qtforpython-6/
- Used for: Desktop GUI (Phase 2+)

### PyAV (av)
- License: BSD-3-Clause
- Website: https://github.com/PyAV-Org/PyAV
- Used for: H.264 video decoding via FFmpeg

### FFmpeg (bundled with PyAV)
- License: LGPL-2.1 (dynamically linked)
- Website: https://ffmpeg.org/
- Used for: Video codec support

## Android SDK

### Android Platform Tools (ADB)
- License: Apache-2.0
- Website: https://developer.android.com/tools/releases/platform-tools
- Used for: USB/network communication with Android devices
- Note: Auto-downloaded if not present; not bundled in source

## Build Tools

### Gradle
- License: Apache-2.0
- Website: https://gradle.org/
- Used for: Building the Android server JAR
