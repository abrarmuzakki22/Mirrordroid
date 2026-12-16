# client/adb.py
# ADB discovery, device management, server push, and port forwarding.
# This module wraps the adb command-line tool and provides a clean Python API
# for all ADB operations MirrorDroid needs.

import json
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger("mirrordroid.adb")


class DeviceState(Enum):
    """Possible states of an ADB device."""
    DEVICE = "device"           # Ready and authorized
    UNAUTHORIZED = "unauthorized"  # USB debugging not authorized
    OFFLINE = "offline"          # Seen but not responding
    NO_PERMISSIONS = "no permissions"  # Linux udev rules missing
    UNKNOWN = "unknown"


@dataclass
class AdbDevice:
    """Represents a discovered Android device."""
    serial: str
    state: DeviceState
    model: str = ""
    product: str = ""
    transport_id: str = ""
    is_wifi: bool = False
    ip_address: str = ""

    @property
    def is_ready(self) -> bool:
        """Returns True if the device is authorized and online."""
        return self.state == DeviceState.DEVICE

    @property
    def display_name(self) -> str:
        """Human-readable device name for the UI."""
        name = self.model or self.product or self.serial
        if self.is_wifi:
            name += " (Wi-Fi)"
        return name

    @property
    def state_message(self) -> str:
        """Actionable message for the current state."""
        if self.state == DeviceState.UNAUTHORIZED:
            return "Check phone for USB debugging authorization dialog"
        elif self.state == DeviceState.OFFLINE:
            return "Device offline - try unplugging and replugging USB"
        elif self.state == DeviceState.NO_PERMISSIONS:
            return "Permission denied - run: sudo adb kill-server && sudo adb start-server"
        elif self.state == DeviceState.DEVICE:
            return "Connected"
        return f"State: {self.state.value}"


class AdbError(Exception):
    """Raised when an ADB command fails."""
    pass


# Global tracking of active mirror server processes across all AdbManager instances
_GLOBAL_SERVER_PROCESSES: Dict[str, subprocess.Popen] = {}
_GLOBAL_PROCESS_LOCK = threading.Lock()


class AdbManager:
    """
    Manages ADB binary discovery/download and device interactions.
    
    Usage:
        adb = AdbManager()
        adb.ensure_adb()          # Find or download adb
        devices = adb.list_devices()
        adb.push_file(serial, local_path, remote_path)
        adb.forward(serial, local_port, remote_socket)
        process = adb.shell(serial, command)
    """

    # Where to store downloaded platform-tools
    TOOLS_DIR = Path(__file__).parent.parent / "tools"

    # Server location on the device
    SERVER_REMOTE_PATH = "/data/local/tmp/mirrordroid-server.jar"
    SERVER_CLASS = "com.mirrordroid.Server"

    # Socket names (must match server)
    SOCKET_NAME_VIDEO = "mirrordroid_video"
    SOCKET_NAME_CONTROL = "mirrordroid_control"
    SOCKET_NAME_AUDIO = "mirrordroid_audio"

    def __init__(self, adb_path: Optional[str] = None):
        self._adb_path = adb_path
        self._server_processes: Dict[str, subprocess.Popen] = {}
        self._server_process: Optional[subprocess.Popen] = None
        self._last_daemon_restart = float("-inf")
        self._last_hard_reset = float("-inf")
        self._daemon_restart_lock = threading.Lock()
        self.last_unpaired_mdns_targets: list[str] = []

    @property
    def adb_path(self) -> str:
        """Returns the path to the adb binary, auto-resolving if needed."""
        if not self._adb_path:
            self.ensure_adb()
        return self._adb_path


    def ensure_adb(self) -> str:
        """
        Finds or downloads the adb binary.
        Returns the path to adb.
        """
        # 1. Check if already set
        if self._adb_path and self._verify_adb(self._adb_path):
            return self._adb_path

        # 2. Check PATH
        adb_in_path = shutil.which("adb")
        if adb_in_path and self._verify_adb(adb_in_path):
            self._adb_path = adb_in_path
            logger.info(f"Found adb in PATH: {adb_in_path}")
            return self._adb_path

        # 3. Check common locations
        common_paths = self._get_common_adb_paths()
        for p in common_paths:
            if os.path.isfile(p) and self._verify_adb(p):
                self._adb_path = p
                logger.info(f"Found adb at: {p}")
                return self._adb_path

        # 4. Check our tools directory
        tools_adb = self._get_tools_adb_path()
        if tools_adb and os.path.isfile(tools_adb) and self._verify_adb(tools_adb):
            self._adb_path = tools_adb
            logger.info(f"Using bundled adb: {tools_adb}")
            return self._adb_path

        # 5. Download platform-tools
        logger.info("ADB not found, downloading platform-tools...")
        self._download_platform_tools()
        tools_adb = self._get_tools_adb_path()
        if tools_adb and self._verify_adb(tools_adb):
            self._adb_path = tools_adb
            return self._adb_path

        raise AdbError(
            "Could not find or download ADB. Please install Android SDK "
            "platform-tools and ensure 'adb' is in your PATH."
        )

    def _verify_adb(self, path: str) -> bool:
        """Verifies that the given path is a working adb binary."""
        try:
            result = subprocess.run(
                [path, "version"],
                capture_output=True, text=True, timeout=5,
                creationflags=(subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0)
            )
            return result.returncode == 0 and "Android Debug Bridge" in result.stdout
        except (subprocess.TimeoutExpired, FileNotFoundError, PermissionError):
            return False

    def _get_common_adb_paths(self) -> list[str]:
        """Returns common adb install locations for the current platform."""
        paths = []
        system = platform.system()
        home = Path.home()

        if system == "Windows":
            paths.extend([
                str(home / "AppData" / "Local" / "Android" / "Sdk" /
                    "platform-tools" / "adb.exe"),
                r"C:\Android\platform-tools\adb.exe",
                r"C:\Program Files\Android\platform-tools\adb.exe",
                r"C:\Program Files (x86)\Android\platform-tools\adb.exe",
            ])
            # Check ANDROID_HOME / ANDROID_SDK_ROOT
            for env_var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
                sdk = os.environ.get(env_var)
                if sdk:
                    paths.append(os.path.join(sdk, "platform-tools", "adb.exe"))
        elif system == "Darwin":
            paths.extend([
                str(home / "Library" / "Android" / "sdk" /
                    "platform-tools" / "adb"),
                "/usr/local/bin/adb",
            ])
        else:  # Linux
            paths.extend([
                str(home / "Android" / "Sdk" / "platform-tools" / "adb"),
                "/usr/bin/adb",
                "/usr/local/bin/adb",
            ])

        return paths

    def _get_tools_adb_path(self) -> Optional[str]:
        """Returns the path to adb in our tools directory."""
        system = platform.system()
        if system == "Windows":
            return str(self.TOOLS_DIR / "platform-tools" / "adb.exe")
        else:
            return str(self.TOOLS_DIR / "platform-tools" / "adb")

    def _download_platform_tools(self):
        """Downloads Android platform-tools from Google."""
        system = platform.system().lower()
        if system == "darwin":
            system = "darwin"
        elif system == "linux":
            system = "linux"
        else:
            system = "windows"

        url = (f"https://dl.google.com/android/repository/"
               f"platform-tools-latest-{system}.zip")

        self.TOOLS_DIR.mkdir(parents=True, exist_ok=True)
        zip_path = self.TOOLS_DIR / "platform-tools.zip"

        logger.info(f"Downloading platform-tools from {url}")
        try:
            urllib.request.urlretrieve(url, str(zip_path))
        except Exception as e:
            raise AdbError(f"Failed to download platform-tools: {e}")

        logger.info("Extracting platform-tools...")
        with zipfile.ZipFile(str(zip_path), 'r') as zf:
            zf.extractall(str(self.TOOLS_DIR))

        # Make adb executable on Unix
        if system != "windows":
            adb_path = self.TOOLS_DIR / "platform-tools" / "adb"
            os.chmod(str(adb_path), 0o755)

        # Clean up zip
        zip_path.unlink()
        logger.info("Platform-tools installed.")

    # --- Device Management ---

    def _parse_devices(self, stdout: str) -> list[AdbDevice]:
        """Parses the output of `adb devices -l` into AdbDevice objects."""
        devices = []
        for line in stdout.strip().split("\n")[1:]:  # Skip header
            line = line.strip()
            if not line:
                continue

            parts = line.split()
            if len(parts) < 2:
                continue

            serial = parts[0]
            state_str = parts[1]

            # Parse state
            try:
                state = DeviceState(state_str)
            except ValueError:
                state = DeviceState.UNKNOWN

            # Parse additional fields (model:xxx product:xxx transport_id:xxx)
            model = ""
            product = ""
            transport_id = ""
            for part in parts[2:]:
                if part.startswith("model:"):
                    model = part.split(":", 1)[1]
                elif part.startswith("product:"):
                    product = part.split(":", 1)[1]
                elif part.startswith("transport_id:"):
                    transport_id = part.split(":", 1)[1]

            # Detect Wi-Fi connections (serial is ip:port)
            is_wifi = bool(re.match(r"\d+\.\d+\.\d+\.\d+:\d+", serial))
            ip_address = serial.split(":")[0] if is_wifi else ""

            devices.append(AdbDevice(
                serial=serial,
                state=state,
                model=model,
                product=product,
                transport_id=transport_id,
                is_wifi=is_wifi,
                ip_address=ip_address,
            ))
        return devices

    def discover_mdns_services(self, timeout: int = 2) -> list[str]:
        """
        Queries `adb mdns services` to discover Android 11+ wireless debugging devices on the LAN.
        Returns a list of 'ip:port' strings.
        """
        try:
            res = self._run_adb(["mdns", "services"], timeout=timeout)
            targets = []
            for line in res.stdout.strip().splitlines():
                if "discovered mdns" in line.lower() or not line.strip():
                    continue
                for token in line.strip().split():
                    if re.match(r'^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d+$', token):
                        if token not in targets:
                            targets.append(token)
            return targets
        except Exception:
            return []

    def has_active_sessions(self) -> bool:
        """Returns True if any mirroring server process is currently running and active, or if mirror sockets are open."""
        with _GLOBAL_PROCESS_LOCK:
            for p in list(_GLOBAL_SERVER_PROCESSES.values()):
                if p is not None and p.poll() is None:
                    return True
            for p in list(self._server_processes.values()):
                if p is not None and p.poll() is None:
                    return True
            if self._server_process is not None and self._server_process.poll() is None:
                return True

        # Socket probe on base video ports (27183, 27193)
        for base_port in (27183, 27193):
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(0.05)
                    if s.connect_ex(('127.0.0.1', base_port)) == 0:
                        return True
            except Exception:
                pass
        return False

    def list_devices(self, auto_recover: bool = False) -> list[AdbDevice]:
        """
        Lists connected ADB devices with their states.
        Equivalent to `adb devices -l`.

        auto_recover first checks for mDNS wireless devices, and only if none
        are discovered does it perform a rate-limited host daemon restart to
        re-enumerate stale USB transports.
        """
        devices = self._scan_devices()
        if devices:
            return devices

        if auto_recover:
            # CRITICAL: Never kill or restart host ADB daemon while a live mirroring session is active!
            # Doing so tears down port 5037, kills adb forwards, and abruptly disconnects the video/audio stream.
            if self.has_active_sessions():
                return devices

            # Check for Wireless Debugging devices via mDNS before restarting server
            try:
                mdns_targets = self.discover_mdns_services(timeout=1)
                if mdns_targets:
                    for target in mdns_targets:
                        try:
                            self.connect_tcp(target, timeout=2)
                        except Exception:
                            pass
                    devices = self._scan_devices()
                    if devices:
                        return devices
            except Exception:
                pass

            if self.restart_server(min_interval=15.0):
                time.sleep(0.5)
                devices = self._scan_devices()
                if not devices:
                    mdns_targets = self.discover_mdns_services(timeout=2)
                    for target in mdns_targets:
                        try:
                            self.connect_tcp(target, timeout=3)
                        except Exception:
                            pass
                    devices = self._scan_devices()

        return devices

    def _scan_devices(self, timeout: int = 5) -> list[AdbDevice]:
        try:
            result = self._run_adb(["devices", "-l"], timeout=timeout)
            return self._parse_devices(result.stdout)
        except Exception:
            return []

    def restart_server(self, min_interval: float = 20.0, force: bool = False) -> bool:
        """Restarts the host ADB daemon to re-enumerate stale USB transports.

        Returns False when a restart happened recently or when an active session is running.
        The reconnect loop must not keep killing the daemon: USB enumeration never settles
        when every scan is followed by another restart.
        """
        if not force and self.has_active_sessions():
            logger.info("Skipping ADB daemon restart because an active mirroring session is in progress.")
            return False

        with self._daemon_restart_lock:
            now = time.monotonic()
            if now - self._last_daemon_restart < min_interval:
                return False
            self._last_daemon_restart = now

        # A dead daemon needs no kill-server call: that command would try to
        # start a client and can burn its full timeout before failing.
        if self._daemon_healthy(timeout=2):
            logger.warning("Restarting host ADB daemon to re-enumerate USB devices...")
            self.kill_adb_server(force=True)
            # The old daemon must fully release port 5037 before a fresh one
            # starts: overlapping daemons leave the new one wedged on stale USB
            # handles, which is how reconnects previously stalled for minutes.
            if not self._wait_port_free(3.0):
                self._force_kill_adb_server()
                self._wait_port_free(2.0)
        else:
            logger.warning("Starting host ADB daemon to re-enumerate USB devices...")
        self.start_server()
        return True

    def hard_reset(self, min_interval: float = 30.0, force: bool = False) -> bool:
        """Kills every ADB process and starts a fresh daemon.

        Last-resort USB recovery: force-killing only the port-5037 listener is
        not enough when other adb clients still hold stale WinUSB handles. Used
        on the second reconnect attempt, before falling back to passive waits.
        """
        if not force and self.has_active_sessions():
            logger.info("Skipping ADB hard reset because an active mirroring session is in progress.")
            return False

        with self._daemon_restart_lock:
            now = time.monotonic()
            if now - self._last_hard_reset < min_interval:
                return False
            self._last_hard_reset = now
            self._last_daemon_restart = now

        logger.warning("Hard-resetting ADB (terminating all adb processes)...")
        if platform.system() == "Windows":
            self._kill_all_adb_processes()
        else:
            self.kill_adb_server(force=True)
        if not self._wait_port_free(3.0):
            self._force_kill_adb_server()
            self._wait_port_free(2.0)
        self.start_server()
        return True

    def wait_for_device(self, serial: str, timeout: float = 12.0,
                        poll_interval: float = 0.5,
                        scan_timeout: int = 6) -> Optional[AdbDevice]:
        """Polls for a specific device without resetting USB transports.

        Returns the device entry once it appears (in any state), or None after
        the timeout. Passive polling matters: `adb reconnect` and repeated
        daemon restarts both delay the device's return. The short scan timeout
        keeps a partially started daemon from blocking the whole attempt.
        """
        if ":" in serial:
            try:
                self.connect_tcp(serial, timeout=3)
            except Exception:
                pass

        deadline = time.monotonic() + timeout
        while True:
            for device in self._scan_devices(timeout=scan_timeout):
                if device.serial == serial:
                    return device
            if ":" in serial:
                try:
                    self.connect_tcp(serial, timeout=2)
                except Exception:
                    pass
            if time.monotonic() >= deadline:
                return None
            time.sleep(max(0.1, poll_interval))

    def get_device_ip(self, serial: str) -> Optional[str]:
        """Gets the Wi-Fi LAN IP address of a USB-connected device."""
        # Method 1: ip -4 addr show wlan0 (most direct and accurate for Wi-Fi LAN)
        try:
            result = self._run_adb(
                ["-s", serial, "shell", "ip -4 addr show wlan0"],
                timeout=8
            )
            match = re.search(r"inet\s+(\d+\.\d+\.\d+\.\d+)", result.stdout)
            if match:
                ip = match.group(1)
                if not ip.startswith("127."):
                    return ip
        except (AdbError, subprocess.TimeoutExpired):
            pass

        # Method 2: ip route looking for wlan or local Wi-Fi subnets (skipping cellular ccmni/rmnet)
        try:
            result = self._run_adb(
                ["-s", serial, "shell", "ip route"],
                timeout=8
            )
            for line in result.stdout.split("\n"):
                if "wlan" in line or "192.168." in line or "172." in line:
                    match = re.search(r"src\s+(\d+\.\d+\.\d+\.\d+)", line)
                    if match:
                        ip = match.group(1)
                        if not ip.startswith("127."):
                            return ip
        except (AdbError, subprocess.TimeoutExpired):
            pass

        # Method 3: dhcp property (very reliable on Transsion / Infinix / MediaTek ROMs)
        try:
            result = self._run_adb(
                ["-s", serial, "shell", "getprop dhcp.wlan0.ipaddress"],
                timeout=8
            )
            ip = (result.stdout or "").strip()
            if ip and re.match(r"^\d+\.\d+\.\d+\.\d+$", ip) and not ip.startswith("127."):
                return ip
        except (AdbError, subprocess.TimeoutExpired):
            pass

        # Method 4: ifconfig wlan0
        try:
            result = self._run_adb(
                ["-s", serial, "shell", "ifconfig wlan0"],
                timeout=8
            )
            match = re.search(r"inet\s+(?:addr:)?(\d+\.\d+\.\d+\.\d+)", result.stdout)
            if match:
                ip = match.group(1)
                if not ip.startswith("127."):
                    return ip
        except (AdbError, subprocess.TimeoutExpired):
            pass

        return None

    # --- Server Management ---

    def push_server(self, serial: str, server_jar_path: str):
        """Pushes the server JAR to the device if not already present with matching size."""
        if not os.path.isfile(server_jar_path):
            raise AdbError(f"Server JAR not found: {server_jar_path}")

        if ":" in serial:
            try:
                self.connect_tcp(serial, timeout=2)
            except Exception:
                pass

        # Fast check: skip re-pushing if the jar already exists on device with identical size
        try:
            local_size = os.path.getsize(server_jar_path)
            res = self._run_adb(["-s", serial, "shell", f"ls -l {self.SERVER_REMOTE_PATH} 2>/dev/null"], timeout=2)
            out = (res.stdout or "").strip()
            # ls -l format typically: -rw-rw---- 1 root root 33755 2026-11-10 05:00 /data/local/tmp/...
            for token in out.split():
                if token.isdigit() and int(token) == local_size:
                    logger.debug(f"Server JAR on {serial} is up-to-date ({local_size} bytes), skipping push.")
                    return
        except Exception:
            pass

        logger.info(f"Pushing server to {serial}...")
        self._run_adb(["-s", serial, "push", server_jar_path,
                       self.SERVER_REMOTE_PATH], timeout=12)
        logger.info("Server pushed successfully.")

    def launch_server(
        self, serial: str,
        max_size: int = 0,
        bit_rate: int = 8_000_000,
        max_fps: int = 60,
        codec: int = 1,
        control: bool = True,
        audio: bool = True,
        audio_codec: int = 1,
        audio_bit_rate: int = 128_000,
        audio_dup: bool = True,
        audio_source: int = 0,
    ) -> subprocess.Popen:
        """
        Launches the MirrorDroid server on the device via app_process.
        Returns the subprocess handle (the server runs in the background).
        """
        if ":" in serial:
            try:
                self.connect_tcp(serial, timeout=2)
            except Exception:
                pass

        try:
            self._run_adb([
                "-s", serial, "shell",
                "settings delete global debug_app 2>/dev/null; "
                "am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS 2>/dev/null; "
                "appops set com.android.shell RECORD_AUDIO allow 2>/dev/null || true"
            ], timeout=3)
        except Exception:
            pass
        # Pass the classpath as a VM option: some vendor ROMs (e.g. Infinix X689B,
        # Android 11) ignore the CLASSPATH env var for app_process, which makes
        # the runtime abort with ClassNotFoundException before main() runs.
        # Giving a dedicated --nice-name prevents Android ActivityManager/AppProfiler
        # from treating the background server process as 'null' and triggering heap dump alerts.
        cmd = [
            self.adb_path, "-s", serial, "shell",
            f"CLASSPATH={self.SERVER_REMOTE_PATH}",
            "app_process",
            f"-Djava.class.path={self.SERVER_REMOTE_PATH}",
            "/data/local/tmp",
            "--nice-name=mirrordroid_server",
            self.SERVER_CLASS,
        ]

        if max_size > 0:
            cmd.extend(["--max-size", str(max_size)])
        cmd.extend(["--bit-rate", str(bit_rate)])
        cmd.extend(["--max-fps", str(max_fps)])
        cmd.extend(["--codec", str(codec)])

        if not audio:
            cmd.append("--no-audio")
        else:
            cmd.append("--audio")
            cmd.extend(["--audio-codec", str(audio_codec)])
            cmd.extend(["--audio-bit-rate", str(audio_bit_rate)])
            cmd.extend(["--audio-source", "mic" if audio_source == 1 else "internal"])
            if audio_dup:
                cmd.append("--audio-dup")
            else:
                cmd.append("--no-audio-dup")

        logger.info(f"Launching server: {' '.join(cmd)}")

        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=(
                subprocess.CREATE_NO_WINDOW
                if platform.system() == "Windows" else 0
            ),
        )

        def _drain_stream(stream, log_fn):
            try:
                for line in iter(stream.readline, b''):
                    msg = line.decode('utf-8', errors='replace').strip()
                    if msg:
                        log_fn(f"[Server] {msg}")
            except Exception:
                pass
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        t_out = threading.Thread(target=_drain_stream, args=(process.stdout, logger.debug), daemon=True)
        t_err = threading.Thread(target=_drain_stream, args=(process.stderr, logger.warning), daemon=True)
        t_out.start()
        t_err.start()

        with _GLOBAL_PROCESS_LOCK:
            _GLOBAL_SERVER_PROCESSES[serial] = process
            self._server_processes[serial] = process
            self._server_process = process
        return process


    def kill_server(self, serial: str):
        """Kills any running MirrorDroid server process on the device without killing unrelated apps or the client APK."""
        with _GLOBAL_PROCESS_LOCK:
            _GLOBAL_SERVER_PROCESSES.pop(serial, None)
        try:
            # Target ONLY processes that run mirrordroid-server.jar, com.mirrordroid.Server, or mirrordroid_server.
            # Never run blanket 'killall -9 app_process' or match 'com.mirrordroid', which kills
            # the Android client app (com.mirrordroid.mobile)!
            kill_cmd = (
                "pkill -9 -f mirrordroid_server 2>/dev/null; "
                "pkill -9 -f mirrordroid-server.jar 2>/dev/null; "
                "pkill -9 -f com.mirrordroid.Server 2>/dev/null; "
                "for pid in $(pidof app_process64 app_process32 app_process mirrordroid_server 2>/dev/null); do "
                "  cmd=$(cat /proc/$pid/cmdline 2>/dev/null | tr '\\0' ' '); "
                "  case \"$cmd\" in "
                "    *mirrordroid_server*|*mirrordroid-server*|*com.mirrordroid.Server*) kill -9 $pid 2>/dev/null ;; "
                "  esac; "
                "done; "
                "for i in 1 2 3 4 5; do "
                "  pids=$(pidof mirrordroid_server 2>/dev/null); "
                "  [ -z \"$pids\" ] && break; "
                "  sleep 0.1; "
                "done; "
                "settings delete global debug_app 2>/dev/null; "
                "am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS 2>/dev/null; "
                "true"
            )
            self._run_adb(["-s", serial, "shell", kill_cmd], timeout=4)
        except (AdbError, subprocess.TimeoutExpired):
            pass

        self.stop_local_shell(serial)

    def stop_local_shell(self, serial: Optional[str] = None):
        """Stops the local `adb shell` client for `serial` (or all if serial is None).

        A stale client keeps a dead USB transport pinned inside the host ADB
        daemon; terminating it early lets the daemon release the tunnel.
        """
        targets = []
        if serial:
            p = self._server_processes.pop(serial, None)
            if p:
                targets.append(p)
            if self._server_process is p:
                self._server_process = next(iter(self._server_processes.values()), None)
        else:
            targets = list(self._server_processes.values())
            self._server_processes.clear()
            if self._server_process and self._server_process not in targets:
                targets.append(self._server_process)
            self._server_process = None

        for process in targets:
            try:
                process.terminate()
                process.wait(timeout=1.5)
            except (subprocess.TimeoutExpired, OSError):
                try:
                    process.kill()
                except OSError:
                    pass

    # --- Port Forwarding ---

    def clean_stale_forward(self, local_port: int):
        """Removes any ADB forward on local_port across all devices."""
        if local_port <= 0:
            return
        try:
            res = self._run_adb(["forward", "--list"], timeout=3)
            for line in (res.stdout or "").strip().splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[1] == f"tcp:{local_port}":
                    dev_serial = parts[0]
                    try:
                        self._run_adb(["-s", dev_serial, "forward", "--remove", f"tcp:{local_port}"], timeout=3)
                    except Exception:
                        pass
        except Exception:
            pass
        try:
            self._run_adb(["forward", "--remove", f"tcp:{local_port}"], timeout=3)
        except Exception:
            pass

    def forward(self, serial: str, local_port: int, remote_socket: str) -> int:
        """
        Sets up ADB port forwarding.
        `adb forward tcp:<local_port> localabstract:<remote_socket>`
        Returns the actual local port bound. If local_port is in use or fails with 10048,
        automatically falls back to dynamic port (tcp:0).
        """
        def _parse_port(text: str) -> Optional[int]:
            for token in reversed((text or "").strip().split()):
                if token.isdigit():
                    return int(token)
            return None

        # Check if already forwarded for this device and socket
        if local_port > 0:
            try:
                res = self._run_adb(["forward", "--list"], timeout=3)
                for line in (res.stdout or "").strip().splitlines():
                    parts = line.split()
                    if (len(parts) >= 3 and parts[0] == serial
                            and parts[1] == f"tcp:{local_port}"
                            and parts[2] == f"localabstract:{remote_socket}"):
                        logger.info(f"Port {local_port} already forwarded for {serial} -> {remote_socket}")
                        return local_port
            except Exception:
                pass

        # Clear any stale listener holding this port
        if local_port > 0:
            self.clean_stale_forward(local_port)

        try:
            out = self._run_adb([
                "-s", serial, "forward",
                f"tcp:{local_port}",
                f"localabstract:{remote_socket}"
            ], timeout=5)
            if local_port == 0:
                p = _parse_port(out.stdout)
                if p:
                    local_port = p
            logger.info(f"Forward: localhost:{local_port} -> {remote_socket}")
            return local_port
        except AdbError as e:
            logger.warning(f"Initial forward on port {local_port} failed ({e}), attempting recovery...")
            if local_port > 0:
                try:
                    self._run_adb(["-s", serial, "forward", "--remove", f"tcp:{local_port}"], timeout=3)
                except Exception:
                    pass
                time.sleep(0.3)
                try:
                    out = self._run_adb([
                        "-s", serial, "forward",
                        f"tcp:{local_port}",
                        f"localabstract:{remote_socket}"
                    ], timeout=5)
                    if local_port == 0:
                        p = _parse_port(out.stdout)
                        if p:
                            local_port = p
                    logger.info(f"Forward recovered: localhost:{local_port} -> {remote_socket}")
                    return local_port
                except Exception:
                    pass

            # Bulletproof fallback: request dynamic port from ADB
            logger.warning(f"Port {local_port} occupied, requesting dynamic port from ADB (tcp:0)...")
            try:
                out = self._run_adb([
                    "-s", serial, "forward",
                    "tcp:0",
                    f"localabstract:{remote_socket}"
                ], timeout=5)
                assigned_port = _parse_port(out.stdout)
                if assigned_port:
                    logger.info(f"Forward (dynamic port): localhost:{assigned_port} -> {remote_socket}")
                    return assigned_port
            except Exception as dyn_e:
                logger.error(f"Dynamic forward failed: {dyn_e}")

            # If this is a Wi-Fi device, we can return local_port and rely on Direct LAN!
            if ":" in serial:
                logger.info(f"Wi-Fi serial {serial}: relying on direct LAN socket for {remote_socket}")
                return local_port if local_port > 0 else 27183

            raise AdbError(f"Failed to forward port for {remote_socket}: {e}")

    def remove_forward(self, serial: str, local_port: int):
        """Removes a specific port forward."""
        try:
            self._run_adb([
                "-s", serial, "forward", "--remove",
                f"tcp:{local_port}"
            ], timeout=3)
        except AdbError:
            pass

    def remove_all_forwards(self, serial: str):
        """Removes all port forwards for a specific device without affecting other devices."""
        try:
            res = self._run_adb(["forward", "--list"], timeout=3)
            for line in (res.stdout or "").strip().splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[0] == serial:
                    # parts[1] is tcp:<port>
                    self._run_adb(["forward", "--remove", parts[1]], timeout=2)
        except Exception:
            pass

    # --- Wi-Fi Mode ---

    def connect_tcp(self, target: str, timeout: int = 5):
        """Connects to a device over Wi-Fi via `adb connect`."""
        result = self._run_adb(["connect", target], timeout=timeout)
        output = (result.stdout or "").strip()
        logger.info(f"ADB connect {target}: {output or 'ok'}")
        if "cannot connect" in output.lower() or "failed" in output.lower():
            raise AdbError(f"ADB could not connect to {target}: {output}")

    def set_stay_awake(self, serial: str, enabled: bool) -> bool:
        """Sets whether the device stays awake while powered/connected."""
        try:
            val = "true" if enabled else "false"
            self._run_adb(["-s", serial, "shell", "svc", "power", "stayon", val], timeout=5)
            logger.info(f"Set stay awake on {serial} to {val}")
            return True
        except Exception as e:
            logger.warning(f"Failed to set stay awake on {serial}: {e}")
            return False

    def ensure_device_awake(self, serial: str) -> bool:
        """
        Wakes up the device display immediately so MediaCodec/VirtualDisplay can stream frames.
        Uses KEYCODE_WAKEUP (224), which safely turns screen ON without toggling off if already awake.
        """
        try:
            # 224 = KEYCODE_WAKEUP (safe: turns screen on, never turns it off)
            self._run_adb(["-s", serial, "shell", "input keyevent 224"], timeout=1.5)
            # Dismiss keyguard if needed so SurfaceFlinger immediately renders dirty frames
            self._run_adb(["-s", serial, "shell", "wm dismiss-keyguard 2>/dev/null || true"], timeout=1.5)
            return True
        except Exception as e:
            logger.debug(f"ensure_device_awake on {serial}: {e}")
            return False

    def enable_wifi_mode(self, serial: str, port: int = 5555) -> str:
        """
        Enables Wi-Fi ADB on the device.
        Returns the IP:port to connect to.
        """
        ip = self.get_device_ip(serial)
        if not ip:
            raise AdbError("Could not determine device IP address. "
                          "Is the device connected to Wi-Fi?")

        # Switch to TCP/IP mode
        self._run_adb(["-s", serial, "tcpip", str(port)])
        time.sleep(1)  # Give the device time to restart adbd

        # Connect
        target = f"{ip}:{port}"
        self._run_adb(["connect", target], timeout=10)

        logger.info(f"Wi-Fi mode enabled: {target}")
        return target

    def pair_device(self, target: str, code: str):
        """Pairs with an Android 11+ device using wireless debugging pairing code."""
        result = self._run_adb(["pair", target, code], timeout=15)
        output = (result.stdout or "").strip()
        logger.info(f"ADB pair {target}: {output}")
        if "successfully paired" not in output.lower():
            raise AdbError(f"Pairing failed: {output}")

    def scan_lan_devices(self, timeout: float = 0.25) -> list[str]:
        """
        Scans the local subnet for Android devices:
        1. Queries `adb mdns services` for Android 11+ Wireless Debugging devices.
        2. Probes the local subnet on standard port 5555.
        Attempts `adb connect` to each responsive host and returns connected targets.
        """
        import concurrent.futures

        connected = []
        unpaired_mdns = []

        # 1. First query mDNS discovery (Android 11+ Wireless Debugging)
        mdns_targets = self.discover_mdns_services(timeout=2)
        for target in mdns_targets:
            try:
                self.connect_tcp(target, timeout=4)
                if target not in connected:
                    connected.append(target)
            except Exception as e:
                logger.warning(f"Found mDNS target {target} but ADB connect failed: {e}")
                if target not in unpaired_mdns:
                    unpaired_mdns.append(target)

        self.last_unpaired_mdns_targets = unpaired_mdns

        # 2. Determine local host IP and probe subnet for port 5555
        local_ip = None
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
            s.close()
        except Exception:
            pass

        if not local_ip:
            try:
                for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
                    if not ip.startswith("127.") and not ip.startswith("169.254."):
                        local_ip = ip
                        break
            except Exception:
                pass

        if not local_ip or "." not in local_ip:
            return connected

        prefix = local_ip.rsplit(".", 1)[0] + "."
        my_last_octet = int(local_ip.rsplit(".", 1)[1])

        targets = [f"{prefix}{i}" for i in range(1, 255) if i != my_last_octet]

        def _probe_port(ip: str) -> Optional[str]:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(timeout)
                res = sock.connect_ex((ip, 5555))
                sock.close()
                if res == 0:
                    return f"{ip}:5555"
            except Exception:
                pass
            return None

        found_targets = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=50) as executor:
            for target in executor.map(_probe_port, targets):
                if target and target not in connected:
                    found_targets.append(target)

        for target in found_targets:
            try:
                self.connect_tcp(target, timeout=4)
                if target not in connected:
                    connected.append(target)
            except Exception as e:
                logger.warning(f"Found {target} on LAN but ADB connect failed: {e}")

        return connected

    # --- Utility ---

    def get_sdk_version(self, serial: str) -> int:
        """Gets the Android SDK/API level of the device."""
        try:
            result = self._run_adb([
                "-s", serial, "shell",
                "getprop", "ro.build.version.sdk"
            ], timeout=5)
            return int(result.stdout.strip())
        except (AdbError, ValueError):
            return 0

    def install_apk(self, serial: str, apk_path: str):
        """Installs an APK on the device."""
        self._run_adb(["-s", serial, "install", "-r", apk_path], timeout=120)

    def push_file(self, serial: str, local_path: str, remote_path: str):
        """Pushes a file to the device."""
        self._run_adb(["-s", serial, "push", local_path, remote_path])

    def shell(self, serial: str, command: str, timeout: int = 10) -> str:
        """Executes a shell command on the device via ADB and returns stdout."""
        res = self._run_adb(["-s", serial, "shell", command], timeout=timeout)
        return res.stdout or ""

    # --- ADB command runner ---

    def _run_adb(self, args: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
        """
        Runs an ADB command and returns the result.
        Raises AdbError on non-zero exit code.
        """
        cmd = [self.adb_path] + args
        logger.debug(f"Running: {' '.join(cmd)}")

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=(
                    subprocess.CREATE_NO_WINDOW
                    if platform.system() == "Windows" else 0
                ),
            )
        except subprocess.TimeoutExpired:
            raise AdbError(f"ADB command timed out ({timeout}s): {' '.join(args)}")
        except FileNotFoundError:
            raise AdbError(f"ADB binary not found at: {self.adb_path}")

        if result.returncode != 0:
            stderr = result.stderr.strip()
            raise AdbError(f"ADB error (exit {result.returncode}): {stderr}")

        return result

    def start_server(self, timeout: int = 20):
        """Starts the host ADB daemon, recovering from a wedged one.

        A wedged daemon either leaves a port-5037 listener that refuses the
        client handshake or blocks `start-server` until timeout. Both cases
        need the stale listener force-killed before a fresh daemon can bind.
        """
        if self._daemon_healthy(timeout=4):
            return

        if self._daemon_port_open():
            logger.warning("Host ADB daemon is not responding - restarting it...")
            self._force_kill_adb_server()
            self._wait_port_free(2.0)

        try:
            self._run_adb(["start-server"], timeout=timeout)
            return
        except AdbError as e:
            logger.warning(f"ADB daemon failed to start ({e}) - escalating recovery...")

        self._kill_all_adb_processes()
        self._wait_port_free(2.0)
        self._run_adb(["start-server"], timeout=timeout)

    @staticmethod
    def _daemon_port_open(timeout: float = 0.3) -> bool:
        """Returns True when something is listening on the local ADB port."""
        try:
            with socket.create_connection(("127.0.0.1", 5037), timeout=timeout):
                return True
        except OSError:
            return False

    @staticmethod
    def _wait_port_free(timeout: float = 3.0) -> bool:
        """Waits for the old daemon to release port 5037 before starting one."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not AdbManager._daemon_port_open():
                return True
            time.sleep(0.15)
        return not AdbManager._daemon_port_open()

    def _daemon_healthy(self, timeout: int = 4) -> bool:
        """Checks that a running daemon answers the client handshake."""
        # Probing first avoids spawning a client (which auto-starts a daemon
        # and can hang for the full timeout) when nothing is listening.
        if not self._daemon_port_open():
            return False
        try:
            result = subprocess.run(
                [self.adb_path, "devices"],
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=(
                    subprocess.CREATE_NO_WINDOW
                    if platform.system() == "Windows" else 0
                ),
            )
        except subprocess.TimeoutExpired:
            return False
        except OSError:
            # Missing/broken binary: let the real start attempt report it.
            return True

        return result.returncode == 0 and "List of devices attached" in result.stdout

    def _kill_all_adb_processes(self):
        """Terminates every local adb process (last-resort daemon recovery)."""
        if platform.system() != "Windows":
            return
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "adb.exe"],
                capture_output=True, timeout=8,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            time.sleep(0.8)
        except (subprocess.TimeoutExpired, OSError):
            pass

    def kill_adb_server(self, force: bool = False):
        """Kills the ADB server daemon.

        If the daemon is wedged it ignores `kill-server`; `force` then
        terminates the local process listening on port 5037 as a last resort.
        """
        try:
            self._run_adb(["kill-server"], timeout=5)
            return
        except AdbError:
            pass

        if force and platform.system() == "Windows":
            self._force_kill_adb_server()

    def _force_kill_adb_server(self):
        """Terminates the Windows adb daemon listening on port 5037."""
        try:
            result = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True, text=True, timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except (subprocess.TimeoutExpired, OSError):
            return

        for line in result.stdout.splitlines():
            parts = line.split()
            if (len(parts) >= 5 and parts[0].upper() == "TCP"
                    and parts[1].endswith(":5037")
                    and parts[3].upper() == "LISTENING"):
                pid = parts[4]
                if not pid.isdigit() or int(pid) == os.getpid():
                    break
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/PID", pid],
                        capture_output=True, timeout=5,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    logger.info(f"Force-killed wedged ADB daemon (PID {pid}).")
                    time.sleep(0.3)
                except (subprocess.TimeoutExpired, OSError):
                    pass
                break
