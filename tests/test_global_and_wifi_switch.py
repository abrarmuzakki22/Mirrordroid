# tests/test_global_and_wifi_switch.py
# Verification tests for Wi-Fi IP auto-adaptation, UDP LAN discovery,
# QR generation, dynamic index.html, and global tunnel regex helpers.

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from client.tunnel import (
    get_lan_ips,
    get_primary_lan_ip,
    TRYCLOUDFLARE_RE,
    LOCALHOST_RUN_RE,
    TunnelManager,
)
from desktop_sender.sender import build_rtc_configuration

TEST_HTTP_PORT = 8093
TEST_UDP_PORT = 27199
TEST_BASE = f"http://127.0.0.1:{TEST_HTTP_PORT}"


@pytest.fixture(scope="module")
def signaling_env_server():
    server_js = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "signaling", "server.js"))
    env = os.environ.copy()
    env["PORT"] = str(TEST_HTTP_PORT)
    env["DISCOVERY_UDP_PORT"] = str(TEST_UDP_PORT)
    env["NODE_ENV"] = "development"

    proc = subprocess.Popen(
        ["node", server_js],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    for _ in range(25):
        time.sleep(0.2)
        try:
            with urllib.request.urlopen(f"{TEST_BASE}/v1/status", timeout=1) as resp:
                if resp.status == 200:
                    break
        except Exception:
            pass

    yield proc

    proc.terminate()
    proc.wait(timeout=5)


def test_dynamic_lan_ip_detection():
    ips = get_lan_ips()
    primary = get_primary_lan_ip()
    assert isinstance(ips, list)
    assert primary != ""
    if ips:
        assert primary == ips[0]
        assert not primary.startswith("169.254.")


def test_tunnel_url_patterns():
    cf_line = "2026-11-10T06:00:00Z INF |  https://gentle-breeze-1234.trycloudflare.com  |"
    lhr_line = "authenticated as anonymous, https://a1b2c3d4e5.lhr.life tunneled"
    assert TRYCLOUDFLARE_RE.search(cf_line).group(0) == "https://gentle-breeze-1234.trycloudflare.com"
    assert LOCALHOST_RUN_RE.search(lhr_line).group(0) == "https://a1b2c3d4e5.lhr.life"
    tm = TunnelManager()
    assert not tm.is_running()


def test_network_info_and_global_url_sync(signaling_env_server):
    with urllib.request.urlopen(f"{TEST_BASE}/v1/network-info", timeout=3) as resp:
        assert resp.status == 200
        info = json.loads(resp.read().decode())
        assert info["port"] == TEST_HTTP_PORT
        assert isinstance(info["localIps"], list)
        assert info["primaryIp"]

    # Reject invalid scheme
    bad_req = urllib.request.Request(
        f"{TEST_BASE}/v1/network-info/global-url",
        data=json.dumps({"globalUrl": "ftp://bad.example.com"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(bad_req, timeout=3)
    assert exc.value.code == 400

    # Accept valid global HTTPS URL from localhost
    ok_req = urllib.request.Request(
        f"{TEST_BASE}/v1/network-info/global-url",
        data=json.dumps({"globalUrl": "https://test-tunnel.trycloudflare.com/"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(ok_req, timeout=3) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["globalUrl"] == "https://test-tunnel.trycloudflare.com"

    with urllib.request.urlopen(f"{TEST_BASE}/v1/status", timeout=3) as resp:
        status_data = json.loads(resp.read().decode())
        assert status_data["globalUrl"] == "https://test-tunnel.trycloudflare.com"


def test_udp_lan_discovery_responder(signaling_env_server):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(2.5)
    try:
        sock.sendto(b"MIRRORDROID_DISCOVER", ("127.0.0.1", TEST_UDP_PORT))
        raw, _ = sock.recvfrom(4096)
        payload = json.loads(raw.decode("utf-8"))
        assert payload["service"] == "mirrordroid-signaling"
        assert payload["port"] == TEST_HTTP_PORT
        assert isinstance(payload["localIps"], list)
    finally:
        sock.close()


def test_web_client_has_no_stale_hardcoded_ip():
    html_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "signaling", "public", "index.html"))
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()
    assert "10.96.15.57" not in html
    assert "isQuickAutoLogin" in html
    assert "updateDynamicNetworkBanner" in html


def test_sender_default_stun_includes_cloudflare_and_google():
    cfg = asyncio.run(build_rtc_configuration(None))
    urls = cfg.iceServers[0].urls
    assert any("stun.l.google.com" in u for u in urls)
    assert any("stun.cloudflare.com" in u for u in urls)


def test_permanent_hostkey_route_and_auth(signaling_env_server):
    # Permanent /c/<deviceId> path should serve HTML client
    with urllib.request.urlopen(f"{TEST_BASE}/c/LAPTOP-PERM01", timeout=3) as resp:
        assert resp.status == 200
        body = resp.read().decode("utf-8")
        assert "video-stage" in body
        assert "updateVideoStageLayout" in body

    # HostKey authentication works and isolates two different hostkeys
    key_a = "hostkey_alpha_secret_1234567890"
    key_b = "hostkey_beta_secret_0987654321"
    auth_req = urllib.request.Request(
        f"{TEST_BASE}/v1/auth/session",
        data=json.dumps({"token": key_a}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(auth_req, timeout=3) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["status"] == "authenticated"
        assert data["user"]["sub"].startswith("key-")

    dev_id = f"perm-laptop-{int(time.time())}"
    urllib.request.urlopen(urllib.request.Request(
        f"{TEST_BASE}/v1/devices",
        data=json.dumps({"deviceId": dev_id, "deviceName": "Perm Laptop", "token": key_a}).encode(),
        headers={"Content-Type": "application/json"},
    ))

    # Different hostkey must get 403
    bad_pair = urllib.request.Request(
        f"{TEST_BASE}/v1/pair-requests",
        data=json.dumps({"targetDeviceId": dev_id, "mobileDeviceId": "ANDROID-999", "token": key_b}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(bad_pair, timeout=3)
    assert exc.value.code == 403


def test_pair_request_includes_mobile_device_id(signaling_env_server):
    tok = "hostkey_mobile_id_test_123456"
    dev_id = f"trust-laptop-{int(time.time())}"
    urllib.request.urlopen(urllib.request.Request(
        f"{TEST_BASE}/v1/devices",
        data=json.dumps({"deviceId": dev_id, "deviceName": "Trust Host", "token": tok}).encode(),
        headers={"Content-Type": "application/json"},
    ))
    urllib.request.urlopen(urllib.request.Request(
        f"{TEST_BASE}/v1/pair-requests",
        data=json.dumps({
            "targetDeviceId": dev_id,
            "mobileDeviceId": "ANDROID-TRUSTED01",
            "mobileName": "Phone Test",
            "token": tok,
        }).encode(),
        headers={"Content-Type": "application/json"},
    ))
    req = urllib.request.Request(
        f"{TEST_BASE}/v1/pair-requests/pending?deviceId={dev_id}",
        headers={"Authorization": f"Bearer {tok}"},
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        pending = json.loads(resp.read().decode())["requests"]
        assert any(r.get("mobileDeviceId") == "ANDROID-TRUSTED01" for r in pending)


def test_trusted_device_persistence_and_auto_approve(tmp_path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from client.settings import SettingsManager
    from client.ui.remote_dialog import RemotePcDialog

    cfg_file = tmp_path / "remote_access_config.json"
    monkeypatch.setattr(SettingsManager, "get_remote_config_file_path", staticmethod(lambda: str(cfg_file)))

    app = QApplication.instance() or QApplication([])
    dlg = RemotePcDialog()
    dlg.settings_manager._qsettings = None
    dlg.settings_manager.current.trusted_remote_devices_json = "{}"
    dlg.settings_manager.trust_remote_device("ANDROID-ABC123", "Pixel 9", "control")

    submitted = []
    prompted = []
    monkeypatch.setattr(dlg, "_submit_pair_decision", lambda rid, act, perm: submitted.append((rid, act, perm)))
    monkeypatch.setattr(dlg, "_prompt_pairing_request", lambda req_data: prompted.append(req_data))

    # Trusted device auto-approves without prompting
    dlg._handle_incoming_pair_request({
        "requestId": "req-1",
        "mobileDeviceId": "ANDROID-ABC123",
        "mobileName": "Pixel 9",
    })
    assert submitted == [("req-1", "approve", "control")]
    assert prompted == []

    # Revoked / untrusted device prompts once
    dlg.settings_manager.revoke_trusted_remote_device("ANDROID-ABC123")
    dlg._handle_incoming_pair_request({
        "requestId": "req-2",
        "mobileDeviceId": "ANDROID-ABC123",
        "mobileName": "Pixel 9",
    })
    assert len(prompted) == 1
    dlg.close()


def test_desktop_oauth_secret_resolution_and_favicon_ignored(monkeypatch):
    import http.server
    import threading
    from client.auth import OAuthCallbackHandler, _resolve_desktop_client_secret

    monkeypatch.setenv("GOOGLE_CLIENT_SECRET_DESKTOP", "test-secret-from-env-xyz")
    assert _resolve_desktop_client_secret("116836381370-5kfavh1tutd2vbqbsmoqfgsdtovpuuad.apps.googleusercontent.com") == "test-secret-from-env-xyz"

    OAuthCallbackHandler.auth_code = None
    OAuthCallbackHandler.error = None
    OAuthCallbackHandler.state = None

    httpd = http.server.HTTPServer(("127.0.0.1", 0), OAuthCallbackHandler)
    port = httpd.server_address[1]

    def serve_two():
        httpd.handle_request()
        httpd.handle_request()

    t = threading.Thread(target=serve_two, daemon=True)
    t.start()

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/favicon.ico", timeout=2) as fav_resp:
            assert fav_resp.status == 204
        assert OAuthCallbackHandler.error is None
        assert OAuthCallbackHandler.auth_code is None

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/?code=abc123&state=st999", timeout=2) as cb_resp:
            assert cb_resp.status == 200
        assert OAuthCallbackHandler.auth_code == "abc123"
        assert OAuthCallbackHandler.state == "st999"
        assert OAuthCallbackHandler.error is None
    finally:
        httpd.server_close()


def test_google_exchange_rejects_non_loopback_and_bridge_single_use(signaling_env_server):
    # 1. google-exchange must reject non-loopback redirectUri
    bad_req = urllib.request.Request(
        f"{TEST_BASE}/v1/auth/google-exchange",
        data=json.dumps({
            "code": "fake-code",
            "codeVerifier": "verifier",
            "redirectUri": "https://evil.example.com/cb",
        }).encode(),
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(bad_req, timeout=3)
    assert exc.value.code == 400

    # 2. google-bridge requires valid auth token
    unauth_bridge = urllib.request.Request(
        f"{TEST_BASE}/v1/auth/google-bridge",
        data=b"{}",
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as exc2:
        urllib.request.urlopen(unauth_bridge, timeout=3)
    assert exc2.value.code == 401

    # 3. authenticated user creates single-use 6-digit code & claims once
    auth_tok = "dev_bridge_owner"
    create_req = urllib.request.Request(
        f"{TEST_BASE}/v1/auth/google-bridge",
        data=json.dumps({"token": auth_tok}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {auth_tok}"},
    )
    with urllib.request.urlopen(create_req, timeout=3) as resp:
        assert resp.status == 201
        created = json.loads(resp.read().decode())
        pin = created["code"]
        assert len(pin) == 6 and pin.isdigit()

    claim_req = urllib.request.Request(
        f"{TEST_BASE}/v1/auth/google-bridge/claim",
        data=json.dumps({"code": pin}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(claim_req, timeout=3) as resp:
        assert resp.status == 200
        claimed = json.loads(resp.read().decode())
        assert claimed["status"] == "authenticated"
        assert claimed["idToken"] == auth_tok

    # Second claim with same pin must return 404 (single-use)
    with pytest.raises(urllib.error.HTTPError) as exc3:
        urllib.request.urlopen(claim_req, timeout=3)
    assert exc3.value.code == 404


def test_google_auth_dpapi_persistence_roundtrip(tmp_path, monkeypatch):
    import client.auth as auth_mod

    cache_file = tmp_path / "google_session.dat"
    monkeypatch.setattr(auth_mod, "get_persisted_auth_path", lambda: str(cache_file))

    mgr = auth_mod.GoogleAuthManager()
    sample_sess = {
        "token": "fake-id-token",
        "refresh_token": "fake-refresh-token-xyz",
        "expires_at": time.time() + 3600,
        "sub": "google-sub-123",
        "name": "Abrar Test",
        "email": "abrar@example.com",
        "picture": "",
        "is_dev": False,
    }
    mgr._save_persisted_session(sample_sess)
    assert cache_file.exists()
    raw_bytes = cache_file.read_bytes()
    assert b"fake-refresh-token-xyz" not in raw_bytes  # must never sit in cleartext

    auth_mod._CURRENT_SESSION = None
    restored = mgr.restore_saved_session()
    assert restored is not None
    assert restored["email"] == "abrar@example.com"
    assert restored["refresh_token"] == "fake-refresh-token-xyz"

    mgr.sign_out()
    assert not cache_file.exists()
    assert mgr.get_session() is None


def test_same_google_account_and_hostkey_auto_approve_without_prompt(tmp_path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from client.settings import SettingsManager
    from client.ui.remote_dialog import RemotePcDialog

    cfg_file = tmp_path / "remote_access_config.json"
    monkeypatch.setattr(SettingsManager, "get_remote_config_file_path", staticmethod(lambda: str(cfg_file)))

    app = QApplication.instance() or QApplication([])
    dlg = RemotePcDialog()
    dlg.settings_manager._qsettings = None
    dlg.settings_manager.current.trusted_remote_devices_json = "{}"
    dlg.settings_manager.current.auto_approve_same_google = True

    submitted = []
    prompted = []
    monkeypatch.setattr(dlg, "_submit_pair_decision", lambda rid, act, perm: submitted.append((rid, act, perm)))
    monkeypatch.setattr(dlg, "_prompt_pairing_request", lambda req_data: prompted.append(req_data))

    # Same Google account auto-approves immediately without dialog prompt
    dlg._handle_incoming_pair_request({
        "requestId": "req-google-1",
        "mobileDeviceId": "ANDROID-GOOGLE01",
        "mobileName": "Infinix Google",
        "authMethod": "google",
    })
    assert submitted == [("req-google-1", "approve", "control")]
    assert prompted == []
    assert "ANDROID-GOOGLE01" in dlg.settings_manager.get_trusted_remote_devices()

    # Permanent hostkey link auto-approves immediately without dialog prompt
    dlg._handle_incoming_pair_request({
        "requestId": "req-hostkey-1",
        "mobileDeviceId": "WEB-LINK01",
        "mobileName": "Browser Link",
        "authMethod": "hostkey",
    })
    assert submitted[-1] == ("req-hostkey-1", "approve", "control")
    assert prompted == []
    dlg.close()


def test_google_refresh_endpoint_and_pair_auth_method_propagation(signaling_env_server):
    bad_refresh = urllib.request.Request(
        f"{TEST_BASE}/v1/auth/google-refresh",
        data=b"{}",
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(bad_refresh, timeout=3)
    assert exc.value.code == 400

    tok = "hostkey_prop_test_998877"
    dev_id = f"prop-laptop-{int(time.time())}"
    urllib.request.urlopen(urllib.request.Request(
        f"{TEST_BASE}/v1/devices",
        data=json.dumps({"deviceId": dev_id, "deviceName": "Prop Host", "token": tok}).encode(),
        headers={"Content-Type": "application/json"},
    ))
    urllib.request.urlopen(urllib.request.Request(
        f"{TEST_BASE}/v1/pair-requests",
        data=json.dumps({
            "targetDeviceId": dev_id,
            "mobileDeviceId": "ANDROID-PROP01",
            "mobileName": "Phone Prop",
            "token": tok,
        }).encode(),
        headers={"Content-Type": "application/json"},
    ))
    with urllib.request.urlopen(urllib.request.Request(
        f"{TEST_BASE}/v1/pair-requests/pending?deviceId={dev_id}",
        headers={"Authorization": f"Bearer {tok}"},
    ), timeout=3) as resp:
        pending = json.loads(resp.read().decode())["requests"]
        matched = [r for r in pending if r.get("mobileDeviceId") == "ANDROID-PROP01"]
        assert matched and matched[0]["authMethod"] == "hostkey"


def test_unified_workspace_single_window_mode_switcher(tmp_path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from unittest.mock import MagicMock
    from client.settings import SettingsManager
    from client.ui.remote_dialog import RemotePcDialog
    from client.ui.unified_shell import UnifiedWorkspaceWindow
    from client.windows_startup import build_autostart_command

    assert "--background" in build_autostart_command()

    cfg_file = tmp_path / "remote_cfg.json"
    monkeypatch.setattr(SettingsManager, "get_remote_config_file_path", staticmethod(lambda: str(cfg_file)))
    monkeypatch.setattr(RemotePcDialog, "_apply_startup_automation", lambda self: None)

    app = QApplication.instance() or QApplication([])
    mock_adb = MagicMock()
    mock_adb.list_devices.return_value = []

    ws = UnifiedWorkspaceWindow(adb_manager=mock_adb, initial_tab=0, background_mode=True)
    assert ws.btn_mode_phone.text().endswith("Screen HP")
    assert "Screen Laptop" in ws.btn_mode_laptop.text()
    assert ws.stack.currentIndex() == 0

    ws.switch_mode(1)
    assert ws.stack.currentIndex() == 1
    assert ws.btn_mode_laptop.isChecked()
    assert not ws.btn_mode_phone.isChecked()

    ws.switch_mode(0)
    assert ws.stack.currentIndex() == 0
    assert ws.btn_mode_phone.isChecked()
    ws.remote_panel.shutdown_service()
    ws._force_quit = True
    ws.close()


def test_main_window_header_mode_switcher_and_audio_only_laptop_phone(tmp_path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication, QWidget
    from unittest.mock import MagicMock
    from client.settings import SettingsManager
    from client.ui.main_window import MainWindow
    from client.ui.remote_dialog import RemotePcDialog
    from client.ui.unified_shell import UnifiedWorkspaceWindow
    from client.stream import VideoHandshake

    cfg_file = tmp_path / "remote_cfg_audio.json"
    keymap_file = tmp_path / "custom_keymaps.json"
    monkeypatch.setattr(SettingsManager, "get_remote_config_file_path", staticmethod(lambda: str(cfg_file)))
    monkeypatch.setattr(SettingsManager, "get_keymaps_file_path", staticmethod(lambda: str(keymap_file)))
    monkeypatch.setattr(RemotePcDialog, "_apply_startup_automation", lambda self: None)

    app = QApplication.instance() or QApplication([])

    # 1. UnifiedWorkspaceWindow hides outer top_bar when live Screen HP widget is present
    mock_adb = MagicMock()
    mock_adb.list_devices.return_value = []
    ws = UnifiedWorkspaceWindow(adb_manager=mock_adb, initial_tab=0, background_mode=True)
    assert ws.top_bar.isHidden() is False
    dummy_hp = QWidget()
    ws._phone_widget = dummy_hp
    ws._update_top_bar_visibility()
    assert ws.top_bar.isHidden() is True
    ws.switch_mode(1)
    assert ws.top_bar.isHidden() is False
    ws._phone_widget = None
    ws.remote_panel.shutdown_service()
    ws._force_quit = True
    ws.close()

    # 2. MainWindow embeds Screen HP / Screen Laptop buttons in header & supports Only Laptop / Only Phone
    switched = []
    reader = MagicMock()
    reader.read_frame.return_value = None
    hs = VideoHandshake(device_name="TestPhone", width=1080, height=1920, codec_id=1)
    win = MainWindow(
        handshake=hs,
        reader=reader,
        on_switch_to_remote_pc=lambda: switched.append("laptop"),
        embedded_in_workspace=True,
    )
    assert "Screen HP" in win.screen_hp_btn.text()
    assert "Screen Laptop" in win.screen_laptop_btn.text()
    win.screen_laptop_btn.click()
    assert switched == ["laptop"]

    monkeypatch.setattr(win, "_start_audio_pipeline_async", lambda: None)
    monkeypatch.setattr(win, "_stop_audio_pipeline", lambda: None)
    win.settings_manager._qsettings = None

    win._set_audio_output_mode("only_phone")
    assert win.settings_manager.current.audio_muted is True
    assert "Only Phone" in win.mute_btn.text()

    win._set_audio_output_mode("only_laptop")
    assert win.settings_manager.current.audio_dup is False
    assert win.settings_manager.current.audio_muted is False
    win.close()


def test_google_oauth_isolated_flow_state_and_dev_upgrade_button(tmp_path, monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    import client.auth as auth_mod
    from client.settings import SettingsManager
    from client.ui.remote_dialog import RemotePcDialog, REMOTE_STYLE
    from client.ui.main_window import STITCH_THEME_STYLE

    assert "QMessageBox QLabel" in REMOTE_STYLE
    assert "QMessageBox QLabel" in STITCH_THEME_STYLE

    # Per-server oauth_result isolation
    import http.server
    import threading
    srv = http.server.HTTPServer(("127.0.0.1", 0), auth_mod.OAuthCallbackHandler)
    srv.oauth_result = {"code": None, "state": None, "error": None}
    port = srv.server_address[1]
    t = threading.Thread(target=srv.handle_request, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/?code=mycode&state=mystate", timeout=2) as r:
            assert r.status == 200
        assert srv.oauth_result["code"] == "mycode"
        assert srv.oauth_result["state"] == "mystate"
    finally:
        srv.server_close()

    # Clicking Login Google while auto-dev session is active must keep btn_login_google enabled
    cfg_file = tmp_path / "remote_cfg_auth_btn.json"
    monkeypatch.setattr(SettingsManager, "get_remote_config_file_path", staticmethod(lambda: str(cfg_file)))
    app = QApplication.instance() or QApplication([])
    dlg = RemotePcDialog()
    dlg.auth_manager.set_dev_session()
    dlg._update_auth_ui()
    assert dlg.btn_login_google.isEnabled() is True
    dlg.close()


def test_input_controller_virtual_keyboard_and_mobile_features(monkeypatch):
    from unittest.mock import MagicMock
    import desktop_sender.sender as sender_mod
    from pynput.keyboard import Key

    fake_kb = MagicMock()
    fake_mouse = MagicMock()
    monkeypatch.setattr(sender_mod, "keyboard", fake_kb)
    monkeypatch.setattr(sender_mod, "mouse", fake_mouse)

    ctrl_view = sender_mod.InputController(1920, 1080, permission="view")
    ctrl_view.handle_command({"type": "text", "text": "secret"})
    ctrl_view.handle_command({"type": "special_key", "key": "enter"})
    ctrl_view.handle_command({"type": "hotkey", "keys": ["ctrl", "c"]})
    fake_kb.type.assert_not_called()
    fake_kb.press.assert_not_called()

    ctrl = sender_mod.InputController(1920, 1080, permission="control")
    ctrl.handle_command({"type": "text", "text": "halo\ndunia\t123"})
    assert [c.args[0] for c in fake_kb.type.call_args_list] == ["halo", "dunia", "123"]
    assert fake_kb.press.call_args_list[0].args[0] == Key.enter
    assert fake_kb.press.call_args_list[1].args[0] == Key.tab

    fake_kb.reset_mock()
    ctrl.handle_command({"type": "special_key", "key": "backspace"})
    ctrl.handle_command({"type": "special_key", "key": "escape"})
    assert [c.args[0] for c in fake_kb.press.call_args_list] == [Key.backspace, Key.esc]
    assert [c.args[0] for c in fake_kb.release.call_args_list] == [Key.backspace, Key.esc]

    fake_kb.reset_mock()
    ctrl.handle_command({"type": "hotkey", "keys": ["ctrl", "v"]})
    assert [c.args[0] for c in fake_kb.press.call_args_list] == [Key.ctrl, "v"]
    assert [c.args[0] for c in fake_kb.release.call_args_list] == ["v", Key.ctrl]

    # Single click, Double click (2x click), and Stationary Hold Right-Click
    fake_dispatch = MagicMock()
    monkeypatch.setattr(sender_mod, "dispatch_click_async", fake_dispatch)
    ctrl.handle_command({"type": "click", "x": 0.5, "y": 0.5})
    fake_dispatch.assert_called_with(960, 540, button="left", count=1)

    ctrl.handle_command({"type": "double_click", "x": 0.5, "y": 0.5})
    fake_dispatch.assert_called_with(960, 540, button="left", count=2)

    ctrl.handle_command({"type": "right_click", "x": 0.5, "y": 0.5})
    fake_dispatch.assert_called_with(960, 540, button="right", count=1)

    # Coordinate-less click must keep cursor in-place (None, None) instead of jumping to (0, 0)
    ctrl.handle_command({"type": "click"})
    fake_dispatch.assert_called_with(None, None, button="left", count=1)

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    with open(os.path.join(root, "signaling", "public", "index.html"), "r", encoding="utf-8") as fh:
        html = fh.read()
    assert "id=\"vk-dock\"" in html
    assert "id=\"vk-input\"" in html
    assert "toggleVirtualKeyboard" in html
    assert "DRAG_THRESHOLD_PX" in html
    assert "LONG_PRESS_RIGHT_CLICK_MS" in html
    assert "DOUBLE_TAP_MAX_DELAY_MS" in html
    assert "playoutDelayHint" in html
    assert "showSoftKeyboard" in html
    assert "touchcancel" in html

    with open(os.path.join(root, "android_client", "src", "com", "mirrordroid", "mobile", "MainActivity.java"), "r", encoding="utf-8") as fh:
        java_src = fh.read()
    assert "resolveReachableServerBase" in java_src
    assert "collectCandidateBaseUrls" in java_src
    assert "normalizeConnectUrl" in java_src
    assert "mirrordroid://auth-complete" in java_src
    assert "showSoftKeyboard" in java_src
    assert "LOAD_NO_CACHE" in java_src

    with open(os.path.join(root, "android_client", "AndroidManifest.xml"), "r", encoding="utf-8") as fh:
        manifest_src = fh.read()
    assert 'android:scheme="mirrordroid"' in manifest_src


def test_modern_dynamic_ui_and_logo_components():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    from client.ui.unified_shell import _resolve_icon_file, WORKSPACE_STYLE
    from client.ui.remote_dialog import _resolve_app_icon_path, RemotePcDialog, REMOTE_STYLE
    from client.ui.main_window import STITCH_THEME_STYLE
    from client.ui.video_widget import VideoWidget

    app = QApplication.instance() or QApplication([])
    assert os.path.exists(_resolve_icon_file())
    assert os.path.exists(_resolve_app_icon_path())

    assert "modeCapsuleTrack" in WORKSPACE_STYLE
    assert "statusHeroStrip" in REMOTE_STYLE
    assert "qrShowcasePod" in REMOTE_STYLE
    assert "border-bottom-left-radius: 20px" in STITCH_THEME_STYLE

    # Verify VideoWidget forwards mouseDoubleClickEvent to mousePressEvent so 2 clicks = 2 clicks
    vw = VideoWidget()
    mock_press = MagicMock()
    vw.mousePressEvent = mock_press
    fake_evt = MagicMock()
    vw.mouseDoubleClickEvent(fake_evt)
    mock_press.assert_called_once_with(fake_evt)

    dlg = RemotePcDialog(embedded=True, auto_start=False)
    assert hasattr(dlg, "hero_emblem")
    dlg.close()

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    with open(os.path.join(root, "signaling", "public", "index.html"), "r", encoding="utf-8") as fh:
        html = fh.read()
    assert 'src="icon.png"' in html

    with open(os.path.join(root, "android_client", "src", "com", "mirrordroid", "mobile", "MainActivity.java"), "r", encoding="utf-8") as fh:
        java_src = fh.read()
    assert "createAppLogoView" in java_src


def test_embedded_fullscreen_and_internal_audio_no_mic():
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget
    from client.stream import VideoHandshake
    from client.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    host = QMainWindow()
    container = QWidget(host)
    layout = QVBoxLayout(container)
    host.setCentralWidget(container)

    fake_reader = MagicMock()
    fake_reader.read_packet.return_value = None
    hs = VideoHandshake(device_name="Infinix X689B", codec_id=0x68323634, width=720, height=1600)
    win = MainWindow(handshake=hs, reader=fake_reader, embedded_in_workspace=True)
    layout.addWidget(win)
    host.show()

    assert win._top_level_window() is host
    assert not host.isFullScreen()
    assert not win.video_widget.fullscreen_mode

    win._toggle_fullscreen()
    assert win.video_widget.fullscreen_mode is True
    assert win.fullscreen_btn.isChecked() is True
    assert win.fullscreen_btn.text() == "✕ Exit"

    win._toggle_fullscreen()
    assert win.video_widget.fullscreen_mode is False
    assert win.fullscreen_btn.isChecked() is False
    assert win.fullscreen_btn.text() == "⛶ Full"

    win.close()
    host.close()

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    with open(os.path.join(root, "server", "src", "com", "mirrordroid", "AudioEncoder.java"), "r", encoding="utf-8") as fh:
        audio_java = fh.read()
    assert "AudioSource.MIC" not in audio_java
    assert "AudioSource.DEFAULT" not in audio_java
    assert "AudioSource.REMOTE_SUBMIX" in audio_java
    assert "prepareSystemContext" in audio_java
    assert "createAudioPolicyRecord" in audio_java
    assert "startWorkaroundAndroid11" in audio_java
    assert "force-stop" in audio_java

    # Verify AudioThread reports silent-mode heartbeats instead of staying stuck on '⏳ Audio...'
    from client.audio import AudioHandshake, AudioPacket, AudioPlayer, AudioThread
    silent_reader = MagicMock()
    silent_reader.read_packet.side_effect = [
        AudioPacket(pts=1000, data=b""),
        AudioPacket(pts=2000, data=b""),
        AudioPacket(pts=3000, data=b""),
        None,
    ]
    ahs = AudioHandshake(sample_rate=48000, channels=2, codec_id=2)  # PCM
    player = AudioPlayer(sample_rate=48000, channels=2)
    ath = AudioThread(silent_reader, ahs, player)
    errors = []
    ath.audio_error.connect(errors.append)
    ath.run()
    assert len(errors) == 1
    player.close()


def test_screen_off_turns_off_lcd_backlight_and_syncs_buttons(monkeypatch):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from unittest.mock import MagicMock
    from PySide6.QtWidgets import QApplication
    from client.stream import VideoHandshake
    from client.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    fake_reader = MagicMock()
    fake_reader.read_packet.return_value = None
    fake_ctrl = MagicMock()
    fake_adb = MagicMock()
    hs = VideoHandshake(device_name="Infinix X689B", codec_id=0x68323634, width=720, height=1600)
    win = MainWindow(handshake=hs, reader=fake_reader, controller=fake_ctrl, embedded_in_workspace=True)
    win.adb_manager = fake_adb

    # Mock _sync_adb_screen_power so it doesn't spawn real adb processes in unit test
    synced_modes = []
    monkeypatch.setattr(win, "_sync_adb_screen_power", lambda m: synced_modes.append(m))

    assert win._screen_power_off is False
    assert win.screen_off_btn.isChecked() is False
    assert win.right_screen_off_btn.isChecked() is False

    # Turn screen OFF via live controller socket
    win._toggle_screen_power()
    assert win._screen_power_off is True
    assert win.screen_off_btn.isChecked() is True
    assert win.right_screen_off_btn.isChecked() is True
    assert win.screen_off_btn.text() == "☀️ Layar On"
    assert win.right_screen_off_btn.text() == "☀️"
    fake_ctrl.set_screen_power_mode.assert_called_with(0)
    assert synced_modes == []

    # Turn screen ON via live controller socket
    win._toggle_screen_power()
    assert win._screen_power_off is False
    assert win.screen_off_btn.isChecked() is False
    assert win.right_screen_off_btn.isChecked() is False
    assert win.screen_off_btn.text() == "🌙 Layar Off"
    assert win.right_screen_off_btn.text() == "🌙"
    fake_ctrl.set_screen_power_mode.assert_called_with(2)

    # Fallback to ADB when controller is None
    win.controller = None
    win._toggle_screen_power()
    assert synced_modes == [0]

    # Reverse notification when physical Power button wakes LCD restores UI toggle state
    win._on_device_screen_power_state(2)
    assert win._screen_power_off is False
    assert win.screen_off_btn.isChecked() is False
    assert win.right_screen_off_btn.isChecked() is False
    assert win.screen_off_btn.text() == "🌙 Layar Off"
    assert win.right_screen_off_btn.text() == "🌙"
    win.close()

    # Verify ControlSocketReader parses TYPE_SCREEN_POWER_STATE (2)
    from client.stream import ControlSocketReader
    reader = ControlSocketReader()
    received_states = []
    reader.on_screen_power_state = lambda m: received_states.append(m)
    chunks = [bytes([ControlSocketReader.TYPE_SCREEN_POWER_STATE]), bytes([2])]
    reader._read_exact = lambda n: chunks.pop(0)
    reader._handle_screen_power_state()
    assert received_states == [2]

    from client.adb import AdbManager
    adb_mgr = AdbManager(adb_path="adb")
    called_adb = []
    monkeypatch.setattr(adb_mgr, "_run_adb", lambda args, timeout=30: (called_adb.append(args), type("R", (), {"stdout": "ok\n"})())[1])
    assert adb_mgr.shell("dev1", "echo ok") == "ok\n"
    assert called_adb == [["-s", "dev1", "shell", "echo ok"]]

    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    with open(os.path.join(root, "server", "src", "com", "mirrordroid", "Device.java"), "r", encoding="utf-8") as fh:
        dev_java = fh.read()
    assert "applyHardwareBacklightOff" in dev_java
    assert "restoreHardwareBacklightOn" in dev_java
    assert "ensureBacklightKeeperRunning" in dev_java
    assert "wakeUpDevice" in dev_java
    assert "setDisplayManagerBrightness" in dev_java
    assert "/sys/class/leds/lcd-backlight/brightness" in dev_java
    assert "getDisplayControlClass" in dev_java
    assert "invokeSurfaceControlPowerMode" in dev_java

    with open(os.path.join(root, "server", "src", "com", "mirrordroid", "Controller.java"), "r", encoding="utf-8") as fh:
        ctrl_java = fh.read()
    assert "screen-power-worker" in ctrl_java
    assert "sendScreenPowerState" in ctrl_java





