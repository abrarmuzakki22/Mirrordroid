# tests/test_adb_recovery.py
# Verifies the host ADB daemon is restarted when a stale process wedges
# port 5037, instead of failing with "ADB command timed out (10s): start-server".

import os
import pytest
import subprocess
import sys
import types

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import client.adb as adb_module
from client.adb import AdbDevice, AdbError, AdbManager, DeviceState


def _completed():
    return types.SimpleNamespace(returncode=0, stdout="", stderr="")


def test_start_server_skips_healthy_daemon(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_daemon_healthy", lambda timeout=4: True)

    calls = []
    monkeypatch.setattr(adb, "_run_adb", lambda args, timeout=30: calls.append(args))

    adb.start_server()

    assert calls == []


def test_start_server_force_restarts_wedged_daemon(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_daemon_healthy", lambda timeout=4: False)
    monkeypatch.setattr(AdbManager, "_daemon_port_open", staticmethod(lambda timeout=0.3: True))
    monkeypatch.setattr(AdbManager, "_wait_port_free", staticmethod(lambda timeout=3.0: True))

    killed = []
    monkeypatch.setattr(adb, "_force_kill_adb_server", lambda: killed.append("kill"))

    calls = []

    def fake_run(args, timeout=30):
        calls.append(args)
        return _completed()

    monkeypatch.setattr(adb, "_run_adb", fake_run)

    adb.start_server()

    assert killed == ["kill"]
    assert calls == [["start-server"]]


def test_start_server_escalates_when_recovery_daemon_also_fails(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_daemon_healthy", lambda timeout=4: False)
    monkeypatch.setattr(adb, "_force_kill_adb_server", lambda: None)

    escalated = []
    monkeypatch.setattr(adb, "_kill_all_adb_processes", lambda: escalated.append("all"))

    calls = []

    def fake_run(args, timeout=30):
        calls.append(args)
        if len(calls) == 1:
            raise AdbError("ADB command timed out (20s): start-server")
        return _completed()

    monkeypatch.setattr(adb, "_run_adb", fake_run)

    adb.start_server()

    assert escalated == ["all"]
    assert calls == [["start-server"], ["start-server"]]


def test_start_server_raises_when_daemon_cannot_be_recovered(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_daemon_healthy", lambda timeout=4: False)
    monkeypatch.setattr(adb, "_force_kill_adb_server", lambda: None)
    monkeypatch.setattr(adb, "_kill_all_adb_processes", lambda: None)

    def fake_run(args, timeout=30):
        raise AdbError("ADB error (exit 1): cannot connect to daemon")

    monkeypatch.setattr(adb, "_run_adb", fake_run)

    with pytest.raises(AdbError, match="cannot connect to daemon"):
        adb.start_server()


def test_daemon_healthy_rejects_half_dead_listener(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_daemon_port_open", lambda timeout=0.3: True)

    half_dead = types.SimpleNamespace(
        returncode=1,
        stdout="",
        stderr="could not read ok from ADB Server",
    )
    monkeypatch.setattr(
        adb_module.subprocess, "run",
        lambda *a, **k: half_dead,
    )
    assert adb._daemon_healthy() is False

    hung = types.SimpleNamespace()
    def timed_out(*a, **k):
        raise subprocess.TimeoutExpired(cmd="adb devices", timeout=4)
    monkeypatch.setattr(adb_module.subprocess, "run", timed_out)
    assert adb._daemon_healthy() is False


def _device(serial="abc", state=DeviceState.DEVICE):
    return AdbDevice(serial=serial, state=state)


def test_wait_for_device_returns_matching_device(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_scan_devices",
                        lambda timeout=5: [_device("other"), _device("abc")])
    monkeypatch.setattr(adb, "restart_server",
                        lambda **k: pytest.fail("wait_for_device must not restart the daemon"))

    assert adb.wait_for_device("abc", timeout=1.0, poll_interval=0.05).serial == "abc"


def test_wait_for_device_times_out_without_touching_daemon(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_scan_devices", lambda timeout=5: [])
    monkeypatch.setattr(adb, "restart_server",
                        lambda **k: pytest.fail("wait_for_device must not restart the daemon"))

    assert adb.wait_for_device("abc", timeout=0.1, poll_interval=0.01) is None


def test_list_devices_auto_recover_restarts_daemon_once(monkeypatch):
    adb = AdbManager(adb_path="adb")
    scans = iter([[], [_device("abc")]])
    monkeypatch.setattr(adb, "_scan_devices", lambda: next(scans))
    restarts = []
    monkeypatch.setattr(adb, "restart_server",
                        lambda min_interval=20.0: restarts.append(min_interval) or True)
    monkeypatch.setattr(adb_module.time, "sleep", lambda seconds: None)

    devices = adb.list_devices(auto_recover=True)

    assert [d.serial for d in devices] == ["abc"]
    assert restarts == [15.0]


def test_list_devices_passive_scan_does_not_restart_daemon(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_scan_devices", lambda: [])
    monkeypatch.setattr(adb, "restart_server",
                        lambda **k: pytest.fail("passive scan must not restart the daemon"))

    assert adb.list_devices() == []


def test_restart_server_is_rate_limited(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_daemon_healthy", lambda timeout=4: True)
    killed = []
    started = []
    monkeypatch.setattr(adb, "kill_adb_server",
                        lambda force=False: killed.append(force))
    monkeypatch.setattr(adb, "start_server", lambda **k: started.append(1))
    monkeypatch.setattr(adb_module.time, "sleep", lambda seconds: None)

    assert adb.restart_server(min_interval=60.0) is True
    assert adb.restart_server(min_interval=60.0) is False
    assert killed == [True]
    assert started == [1]


def test_restart_server_skips_kill_when_daemon_is_down(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_daemon_healthy", lambda timeout=4: False)
    killed = []
    started = []
    monkeypatch.setattr(adb, "kill_adb_server",
                        lambda force=False: killed.append(force))
    monkeypatch.setattr(adb, "start_server", lambda **k: started.append(1))

    assert adb.restart_server(min_interval=60.0) is True
    assert killed == []
    assert started == [1]


def test_daemon_healthy_skips_client_when_port_closed(monkeypatch):
    adb = AdbManager(adb_path="adb")
    monkeypatch.setattr(adb, "_daemon_port_open", lambda timeout=0.3: False)
    monkeypatch.setattr(
        adb_module.subprocess, "run",
        lambda *a, **k: pytest.fail("must not spawn adb when port 5037 is closed"),
    )

    assert adb._daemon_healthy() is False


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-v"]))
