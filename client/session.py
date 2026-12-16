# client/session.py
# Multi-device session manager and port allocator for MirrorDroid.
# Powers seamless device switching and concurrent dual-screen (multi-device) mirroring.

import logging
import os
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple, Any

from client.adb import AdbDevice, AdbError, AdbManager, DeviceState
from client.stream import VideoHandshake, VideoStreamReader

logger = logging.getLogger("mirrordroid.session")

BASE_VIDEO_PORT = 27183
BASE_CONTROL_PORT = 27184
BASE_AUDIO_PORT = 27185

# Global registry of active windows to prevent garbage collection during multi-window mirroring
ACTIVE_WINDOWS: List[Any] = []


def register_window(win: Any):
    if win not in ACTIVE_WINDOWS:
        ACTIVE_WINDOWS.append(win)


def unregister_window(win: Any):
    if win in ACTIVE_WINDOWS:
        ACTIVE_WINDOWS.remove(win)


def find_server_jar() -> str:
    """Finds the mirrordroid-server.jar file."""
    base_dirs = []
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            base_dirs.append(sys._MEIPASS)
        base_dirs.append(os.path.dirname(sys.executable))
    base_dirs.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    base_dirs.append(os.path.dirname(os.path.abspath(__file__)))
    base_dirs.append(os.getcwd())

    candidates = []
    for b in base_dirs:
        candidates.extend([
            os.path.join(b, "server", "build", "libs", "mirrordroid-server.jar"),
            os.path.join(b, "mirrordroid-server.jar"),
            os.path.join(b, "server", "mirrordroid-server.jar"),
        ])
    for p in candidates:
        if os.path.isfile(p):
            return os.path.abspath(p)

    raise FileNotFoundError(
        "mirrordroid-server.jar not found! Please build the server JAR or verify installation."
    )


_PORT_ALLOC_LOCK = threading.Lock()
_IN_USE_PORTS = set()


def allocate_device_ports(serial: str, adb: Optional[AdbManager] = None) -> Tuple[int, int, int]:
    """
    Allocates collision-free (video_port, control_port, audio_port) on 127.0.0.1.
    Allows running multiple MirrorDroid windows simultaneously for different devices.
    Thread-safe to prevent race conditions during dual-screen startup.
    """
    with _PORT_ALLOC_LOCK:
        other_device_ports = set(_IN_USE_PORTS)
        own_forwards = {}

        if adb:
            try:
                res = adb._run_adb(["forward", "--list"], timeout=3)
                for line in (res.stdout or "").strip().splitlines():
                    parts = line.split()
                    if len(parts) >= 3 and parts[1].startswith("tcp:"):
                        try:
                            p = int(parts[1].split(":")[1])
                            dev_serial = parts[0]
                            sock_name = parts[2]
                            if dev_serial == serial:
                                own_forwards[sock_name] = p
                            else:
                                other_device_ports.add(p)
                        except Exception:
                            pass
            except Exception:
                pass

        # Check slots: slot 0 (27183..27185), slot 1 (27193..27195), etc.
        for slot in range(20):
            v = BASE_VIDEO_PORT + slot * 10
            c = BASE_CONTROL_PORT + slot * 10
            a = BASE_AUDIO_PORT + slot * 10

            # Cannot conflict with other devices' existing forwards or pending in-use ports
            if v in other_device_ports or c in other_device_ports or a in other_device_ports:
                continue

            # Check local socket availability
            conflict = False
            for p in (v, c, a):
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                        s.settimeout(0.1)
                        s.bind(('127.0.0.1', p))
                except OSError:
                    # If this port is already forwarded for THIS device, it's fine to reuse
                    if p not in own_forwards.values():
                        conflict = True
                        break

            if not conflict:
                _IN_USE_PORTS.update([v, c, a])
                logger.info(f"Allocated ports for {serial}: video={v}, control={c}, audio={a} (slot {slot})")
                return v, c, a

        # Fallback: dynamically let OS pick available ports
        def _free_port():
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('127.0.0.1', 0))
                p = s.getsockname()[1]
                _IN_USE_PORTS.add(p)
                return p

        return _free_port(), _free_port(), _free_port()


@dataclass
class DeviceSessionResult:
    serial: str
    device_name: str
    handshake: VideoHandshake
    reader: VideoStreamReader
    controller: Optional[Any]
    audio_reader: Optional[Any]
    audio_handshake: Optional[Any]
    server_process: Optional[subprocess.Popen]
    video_port: int
    control_port: Optional[int]
    audio_port: Optional[int]
    is_wifi: bool


# Global lock to serialize session starts and prevent concurrent server launches
_SESSION_START_LOCK = threading.Lock()


def start_device_session(
    serial: str,
    adb: AdbManager,
    max_size: int = 0,
    bit_rate: int = 8_000_000,
    max_fps: int = 60,
    no_control: bool = False,
    audio_enabled: bool = True,
    audio_dup: bool = True,
    audio_source: int = 0,
    audio_codec: int = 1,
    timeout: float = 12.0
) -> DeviceSessionResult:
    """
    Initializes and starts a complete MirrorDroid streaming session for the specified device.
    Supports both USB and Wi-Fi devices, with isolated ports for dual-screen operation.
    """
    logger.info(f"Starting session for device: {serial}...")
    device = adb.wait_for_device(serial, timeout=5.0)
    if device is None:
        raise ConnectionError(f"Device {serial} is not detected via ADB. Check connection.")
    if device.state != DeviceState.DEVICE:
        raise ConnectionError(f"Device {serial} is in {device.state.value} state.")

    server_jar = find_server_jar()
    adb.push_server(serial, server_jar)

    is_wifi_device = ":" in serial or (device and device.is_wifi)
    target_ip = serial.split(":")[0] if is_wifi_device else None

    # Allocate dedicated local ports for this device session
    video_port, control_port, audio_port = allocate_device_ports(serial, adb)

    actual_video_port = video_port
    actual_control_port = control_port if not no_control else None
    actual_audio_port = audio_port if audio_enabled else None

    try:
        actual_video_port = adb.forward(serial, video_port, adb.SOCKET_NAME_VIDEO)
    except Exception as fe:
        if is_wifi_device:
            logger.info(f"ADB video forward skipped on Wi-Fi ({fe}), using Direct LAN")
            actual_video_port = video_port
        else:
            raise

    if not no_control:
        try:
            actual_control_port = adb.forward(serial, control_port, adb.SOCKET_NAME_CONTROL)
        except Exception as fe:
            if is_wifi_device:
                actual_control_port = control_port
            else:
                actual_control_port = None

    if audio_enabled:
        try:
            actual_audio_port = adb.forward(serial, audio_port, adb.SOCKET_NAME_AUDIO)
        except Exception as fe:
            if is_wifi_device:
                actual_audio_port = None
            else:
                logger.warning(f"Audio forward failed: {fe}")
                actual_audio_port = None

    # Kill old server process and launch fresh one atomically under lock
    with _SESSION_START_LOCK:
        adb.kill_server(serial)
        time.sleep(0.2)

        # Ensure device display is awake so MediaCodec/VirtualDisplay produces active frames
        try:
            if hasattr(adb, 'ensure_device_awake'):
                adb.ensure_device_awake(serial)
        except Exception:
            pass

        # Launch server on Android
        server_process = adb.launch_server(
            serial,
            max_size=max_size,
            bit_rate=bit_rate,
            max_fps=max_fps,
            control=not no_control,
            audio=audio_enabled,
            audio_codec=audio_codec,
            audio_dup=audio_dup,
            audio_source=audio_source,
        )
        time.sleep(0.3)

    if server_process.poll() is not None:
        try:
            stdout, stderr = server_process.communicate(timeout=2)
            stdout = stdout.decode('utf-8', errors='replace') if stdout else ''
            stderr = stderr.decode('utf-8', errors='replace') if stderr else ''
        except Exception:
            stdout, stderr = '', ''
        raise RuntimeError(f"Server on {serial} exited prematurely:\n{stderr or stdout}")

    # Video Reader connection
    direct_lan_connected = False
    reader = None
    handshake = None

    if is_wifi_device and target_ip:
        direct_reader = None
        try:
            logger.info(f"Probing Direct Wi-Fi LAN to {target_ip}:{BASE_VIDEO_PORT}...")
            direct_reader = VideoStreamReader(host=target_ip, port=BASE_VIDEO_PORT)
            handshake = direct_reader.connect_and_read_handshake(timeout=3.5, retry_delay=0.3)
            reader = direct_reader
            direct_lan_connected = True
            logger.info(f"Direct Wi-Fi LAN active for {serial}")
        except Exception as e:
            if direct_reader:
                try: direct_reader.close()
                except Exception: pass
            logger.info(f"Direct Wi-Fi probe for {serial} failed ({e}), falling back to ADB tunnel")

    if not direct_lan_connected:
        reader = VideoStreamReader(host="127.0.0.1", port=actual_video_port)
        handshake = reader.connect_and_read_handshake(timeout=timeout)

    # Control connection
    controller = None
    if not no_control:
        from client.control_manager import ControlManager
        if direct_lan_connected and target_ip:
            try:
                controller = ControlManager(host=target_ip, port=BASE_CONTROL_PORT)
                controller.connect(timeout=3.0)
                if not controller.is_connected:
                    controller.close()
                    controller = None
            except Exception:
                controller = None
        if controller is None and actual_control_port:
            try:
                controller = ControlManager(host="127.0.0.1", port=actual_control_port)
                controller.connect(timeout=4.0)
                if not controller.is_connected:
                    controller.close()
                    controller = None
            except Exception as e:
                logger.warning(f"Could not connect control for {serial}: {e}")
                controller = None

    # Audio connection
    audio_reader = None
    audio_handshake = None
    if audio_enabled:
        from client.audio import AudioStreamReader
        if direct_lan_connected and target_ip:
            try:
                audio_reader = AudioStreamReader(host=target_ip, port=BASE_AUDIO_PORT)
                audio_handshake = audio_reader.connect_and_read_handshake(timeout=4.0)
            except Exception:
                if audio_reader:
                    try: audio_reader.close()
                    except Exception: pass
                audio_reader = None

        if audio_reader is None and (actual_audio_port or not is_wifi_device):
            f_port = actual_audio_port or BASE_AUDIO_PORT
            try:
                audio_reader = AudioStreamReader(host="127.0.0.1", port=f_port)
                audio_handshake = audio_reader.connect_and_read_handshake(timeout=5.0)
            except Exception as e:
                logger.warning(f"Audio forward connection failed for {serial}: {e}")
                if audio_reader:
                    try: audio_reader.close()
                    except Exception: pass
                audio_reader = None
                audio_handshake = None

    return DeviceSessionResult(
        serial=serial,
        device_name=handshake.device_name,
        handshake=handshake,
        reader=reader,
        controller=controller,
        audio_reader=audio_reader,
        audio_handshake=audio_handshake,
        server_process=server_process,
        video_port=actual_video_port,
        control_port=actual_control_port,
        audio_port=actual_audio_port,
        is_wifi=is_wifi_device,
    )

