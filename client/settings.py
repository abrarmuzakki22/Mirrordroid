# client/settings.py
# Persistent user configuration and preferences manager for MirrorDroid using QSettings.

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

try:
    from PySide6.QtCore import QByteArray, QSettings
    PYSIDE_AVAILABLE = True
except ImportError:
    PYSIDE_AVAILABLE = False

logger = logging.getLogger("mirrordroid.settings")


DEFAULT_KEYMAPS: Dict[str, Dict[str, Any]] = {
    "roblox": {
        "name": "Roblox",
        "wasd": {"x": 0.18, "y": 0.72, "radius": 0.11},
        "buttons": [
            {"id": "btn_space", "key": "Space", "name": "Space", "x": 0.88, "y": 0.82, "radius": 26},
            {"id": "btn_shift", "key": "Shift", "name": "Shift", "x": 0.82, "y": 0.88, "radius": 22},
            {"id": "btn_e",     "key": "E",     "name": "E",     "x": 0.85, "y": 0.65, "radius": 22},
            {"id": "btn_q",     "key": "Q",     "name": "Q",     "x": 0.76, "y": 0.73, "radius": 22},
            {"id": "btn_f",     "key": "F",     "name": "F",     "x": 0.73, "y": 0.58, "radius": 20},
            {"id": "btn_1",     "key": "1",     "name": "1",     "x": 0.35, "y": 0.88, "radius": 20},
            {"id": "btn_2",     "key": "2",     "name": "2",     "x": 0.42, "y": 0.88, "radius": 20},
            {"id": "btn_3",     "key": "3",     "name": "3",     "x": 0.49, "y": 0.88, "radius": 20},
        ]
    },
    "rpg": {
        "name": "Action RPG (Honkai / Genshin)",
        "wasd": {"x": 0.18, "y": 0.72, "radius": 0.11},
        "buttons": [
            {"id": "btn_space", "key": "Space", "name": "Space", "x": 0.88, "y": 0.80, "radius": 26},
            {"id": "btn_shift", "key": "Shift", "name": "Shift", "x": 0.82, "y": 0.88, "radius": 22},
            {"id": "btn_q",     "key": "Q",     "name": "Q",     "x": 0.77, "y": 0.73, "radius": 22},
            {"id": "btn_e",     "key": "E",     "name": "E",     "x": 0.85, "y": 0.63, "radius": 22},
            {"id": "btn_f",     "key": "F",     "name": "F",     "x": 0.73, "y": 0.58, "radius": 20},
            {"id": "btn_1",     "key": "1",     "name": "1",     "x": 0.35, "y": 0.88, "radius": 20},
            {"id": "btn_2",     "key": "2",     "name": "2",     "x": 0.42, "y": 0.88, "radius": 20},
            {"id": "btn_3",     "key": "3",     "name": "3",     "x": 0.49, "y": 0.88, "radius": 20},
        ]
    },
    "fps": {
        "name": "Battle Royale / FPS (PUBG Mobile)",
        "wasd": {"x": 0.16, "y": 0.74, "radius": 0.11},
        "buttons": [
            {"id": "btn_space", "key": "Space", "name": "Space", "x": 0.89, "y": 0.78, "radius": 26},
            {"id": "btn_shift", "key": "Shift", "name": "Shift", "x": 0.16, "y": 0.52, "radius": 22},
            {"id": "btn_c",     "key": "C",     "name": "C",     "x": 0.88, "y": 0.62, "radius": 20},
            {"id": "btn_z",     "key": "Z",     "name": "Z",     "x": 0.88, "y": 0.48, "radius": 20},
            {"id": "btn_r",     "key": "R",     "name": "R",     "x": 0.84, "y": 0.66, "radius": 20},
        ]
    },
    "moba": {
        "name": "MOBA (Mobile Legends / Wild Rift)",
        "wasd": {"x": 0.16, "y": 0.72, "radius": 0.12},
        "buttons": [
            {"id": "btn_space", "key": "Space", "name": "Space", "x": 0.88, "y": 0.82, "radius": 28},
            {"id": "btn_q",     "key": "Q",     "name": "Q",     "x": 0.72, "y": 0.80, "radius": 22},
            {"id": "btn_w",     "key": "W",     "name": "W",     "x": 0.78, "y": 0.68, "radius": 22},
            {"id": "btn_e",     "key": "E",     "name": "E",     "x": 0.86, "y": 0.62, "radius": 22},
        ]
    },
    "custom": {
        "name": "Custom Keymap",
        "wasd": {"x": 0.18, "y": 0.72, "radius": 0.11},
        "buttons": [
            {"id": "btn_space", "key": "Space", "name": "Space", "x": 0.88, "y": 0.80, "radius": 24},
            {"id": "btn_shift", "key": "Shift", "name": "Shift", "x": 0.82, "y": 0.88, "radius": 20},
        ]
    }
}


@dataclass
class AppSettings:
    """Dataclass holding all configurable user settings."""
    # Video settings
    bit_rate: int = 8_000_000          # 8 Mbps default (smoother, higher quality for 60fps)
    max_fps: int = 60                  # 60 FPS default (low latency gaming & UI)
    max_size: int = 0                  # Native resolution
    stay_awake: bool = False           # Keep device awake while connected
    turn_screen_off: bool = False      # Turn device screen off while mirroring
    game_mode: bool = False            # WASD virtual game controller
    joystick_x: float = 0.18           # Normalized X position of virtual joystick
    joystick_y: float = 0.72           # Normalized Y position of virtual joystick
    joystick_radius: float = 0.11      # Normalized radius based on video height
    joystick_opacity: float = 0.65     # HUD opacity (0.1 to 1.0, default 65%)
    joystick_profile: str = "roblox"   # "roblox", "rpg", "fps", "moba", "custom"
    extra_keys_enabled: bool = True    # Action keys HUD and mapping (Space, Shift, Q, E, etc.)
    button_radius_scale: float = 1.0   # Scale multiplier for action button radius
    custom_keymaps_json: str = ""      # JSON string mapping profile names to user button layouts

    # Audio settings
    audio_enabled: bool = True         # Stream audio (enabled by default)
    audio_source: int = 0              # 0 = Internal Audio Saja (Tanpa Mic), 1 = Microphone HP
    audio_dup: bool = False            # False = Hanya di Laptop (HP Mute), True = Duplikasi ke Speaker HP (Android 13+)
    audio_codec: int = 1               # 1 = Opus, 2 = PCM
    audio_bit_rate: int = 128_000      # 128 kbps
    audio_volume: float = 1.0          # 0.0 to 1.0
    audio_muted: bool = False          # Mute audio

    # Connection & state
    last_serial: str = ""              # Last connected device serial
    last_wifi_ip: str = ""             # Last connected Wi-Fi IP:port
    known_wifi_ips: list[str] = field(default_factory=list)  # All known Wi-Fi endpoints
    window_geometry: Optional[bytes] = None  # Saved window geometry
    always_on_top: bool = False        # Keep window above other applications

    # Remote Access (PC -> Phone) persistent per-computer setup & trusted devices
    remote_device_id: str = ""
    remote_access_mode: str = "lan"    # "lan" | "quick_global" | "permanent_url" | "cloudflare_token"
    remote_static_url: str = ""
    remote_tunnel_token: str = ""
    remote_pair_key: str = ""
    trusted_remote_devices_json: str = ""
    remote_auto_online: bool = True
    remote_auto_global: bool = True
    remote_autostart_windows: bool = True
    auto_approve_same_google: bool = True
    remote_firebase_url: str = ""


class SettingsManager:
    """Manages reading and writing application settings via QSettings with file-backed keymap persistence."""

    ORGANIZATION = "MirrorDroid"
    APPLICATION = "MirrorDroid"

    @staticmethod
    def get_keymaps_file_path() -> str:
        """Returns the persistent JSON file path for custom keymaps."""
        base_dir = os.path.join(os.getenv("APPDATA") or os.path.expanduser("~"), "MirrorDroid")
        try:
            os.makedirs(base_dir, exist_ok=True)
        except Exception:
            pass
        return os.path.join(base_dir, "custom_keymaps.json")

    @staticmethod
    def get_remote_config_file_path() -> str:
        """Returns persistent JSON path for permanent remote URL & trusted mobile devices."""
        base_dir = os.path.join(os.getenv("APPDATA") or os.path.expanduser("~"), "MirrorDroid")
        try:
            os.makedirs(base_dir, exist_ok=True)
        except Exception:
            pass
        return os.path.join(base_dir, "remote_access_config.json")

    def __init__(self, load_existing: bool = True):
        self._settings = AppSettings()
        if PYSIDE_AVAILABLE:
            self._qsettings = QSettings(self.ORGANIZATION, self.APPLICATION)
            if load_existing:
                self.load()
        else:
            self._qsettings = None
            if load_existing:
                self._load_remote_config_disk()

    @property
    def current(self) -> AppSettings:
        return self._settings

    def load(self) -> AppSettings:
        """Loads settings from QSettings into self._settings."""
        if not self._qsettings:
            return self._settings

        try:
            bit_rate = int(self._qsettings.value("video/bit_rate", 8_000_000))
            if bit_rate <= 4_000_000:
                bit_rate = 8_000_000
            self._settings.bit_rate = bit_rate

            fps = int(self._qsettings.value("video/max_fps", 60))
            if fps <= 30:
                fps = 60
            self._settings.max_fps = fps
            self._settings.max_size = int(self._qsettings.value("video/max_size", 0))
            self._settings.stay_awake = self._to_bool(self._qsettings.value("video/stay_awake", False))
            self._settings.turn_screen_off = self._to_bool(self._qsettings.value("video/turn_screen_off", False))
            self._settings.game_mode = self._to_bool(self._qsettings.value("game/game_mode", False))
            self._settings.joystick_x = float(self._qsettings.value("game/joystick_x", 0.18))
            self._settings.joystick_y = float(self._qsettings.value("game/joystick_y", 0.72))
            self._settings.joystick_radius = float(self._qsettings.value("game/joystick_radius", 0.11))
            self._settings.joystick_opacity = float(self._qsettings.value("game/joystick_opacity", 0.65))
            self._settings.joystick_profile = str(self._qsettings.value("game/joystick_profile", "roblox"))
            self._settings.extra_keys_enabled = self._to_bool(self._qsettings.value("game/extra_keys_enabled", True))
            self._settings.button_radius_scale = float(self._qsettings.value("game/button_radius_scale", 1.0))
            
            raw_keymaps = str(self._qsettings.value("game/custom_keymaps_json", ""))
            if not raw_keymaps or raw_keymaps == "{}":
                # Fallback to persistent disk file
                file_path = self.get_keymaps_file_path()
                if os.path.exists(file_path):
                    try:
                        with open(file_path, "r", encoding="utf-8") as f:
                            disk_content = f.read().strip()
                            if disk_content:
                                raw_keymaps = disk_content
                    except Exception as fe:
                        logger.warning(f"Error reading keymaps fallback from disk: {fe}")
            self._settings.custom_keymaps_json = raw_keymaps

            self._settings.audio_enabled = self._to_bool(self._qsettings.value("audio/audio_enabled", True))
            self._settings.audio_source = 0
            self._qsettings.setValue("audio/audio_source", 0)
            self._settings.audio_dup = self._to_bool(self._qsettings.value("audio/audio_dup", False))
            self._settings.audio_codec = int(self._qsettings.value("audio/audio_codec", 1))
            self._settings.audio_bit_rate = int(self._qsettings.value("audio/audio_bit_rate", 128_000))
            self._settings.audio_volume = float(self._qsettings.value("audio/audio_volume", 1.0))
            self._settings.audio_muted = self._to_bool(self._qsettings.value("audio/audio_muted", False))

            self._settings.last_serial = str(self._qsettings.value("device/last_serial", ""))
            self._settings.last_wifi_ip = str(self._qsettings.value("device/last_wifi_ip", ""))
            raw_ips = str(self._qsettings.value("device/known_wifi_ips", ""))
            loaded_ips = [ip.strip() for ip in raw_ips.split(",") if ip.strip()]
            if self._settings.last_wifi_ip and self._settings.last_wifi_ip not in loaded_ips:
                loaded_ips.append(self._settings.last_wifi_ip)
            self._settings.known_wifi_ips = loaded_ips

            geom = self._qsettings.value("window/geometry", None)
            if geom is not None and isinstance(geom, (bytes, QByteArray)):
                self._settings.window_geometry = bytes(geom)

            self._settings.always_on_top = self._to_bool(
                self._qsettings.value("window/always_on_top", False)
            )

            self._settings.remote_device_id = str(self._qsettings.value("remote/device_id", ""))
            self._settings.remote_access_mode = str(self._qsettings.value("remote/access_mode", "lan"))
            self._settings.remote_static_url = str(self._qsettings.value("remote/static_url", ""))
            self._settings.remote_tunnel_token = str(self._qsettings.value("remote/tunnel_token", ""))
            self._settings.remote_pair_key = str(self._qsettings.value("remote/pair_key", ""))
            self._settings.trusted_remote_devices_json = str(self._qsettings.value("remote/trusted_devices_json", ""))
            self._settings.remote_auto_online = self._to_bool(self._qsettings.value("remote/auto_online", True))
            if not self._to_bool(self._qsettings.value("remote/global_default_migrated_v2", False)):
                self._settings.remote_auto_global = True
                self._qsettings.setValue("remote/auto_global", True)
                self._qsettings.setValue("remote/global_default_migrated_v2", True)
            else:
                self._settings.remote_auto_global = self._to_bool(self._qsettings.value("remote/auto_global", True))
            self._settings.remote_autostart_windows = self._to_bool(self._qsettings.value("remote/autostart_windows", True))
            self._settings.auto_approve_same_google = self._to_bool(self._qsettings.value("remote/auto_approve_same_google", True))
            if not self._settings.remote_pair_key or not self._settings.trusted_remote_devices_json:
                self._load_remote_config_disk()

        except Exception as e:
            logger.warning(f"Error loading settings: {e}. Using defaults.")

        return self._settings

    def _load_remote_config_disk(self):
        """Loads remote permanent setup and trusted devices from JSON disk fallback."""
        try:
            cfg_path = self.get_remote_config_file_path()
            if os.path.exists(cfg_path):
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    self._settings.remote_device_id = self._settings.remote_device_id or data.get("remote_device_id", "")
                    if not self._settings.remote_static_url and data.get("remote_static_url"):
                        self._settings.remote_static_url = data.get("remote_static_url", "")
                    if self._settings.remote_access_mode == "lan" and data.get("remote_access_mode"):
                        self._settings.remote_access_mode = data.get("remote_access_mode", "lan")
                    self._settings.remote_tunnel_token = self._settings.remote_tunnel_token or data.get("remote_tunnel_token", "")
                    self._settings.remote_pair_key = self._settings.remote_pair_key or data.get("remote_pair_key", "")
                    if not self._settings.trusted_remote_devices_json and "trusted_devices" in data:
                        self._settings.trusted_remote_devices_json = json.dumps(data.get("trusted_devices", {}))
                    if "remote_auto_online" in data:
                        self._settings.remote_auto_online = self._to_bool(data.get("remote_auto_online"))
                    if "remote_auto_global" in data and data.get("global_default_v2"):
                        self._settings.remote_auto_global = self._to_bool(data.get("remote_auto_global"))
                    elif not data.get("global_default_v2"):
                        self._settings.remote_auto_global = True
                    if "remote_autostart_windows" in data:
                        self._settings.remote_autostart_windows = self._to_bool(data.get("remote_autostart_windows"))
                    if "auto_approve_same_google" in data:
                        self._settings.auto_approve_same_google = self._to_bool(data.get("auto_approve_same_google"))
                    if "remote_firebase_url" in data:
                        self._settings.remote_firebase_url = data.get("remote_firebase_url", "")
        except Exception as e:
            logger.debug(f"Could not read remote_access_config.json: {e}")

    def _save_remote_config_disk(self):
        """Mirrors permanent remote setup and trusted devices to JSON file on disk."""
        try:
            trusted_dict = self.get_trusted_remote_devices()
            payload = {
                "remote_device_id": self._settings.remote_device_id,
                "remote_access_mode": self._settings.remote_access_mode,
                "remote_static_url": self._settings.remote_static_url,
                "remote_tunnel_token": self._settings.remote_tunnel_token,
                "remote_pair_key": self._settings.remote_pair_key,
                "trusted_devices": trusted_dict,
                "remote_auto_online": self._settings.remote_auto_online,
                "remote_auto_global": self._settings.remote_auto_global,
                "global_default_v2": True,
                "remote_autostart_windows": self._settings.remote_autostart_windows,
                "auto_approve_same_google": self._settings.auto_approve_same_google,
                "remote_firebase_url": self._settings.remote_firebase_url,
            }
            with open(self.get_remote_config_file_path(), "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
        except Exception as e:
            logger.warning(f"Error saving remote_access_config.json: {e}")

    def save(self, settings: Optional[AppSettings] = None):
        """Saves current settings to QSettings and syncs keymaps + remote config to disk."""
        if settings is not None:
            self._settings = settings

        self._save_remote_config_disk()
        if not self._qsettings:
            return

        try:
            self._qsettings.setValue("video/bit_rate", self._settings.bit_rate)
            self._qsettings.setValue("video/max_fps", self._settings.max_fps)
            self._qsettings.setValue("video/max_size", self._settings.max_size)
            self._qsettings.setValue("video/stay_awake", self._settings.stay_awake)
            self._qsettings.setValue("video/turn_screen_off", self._settings.turn_screen_off)
            self._qsettings.setValue("game/game_mode", self._settings.game_mode)
            self._qsettings.setValue("game/joystick_x", self._settings.joystick_x)
            self._qsettings.setValue("game/joystick_y", self._settings.joystick_y)
            self._qsettings.setValue("game/joystick_radius", self._settings.joystick_radius)
            self._qsettings.setValue("game/joystick_opacity", self._settings.joystick_opacity)
            self._qsettings.setValue("game/joystick_profile", self._settings.joystick_profile)
            self._qsettings.setValue("game/extra_keys_enabled", self._settings.extra_keys_enabled)
            self._qsettings.setValue("game/button_radius_scale", self._settings.button_radius_scale)
            self._qsettings.setValue("game/custom_keymaps_json", self._settings.custom_keymaps_json)

            self._qsettings.setValue("audio/audio_enabled", self._settings.audio_enabled)
            self._qsettings.setValue("audio/audio_source", self._settings.audio_source)
            self._qsettings.setValue("audio/audio_dup", self._settings.audio_dup)
            self._qsettings.setValue("audio/audio_codec", self._settings.audio_codec)
            self._qsettings.setValue("audio/audio_bit_rate", self._settings.audio_bit_rate)
            self._qsettings.setValue("audio/audio_volume", self._settings.audio_volume)
            self._qsettings.setValue("audio/audio_muted", self._settings.audio_muted)

            self._qsettings.setValue("device/last_serial", self._settings.last_serial)
            self._qsettings.setValue("device/last_wifi_ip", self._settings.last_wifi_ip)
            if self._settings.last_wifi_ip and self._settings.last_wifi_ip not in self._settings.known_wifi_ips:
                self._settings.known_wifi_ips.append(self._settings.last_wifi_ip)
            self._qsettings.setValue("device/known_wifi_ips", ",".join(self._settings.known_wifi_ips))

            if self._settings.window_geometry is not None:
                self._qsettings.setValue("window/geometry", QByteArray(self._settings.window_geometry))

            self._qsettings.setValue("window/always_on_top", self._settings.always_on_top)

            self._qsettings.setValue("remote/device_id", self._settings.remote_device_id)
            self._qsettings.setValue("remote/access_mode", self._settings.remote_access_mode)
            self._qsettings.setValue("remote/static_url", self._settings.remote_static_url)
            self._qsettings.setValue("remote/tunnel_token", self._settings.remote_tunnel_token)
            self._qsettings.setValue("remote/pair_key", self._settings.remote_pair_key)
            self._qsettings.setValue("remote/trusted_devices_json", self._settings.trusted_remote_devices_json)
            self._qsettings.setValue("remote/auto_online", self._settings.remote_auto_online)
            self._qsettings.setValue("remote/auto_global", self._settings.remote_auto_global)
            self._qsettings.setValue("remote/global_default_migrated_v2", True)
            self._qsettings.setValue("remote/autostart_windows", self._settings.remote_autostart_windows)
            self._qsettings.setValue("remote/auto_approve_same_google", self._settings.auto_approve_same_google)

            self._qsettings.sync()

            # Mirror keymaps to persistent JSON file on disk
            if self._settings.custom_keymaps_json:
                try:
                    file_path = self.get_keymaps_file_path()
                    with open(file_path, "w", encoding="utf-8") as f:
                        f.write(self._settings.custom_keymaps_json)
                except Exception as fe:
                    logger.warning(f"Error persisting keymaps to disk file: {fe}")

            logger.info("Application settings saved.")
        except Exception as e:
            logger.error(f"Error saving settings: {e}")

    def add_known_wifi_ip(self, ip: str):
        """Adds a verified Wi-Fi endpoint to persistent known list."""
        if ip and ":" in ip:
            if ip not in self._settings.known_wifi_ips:
                self._settings.known_wifi_ips.append(ip)
            self._settings.last_wifi_ip = ip
            self.save()

    def get_or_create_remote_identity(self) -> tuple[str, str]:
        """Returns persistent (remote_device_id, remote_pair_key) for this computer."""
        import secrets
        import socket
        changed = False
        if not self._settings.remote_device_id:
            clean_host = "".join(c if c.isalnum() or c == "-" else "-" for c in socket.gethostname().upper()).strip("-")
            self._settings.remote_device_id = f"LAPTOP-{clean_host or 'PC'}"
            changed = True
        if not self._settings.remote_pair_key or not self._settings.remote_pair_key.startswith("hostkey_"):
            self._settings.remote_pair_key = "hostkey_" + secrets.token_urlsafe(18)
            changed = True
        if changed:
            self.save()
        return self._settings.remote_device_id, self._settings.remote_pair_key

    def get_trusted_remote_devices(self) -> Dict[str, Dict[str, Any]]:
        """Returns mapping of mobileDeviceId -> { name, permission, trusted_at }."""
        raw = self._settings.trusted_remote_devices_json
        if not raw:
            return {}
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def trust_remote_device(self, mobile_device_id: str, mobile_name: str, permission: str = "control"):
        """Marks a mobile device ID as trusted so future connections auto-approve cleanly."""
        if not mobile_device_id:
            return
        import time
        trusted = self.get_trusted_remote_devices()
        trusted[mobile_device_id] = {
            "name": mobile_name or mobile_device_id,
            "permission": "control" if permission == "control" else "view",
            "trusted_at": int(time.time()),
        }
        self._settings.trusted_remote_devices_json = json.dumps(trusted)
        self.save()

    def revoke_trusted_remote_device(self, mobile_device_id: str):
        """Removes a previously trusted mobile device so it requires confirmation again."""
        trusted = self.get_trusted_remote_devices()
        if mobile_device_id in trusted:
            del trusted[mobile_device_id]
            self._settings.trusted_remote_devices_json = json.dumps(trusted)
            self.save()

    def get_keymap(self, profile_name: str) -> Dict[str, Any]:
        """Returns keymap dict for given profile, with fallback to disk and DEFAULT_KEYMAPS."""
        if self._settings.custom_keymaps_json:
            try:
                data = json.loads(self._settings.custom_keymaps_json)
                if profile_name in data:
                    return data[profile_name]
            except Exception:
                pass
        # Check disk file
        try:
            file_path = self.get_keymaps_file_path()
            if os.path.exists(file_path):
                with open(file_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if profile_name in data:
                        return data[profile_name]
        except Exception:
            pass

        return DEFAULT_KEYMAPS.get(profile_name, DEFAULT_KEYMAPS.get("custom", {}))

    def save_keymap(self, profile_name: str, keymap: Dict[str, Any]):
        """Saves keymap dict for given profile and writes to QSettings and disk."""
        try:
            data = {}
            if self._settings.custom_keymaps_json:
                try:
                    data = json.loads(self._settings.custom_keymaps_json)
                except Exception:
                    data = {}
            if not data:
                # Check disk file
                try:
                    file_path = self.get_keymaps_file_path()
                    if os.path.exists(file_path):
                        with open(file_path, "r", encoding="utf-8") as f:
                            data = json.load(f)
                except Exception:
                    data = {}

            data[profile_name] = keymap
            self._settings.custom_keymaps_json = json.dumps(data)
            self._settings.joystick_profile = profile_name
            if "wasd" in keymap:
                w = keymap["wasd"]
                self._settings.joystick_x = float(w.get("x", self._settings.joystick_x))
                self._settings.joystick_y = float(w.get("y", self._settings.joystick_y))
                self._settings.joystick_radius = float(w.get("radius", self._settings.joystick_radius))
            self.save()
        except Exception as e:
            logger.error(f"Failed to save custom keymap for {profile_name}: {e}")

    def reset_to_defaults(self):
        """Resets all settings to default values and clears QSettings."""
        if self._qsettings:
            self._qsettings.clear()
            self._qsettings.sync()
        self._settings = AppSettings()

    @staticmethod
    def _to_bool(val: Any) -> bool:
        if isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            return bool(val)
        if isinstance(val, str):
            return val.lower() in ("true", "1", "yes", "y", "on")
        return False
