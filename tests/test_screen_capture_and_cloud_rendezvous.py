# tests/test_screen_capture_and_cloud_rendezvous.py
# Verification for live desktop screen capture (non-black frames) and cloud rendezvous.

import asyncio
import hashlib
import json
import os
import sys
import time
import urllib.request
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from desktop_sender.sender import ScreenCaptureTrack, ensure_default_desktop


def test_screen_capture_track_yields_live_frames():
    """Verifies that ScreenCaptureTrack captures real desktop screen pixels (not black frames)."""
    async def _run():
        ensure_default_desktop()
        track = ScreenCaptureTrack(fps=30)
        assert track.stream_width > 0
        assert track.stream_height > 0

        # Grab 3 consecutive frames
        frames = []
        for _ in range(3):
            frame = await track.recv()
            assert frame is not None
            frames.append(frame)

        arr = frames[-1].to_ndarray(format="bgr24")
        assert arr.shape == (track.stream_height, track.stream_width, 3)
        brightness = float(np.mean(arr))
        # Frame must not be solid black
        assert brightness > 0.0, f"Screen capture returned black frame (mean={brightness})"

    asyncio.run(_run())


def test_cloud_rendezvous_roundtrip():
    """Verifies that cloud rendezvous publishing and querying for a Google user roundtrips cleanly."""
    test_email = "test_user_rendezvous@mirrordroid.test"
    clean_email = test_email.strip().lower()
    email_hash = hashlib.sha256(f"mirrordroid_google_{clean_email}".encode("utf-8")).hexdigest()[:32]
    channel = f"md_account_{email_hash}"

    test_payload = {
        "globalUrl": "https://test-node-rendezvous.trycloudflare.com",
        "computerName": "DESKTOP-TEST-NODE",
        "deviceId": "test-dev-1234",
        "email": clean_email,
        "updated": int(time.time()),
        "status": "online"
    }

    # 1. Publish and query via resilient multi-mirror ntfy list (same order as APK & desktop)
    ntfy_mirrors = [
        "https://ntfy.adminforge.de",
        "https://ntfy.tedomum.fr",
        "https://ntfy.envs.net",
        "https://ntfy.sh",
    ]
    raw_body = ""
    last_err = None
    for base in ntfy_mirrors:
        try:
            req = urllib.request.Request(
                f"{base}/{channel}",
                data=json.dumps(test_payload).encode("utf-8"),
                headers={"Title": "MirrorDroid Test", "Tags": "test"}
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                assert resp.status == 200

            poll_req = urllib.request.Request(f"{base}/{channel}/json?poll=1&since=all")
            with urllib.request.urlopen(poll_req, timeout=5) as resp:
                assert resp.status == 200
                raw_body = resp.read().decode("utf-8")
                if raw_body.strip():
                    break
        except Exception as exc:
            last_err = exc
            continue

    assert raw_body.strip(), f"Expected to publish & poll globalUrl via ntfy mirrors, last error: {last_err}"
    lines = [l.strip() for l in raw_body.splitlines() if l.strip()]
    assert len(lines) > 0
    parsed_any = False
    for line in lines:
        if line.startswith("{"):
            raw_obj = json.loads(line)
            inner = raw_obj.get("message", line)
            obj = json.loads(inner) if isinstance(inner, str) and inner.startswith("{") else raw_obj
            if obj.get("globalUrl") == test_payload["globalUrl"]:
                parsed_any = True
                break
    assert parsed_any, "Expected to find published globalUrl in ntfy json feed"
    envelope = json.loads(lines[-1])
    inner_payload = json.loads(envelope["message"]) if "message" in envelope else envelope
    assert inner_payload.get("globalUrl") == "https://test-node-rendezvous.trycloudflare.com"
    assert inner_payload.get("computerName") == "DESKTOP-TEST-NODE"
