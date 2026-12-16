# Panduan Deployment Server Signaling MirrorDroid di Cloud Gratis (0 Biaya & 0 MB Disk Laptop)

Untuk memastikan laptop Anda tetap bersih tanpa memakan ruang penyimpanan (disk space) dan tanpa biaya server bulanan, Anda dapat menaruh server signaling di layanan Cloud Gratis (Free Tier) berikut:

---

## Opsi 1: Render.com (Paling Direkomendasikan - Free Web Service)
1. Buka [https://render.com](https://render.com) dan daftar akun gratis.
2. Klik **New +** -> **Web Service**.
3. Hubungkan repository GitHub Anda atau pilih **Public Git Repository**.
4. Masukkan konfigurasi berikut:
   - **Environment**: `Node`
   - **Build Command**: `npm install`
   - **Start Command**: `node server.js`
   - **Plan**: `Free (0 USD/month)`
5. Klik **Create Web Service**.
6. Anda akan mendapatkan URL publik HTTPS/WSS gratis, misalnya:
   `https://mirrordroid-relay.onrender.com`
7. Masukkan URL ini di kolom Host aplikasi HP & Laptop:
   `mirrordroid-relay.onrender.com:443`

---

## Opsi 2: Glitch.com (1-Klik Tanpa Perlu Setup)
1. Buka [https://glitch.com](https://glitch.com).
2. Klik **New Project** -> **Import from GitHub** atau buat project Node.js baru.
3. Salin isi folder `cloud_free_server/` (`package.json` dan `server.js`) ke Glitch.
4. Glitch akan langsung menjalankan server secara instan dan memberikan URL:
   `https://[nama-project-anda].glitch.me`
5. Server langsung aktif 24/7 gratis!

---

## Opsi 3: Google STUN Server (Sudah Terintegrasi Otomatis)
WebRTC MirrorDroid sudah dikonfigurasi menggunakan cluster server STUN resmi dari Google:
- `stun:stun.l.google.com:19302`
- `stun:stun1.l.google.com:19302`
- `stun:stun2.l.google.com:19302`
- `stun:stun3.l.google.com:19302`
- `stun:stun4.l.google.com:19302`

Server STUN Google ini berfungsi menembus NAT/Firewall dan jaringan seluler (4G/5G) secara global tanpa biaya dan tanpa memakan kapasitas penyimpanan laptop Anda (0 MB disk space).

