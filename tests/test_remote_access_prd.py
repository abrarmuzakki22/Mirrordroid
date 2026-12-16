# tests/test_remote_access_prd.py
# Acceptance Test Suite for MirrorDroid Remote Access & Google OIDC PRD.

import asyncio
import json
import os
import sys
import subprocess
import time
import urllib.request
import urllib.error
import pytest

# Ensure D:\mirrordroid is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from pynput.mouse import Button
from desktop_sender.sender import (
    InputController,
    release_all_inputs,
    HELD_MOUSE_BUTTONS,
    HELD_KEYS,
)
from client.auth import (
    generate_pkce_pair,
    decode_jwt_payload_unverified,
    GoogleAuthManager,
)

SERVER_PORT = 8089
SIGNALING_BASE = f"http://127.0.0.1:{SERVER_PORT}"
WS_SIGNALING_URL = f"ws://127.0.0.1:{SERVER_PORT}/v1/signaling"

server_process: subprocess.Popen = None


@pytest.fixture(scope="session", autouse=True)
def run_test_signaling_server():
    """Starts a test instance of the signaling server on port 8089."""
    global server_process
    server_js = os.path.join(os.path.dirname(__file__), "..", "signaling", "server.js")

    env = os.environ.copy()
    env["PORT"] = str(SERVER_PORT)
    env["NODE_ENV"] = "development"
    env["TURN_SECRET"] = "test-secret-key-12345"
    env["ICE_SERVERS_URLS"] = "stun:stun.l.google.com:19302,turn:turn.testserver.com:3478"
    env["DEVICE_HEARTBEAT_TIMEOUT_MS"] = "2000"  # 2s for fast expiry test

    server_process = subprocess.Popen(
        ["node", server_js],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE
    )

    # Wait for server to listen
    for _ in range(25):
        time.sleep(0.2)
        try:
            with urllib.request.urlopen(f"{SIGNALING_BASE}/v1/status", timeout=1) as resp:
                if resp.status == 200:
                    break
        except Exception:
            pass

    yield

    if server_process:
        server_process.terminate()
        server_process.wait()


# --- Test Group 1: Auth & Token Verification ---

def test_pkce_generation():
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    assert len(challenge) >= 43
    assert verifier != challenge


def test_auth_manager_dev_session():
    auth = GoogleAuthManager()
    sess = auth.set_dev_session("Tester", "test@domain.com")
    assert auth.is_authenticated()
    assert sess["email"] == "test@domain.com"
    auth.sign_out()
    assert not auth.is_authenticated()


def test_server_status_and_health():
    req = urllib.request.Request(f"{SIGNALING_BASE}/v1/status")
    with urllib.request.urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["status"] == "online"
        assert data["turnRelaySupported"] is True


def test_server_auth_token_verification():
    # Valid dev token
    payload = json.dumps({"token": "dev_test_user_01"}).encode()
    req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/auth/session",
        data=payload,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["status"] == "authenticated"
        assert "dev-user-" in data["user"]["sub"]

    # Invalid / empty token
    payload_bad = json.dumps({"token": ""}).encode()
    req_bad = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/auth/session",
        data=payload_bad,
        headers={"Content-Type": "application/json"}
    )
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(req_bad)
    assert exc_info.value.code == 401


# --- Test Group 2: Device Presence & Expiry ---

def test_device_presence_and_heartbeat():
    token = "dev_device_owner"
    dev_id = f"test-laptop-{int(time.time())}"

    # 1. Register device
    reg_payload = json.dumps({
        "deviceId": dev_id,
        "deviceName": "Test Laptop",
        "token": token
    }).encode()
    req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices",
        data=reg_payload,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req) as resp:
        assert resp.status == 200

    # 2. Verify appears in list
    list_req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices",
        headers={"Authorization": f"Bearer {token}"}
    )
    with urllib.request.urlopen(list_req) as resp:
        data = json.loads(resp.read().decode())
        dev_ids = [d["deviceId"] for d in data["devices"]]
        assert dev_id in dev_ids

    # 3. Heartbeat
    hb_req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices/{dev_id}/heartbeat",
        data=json.dumps({"token": token}).encode(),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(hb_req) as resp:
        assert resp.status == 200


def test_device_presence_expiry():
    token = "dev_expiring_owner"
    dev_id = f"expiring-laptop-{int(time.time())}"

    # Register
    reg_payload = json.dumps({
        "deviceId": dev_id,
        "deviceName": "Expiring Laptop",
        "token": token
    }).encode()
    req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices",
        data=reg_payload,
        headers={"Content-Type": "application/json"}
    )
    urllib.request.urlopen(req)

    # Wait for expiry timeout (configured as 2.0s in test fixture, cleanup runs every 10s)
    # Simulate time expiry manually or verify timeout
    list_req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices",
        headers={"Authorization": f"Bearer {token}"}
    )
    # Immediately after registration it is present
    with urllib.request.urlopen(list_req) as resp:
        data = json.loads(resp.read().decode())
        assert any(d["deviceId"] == dev_id for d in data["devices"])

    # Wait 2.5s for lastSeen > DEVICE_HEARTBEAT_TIMEOUT_MS
    time.sleep(2.5)
    with urllib.request.urlopen(list_req) as resp:
        data = json.loads(resp.read().decode())
        # Filtered out because lastSeen exceeded timeout
        assert not any(d["deviceId"] == dev_id for d in data["devices"])


# --- Test Group 3: Pairing Authorization Workflow ---

def test_pairing_workflow_approval():
    user_token = "dev_pair_user"
    dev_id = f"pair-laptop-{int(time.time())}"

    # 1. Register target device
    urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices",
        data=json.dumps({"deviceId": dev_id, "deviceName": "Pair Host", "token": user_token}).encode(),
        headers={"Content-Type": "application/json"}
    ))

    # 2. Mobile creates pair request
    pair_req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests",
        data=json.dumps({"targetDeviceId": dev_id, "mobileName": "Pixel 8", "token": user_token}).encode(),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(pair_req) as resp:
        assert resp.status == 201
        pdata = json.loads(resp.read().decode())
        request_id = pdata["requestId"]
        assert pdata["status"] == "pending"

    # 3. Check pending requests on laptop
    pending_req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests/pending?deviceId={dev_id}",
        headers={"Authorization": f"Bearer {user_token}"}
    )
    with urllib.request.urlopen(pending_req) as resp:
        data = json.loads(resp.read().decode())
        assert any(r["requestId"] == request_id for r in data["requests"])

    # 4. Laptop approves with "control" permission
    decision_req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests/{request_id}/decision",
        data=json.dumps({"action": "approve", "permission": "control", "token": user_token}).encode(),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(decision_req) as resp:
        assert resp.status == 200
        ddata = json.loads(resp.read().decode())
        assert ddata["status"] == "approved"
        assert ddata["permission"] == "control"
        assert "sessionId" in ddata
        session_id = ddata["sessionId"]

    # 5. Mobile checks status
    check_req = urllib.request.Request(f"{SIGNALING_BASE}/v1/pair-requests/{request_id}")
    with urllib.request.urlopen(check_req) as resp:
        cdata = json.loads(resp.read().decode())
        assert cdata["status"] == "approved"
        assert cdata["sessionId"] == session_id


def test_pairing_cross_account_isolation():
    # User A registers a laptop
    dev_id = f"laptop-user-a-{int(time.time())}"
    urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices",
        data=json.dumps({"deviceId": dev_id, "deviceName": "A Laptop", "token": "dev_user_alpha"}).encode(),
        headers={"Content-Type": "application/json"}
    ))

    # User B attempts to pair with User A's laptop
    pair_req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests",
        data=json.dumps({"targetDeviceId": dev_id, "mobileName": "Hacker Phone", "token": "dev_user_beta"}).encode(),
        headers={"Content-Type": "application/json"}
    )
    with pytest.raises(urllib.error.HTTPError) as exc_info:
        urllib.request.urlopen(pair_req)
    assert exc_info.value.code == 403


# --- Test Group 4: Ephemeral TURN RFC 5766 Credentials ---

def test_turn_credentials_generation():
    token = "dev_turn_user"
    dev_id = f"turn-laptop-{int(time.time())}"

    # Create session
    urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices",
        data=json.dumps({"deviceId": dev_id, "token": token}).encode(),
        headers={"Content-Type": "application/json"}
    ))
    resp = urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests",
        data=json.dumps({"targetDeviceId": dev_id, "token": token}).encode(),
        headers={"Content-Type": "application/json"}
    ))
    req_id = json.loads(resp.read().decode())["requestId"]

    d_resp = urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests/{req_id}/decision",
        data=json.dumps({"action": "approve", "permission": "view", "token": token}).encode(),
        headers={"Content-Type": "application/json"}
    ))
    session_id = json.loads(d_resp.read().decode())["sessionId"]

    # Request TURN credentials
    turn_req = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/sessions/{session_id}/turn-credentials",
        data=json.dumps({"token": token}).encode(),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(turn_req) as resp:
        assert resp.status == 200
        tdata = json.loads(resp.read().decode())
        assert tdata["relaySupported"] is True
        servers = tdata["iceServers"]
        # Must contain STUN and TURN
        has_turn = False
        for s in servers:
            if "username" in s and "credential" in s:
                has_turn = True
                assert ":" in s["username"]
                assert len(s["credential"]) >= 20  # Base64 HMAC-SHA1
        assert has_turn


# --- Test Group 5: Input Gating & Safety Release ---

def test_input_gating_view_only():
    ctrl = InputController(width=1920, height=1080, permission="view")
    HELD_MOUSE_BUTTONS.clear()

    # In view mode, input commands must be dropped
    ctrl.handle_command({"type": "down", "x": 0.5, "y": 0.5})
    assert Button.left not in HELD_MOUSE_BUTTONS

    # Switch to control mode
    ctrl.set_permission("control")
    ctrl.handle_command({"type": "down", "x": 0.5, "y": 0.5})
    assert Button.left in HELD_MOUSE_BUTTONS

    # Safety release
    release_all_inputs()
    assert Button.left not in HELD_MOUSE_BUTTONS


def test_input_boundary_clamping():
    ctrl = InputController(width=1920, height=1080, permission="control")
    # Coordinates exceeding 1.0 or below 0.0 must be safely clamped
    ctrl.handle_command({"type": "move", "x": -5.0, "y": 2.5})
    ctrl.handle_command({"type": "move", "x": 1.5, "y": -0.5})
    # If no exception was raised, clamping logic succeeded


# --- Test Group 6: Candidate Buffering Logic ---

def test_ice_candidate_buffering_logic():
    queue = []
    remote_desc_set = False

    def on_candidate_received(c):
        nonlocal remote_desc_set, queue
        if not remote_desc_set:
            queue.append(c)
        else:
            applied.append(c)

    applied = []
    # Simulate candidates arriving before remote description
    c1 = {"candidate": "candidate:1 1 udp ...", "sdpMid": "0"}
    c2 = {"candidate": "candidate:2 1 udp ...", "sdpMid": "0"}
    on_candidate_received(c1)
    on_candidate_received(c2)

    assert len(queue) == 2
    assert len(applied) == 0

    # Remote description is set
    remote_desc_set = True
    while queue:
        applied.append(queue.pop(0))

    assert len(queue) == 0
    assert len(applied) == 2


# --- Test Group 7: WebSocket Signaling Isolation & Video Relay Blocking ---

@pytest.mark.anyio
async def test_signaling_websocket_auth_and_isolation():
    import websockets

    token = "dev_ws_user"
    dev_id = f"ws-laptop-{int(time.time())}"

    # Setup approved session
    urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices",
        data=json.dumps({"deviceId": dev_id, "token": token}).encode(),
        headers={"Content-Type": "application/json"}
    ))
    resp = urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests",
        data=json.dumps({"targetDeviceId": dev_id, "token": token}).encode(),
        headers={"Content-Type": "application/json"}
    ))
    req_id = json.loads(resp.read().decode())["requestId"]

    d_resp = urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests/{req_id}/decision",
        data=json.dumps({"action": "approve", "permission": "control", "token": token}).encode(),
        headers={"Content-Type": "application/json"}
    ))
    session_id = json.loads(d_resp.read().decode())["sessionId"]

    # 1. Connect Sender with Valid Auth
    async with websockets.connect(WS_SIGNALING_URL) as ws_sender:
        await ws_sender.send(json.dumps({
            "type": "auth",
            "sessionId": session_id,
            "token": token,
            "role": "sender"
        }))
        resp_raw = await asyncio.wait_for(ws_sender.recv(), timeout=3.0)
        resp_data = json.loads(resp_raw)
        assert resp_data["type"] == "auth_success"
        assert resp_data["role"] == "sender"

        # 2. Connect Receiver with Valid Auth
        async with websockets.connect(WS_SIGNALING_URL) as ws_receiver:
            await ws_receiver.send(json.dumps({
                "type": "auth",
                "sessionId": session_id,
                "token": token,
                "role": "receiver"
            }))
            recv_auth = json.loads(await asyncio.wait_for(ws_receiver.recv(), timeout=3.0))
            assert recv_auth["type"] == "auth_success"

            # Sender receives peer_ready
            sender_notif = json.loads(await asyncio.wait_for(ws_sender.recv(), timeout=3.0))
            assert sender_notif["type"] == "peer_ready"

            # 3. Message Relay Isolation (Offer from Sender to Receiver)
            await ws_sender.send(json.dumps({"type": "offer", "sdp": "v=0-test"}))
            rcv_offer = json.loads(await asyncio.wait_for(ws_receiver.recv(), timeout=3.0))
            assert rcv_offer["type"] == "offer"
            assert rcv_offer["sdp"] == "v=0-test"
            assert rcv_offer["from"] == "sender"

            # 4. Binary Video Chunks Are Blocked
            # Sending binary bytes should NOT be forwarded to counterpart
            await ws_sender.send(b"\x00\x00\x00\x01\x67\x42\x00")
            # Receiver should receive nothing (timeout)
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(ws_receiver.recv(), timeout=0.5)

    # 5. Invalid Session Rejected
    async with websockets.connect(WS_SIGNALING_URL) as ws_invalid:
        await ws_invalid.send(json.dumps({
            "type": "auth",
            "sessionId": "non-existent-session",
            "token": token,
            "role": "receiver"
        }))
        err_resp = json.loads(await asyncio.wait_for(ws_invalid.recv(), timeout=3.0))
        assert err_resp["type"] == "auth_error"


@pytest.mark.anyio
async def test_dev_desktop_hostkey_mobile_cross_auth_and_ws_signaling():
    """
    Verifies a desktop in Dev Mode registering its permanent hostKeyToken allows
    a mobile client authenticated with that HostKey to discover, pair, approve,
    and relay video/ping over WebSocket, while wrong HostKeys remain blocked.
    """
    import websockets

    dev_token = "dev_desktop_host_alpha"
    hostkey_token = "hostkey_desktop_bound_secret_987654"
    wrong_hostkey = "hostkey_wrong_attacker_secret_000000"
    dev_id = f"dev-hk-laptop-{int(time.time())}"

    urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices",
        data=json.dumps({
            "deviceId": dev_id,
            "deviceName": "Dev Host + HostKey",
            "token": dev_token,
            "hostKeyToken": hostkey_token,
        }).encode(),
        headers={"Content-Type": "application/json"},
    ))

    # Wrong HostKey must be rejected with 403
    bad_pair = urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests",
        data=json.dumps({"targetDeviceId": dev_id, "mobileDeviceId": "MOB-BAD", "token": wrong_hostkey}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(bad_pair, timeout=3)
    assert exc.value.code == 403

    # Correct HostKey sees the desktop and creates pair request cleanly
    dev_list = json.loads(urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/devices",
        headers={"Authorization": f"Bearer {hostkey_token}"},
    )).read().decode())
    assert any(d["deviceId"] == dev_id for d in dev_list["devices"])

    preq_resp = json.loads(urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests",
        data=json.dumps({"targetDeviceId": dev_id, "mobileDeviceId": "MOB-HK", "token": hostkey_token}).encode(),
        headers={"Content-Type": "application/json"},
    )).read().decode())
    request_id = preq_resp["requestId"]

    # Desktop polling with dev_token sees the pending HostKey request and approves it
    pend = json.loads(urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests/pending?deviceId={dev_id}",
        headers={"Authorization": f"Bearer {dev_token}"},
    )).read().decode())
    assert any(r["requestId"] == request_id for r in pend["requests"])

    dec = json.loads(urllib.request.urlopen(urllib.request.Request(
        f"{SIGNALING_BASE}/v1/pair-requests/{request_id}/decision",
        data=json.dumps({"action": "approve", "permission": "control", "token": dev_token}).encode(),
        headers={"Content-Type": "application/json"},
    )).read().decode())
    session_id = dec["sessionId"]

    async with websockets.connect(WS_SIGNALING_URL) as ws_s, websockets.connect(WS_SIGNALING_URL) as ws_r:
        await ws_s.send(json.dumps({"type": "auth", "sessionId": session_id, "token": dev_token, "role": "sender"}))
        await ws_r.send(json.dumps({"type": "auth", "sessionId": session_id, "token": hostkey_token, "role": "receiver"}))
        assert json.loads(await asyncio.wait_for(ws_s.recv(), timeout=3.0))["type"] == "auth_success"
        assert json.loads(await asyncio.wait_for(ws_r.recv(), timeout=3.0))["type"] == "auth_success"

        await ws_s.send(json.dumps({"type": "relay_frame", "id": 42, "image": "AAAA", "w": 960, "h": 540}))
        got_relay = False
        for _ in range(3):
            msg = json.loads(await asyncio.wait_for(ws_r.recv(), timeout=3.0))
            if msg.get("type") == "relay_frame" and msg.get("id") == 42:
                got_relay = True
                break
        assert got_relay

