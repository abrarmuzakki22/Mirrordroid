# client/usb_repair.py
# Windows-only recovery for a wedged ADB USB interface.
#
# When the phone stays visible in Device Manager with ProblemCode 0 but
# `adb devices` is empty, the WinUSB function has stalled at the driver level:
# killing every adb process cannot free it, because no handle is held any
# more. Restarting the PnP device node re-enumerates the interface, which is
# what a physical replug does. Windows requires elevation for that, so the app
# only runs it after an explicit user request (one UAC prompt).

import logging
import platform
import re
import subprocess
from typing import Optional

logger = logging.getLogger("mirrordroid.usb")

_ADB_COMPATIBLE_ID = r"USB\Class_FF&SubClass_42&Prot_01"
_INSTANCE_ID_RE = re.compile(r"^USB\\[A-Za-z0-9_.&\\-]+$")
_CREATE_NO_WINDOW = 0x08000000

_ENUMERATE_SCRIPT = (
    "Get-PnpDevice -PresentOnly | "
    "Where-Object { $_.InstanceId -like 'USB\\*' } | "
    "ForEach-Object { "
    "$p = Get-PnpDeviceProperty -InstanceId $_.InstanceId "
    "-KeyName 'DEVPKEY_Device_CompatibleIds' -ErrorAction SilentlyContinue; "
    "if ($p.Data -contains 'USB\\Class_FF&SubClass_42&Prot_01') "
    "{ $_.InstanceId } }"
)


def find_adb_usb_interfaces(timeout: float = 30.0) -> list[str]:
    """Returns PnP instance IDs of present ADB-class USB interfaces."""
    if platform.system() != "Windows":
        return []
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive",
             "-Command", _ENUMERATE_SCRIPT],
            capture_output=True, text=True, timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        logger.warning(f"USB interface enumeration failed: {e}")
        return []

    interfaces = []
    for line in result.stdout.splitlines():
        candidate = line.strip()
        if _INSTANCE_ID_RE.match(candidate) and candidate not in interfaces:
            interfaces.append(candidate)
    return interfaces


def restart_adb_usb_interface(instance_id: str, timeout: float = 90.0) -> tuple[bool, str]:
    """Restarts one PnP device node, asking Windows for elevation."""
    if not _INSTANCE_ID_RE.match(instance_id):
        raise ValueError(f"Invalid PnP instance ID: {instance_id!r}")

    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$p = Start-Process -FilePath 'pnputil.exe' -Verb RunAs "
        "-WindowStyle Hidden -PassThru "
        f"-ArgumentList '/restart-device','{instance_id}'; "
        "$p.WaitForExit(); exit $p.ExitCode"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive",
             "-Command", script],
            capture_output=True, text=True, timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        logger.warning("USB interface restart timed out.")
        return False, "USB repair timed out — re-plug the USB cable"

    if result.returncode not in (0, 3010):
        details = (result.stderr or result.stdout).strip()
        logger.warning(
            f"pnputil restart-device failed (exit {result.returncode}): {details}"
        )
        return False, "USB repair needs administrator approval — re-plug the cable"

    logger.warning(f"Restarted ADB USB interface: {instance_id}")
    return True, "USB interface restarted — waiting for the phone…"


def repair_adb_usb(serial: Optional[str] = None) -> tuple[bool, str]:
    """Restarts the ADB USB interface(s), preferring the one for `serial`."""
    if platform.system() != "Windows":
        return False, "Automatic USB repair is only available on Windows"

    interfaces = find_adb_usb_interfaces()
    if not interfaces:
        return False, "No ADB USB interface found — re-plug the USB cable"

    if serial:
        matching = [i for i in interfaces if serial.lower() in i.lower()]
        if matching:
            interfaces = matching

    for instance_id in interfaces:
        ok, message = restart_adb_usb_interface(instance_id)
        if not ok:
            return False, message
    return True, "USB interface restarted — waiting for the phone…"
