# client/windows_startup.py
# Manages Windows HKCU Run startup registration for MirrorDroid background agent.

import logging
import os
import sys
from typing import Tuple

logger = logging.getLogger("MirrorDroid.Startup")

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "MirrorDroidRemoteAgent"


def build_autostart_command() -> str:
    """Returns the command line registered in HKCU Run for background tray operation."""
    if getattr(sys, "frozen", False):
        exe_path = os.path.abspath(sys.executable)
        return f'"{exe_path}" --background'

    py_dir = os.path.dirname(os.path.abspath(sys.executable))
    pythonw = os.path.join(py_dir, "pythonw.exe")
    runner = pythonw if os.path.isfile(pythonw) else os.path.abspath(sys.executable)
    root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    entry = os.path.join(root_dir, "mirrordroid_view.py")
    return f'"{runner}" "{entry}" --background'


def is_windows_autostart_enabled() -> bool:
    """Returns True if MirrorDroidRemoteAgent exists in HKCU Run."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return bool(val)
    except FileNotFoundError:
        return False
    except Exception as e:
        logger.debug(f"Registry read failed: {e}")
        return False


def set_windows_autostart(enabled: bool) -> Tuple[bool, str]:
    """Enables or disables silent Windows logon auto-start in HKCU Run."""
    if sys.platform != "win32":
        return False, "Auto-start registry is only supported on Windows."
    try:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                cmd = build_autostart_command()
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                logger.info(f"Enabled Windows startup agent: {cmd}")
                return True, cmd
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                    logger.info("Disabled Windows startup agent.")
                except FileNotFoundError:
                    pass
                return True, "disabled"
    except Exception as e:
        logger.warning(f"Failed to update Windows startup registration: {e}")
        return False, str(e)

