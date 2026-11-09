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

    def __init__(self):
        self._settings = AppSettings()
        if PYSIDE_AVAILABLE:
            self._qsettings = QSettings(self.ORGANIZATION, self.APPLICATION)
            self.load()
        else:
            self._qsettings = None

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
            self._settings.audio_source = int(self._qsettings.value("audio/audio_source", 0))
            self._settings.audio_dup = self._to_bool(self._qsettings.value("audio/audio_dup", False))
            self._settings.audio_codec = int(self._qsettings.value("audio/audio_codec", 1))
            self._settings.audio_bit_rate = int(self._qsettings.value("audio/audio_bit_rate", 128_000))
            self._settings.audio_volume = float(self._qsettings.value("audio/audio_volume", 1.0))
            self._settings.audio_muted = self._to_bool(self._qsettings.value("audio/audio_muted", False))

            self._settings.last_serial = str(self._qsettings.value("device/last_serial", ""))
            self._settings.last_wifi_ip = str(self._qsettings.value("device/last_wifi_ip", ""))
            raw_ips = str(self._qsettings.value("device/known_wifi_ips", ""))
            loaded_ips = [ip.strip() for ip in raw_ips.split(",") if ip.strip()]
            for default_candidate in ["192.168.1.6:43855", "192.168.1.10:38299"]:
                if default_candidate not in loaded_ips:
                    loaded_ips.append(default_candidate)
            if self._settings.last_wifi_ip and self._settings.last_wifi_ip not in loaded_ips:
                loaded_ips.append(self._settings.last_wifi_ip)
            self._settings.known_wifi_ips = loaded_ips

            geom = self._qsettings.value("window/geometry", None)
            if geom is not None and isinstance(geom, (bytes, QByteArray)):
                self._settings.window_geometry = bytes(geom)

            self._settings.always_on_top = self._to_bool(
                self._qsettings.value("window/always_on_top", False)
            )

        except Exception as e:
            logger.warning(f"Error loading settings: {e}. Using defaults.")

        return self._settings

    def save(self, settings: Optional[AppSettings] = None):
        """Saves current settings to QSettings and syncs keymaps to disk."""
        if not self._qsettings:
            return

        if settings is not None:
            self._settings = settings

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
