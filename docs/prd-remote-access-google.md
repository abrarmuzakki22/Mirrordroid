# PRD: Koneksi Jarak Jauh MirrorDroid dengan Akun Google

**Status:** Draft untuk implementasi  
**Pemilik produk:** MirrorDroid  
**Target:** Pengguna Windows dan aplikasi MirrorDroid Android  
**Tujuan:** Menghubungkan laptop dan HP dari jaringan mana pun dengan pengalaman login dan pairing yang sederhana, tanpa memasukkan alamat IP atau melakukan port forwarding.

## 1. Ringkasan

MirrorDroid akan menyediakan koneksi jarak jauh laptop-ke-HP. Pengguna masuk ke akun Google yang sama pada aplikasi laptop dan Android, memilih laptop yang tersedia, lalu menyetujui permintaan koneksi. Video layar dikirim melalui WebRTC. Input sentuh dan keyboard hanya dapat dikirim jika pengguna laptop mengizinkannya.

Google dipakai untuk autentikasi dan pencocokan akun, bukan untuk membawa video. Server MirrorDroid menangani autentikasi, status perangkat, pairing, dan signaling WebRTC. Media berjalan langsung antarklien bila koneksi jaringan memungkinkan; TURN relay dipakai saat koneksi langsung gagal.

## 2. Masalah yang diselesaikan

- Koneksi saat ini mengharuskan kedua perangkat berada pada LAN yang sama dan pengguna memahami alamat IP/Room ID.
- Room ID yang tidak sama membuat klien tidak bertemu.
- Pengaturan Google di desktop saat ini belum melakukan OAuth sungguhan.
- Sender desktop mengarah ke `127.0.0.1:8080`, bukan server signaling publik.
- Konfigurasi WebRTC hanya menyertakan STUN, tanpa TURN sebagai jalur relay.
- Belum ada sumber aplikasi Android dalam repo ini. Implementasi Android harus diarahkan ke repo/proyek Android yang benar, bukan diasumsikan ada di dalam repo desktop.

## 3. Sasaran dan bukan sasaran

### Sasaran

1. Koneksi bekerja saat laptop dan HP menggunakan jaringan berbeda, termasuk Wi-Fi dan seluler.
2. Pengguna tidak memasukkan IP, port, Room ID, atau token secara manual.
3. Pengguna dapat melihat laptop online, memulai sesi, dan menghentikan sesi.
4. Laptop meminta persetujuan akses dan menampilkan indikator saat layar sedang dibagikan.
5. Pengguna dapat mengizinkan atau menolak kontrol mouse/keyboard dari HP.
6. Koneksi gagal dengan pesan yang menjelaskan langkah pemulihan.
7. Token dan sesi dilindungi; tidak ada secret OAuth/TURN yang ditanam permanen di klien.

### Bukan sasaran rilis pertama

- Mengendalikan laptop ketika laptop mati, tidur, tidak terhubung internet, atau aplikasi MirrorDroid ditutup.
- Akses tersembunyi tanpa indikator atau tanpa persetujuan pengguna.
- Transfer file, audio dua arah, chat, multi-user conference, atau rekaman sesi.
- Menjamin video selalu P2P. Sebagian jaringan akan memerlukan TURN relay.
- Mengganti koneksi Android-ke-laptop melalui ADB yang sudah ada.

## 4. Pengguna dan kebutuhan

### Pengguna utama

Pemilik laptop yang ingin melihat layar laptop atau mengontrolnya dari HP saat sedang berada di jaringan lain.

### Cerita pengguna

- Sebagai pengguna, saya masuk menggunakan Google yang sama di laptop dan HP agar perangkat saya mudah dikenali.
- Sebagai pengguna HP, saya ingin melihat laptop yang online dan mengetuk **Sambungkan** tanpa mengatur jaringan.
- Sebagai pengguna laptop, saya ingin menyetujui/menolak permintaan dan menghentikan sesi kapan pun.
- Sebagai pengguna laptop, saya ingin memilih **Lihat saja** atau **Izinkan kontrol** sebelum sesi dimulai.
- Sebagai pengguna, saya ingin mendapat pesan yang membedakan masalah login, laptop offline, signaling, izin layar, dan kegagalan jaringan WebRTC.

## 5. Alur pengguna yang diharapkan

### 5.1 Setup satu kali

1. Pengguna memasang aplikasi MirrorDroid laptop dan aplikasi MirrorDroid Android.
2. Pengguna masuk ke akun Google pada kedua aplikasi.
3. Laptop mendaftarkan nama perangkat pada akun tersebut.
4. Pengguna mengaktifkan **Izinkan koneksi jarak jauh**. Pengaturan ini dapat dinonaktifkan kapan saja.
5. HP menampilkan laptop yang online pada daftar **Perangkat saya**.

### 5.2 Memulai sesi

1. Pengguna membuka MirrorDroid di HP dan memilih laptop.
2. Laptop menampilkan prompt lokal dengan nama HP dan pilihan **Lihat saja**, **Izinkan kontrol**, atau **Tolak**.
3. Setelah persetujuan, laptop meminta/menginisiasi screen capture Windows dan mengirim video lewat WebRTC.
4. UI kedua perangkat menunjukkan status tersambung. Laptop memiliki tombol **Hentikan sesi** yang selalu terlihat.
5. Ketika koneksi terputus, klien mencoba reconnect terbatas lalu menampilkan aksi **Coba lagi**.

### 5.3 Pairing perangkat

- Hanya perangkat yang dimiliki akun Google yang sama yang ditampilkan sebagai kandidat.
- Pairing awal memerlukan konfirmasi lokal di laptop. Jika pengguna memilih **Ingat HP ini**, persetujuan dapat diingat untuk koneksi berikutnya.
- Pengguna dapat mencabut perangkat tepercaya dari daftar perangkat.
- Akun yang sama saja tidak cukup untuk melewati persetujuan pertama.

## 6. Persyaratan fungsional

### Autentikasi dan akun

- Implementasikan Google Sign-In resmi pada desktop dan Android menggunakan OAuth/OIDC flow yang sesuai untuk masing-masing platform.
- Klien mengirim Google ID token ke backend melalui HTTPS/WSS; jangan mengirim API key rahasia atau mempercayai email/UID mentah.
- Backend memverifikasi signature, `aud`, `iss`, dan `exp` token. Simpan identitas stabil `sub` sebagai user ID internal.
- Sediakan logout yang menghapus token lokal dan menghentikan sesi aktif.
- Token memiliki masa berlaku; refresh/reauth harus mengikuti mekanisme resmi Google dan tidak mencatat token ke log.

### Registrasi dan status laptop

- Laptop mengirim heartbeat terautentikasi saat **Izinkan koneksi jarak jauh** aktif.
- Status perangkat: `offline`, `online`, `ringing`, `connected`.
- Daftar perangkat menampilkan nama perangkat dan status terakhir online.
- Presence kedaluwarsa otomatis setelah heartbeat berhenti; jangan mengandalkan status yang tersimpan permanen.
- Default harus nonaktif setelah instalasi. Bila ada opsi mulai saat Windows login, pengguna mengaktifkannya secara sadar.

### Signaling dan media

- Ganti URL sender `127.0.0.1:8080` dengan URL konfigurasi WSS produksi/staging.
- Signaling server menghubungkan klien yang sudah terautentikasi dan authorized; room ID dibuat acak, singkat masa berlakunya, dan tidak memakai UID/email sebagai rahasia.
- Teruskan SDP offer/answer dan ICE candidate hanya ke peer yang disetujui.
- Implementasikan antrean ICE candidate sampai `setRemoteDescription` selesai agar candidate awal tidak hilang/race.
- Atur timeout signaling, ICE connection state, retry terbatas, cleanup peer connection, dan ICE restart saat jaringan berubah.
- Gunakan STUN untuk penemuan jalur langsung dan TURN (UDP serta fallback TCP/TLS bila tersedia) untuk relay. TURN credential harus sementara dan dibuat server-side.
- Jangan menganggap STUN sendiri menjamin koneksi berhasil di semua NAT/firewall.
- Versi pertama mengirim satu track video dari capture layar Windows. Audio laptop berada di luar scope.
- Batasi resolusi/FPS/bitrate melalui konfigurasi yang wajar; adaptasikan kualitas bila tersedia metrik bandwidth.

### Kontrol laptop

- Gunakan WebRTC DataChannel atau kanal kontrol terautentikasi terpisah untuk input.
- Default sesi adalah **Lihat saja**. Input hanya aktif setelah pilihan eksplisit **Izinkan kontrol** di laptop.
- Batasi pesan kontrol ke skema yang dikenal (pointer, klik, scroll, tombol keyboard) dan validasi koordinat, ukuran, tipe, serta rate.
- Saat sesi berhenti/terputus, lepaskan semua tombol mouse/keyboard yang sedang ditekan.
- Abaikan input saat dialog izin ditolak, sesi berakhir, atau peer tidak authorized.

### UI dan pesan kesalahan

- Desktop: status remote access, akun aktif, nama laptop, toggle izin koneksi, status online/offline, prompt permintaan, daftar HP tepercaya, tombol stop dan revoke.
- Android: daftar laptop milik akun, tombol sambungkan, pilihan lihat/kontrol jika sesuai, status koneksi dan tombol putus.
- Tampilkan langkah pemulihan spesifik: belum login, perlu konfirmasi laptop, laptop offline, signaling tidak tersedia, izin screen capture, ICE gagal/TURN tidak tersedia.
- Hapus instruksi LAN/IP dari alur remote internet. LAN tetap boleh tersedia sebagai metode lokal tersendiri.
- Jangan menampilkan status “Google terhubung” atau “Cloud siap” sebelum token benar-benar diverifikasi dan layanan terhubung.

## 7. Arsitektur target

```text
MirrorDroid Desktop (Google login, screen capture, WebRTC sender)
        | HTTPS/WSS: auth, heartbeat, daftar perangkat, izin, SDP/ICE
        v
Backend MirrorDroid (Google token verification, pairing, signaling)
        ^
        | HTTPS/WSS: Google login, daftar perangkat, SDP/ICE
MirrorDroid Android (Google login, WebRTC receiver, touch/control)

Desktop <========== WebRTC video + optional control DataChannel ==========> Android
                     direct ICE path when possible
                     TURN relay when direct path fails
```

Backend signaling tidak memproses video pada jalur P2P. Saat TURN dipakai, TURN meneruskan media dan akan menggunakan bandwidth server. Server signaling harus memakai TLS dan konfigurasi production yang terpisah dari development.

### Komponen

1. **Identity:** Google OAuth/OIDC; backend memverifikasi ID token dengan client ID yang benar.
2. **Device API:** daftar perangkat milik pengguna, heartbeat, pair request, approval, revoke.
3. **Signaling:** WebSocket WSS untuk sesi dan pesan offer/answer/ICE.
4. **Session authorization:** izin satu sesi atau trusted-device permission yang dapat dicabut.
5. **ICE services:** STUN dan TURN dengan credentials sementara. Sediakan deployment/monitoring dan batas biaya TURN.
6. **Clients:** desktop Python/PySide6 yang ada dan aplikasi Android di proyek yang harus diidentifikasi.

### Rancangan API minimum (boleh disesuaikan setelah inspeksi)

- `POST /v1/auth/session`: validasi Google ID token, kembalikan session token MirrorDroid.
- `POST /v1/devices`: registrasi/ubah nama perangkat.
- `POST /v1/devices/{id}/heartbeat`: presence laptop.
- `GET /v1/devices`: daftar perangkat pengguna.
- `POST /v1/pair-requests`: minta koneksi ke perangkat.
- `POST /v1/pair-requests/{id}/decision`: approve/deny dari laptop.
- `POST /v1/sessions/{id}/turn-credentials`: credentials TURN sementara untuk anggota sesi.
- `WSS /v1/signaling`: signaling terautentikasi, pesan dibatasi ke sesi aktif.
- `DELETE /v1/sessions/{id}` dan `DELETE /v1/devices/{id}/trusted-peers/{peerId}`: putus sesi/cabut pairing.

Endpoint bukan kontrak final; konsolidasikan dengan konvensi backend yang sudah ada sebelum coding.

## 8. Keamanan dan privasi (wajib)

- HTTPS/WSS saja pada production. Tolak `ws://` dan token di URL/query string pada production.
- Verifikasi Google ID token di server; jangan menerima `dev_token`, UID/email bebas, atau token tanpa validasi di production.
- Gunakan secret dari environment/secret manager. Hapus kredensial/token yang di-hardcode dan rotasi credential bila pernah dipublikasikan.
- Pair request harus diikat ke user, laptop, peer, expiry, dan session ID acak; lakukan authorization server-side untuk setiap event signaling.
- Rate-limit login, pairing, signaling, dan TURN credential issuance.
- Jangan log ID token, credential TURN, SDP lengkap, atau isi input pengguna. Log ID sesi internal dan state minimal.
- Desktop menampilkan indikator yang jelas selama screen capture dan kontrol remote; menyediakan stop instan.
- Persetujuan akses dan status always-on harus eksplisit, dapat dicabut, dan terdokumentasi.
- TURN dapat melihat metadata koneksi dan membawa traffic; gunakan autentikasi sementara, kuota, monitoring, dan disclosure privasi.
- Hindari menampilkan desktop secure/UAC screen jika capture API tidak mendukungnya; jelaskan keterbatasan dan jangan melewati proteksi sistem.

## 9. Kebutuhan nonfungsional

- Koneksi normal harus dapat dimulai tanpa input jaringan manual.
- Waktu dari tekan **Sambungkan** sampai video terlihat: target p95 <= 10 detik pada jaringan yang mendukung koneksi.
- Tampilkan error yang dapat ditindaklanjuti dalam 15 detik bila gagal.
- Reconnect satu kali setelah perubahan jaringan, kemudian tawarkan coba ulang.
- Server signaling dapat di-restart tanpa menyisakan presence/session palsu.
- Konfigurasi environment minimal: signaling URL, Google OAuth client IDs, TURN URL/secret, session TTL, allowed origins.
- Tambahkan metrics operasional agregat: auth failure, pairing outcome, ICE outcome (`host/srflx/relay`), startup duration, disconnect reason. Jangan merekam konten layar.

## 10. Kriteria penerimaan

### Koneksi dan pairing

1. Dua klien login ke Google user yang sama; laptop tampil pada daftar HP saat online.
2. Dari jaringan berbeda (misalnya laptop Wi-Fi dan HP seluler), HP dapat meminta sesi tanpa IP/port/room manual.
3. Permintaan koneksi muncul di laptop dengan nama perangkat; **Tolak** mencegah video dan input.
4. **Setujui lihat saja** memulai video, tetapi sentuhan/keyboard HP tidak mengontrol laptop.
5. **Setujui dengan kontrol** mengaktifkan input; sesi yang diputus melepaskan seluruh tombol aktif.
6. Perangkat yang tidak login atau bukan pasangan authorized tidak dapat masuk ke sesi dengan mengetahui session ID.
7. Saat jalur P2P gagal dan TURN tersedia, sesi dapat tersambung melalui relay; UI/telemetry membedakan mode relay.
8. Jika laptop offline, HP menampilkan status offline dan tidak membuat sesi menggantung.
9. Logout, revoke, stop, dan expiry token membatalkan otorisasi terkait.

### Keamanan

1. Token Google dengan `aud` salah, signature tidak valid, atau expired ditolak backend.
2. Token tidak muncul di URL, log, atau pesan error.
3. WSS/TLS digunakan di production; konfigurasi production gagal cepat jika secret/URL wajib tidak tersedia.
4. Pairing/approval dan seluruh signaling memiliki authorization server-side.
5. Prompt persetujuan/indikator capture dapat dilihat dan dihentikan di laptop.

### Kualitas dan operasi

1. Unit/integration tests mencakup auth, pairing, presence expiry, signaling authorization, ICE buffering, cleanup, dan input gating.
2. Manual test checklist mencakup Windows Firewall, jaringan seluler, NAT ketat/TURN, perubahan Wi-Fi ke seluler, suspend/resume, dan server reconnect.
3. Tidak ada klaim “pasti tersambung”, “gratis selamanya”, atau “cloud siap” tanpa kondisi deployment yang mendukung.

## 11. Tahapan implementasi yang disarankan

### Tahap 0 — Audit dan keputusan (wajib sebelum perubahan besar)

- Inventaris source mobile yang sebenarnya, alur auth saat ini, deployment signaling, domain/TLS, database, dan TURN yang tersedia.
- Tentukan repo Android jika berada di luar workspace ini. Jangan buat Android client tiruan dalam repo Python.
- Buat diagram sequence, skema pesan, threat model ringkas, dan daftar perubahan per file.
- Pastikan credential hardcoded/terekspos tidak digunakan lagi dan siapkan rotasi.

### Tahap 1 — Signaling aman dan konfigurasi environment

- Pindahkan sender ke endpoint WSS configurable; pisahkan dev/staging/prod.
- Validasi session token, role, room/session authorization; gunakan session ID acak TTL.
- Tambahkan penanganan disconnect, reconnect, ICE candidate buffering, serta test signaling.
- Hilangkan status cloud palsu di UI.

### Tahap 2 — Google login dan perangkat

- Implementasikan OAuth desktop dan Android.
- Verifikasi token pada backend.
- Implementasikan registrasi/presence/daftar perangkat dan revocation.
- Tambahkan pairing pertama dengan konfirmasi laptop.

### Tahap 3 — Koneksi media lintas jaringan

- Integrasikan konfigurasi TURN dan credential sementara.
- Uji ICE direct dan relay di jaringan berbeda.
- Tambahkan timeout, telemetry state, retry, dan pesan error.

### Tahap 4 — Kontrol aman dan UX

- Tambahkan mode lihat saja dan persetujuan kontrol terpisah.
- Terapkan validation/rate limits untuk event input dan release keys saat disconnect.
- Finalisasi tampilan online/offline, izin, indikator capture, dan revoke.

### Tahap 5 — Hardening dan release

- Jalankan test otomatis dan manual cross-network matrix.
- Review keamanan token, pairing, WSS/TURN, update aplikasi, log, dan deployment.
- Dokumentasikan setup operator: OAuth client IDs, domain, secrets, TURN, backup, monitor, incident/revoke.

## 12. Risiko dan mitigasi

| Risiko | Dampak | Mitigasi |
|---|---|---|
| Google OAuth dibuat seperti sekadar kolom API key | Login palsu/tidak aman | OAuth platform flow dan server-side token verification |
| STUN saja tidak cukup | Sebagian jaringan gagal tersambung | TURN terautentikasi dengan fallback TCP/TLS dan error yang jelas |
| Session ID mudah ditebak | Akses laptop tanpa izin | ID acak ber-entropi tinggi, TTL pendek, authorization setiap pesan |
| Pairing satu akun dianggap cukup | Perangkat akun yang kompromi dapat mengakses PC | Persetujuan lokal, mode kontrol terpisah, revoke |
| TURN bandwidth mahal | Biaya tidak terduga | Kuota, rate limit, pemantauan relay usage, kebijakan kualitas |
| Sumber Android tidak ada di repo ini | Implementasi mobile tidak dapat diselesaikan pada workspace ini | Temukan/berikan repo Android pada Tahap 0 |
| WebRTC signaling race dan variasi jaringan | Gagal sporadis | ICE buffer, state machine, timeout, test jaringan dan telemetry |

## 13. Asumsi dan pertanyaan yang harus dijawab saat audit

- Apakah APK Android MirrorDroid adalah source milik proyek ini atau proyek terpisah?
- Apakah rilis pertama harus mendukung **lihat saja** saja, atau langsung kontrol mouse/keyboard?
- Apakah laptop harus tersedia hanya ketika pengguna menekan **Aktifkan Remote**, atau boleh berjalan saat Windows login setelah opt-in?
- Domain/hosting signaling dan TURN apa yang akan dipakai, siapa yang membayar dan memonitor traffic?
- Apakah daftar perangkat disimpan pada database managed, atau layanan backend yang sudah tersedia?

Default PRD bila belum ada keputusan: video + kontrol opsional dengan persetujuan eksplisit, laptop hanya reachable saat opt-in remote access aktif, satu environment production dikelola proyek, TURN memakai credentials sementara dan batas bandwidth.

## 15. Catatan repo saat PRD dibuat

- Desktop remote sender: `desktop_sender/sender.py`.
- UI Remote PC: `client/ui/remote_dialog.py`.
- WebSocket signaling dan halaman receiver browser: `signaling/server.js`, `signaling/public/index.html`.
- UI saat ini memulai signaling lokal dan sender mengarah ke `127.0.0.1:8080`.
- Backend token verification hanya aktif jika `GOOGLE_CLIENT_ID` dikonfigurasi; jalur fallback development tidak boleh dipakai di production.
- Repo tidak menunjukkan source Android native pada audit awal. Verifikasi APK/repo Android sebelum menjanjikan implementasi end-to-end.
- TURN belum tampak dikonfigurasi pada sender maupun browser receiver.
