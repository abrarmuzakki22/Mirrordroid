# MirrorDroid Ultra 🚀

<p align="center">
  <img src="resources/icon.ico" width="100" height="100" alt="MirrorDroid Logo">
</p>

<p align="center">
  <b>Ultra-low latency Android screen mirroring, desktop control, and audio streaming workstation.</b><br>
  <i>Real-time 60+ FPS video, direct Wi-Fi LAN streaming, dual-screen multi-device mirroring, on-screen visual game keymapper, and screen recording without root.</i>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue?logo=python" alt="Python">
  <img src="https://img.shields.io/badge/GUI-PySide6%20%2F%20Qt-green?logo=qt" alt="PySide6">
  <img src="https://img.shields.io/badge/Android-5.0%20to%2016%2B-brightgreen?logo=android" alt="Android">
  <img src="https://img.shields.io/badge/Latency-%3C%2030ms-orange" alt="Latency">
  <img src="https://img.shields.io/badge/Root-Not%20Required-success" alt="No Root">
  <img src="https://img.shields.io/badge/License-Apache%202.0-blue" alt="License">
</p>

---

## 📦 Download & Pakai Langsung (Tanpa Setup)

Pengguna akhir **tidak perlu melakukan setup manual apa pun**:

- **Dari GitHub `<> Code → Download ZIP`**:
  1. Klik **`<> Code`** → **`Download ZIP`**, lalu ekstrak file `.zip`.
  2. Klik 2x **`Launch_MirrorDroid.bat`** — saat pertama kali dibuka, skrip akan menyiapkan environment & dependensi secara otomatis lalu langsung membuka MirrorDroid (klik berikutnya langsung terbuka instan).
- **Dari GitHub Releases (Pre-built `.exe`)**:
  1. Download **`MirrorDroid-Windows-Portable.zip`** dari halaman [**Releases**](https://github.com/abrarmuzakki22/Mirrordroid/releases).
  2. Ekstrak lalu klik 2x **`MirrorDroid.exe`**.

---

## 🌟 Apa itu MirrorDroid? (Overview)

**MirrorDroid Ultra** adalah aplikasi desktop modern berperforma tinggi untuk memproyeksikan layar perangkat Android ke PC Windows secara real-time, mentransmisikan audio internal, dan mengendalikan perangkat secara penuh menggunakan keyboard dan mouse.

Aplikasi ini menggunakan teknologi native Android `MediaCodec` berbasis hardware encoder (H.264/H.265) dan dekoder hardware PyAV pada sisi client desktop, menghasilkan latensi ultra-rendah (**< 30 ms** via USB dan **< 50 ms** via Wi-Fi 5GHz).

MirrorDroid berjalan langsung melalui shell Android (`app_process`) dengan izin `android.permission.INJECT_EVENTS`. **Tidak memerlukan root** dan **tidak menginstal aplikasi permanen** (bloatware) di ponsel Anda.

---

## 🏆 Kelebihan MirrorDroid Dibandingkan Aplikasi Lain

| Fitur / Kemampuan | **MirrorDroid Ultra** | **scrcpy** | **Vysor** | **ApowerMirror** |
| :--- | :---: | :---: | :---: | :---: |
| **Harga & Lisensi** | **100% Gratis & Open Source** | Gratis & Open Source | Berbayar ($2.50/bln) | Berbayar ($19.95/bln) |
| **Antarmuka (GUI)** | **Cyberpunk Glassmorphism UI Bawaan** | Command-line (Perlu wrapper terpisah) | Web / Electron GUI | Proprietary GUI |
| **Multi-Device / Dual Screen** | **Buka Banyak Layar Sekaligus (Multi-Window)** | Perlu multi-terminal CLI manual | Berbayar / Terbatas | Terbatas |
| **Beralih Device (Switching)** | **Instan 1-Klik Bebas Freeze** | Restart terminal manual | Lambat | Perlu disconnect manual |
| **Game Controls & Keymapper** | **Editor Visual On-Screen + WASD Analog** | Konfigurasi teks / Script | Terbatas di Pro | Terbatas di VIP |
| **Screen Recording + Audio** | **MP4 Terintegrasi (Video + Audio Internal)** | CLI command manual | Fitur Pro | Watermark di versi Free |
| **Audio Internal (Android 10+)** | **Opus 48 kHz Stereo + Live A/V Sync HUD** | Ya (sejak v2.0) | Fitur Pro | Sering delay / pecah |
| **Direct Wi-Fi LAN 5GHz** | **DualServer (TCP LAN + ADB Tunnel)** | ADB TCP tunnel saja | Lambat di Free | Cloud / Akun login |
| **Mode Layar Mati (Power Saver)** | **Otomatis & Kompatibel Android 12–16** | Command line flag | Terbatas | Tidak tersedia |
| **Tanpa Akun / Tanpa Iklan** | **Ya (Privasi 100% Lokal & Offline)** | Ya | Banyak iklan di Free | Perlu login akun |

### 🚀 Keunggulan Utama MirrorDroid:
1. **Integrated Modern GUI**: Dilengkapi status telemetry langsung (FPS riil, latensi milidetik, A/V skew sync chip, device badge, navigation bar cepat).
2. **True Multi-Screen Concurrency**: Buka 2, 3, atau lebih ponsel Android secara bersamaan di layar laptop Anda dengan isolasi port otomatis (`27183`, `27193`, `27203`, dst.).
3. **Visual On-Screen Keymapper Studio**: Atur posisi tombol analog WASD dan tombol aksi game (Mobile Legends, PUBG, Free Fire, Roblox, Genshin Impact) langsung di atas layar game secara drag-and-drop.
4. **Direct Wi-Fi LAN**: Server Android membuka socket TCP langsung di jaringan lokal sehingga streaming nirkabel 5GHz tidak terbebani overhead ADB tunnel.
5. **Portable & Ringan**: Tersedia versi executable mandiri (`MirrorDroid.exe`) yang siap dijalankan dengan sekali klik tanpa perlu install Python maupun Java.

---

## ✨ Fitur-Fitur Lengkap (Features)

### ⚡ 1. Video Mirroring Ultra-Rendah Latensi
- Streaming resolusi native hingga **Full HD / 2K** dengan frame rate **60 FPS hingga 120 FPS**.
- Menggunakan encoder hardware native `MediaCodec` di Android dan dekoder `PyAV` (FFmpeg) pada PC.
- Rotasi otomatis responsif saat orientasi layar berganti dari Portrait ke Landscape.

### 🔊 2. Transmisi Audio Internal (Android 10+)
- Menangkap audio sistem perangkat Android menggunakan `AudioPlaybackCaptureConfiguration`.
- Kompresi audio **Opus 48.000 Hz Stereo** dengan transmisi socket terpisah.
- Pemutaran audio mulus dengan `QAudioSink` pada PC dan pemantauan sinkronisasi audio-video (A/V Skew) secara riil.

### ❐ 3. Multi-Device & Dual Screen Workspace
- **Beralih Device Cepat**: Berpindah antar ponsel yang terhubung hanya dengan satu klik pada menu *Devices*.
- **Buka di Layar Baru (Dual Screen)**: Jalankan 2 layar ponsel berdampingan di jendela terpisah.
- **Buka Semua Layar Sekaligus**: Buka semua perangkat yang terdeteksi secara paralel dengan port independen tanpa tabrakan.

### 🎮 4. Mode Game & On-Screen Keymapper Editor
- **Analog WASD Halus**: Navigasi joystick analog bebas getar/jitter untuk game aksi dan MOBA.
- **Mode Atur Tombol (Visual Editor)**: Klik *"Atur Tombol"* untuk menggeser posisi joystick dan tombol aksi langsung di layar.
- **Kustomisasi Profil**: Simpan tata letak tombol per-game dan atur tingkat transparansi (opacity) overlay tombol.

### 📹 5. Perekam Layar (Screen Recorder) MP4
- Rekam layar ponsel beserta audio internal langsung ke format MP4 berkualitas tinggi.
- Video hasil rekaman tersimpan otomatis di folder `video/Mirrordroid`.
- Dilengkapi tombol cepat untuk membuka folder rekaman secara langsung.

### 🌙 6. Mode Layar Mati (Power Saver Mode)
- Matikan layar fisik ponsel saat mirroring tetap aktif di layar laptop (`cmd display power-off 0` & `setScreenPowerMode(0)`).
- Menghindari panas berlebih (overheat), menghemat daya baterai, dan mencegah *burn-in* pada panel OLED/AMOLED.

### 📋 7. Sinkronisasi Clipboard Dua Arah
- Salin teks di PC lalu tempel ke HP dengan `Ctrl + V`.
- Salin teks di HP lalu otomatis tersinkronisasi ke clipboard PC (`Ctrl + Shift + C`).

### 🖱️ 8. Kontrol Mouse & Touch Gesture Lengkap
- Klik & geser mouse: Simulasi tap, swipe, dan fling.
- Klik kanan atau tombol `Esc`: Tombol Back Android.
- Klik tengah: Tombol Home Android.
- Scroll mouse: Gulir layar ke atas / bawah.
- `Ctrl + Scroll Mouse`: Simulasi cubit untuk zoom (*Pinch-to-Zoom*).

---

## 🏗️ Arsitektur Sistem (System Architecture)

```mermaid
flowchart TD
    subgraph HP ["Perangkat Android (via app_process)"]
        SC["SurfaceControl / VirtualDisplay"] --> VE["MediaCodec H.264/H.265"]
        AP["AudioPlaybackCapture"] --> AE["MediaCodec Opus"]
        IM["InputManager Injection"] <-- CM["ControlManager"]
        CB["IClipboard Service"] <--> CBS["Clipboard Handler"]

        VE --> VS["DualServer Video (:27183 / mirrordroid)"]
        AE --> AS["DualServer Audio (:27185 / mirrordroid_audio)"]
        CM <-- CS["DualServer Control (:27184 / mirrordroid_control)"]
    end

    subgraph PC ["Aplikasi Desktop MirrorDroid Ultra"]
        VS -. Direct LAN / ADB Forward .-> VDec["PyAV Video Decoder"]
        AS -. Direct LAN / ADB Forward .-> ADec["PyAV Opus + QAudioSink"]
        CS .- Direct LAN / ADB Forward .-. Ctrl["Input & Touch Controller"]

        VDec --> UI["OpenGL Render Viewport + Game Keymapper"]
        ADec --> SPK["Speaker / Headset PC"]
        UI --> Ctrl
        UI --> REC["MP4 Recorder (video/Mirrordroid)"]
    end
```

---

## 🚀 Panduan Memulai & Menjalankan (Getting Started)

### Persyaratan Sistem
- **PC**: Windows 10 / 11 (64-bit)
- **HP**: Android 5.0 ke atas (Android 10+ untuk audio internal) dengan **USB Debugging** aktif.
- **Koneksi**: Kabel data USB atau jaringan Wi-Fi lokal yang sama.

---

### Cara 1: Menggunakan Executable Siap Pakai (Rekomendasi)
Anda **tidak perlu** menginstal Python atau Java!
1. Buka folder `dist/MirrorDroid/`.
2. Jalankan **`MirrorDroid.exe`** (atau klik shortcut `MirrorDroid.lnk` / `Launch_MirrorDroid.vbs`).
3. Sambungkan ponsel Android Anda, dan aplikasi akan langsung mendeteksi perangkat secara otomatis.

---

### Cara 2: Menjalankan dari Source Code (Python)

#### 1. Clone Repositori
```bash
git clone https://github.com/abrarmuzakki22/Mirrordroid.git
cd Mirrordroid
```

#### 2. Pasang Dependensi Python
```bash
pip install -r requirements.txt
# Atau instal manual:
pip install PySide6 av numpy
```

#### 3. Jalankan Aplikasi
```bash
# Mode standar (mendeteksi device otomatis):
python mirrordroid_view.py

# Mode simulasi demo 60 FPS (tanpa perlu device fisik):
python mirrordroid_view.py --demo

# Menghubungkan ke device tertentu:
python mirrordroid_view.py -s 192.168.1.10:38299
```

---

## 📶 Panduan Mirroring Nirkabel (Wi-Fi)

MirrorDroid mendukung koneksi Wi-Fi penuh tanpa kabel:

### Opsi A — Melalui Menu GUI (1-Klik)
1. Sambungkan ponsel dengan kabel USB terlebih dahulu.
2. Buka menu **Devices** (🗂) di toolbar MirrorDroid.
3. Klik **"📶 Switch USB to Wireless"**.
4. Cabut kabel USB. Ponsel Anda sekarang dapat di-mirror secara nirkabel melalui jaringan Wi-Fi lokal!

### Opsi B — Pairing Nirkabel Android 11+ (Tanpa Colok Kabel Sama Sekali)
1. Di ponsel, buka **Opsi Pengembang** > **Proses Debug Nirkabel** (Wireless Debugging).
2. Pilih **"Pasangkan perangkat dengan kode pemasangan"** (Pair device with pairing code).
3. Di MirrorDroid, buka menu **Devices** > **Tab Wi-Fi** > Klik **"🔑 Pair Android 11+"**.
4. Masukkan IP:Port dan 6-digit kode pairing yang tampil di layar HP.
5. Klik **Pair Device**, lalu hubungkan!

---

## ⌨️ Daftar Shortcut Keyboard & Navigasi

| Shortcut | Aksi | Deskripsi |
| :--- | :--- | :--- |
| **Klik Kiri + Geser** | Touch / Swipe | Sentuhan layar dengan kalkulasi kecepatan (*fling*) |
| **Klik Kanan / Esc** | Back | Menekan tombol Kembali Android (`KEYCODE_BACK`) |
| **Klik Tengah** | Home | Menekan tombol Beranda Android (`KEYCODE_HOME`) |
| **Scroll Mouse** | Scroll | Menggulir halaman ke atas / bawah |
| **Ctrl + Scroll** | Pinch-to-Zoom | Memperbesar / memperkecil tampilan (dual-touch) |
| **Ctrl + H** | Home Screen | Kembali ke launcher utama ponsel |
| **Ctrl + B** | Back Button | Navigasi mundur |
| **Ctrl + S** | Recent Apps | Membuka daftar aplikasi terbaru |
| **Ctrl + P** | Power Toggle | Menyalakan / mematikan layar ponsel |
| **Ctrl + R** | Rotate Screen | Memutar orientasi layar 90 derajat |
| **Ctrl + Shift + Up** | Volume Up | Menaikkan volume suara ponsel |
| **Ctrl + Shift + Down**| Volume Down | Menurunkan volume suara ponsel |
| **Ctrl + M** | Mute Audio | Membisukan suara audio client di PC |
| **Ctrl + V** | Paste ke HP | Mengirim isi clipboard PC ke HP |
| **Ctrl + Shift + C** | Copy dari HP | Mengambil teks clipboard aktif HP ke PC |
| **F11 / Ctrl + F** | Fullscreen | Mode layar penuh tanpa bingkai |
| **F9** | Status Overlay | Menampilkan HUD telemetri FPS & latensi |
| **Ctrl + ,** | Settings | Membuka jendela pengaturan resolusi & bitrate |
| **Ctrl + Q** | Keluar | Menutup koneksi dan keluar dari aplikasi |

---

## 🎛️ Opsi Command-Line (CLI Flags)

| Flag | Singkatan | Nilai Default | Penjelasan |
| :--- | :---: | :---: | :--- |
| `--demo` | - | `False` | Menjalankan mock server sintetis 60 FPS tanpa HP fisik |
| `--serial` | `-s` | `None` | Menentukan serial HP atau alamat `IP:port` target |
| `--max-size` | `-m` | `0` | Membatasi dimensi terpanjang layar (`0` = resolusi asli) |
| `--bit-rate` | `-b` | `8000000` | Kecepatan bit video (contoh: `8000000` = 8 Mbps) |
| `--max-fps` | `-f` | `60` | Batas maksimum frame per detik (contoh: 30, 60, 120) |
| `--no-control` | - | `False` | Mode pantau saja (menonaktifkan kontrol keyboard & mouse) |
| `--no-audio` | - | `False` | Menonaktifkan penangkapan audio perangkat |
| `--audio-codec` | - | `1` | Pilihan codec audio: `1` = Opus (default), `2` = Raw PCM |
| `--verbose` | `-v` | `False` | Mengaktifkan output log DEBUG mendalam di konsol |

---

## 🔨 Membangun File Executable (.exe)

Untuk mem-build executable mandiri MirrorDroid untuk Windows:

```bash
python scripts/build_executable.py
```

Output build akan tersimpan di folder `dist/MirrorDroid/`, lengkap dengan dependensi PySide6, FFmpeg/PyAV, file `qt.conf`, pustaka platform, dan file `mirrordroid-server.jar`.

---

## 📄 Lisensi (License)

Proyek ini didistribusikan di bawah lisensi **Apache License 2.0**.
Lihat file [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) untuk lisensi komponen pihak ketiga yang digunakan (Qt/PySide6, FFmpeg/PyAV, NumPy).
