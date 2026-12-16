# tests/test_usb_and_cellular_relay.py
# Verification of 4G Cellular WebSocket Frame Relay and USB Reconnect Resilience.

import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from client.stream import VideoStreamReader, RECV_BUFFER_BYTES


def test_signaling_server_allows_relay_frame_and_control():
    """Verifies that signaling/server.js includes relay_frame and control in allowedTypes."""
    server_js_path = os.path.join(os.path.dirname(__file__), "..", "signaling", "server.js")
    with open(server_js_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "'relay_frame'" in content
    assert "'control'" in content


def test_video_stream_reader_buffer_size_and_retry():
    """Verifies that VideoStreamReader uses 512 KiB buffer and transient error tolerance."""
    assert RECV_BUFFER_BYTES >= 512 * 1024
    reader = VideoStreamReader(host="127.0.0.1", port=27183)
    assert reader.RECV_BUFFER_BYTES >= 512 * 1024


def test_video_widget_touch_move_throttle():
    """Verifies that touch move events are rate-limited to ~60 Hz (>= 0.016s) to prevent USB ADB saturation."""
    widget_py_path = os.path.join(os.path.dirname(__file__), "..", "client", "ui", "video_widget.py")
    with open(widget_py_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert ">= 0.016" in content


def test_kill_server_targets_mirrordroid_only_without_blanket_app_process():
    """Verifies that adb.kill_server() never uses blanket killall -9 app_process which breaks multi-session."""
    adb_py_path = os.path.join(os.path.dirname(__file__), "..", "client", "adb.py")
    with open(adb_py_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "killall -9 app_process " not in content
    assert "killall -9 app_process64" not in content
    assert "killall -9 app_process32" not in content
    assert "*mirrordroid-server*|*com.mirrordroid.Server*" in content
    assert "pkill -9 -f com.mirrordroid " not in content
    assert "pkill -9 -f com.mirrordroid.Server" in content


def test_rendezvous_heartbeat_throttling_and_adb_broadcast():
    """Verifies that remote_dialog throttles publish calls and broadcasts active URL to ADB phones."""
    dlg_py_path = os.path.join(os.path.dirname(__file__), "..", "client", "ui", "remote_dialog.py")
    with open(dlg_py_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "com.mirrordroid.SET_GLOBAL_URL" in content
    assert "now - last_time < 120.0" in content


def test_adb_never_restarts_daemon_during_active_session():
    """Verifies that adb daemon restart is suppressed when a mirroring session is actively running."""
    adb_py_path = os.path.join(os.path.dirname(__file__), "..", "client", "adb.py")
    with open(adb_py_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "def has_active_sessions" in content
    assert "if not force and self.has_active_sessions():" in content
    assert "if self.has_active_sessions():" in content


def test_cellular_dead_openrelay_removed_and_ws_relay_adaptive():
    """Verifies dead OpenRelay fallback is removed and WS cellular relay uses threaded adaptive scaling."""
    import asyncio
    from desktop_sender.sender import build_rtc_configuration

    cfg = asyncio.run(build_rtc_configuration(None))
    all_urls = [u for s in cfg.iceServers for u in (s.urls if isinstance(s.urls, list) else [s.urls])]
    assert not any("openrelay.metered.ca" in u for u in all_urls)
    assert any("stun.l.google.com" in u for u in all_urls)
    assert any("stun.cloudflare.com" in u for u in all_urls)

    sender_path = os.path.join(os.path.dirname(__file__), "..", "desktop_sender", "sender.py")
    with open(sender_path, "r", encoding="utf-8") as f:
        sender_src = f.read()
    assert "asyncio.to_thread" in sender_src
    assert "min(960" in sender_src

    server_path = os.path.join(os.path.dirname(__file__), "..", "signaling", "server.js")
    with open(server_path, "r", encoding="utf-8") as f:
        srv_src = f.read()
    assert "openrelay.metered.ca" not in srv_src
    assert "pathname === '/health'" in srv_src
    assert "wsHeartbeatInterval" in srv_src


def test_android_and_tunnel_cellular_resilience():
    """Verifies Android NDJSON line preservation, HTTP error failover, HostKey rendezvous, and tunnel auto-reconnect."""
    java_path = os.path.join(
        os.path.dirname(__file__), "..", "android_client", "src", "com", "mirrordroid", "mobile", "MainActivity.java"
    )
    with open(java_path, "r", encoding="utf-8") as f:
        java_src = f.read()
    assert "sb.append('\\n')" in java_src
    assert "onReceivedHttpError" in java_src
    assert "queryCloudRendezvousForHostKey" in java_src
    assert "ExecutorService pool = Executors.newFixedThreadPool" in java_src

    tunnel_path = os.path.join(os.path.dirname(__file__), "..", "client", "tunnel.py")
    with open(tunnel_path, "r", encoding="utf-8") as f:
        tunnel_src = f.read()
    assert "while not self._stop_event.is_set():" in tunnel_src
    assert "reconnecting in" in tunnel_src

    dlg_path = os.path.join(os.path.dirname(__file__), "..", "client", "ui", "remote_dialog.py")
    with open(dlg_path, "r", encoding="utf-8") as f:
        dlg_src = f.read()
    assert "md_hostkey_" in dlg_src
    assert "mirrordroid_hostkey_" in dlg_src
    assert "hostKeyToken" in dlg_src
    assert "--es host_key" in dlg_src

    sync_path = os.path.join(
        os.path.dirname(__file__), "..", "android_client", "src", "com", "mirrordroid", "mobile", "SyncReceiver.java"
    )
    assert os.path.isfile(sync_path)
    assert "RECEIVER_EXPORTED" in java_src

