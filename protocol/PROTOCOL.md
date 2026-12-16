# MirrorDroid Protocol Specification v1.0

All multi-byte integers are **big-endian** (network byte order).
All strings are UTF-8 unless noted.

---

## 1. Transport

Two TCP connections are established over ADB port-forwarding:

| Socket   | Direction           | ADB forward name                     |
|----------|---------------------|--------------------------------------|
| Video    | Server → Client     | `localabstract:mirrordroid_video`    |
| Control  | Bidirectional       | `localabstract:mirrordroid_control`  |

The client connects to `localhost:<forwarded_port>`. The server listens on
the abstract UNIX socket and accepts exactly one connection per socket.

### Connection Sequence

1. Client pushes server jar.
2. Client sets up ADB forward for both sockets.
3. Client launches server via `app_process`.
4. Server opens the abstract sockets and waits for client.
5. Client connects to the video socket first, then the control socket.
6. Server sends the video handshake, then begins streaming.

---

## 2. Video Socket

### 2.1 Handshake (Server → Client, sent once)

| Offset | Size   | Field         | Description                                    |
|--------|--------|---------------|------------------------------------------------|
| 0      | 64     | `device_name` | UTF-8 device name, null-padded to 64 bytes     |
| 64     | 2      | `width`       | `u16` initial display width in pixels          |
| 66     | 2      | `height`      | `u16` initial display height in pixels         |
| 68     | 1      | `codec_id`    | `u8` codec: 1=H.264, 2=H.265, 3=AV1           |

Total handshake: **69 bytes**.

### 2.2 Video Packets (Server → Client, repeated)

| Offset | Size   | Field            | Description                                |
|--------|--------|------------------|--------------------------------------------|
| 0      | 8      | `pts_and_flags`  | `u64` see below                            |
| 8      | 4      | `size`           | `u32` payload size in bytes                |
| 12     | `size` | `payload`        | H.264 Annex-B NAL units                   |

**`pts_and_flags` layout:**

| Bits    | Field      | Description                                             |
|---------|------------|---------------------------------------------------------|
| 63      | `config`   | 1 = this packet is SPS/PPS configuration data           |
| 62      | `keyframe` | 1 = this packet is a keyframe (IDR)                     |
| 0–61    | `pts`      | Presentation timestamp in microseconds                  |

**Rules:**
- The very first packet MUST be a config packet (SPS/PPS).
- A config packet MUST be sent again after every orientation/size change.
- After a config packet, the next packet MUST be a keyframe.
- `size` MUST NOT exceed 4 MiB (4,194,304 bytes). Packets exceeding this
  limit MUST be dropped by the client.
- If `size` is 0, the packet is a heartbeat and MUST be ignored.

---

## 3. Control Socket

### 3.1 Client → Server Messages

Every message starts with `u8 type`, followed by a type-specific payload.

#### Type 0: `INJECT_KEYCODE`

| Offset | Size | Field       | Description                                 |
|--------|------|-------------|---------------------------------------------|
| 0      | 1    | `type`      | 0                                           |
| 1      | 1    | `action`    | 0=ACTION_DOWN, 1=ACTION_UP                  |
| 2      | 4    | `keycode`   | `i32` Android KeyEvent keycode              |
| 6      | 4    | `repeat`    | `i32` repeat count                          |
| 10     | 4    | `metastate` | `i32` meta state flags                      |

Total: **14 bytes**.

#### Type 1: `INJECT_TEXT`

| Offset | Size     | Field    | Description                              |
|--------|----------|----------|------------------------------------------|
| 0      | 1        | `type`   | 1                                        |
| 1      | 4        | `length` | `u32` text length in bytes (max 300)     |
| 5      | `length` | `text`   | UTF-8 encoded text                       |

Total: 5 + `length` bytes. `length` MUST NOT exceed 300. Messages exceeding
this are silently dropped.

#### Type 2: `INJECT_TOUCH`

| Offset | Size | Field        | Description                              |
|--------|------|--------------|------------------------------------------|
| 0      | 1    | `type`       | 2                                        |
| 1      | 1    | `action`     | MotionEvent action                       |
| 2      | 8    | `pointer_id` | `u64` unique pointer identifier          |
| 10     | 4    | `x`          | `i32` x coordinate in device pixels      |
| 14     | 4    | `y`          | `i32` y coordinate in device pixels      |
| 18     | 2    | `screen_w`   | `u16` current video frame width          |
| 20     | 2    | `screen_h`   | `u16` current video frame height         |
| 22     | 2    | `pressure`   | `u16` pressure (0xFFFF = max, 0 = none)  |
| 24     | 4    | `buttons`    | `u32` MotionEvent button state           |

Total: **28 bytes**.

#### Type 3: `INJECT_SCROLL`

| Offset | Size | Field      | Description                                |
|--------|------|------------|--------------------------------------------|
| 0      | 1    | `type`     | 3                                          |
| 1      | 4    | `x`        | `i32` x coordinate                         |
| 5      | 4    | `y`        | `i32` y coordinate                         |
| 9      | 2    | `screen_w` | `u16` current video frame width            |
| 11     | 2    | `screen_h` | `u16` current video frame height           |
| 13     | 4    | `h_scroll` | `i32` horizontal scroll (fixed-point 16.16)|
| 17     | 4    | `v_scroll` | `i32` vertical scroll (fixed-point 16.16)  |
| 21     | 4    | `buttons`  | `u32` button state                         |

Total: **25 bytes**.

#### Type 4: `BACK_OR_SCREEN_ON`

| Offset | Size | Field  | Description |
|--------|------|--------|-------------|
| 0      | 1    | `type` | 4           |
| 1      | 1    | `action`| 0=DOWN, 1=UP |

Total: **2 bytes**. If screen is off, turn it on. If screen is on, press Back.

#### Type 5: `EXPAND_NOTIFICATION_PANEL`

| Offset | Size | Field  | Description |
|--------|------|--------|-------------|
| 0      | 1    | `type` | 5           |

Total: **1 byte**.

#### Type 6: `COLLAPSE_NOTIFICATION_PANEL`

| Offset | Size | Field  | Description |
|--------|------|--------|-------------|
| 0      | 1    | `type` | 6           |

Total: **1 byte**.

#### Type 7: `SET_CLIPBOARD`

| Offset | Size     | Field    | Description                                |
|--------|----------|----------|--------------------------------------------|
| 0      | 1        | `type`   | 7                                          |
| 1      | 1        | `paste`  | 1 = also paste after setting               |
| 2      | 4        | `length` | `u32` text length in bytes (max 262,144)   |
| 6      | `length` | `text`   | UTF-8 clipboard text                       |

Total: 6 + `length` bytes. Max clipboard size: 256 KiB.

#### Type 8: `SET_SCREEN_POWER_MODE`

| Offset | Size | Field  | Description                              |
|--------|------|--------|------------------------------------------|
| 0      | 1    | `type` | 8                                        |
| 1      | 1    | `mode` | 0=OFF, 2=NORMAL                          |

Total: **2 bytes**.

#### Type 9: `ROTATE_DEVICE`

| Offset | Size | Field  | Description |
|--------|------|--------|-------------|
| 0      | 1    | `type` | 9           |

Total: **1 byte**. Requests the device to auto-rotate.

---

### 3.2 Server → Client Messages (reverse channel)

#### Type 0: `CLIPBOARD`

| Offset | Size     | Field    | Description                              |
|--------|----------|----------|------------------------------------------|
| 0      | 1        | `type`   | 0                                        |
| 1      | 4        | `length` | `u32` text length in bytes (max 262,144) |
| 5      | `length` | `text`   | UTF-8 clipboard text                     |

#### Type 1: `DEVICE_ROTATED`

| Offset | Size | Field    | Description                               |
|--------|------|----------|-------------------------------------------|
| 0      | 1    | `type`   | 1                                         |
| 1      | 2    | `width`  | `u16` new width                           |
| 3      | 2    | `height` | `u16` new height                          |

Total: **5 bytes**.

---

## 4. Error Handling

- **Malformed messages** (wrong size, unknown type, invalid field values):
  The receiver MUST silently drop the message and continue. It MUST NOT
  crash, disconnect, or send an error response.
- **Partial reads**: The receiver MUST buffer incoming data and only process
  complete messages. Implementors MUST handle TCP fragmentation.
- **Connection loss**: Both sides should detect via socket error or timeout
  (10 seconds with no data on the video socket) and clean up gracefully.

---

## 5. Version Negotiation (future)

Reserved for v2: the handshake may gain a version field. Current version is
implicitly v1 (69-byte handshake = v1).
