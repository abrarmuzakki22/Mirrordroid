# tests/test_usb_repair.py
# Verifies Windows USB interface discovery and the elevated PnP restart path
# used by the "Repair USB" action.

import types

import pytest

import client.usb_repair as usb_repair


def _completed(returncode=0, stdout="", stderr=""):
    return types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_find_interfaces_parses_and_validates_ids(monkeypatch):
    monkeypatch.setattr(usb_repair.platform, "system", lambda: "Windows")
    stdout = (
        "USB\\VID_0E8D&PID_201C\\066943315N101352\r\n"
        "warning: something noisy\r\n"
        "USB\\VID_18D1&PID_4EE7\\ABC123\r\n"
        "USB\\VID_0E8D&PID_201C\\066943315N101352\r\n"
    )
    monkeypatch.setattr(usb_repair.subprocess, "run",
                        lambda *a, **k: _completed(stdout=stdout))

    assert usb_repair.find_adb_usb_interfaces() == [
        r"USB\VID_0E8D&PID_201C\066943315N101352",
        r"USB\VID_18D1&PID_4EE7\ABC123",
    ]


def test_find_interfaces_returns_empty_off_windows(monkeypatch):
    monkeypatch.setattr(usb_repair.platform, "system", lambda: "Linux")
    assert usb_repair.find_adb_usb_interfaces() == []


def test_restart_interface_rejects_invalid_instance_id():
    with pytest.raises(ValueError):
        usb_repair.restart_adb_usb_interface("USB\\VID_X'; Remove-Item C:\\ -Recurse")


def test_restart_interface_uses_elevated_pnputil(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return _completed()

    monkeypatch.setattr(usb_repair.subprocess, "run", fake_run)

    ok, message = usb_repair.restart_adb_usb_interface(
        r"USB\VID_0E8D&PID_201C\066943315N101352"
    )

    assert ok is True
    assert "restarted" in message.lower()
    script = calls[0][-1]
    assert "RunAs" in script
    assert "pnputil.exe" in script
    assert "/restart-device" in script
    assert r"USB\VID_0E8D&PID_201C\066943315N101352" in script


def test_restart_interface_reports_denied_elevation(monkeypatch):
    monkeypatch.setattr(
        usb_repair.subprocess, "run",
        lambda *a, **k: _completed(
            returncode=1,
            stderr="This operation was canceled by the user.",
        ),
    )

    ok, message = usb_repair.restart_adb_usb_interface(
        r"USB\VID_0E8D&PID_201C\066943315N101352"
    )

    assert ok is False
    assert "re-plug" in message.lower()


def test_repair_prefers_matching_serial(monkeypatch):
    monkeypatch.setattr(usb_repair.platform, "system", lambda: "Windows")
    monkeypatch.setattr(
        usb_repair, "find_adb_usb_interfaces",
        lambda timeout=30.0: [
            r"USB\VID_18D1&PID_4EE7\OTHER",
            r"USB\VID_0E8D&PID_201C\066943315N101352",
        ],
    )
    restarted = []
    monkeypatch.setattr(
        usb_repair, "restart_adb_usb_interface",
        lambda instance_id, timeout=90.0: restarted.append(instance_id)
        or (True, "USB interface restarted"),
    )

    ok, _ = usb_repair.repair_adb_usb("066943315N101352")

    assert ok is True
    assert restarted == [r"USB\VID_0E8D&PID_201C\066943315N101352"]


def test_repair_without_interface_tells_user_to_replug(monkeypatch):
    monkeypatch.setattr(usb_repair.platform, "system", lambda: "Windows")
    monkeypatch.setattr(usb_repair, "find_adb_usb_interfaces",
                        lambda timeout=30.0: [])

    ok, message = usb_repair.repair_adb_usb("066943315N101352")

    assert ok is False
    assert "re-plug" in message.lower()
