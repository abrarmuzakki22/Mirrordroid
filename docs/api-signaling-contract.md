# MirrorDroid Mobile API & WebRTC Signaling Contract

Dokumentasi spesifikasi protokol komunikasi antara aplikasi **MirrorDroid Mobile (Flutter)** di `D:\mirrordroid_mobile`, **Signaling Backend (Node.js)** di `mirrordroid/signaling`, dan **Desktop Broadcaster (Python)** di `mirrordroid/desktop_sender`.

---

## 1. Alur Interaksi & Siklus Hidup Sesi

```
[Android Mobile]                 [Signaling / Auth Backend]             [Desktop Sender (Laptop)]
       |                                     |                                      |
       |--- 1. Login Google OIDC ----------->|                                      |
       |    (ID Token via google_sign_in)    |                                      |
       |                                     |<--- 2. Register Device Presence -----|
       |                                     |     (POST /v1/devices + Heartbeat)   |
       |<-- 3. GET /v1/devices --------------|                                      |
       |    (List online laptops)            |                                      |
       |                                     |                                      |
       |--- 4. POST /v1/pair-requests ------>|                                      |
       |    (targetDeviceId, mobileName)     |--- 5. Notifikasi Pairing ------------>|
       |                                     |    (Dialog: Lihat Saja / Kontrol)    |
       |                                     |<-- 6. POST /pair-requests/:id/decide-|
       |<-- 7. Polling status: approved -----|       (sessionId, permission)        |
       |                                     |                                      |
       |--- 8. GET /v1/sessions/:id/turn --->|                                      |
       |    (Dapatkan STUN + TURN ephemeral) |                                      |
       |                                     |                                      |
       |=== 9. WSS Connect /v1/signaling ====|=== 9. WSS Connect /v1/signaling =====|
       |    {"type":"auth", role:"receiver"} |    {"type":"auth", role:"sender"}    |
       |                                     |                                      |
       |<============== 10. WebRTC SDP Offer / Answer & ICE Candidates ============>|
       |                                                                            |
       |<============== 11. P2P Direct Media Stream (MSS -> H.264/VP8) =============|
       |                                                                            |
       |============== 12. DataChannel 'control' (Touch, Click, Scroll) ===========>|
```

---

## 2. Spesifikasi REST API

Base URL Production: `https://<DOMAIN_SIGNALING>`  
Base URL Lokal/LAN: `http://<IP_LAPTOP>:8080`

### 2.1 Autentikasi Sesi (`POST /v1/auth/session`)
Memverifikasi Google ID Token yang diperoleh dari Google Sign-In native Android.
- **Headers**: `Content-Type: application/json`
- **Body**:
  ```json
  {
    "token": "<GOOGLE_ID_TOKEN>"
  }
  ```
- **Response 200 OK**:
  ```json
  {
    "status": "authenticated",
    "user": {
      "sub": "108392019283746501928",
      "name": "Abrar Muzakki",
      "email": "abrar@gmail.com",
      "isDev": false
    }
  }
  ```

### 2.2 Daftar Laptop Online Milik Pengguna (`GET /v1/devices`)
Mengambil daftar laptop yang sedang online (mengirim heartbeat) dan terikat dengan akun Google yang sama.
- **Headers**: `Authorization: Bearer <GOOGLE_ID_TOKEN>`
- **Response 200 OK**:
  ```json
  {
    "devices": [
      {
        "deviceId": "LAPTOP-PROCOM-WIN10",
        "deviceName": "PROCOM-PC (MirrorDroid Desktop)",
        "capabilities": ["screen_share", "remote_control"],
        "lastSeen": 1794262800000,
        "status": "online"
      }
    ]
  }
  ```

### 2.3 Buat Permintaan Pairing (`POST /v1/pair-requests`)
Mengajukan permohonan koneksi ke laptop target. Permintaan memiliki TTL 60 detik.
- **Headers**: `Authorization: Bearer <GOOGLE_ID_TOKEN>`
- **Body**:
  ```json
  {
    "targetDeviceId": "LAPTOP-PROCOM-WIN10",
    "mobileName": "Infinix X689B"
  }
  ```
- **Response 201 Created**:
  ```json
  {
    "status": "pending",
    "requestId": "488f78d6-9bf2-4d22-83b6-71d798abf192",
    "expiresInSeconds": 60
  }
  ```

### 2.4 Cek Status Permintaan Pairing (`GET /v1/pair-requests/:id`)
Aplikasi Android melakukan polling setiap 1-2 detik untuk memeriksa keputusan pemilik laptop.
- **Response 200 OK**:
  ```json
  {
    "requestId": "488f78d6-9bf2-4d22-83b6-71d798abf192",
    "status": "approved",
    "permission": "control",
    "sessionId": "a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d"
  }
  ```
  *(Status dapat bernilai: `pending`, `approved`, `rejected`, atau `expired`)*.

### 2.5 Dapatkan Kredensial STUN/TURN Sesi (`POST /v1/sessions/:id/turn-credentials`)
Mengambil daftar ICE Server (STUN publik dan kredensial TURN ephemeral HMAC-SHA1).
- **Headers**: `Authorization: Bearer <GOOGLE_ID_TOKEN>`
- **Response 200 OK**:
  ```json
  {
    "sessionId": "a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d",
    "relaySupported": true,
    "iceServers": [
      { "urls": ["stun:stun.l.google.com:19302", "stun:stun1.l.google.com:19302"] },
      {
        "urls": ["turn:turn.domain.com:3478?transport=udp"],
        "username": "1794266400:108392019283746501928",
        "credential": "base64(hmac_sha1)",
        "ttl": 3600
      }
    ]
  }
  ```

### 2.6 Hentikan Sesi (`DELETE /v1/sessions/:id`)
Memutuskan sesi aktif dan menutup saluran transmisi WebRTC seketika.
- **Headers**: `Authorization: Bearer <GOOGLE_ID_TOKEN>`
- **Response 200 OK**: `{"status": "revoked", "sessionId": "..."}`

---

## 3. Spesifikasi WebSocket Signaling (`/v1/signaling`)

Endpoint: `ws://<HOST>:8080/v1/signaling` atau `wss://<DOMAIN>/v1/signaling`

### 3.1 Handshake Otentikasi (Pesan Pertama Wajib Dikirim Klien)
Begitu koneksi WebSocket terbuka, klien Android wajib mengirim pesan autentikasi dalam waktu 10 detik:
```json
{
  "type": "auth",
  "sessionId": "a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d",
  "token": "<GOOGLE_ID_TOKEN>",
  "role": "receiver"
}
```

Balasan dari server jika sukses:
```json
{
  "type": "auth_success",
  "sessionId": "a1b2c3d4-e5f6-7a8b-9c0d-1e2f3a4b5c6d",
  "role": "receiver",
  "permission": "control",
  "counterpartReady": true
}
```

### 3.2 Pertukaran Sinyal WebRTC
Pesan sinyal diteruskan secara terisolasi hanya kepada rekan sesi (`counterpart`):
- **Offer** (dari Desktop Sender):
  ```json
  { "type": "offer", "sdp": "v=0\r\no=..." }
  ```
- **Answer** (dari Mobile Receiver):
  ```json
  { "type": "answer", "sdp": "v=0\r\no=..." }
  ```
- **Candidate** (ICE Trickle dari kedua sisi):
  ```json
  {
    "type": "candidate",
    "candidate": {
      "candidate": "candidate:842163049 1 udp 1686052607 ...",
      "sdpMid": "0",
      "sdpMLineIndex": 0
    }
  }
  ```
- **Peer Disconnected / Session Terminated**:
  ```json
  { "type": "peer_disconnected", "role": "sender", "sessionId": "..." }
  ```

---

## 4. Spesifikasi WebRTC DataChannel (`control`)

DataChannel bernama `"control"` dibuka oleh Desktop Sender dengan ordered delivery.

### 4.1 Latency Ping-Pong
Mobile mengirim:
```json
{ "type": "ping" }
```
Laptop membalas:
```json
{ "type": "pong", "time": 1794262800.123 }
```

### 4.2 Injeksi Kontrol Sentuh & Mouse (Hanya Aktif Jika `permission == "control"`)
Koordinat `x` dan `y` dinormalisasi dalam rentang desimal `0.0` sampai `1.0`:
- **Touch / Left Mouse Down**:
  ```json
  { "type": "down", "x": 0.452, "y": 0.618 }
  ```
- **Touch / Mouse Move**:
  ```json
  { "type": "move", "x": 0.455, "y": 0.620 }
  ```
- **Touch / Left Mouse Up**:
  ```json
  { "type": "up", "x": 0.455, "y": 0.620 }
  ```
- **Right Click**:
  ```json
  { "type": "right_click", "x": 0.455, "y": 0.620 }
  ```
- **Mouse Wheel Scroll**:
  ```json
  { "type": "scroll", "dy": -3 }
  ```
- **Karakter Keyboard**:
  ```json
  { "type": "key", "key": "a" }
  ```

---

## 5. Rencana Pembaruan pada `D:\mirrordroid_mobile`

1. **`lib/services/webrtc_service.dart`**:
   - Ganti koneksi URL legacy (`/ws?token=...`) ke endpoint standar `/v1/signaling`.
   - Implementasikan pengiriman pesan `{ "type": "auth", ... }` setelah WebSocket terhubung.
   - Ambil konfigurasi ICE servers dari API `POST /v1/sessions/:id/turn-credentials` sebelum memanggil `createPeerConnection()`.
2. **`lib/screens/connection_screen.dart`**:
   - Tambahkan integrasi `google_sign_in` untuk mengambil token resmi pengguna.
   - Ganti form input manual Room ID dengan daftar perangkat yang diambil dari `GET /v1/devices`.
   - Tambahkan penanganan alur pairing (tampilkan status "Menunggu persetujuan di laptop...").

