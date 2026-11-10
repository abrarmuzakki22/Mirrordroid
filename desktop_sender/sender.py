# mirrordroid/desktop_sender/sender.py
# Real-time WebRTC Screen Broadcaster and Secure Remote Input Injection Engine.

import argparse
import asyncio
import json
import logging
import sys
import time
from typing import Optional, Set
import mss
import numpy as np
import websockets
from av import VideoFrame
from aiortc import (
    RTCPeerConnection,
    RTCSessionDescription,
    RTCIceCandidate,
    VideoStreamTrack,
    RTCConfiguration,
    RTCIceServer
)
from aiortc.sdp import candidate_from_sdp
from pynput.mouse import Controller as MouseController, Button
from pynput.keyboard import Controller as KeyboardController, Key

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("MirrorDroid.Sender")

mouse = MouseController()
keyboard = KeyboardController()

# Track held inputs for emergency release on session termination or permission downgrade
HELD_MOUSE_BUTTONS: Set[Button] = set()
HELD_KEYS: Set[str] = set()


def release_all_inputs():
    """Safety mechanism: releases all currently held mouse buttons and keys."""
    global HELD_MOUSE_BUTTONS, HELD_KEYS
    try:
        for btn in list(HELD_MOUSE_BUTTONS):
            try:
                mouse.release(btn)
            except Exception:
                pass
        HELD_MOUSE_BUTTONS.clear()

        for k in list(HELD_KEYS):
            try:
                keyboard.release(k)
            except Exception:
                pass
        HELD_KEYS.clear()
        logger.info("Safety: All held mouse buttons and keyboard keys released.")
    except Exception as e:
        logger.warning(f"Error releasing held inputs: {e}")


def ensure_default_desktop():
    """Binds current thread to the interactive Windows user desktop."""
    if sys.platform == "win32":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            h_default = user32.OpenDesktopW("Default", 0, False, 0x01FF)
            if h_default:
                user32.SetThreadDesktop(h_default)
        except Exception as e:
            logger.warning(f"Failed to bind thread desktop: {e}")


class ScreenCaptureTrack(VideoStreamTrack):
    """
    Captures the primary monitor using mss and streams real-time frames via WebRTC.
    """
    def __init__(self, fps: int = 30, scale_factor: float = 1.0):
        super().__init__()
        self.fps = fps
        self.frame_interval = 1.0 / fps
        ensure_default_desktop()
        self.sct = mss.MSS()
        self.monitor = self.sct.monitors[1]  # Primary monitor
        self.width = self.monitor["width"]
        self.height = self.monitor["height"]
        self.last_capture_time = 0.0

    async def recv(self):
        # Precise framerate pacing
        now = time.time()
        elapsed = now - self.last_capture_time
        if elapsed < self.frame_interval:
            await asyncio.sleep(self.frame_interval - elapsed)
        self.last_capture_time = time.time()

        pts, time_base = await self.next_timestamp()

        # Capture raw frame buffer (BGRA) with fallback protection
        try:
            raw_img = self.sct.grab(self.monitor)
            img_np = np.frombuffer(raw_img.raw, dtype=np.uint8).reshape((raw_img.height, raw_img.width, 4))
            bgr_frame = img_np[:, :, :3]
            frame = VideoFrame.from_ndarray(bgr_frame, format="bgr24")
        except Exception:
            ensure_default_desktop()
            black_np = np.zeros((self.height, self.width, 3), dtype=np.uint8)
            frame = VideoFrame.from_ndarray(black_np, format="bgr24")

        frame.pts = pts
        frame.time_base = time_base
        return frame


class InputController:
    """
    Handles remote input events with explicit permission gating, boundary clamping,
    and rate-limiting protection.
    """
    def __init__(self, width: int, height: int, permission: str = "view"):
        self.width = width
        self.height = height
        self.permission = permission  # "view" or "control"
        self._last_event_time = 0.0
        self._event_count = 0

    def set_permission(self, new_permission: str):
        if self.permission != new_permission:
            logger.info(f"InputController permission updated: {self.permission} -> {new_permission}")
            if new_permission != "control":
                release_all_inputs()
            self.permission = new_permission

    def handle_command(self, cmd: dict):
        if self.permission != "control":
            # Gated: Session is view-only, drop input command silently
            return

        # Simple rate limiter (max 150 events/sec)
        now = time.time()
        if now - self._last_event_time > 1.0:
            self._last_event_time = now
            self._event_count = 0
        self._event_count += 1
        if self._event_count > 150:
            return

        msg_type = cmd.get("type")
        if not msg_type:
            return

        # Coordinate normalization and strict bounding box clamping [0.0, 1.0]
        try:
            norm_x = max(0.0, min(1.0, float(cmd.get("x", 0.0))))
            norm_y = max(0.0, min(1.0, float(cmd.get("y", 0.0))))
            target_x = max(0, min(self.width - 1, int(norm_x * self.width)))
            target_y = max(0, min(self.height - 1, int(norm_y * self.height)))

            if msg_type == "down":
                mouse.position = (target_x, target_y)
                mouse.press(Button.left)
                HELD_MOUSE_BUTTONS.add(Button.left)
            elif msg_type == "move":
                mouse.position = (target_x, target_y)
            elif msg_type == "up":
                mouse.position = (target_x, target_y)
                mouse.release(Button.left)
                HELD_MOUSE_BUTTONS.discard(Button.left)
            elif msg_type == "right_click":
                mouse.position = (target_x, target_y)
                mouse.click(Button.right)
            elif msg_type == "scroll":
                dy = int(cmd.get("dy", 0))
                # Clamp scroll amount
                dy = max(-50, min(50, dy))
                mouse.scroll(0, dy)
            elif msg_type == "key":
                char = cmd.get("key")
                if char and isinstance(char, str) and len(char) <= 10:
                    keyboard.type(char)
        except Exception as e:
            logger.debug(f"Input execution error: {e}")


async def build_rtc_configuration(ice_servers_config) -> RTCConfiguration:
    """Builds RTCConfiguration supporting both STUN and short-lived TURN servers."""
    rtc_servers = []

    if isinstance(ice_servers_config, list) and len(ice_servers_config) > 0:
        for entry in ice_servers_config:
            if isinstance(entry, dict):
                urls = entry.get("urls")
                if isinstance(urls, str):
                    urls = [urls]
                username = entry.get("username")
                credential = entry.get("credential")
                rtc_servers.append(RTCIceServer(urls=urls, username=username, credential=credential))
    else:
        # Default Google STUN fallback
        rtc_servers.append(RTCIceServer(urls=[
            "stun:stun.l.google.com:19302",
            "stun:stun1.l.google.com:19302",
            "stun:stun2.l.google.com:19302",
        ]))

    return RTCConfiguration(iceServers=rtc_servers)


async def run_sender(
    signaling_url: str,
    session_id: str,
    token: str,
    permission: str = "view",
    fps: int = 30,
    ice_servers_json: Optional[str] = None
):
    """
    Main asynchronous sender loop connecting to the signaling server and streaming screen.
    """
    logger.info("=======================================================")
    logger.info(" MirrorDroid Secure WebRTC Sender Initialized")
    logger.info(f" Endpoint:   {signaling_url}")
    logger.info(f" Session ID: {session_id}")
    logger.info(f" Permission: {permission.upper()}")
    logger.info(f" Target FPS: {fps}")
    logger.info("=======================================================")

    ice_config_list = None
    if ice_servers_json:
        try:
            ice_config_list = json.loads(ice_servers_json)
        except Exception as e:
            logger.warning(f"Failed to parse ICE servers JSON: {e}")

    rtc_config = await build_rtc_configuration(ice_config_list)

    reconnect_delay = 2.0
    while True:
        pc: Optional[RTCPeerConnection] = None
        ice_candidate_queue = []
        remote_description_set = False

        try:
            logger.info(f"Connecting to Signaling: {signaling_url}...")
            async with websockets.connect(
                signaling_url,
                ping_interval=15,
                ping_timeout=10,
                max_size=2 * 1024 * 1024
            ) as ws:
                # 1. Send Authentication Handshake
                auth_payload = {
                    "type": "auth",
                    "sessionId": session_id,
                    "token": token,
                    "role": "sender"
                }
                await ws.send(json.dumps(auth_payload))

                # 2. Setup RTCPeerConnection
                pc = RTCPeerConnection(configuration=rtc_config)
                track = ScreenCaptureTrack(fps=fps)
                pc.addTrack(track)

                input_controller = InputController(track.width, track.height, permission=permission)

                # DataChannel for Control and Telemetry
                channel = pc.createDataChannel("control")

                @channel.on("open")
                def on_channel_open():
                    logger.info("Control DataChannel OPEN. Ready for telemetry / input.")
                    channel.send(json.dumps({
                        "type": "status",
                        "permission": input_controller.permission,
                        "resolution": {"width": track.width, "height": track.height}
                    }))

                @channel.on("message")
                def on_channel_message(message):
                    try:
                        cmd = json.loads(message)
                        if cmd.get("type") == "ping":
                            channel.send(json.dumps({"type": "pong", "time": time.time()}))
                            return
                        input_controller.handle_command(cmd)
                    except Exception as err:
                        logger.debug(f"DataChannel message parse error: {err}")

                # Monitor ICE Connection State
                @pc.on("iceconnectionstatechange")
                def on_ice_state_change():
                    logger.info(f"ICE Connection State: {pc.iceConnectionState}")
                    if pc.iceConnectionState == "failed":
                        logger.warning("ICE Connection failed. Peer connection needs restart.")

                @pc.on("connectionstatechange")
                def on_connection_state_change():
                    logger.info(f"PeerConnection State: {pc.connectionState}")

                # Signaling candidate forwarding
                @pc.on("icecandidate")
                async def on_local_ice_candidate(candidate):
                    if candidate and ws.open:
                        await ws.send(json.dumps({
                            "type": "candidate",
                            "candidate": {
                                "candidate": candidate.candidate,
                                "sdpMid": candidate.sdpMid,
                                "sdpMLineIndex": candidate.sdpMLineIndex,
                            }
                        }))

                async def process_candidate(c_data):
                    try:
                        cand_raw = c_data.get("candidate")
                        if cand_raw:
                            c_obj = candidate_from_sdp(cand_raw)
                            c_obj.sdpMid = c_data.get("sdpMid")
                            c_obj.sdpMLineIndex = c_data.get("sdpMLineIndex")
                            await pc.addIceCandidate(c_obj)
                    except Exception as ce:
                        logger.debug(f"Error adding remote ICE candidate: {ce}")

                # 3. Handle Signaling Messages
                async for msg in ws:
                    try:
                        data = json.loads(msg)
                    except Exception:
                        continue

                    msg_type = data.get("type")

                    if msg_type == "auth_success":
                        actual_perm = data.get("permission", permission)
                        input_controller.set_permission(actual_perm)
                        logger.info(f"Signaling Handshake OK. Role: sender, Perm: {actual_perm}")
                        if data.get("counterpartReady") and pc.signalingState == "stable":
                            logger.info("Counterpart ready! Creating SDP Offer...")
                            offer = await pc.createOffer()
                            await pc.setLocalDescription(offer)
                            await ws.send(json.dumps({
                                "type": "offer",
                                "sdp": pc.localDescription.sdp
                            }))

                    elif msg_type == "auth_error":
                        logger.error(f"Signaling Authentication Refused: {data.get('message')}")
                        release_all_inputs()
                        return

                    elif msg_type == "peer_ready":
                        if pc.signalingState == "stable":
                            logger.info("Mobile Peer Connected! Generating WebRTC Offer...")
                            offer = await pc.createOffer()
                            await pc.setLocalDescription(offer)
                            await ws.send(json.dumps({
                                "type": "offer",
                                "sdp": pc.localDescription.sdp
                            }))

                    elif msg_type == "answer":
                        logger.info("Received SDP Answer from Mobile Client.")
                        answer = RTCSessionDescription(sdp=data["sdp"], type=data["type"])
                        await pc.setRemoteDescription(answer)
                        remote_description_set = True
                        logger.info("Remote Description set. Streaming Live!")

                        # Flush queued ICE candidates
                        while ice_candidate_queue:
                            queued_cand = ice_candidate_queue.pop(0)
                            await process_candidate(queued_cand)

                    elif msg_type == "candidate" and data.get("candidate"):
                        c = data["candidate"]
                        if not remote_description_set:
                            # Buffer until remote description is set
                            ice_candidate_queue.append(c)
                        else:
                            await process_candidate(c)

                    elif msg_type == "permission_update":
                        new_perm = data.get("permission", "view")
                        input_controller.set_permission(new_perm)

                    elif msg_type in ("peer_disconnected", "session_terminated"):
                        reason = data.get("reason", "peer closed")
                        logger.warning(f"Session terminated / Peer disconnected ({reason}). Releasing inputs.")
                        release_all_inputs()
                        if pc:
                            await pc.close()
                        return

        except (websockets.ConnectionClosedError, ConnectionRefusedError) as e:
            logger.warning(f"Signaling disconnected ({e}). Retrying in {reconnect_delay}s...")
            release_all_inputs()
            if pc:
                await pc.close()
            await asyncio.sleep(reconnect_delay)
        except asyncio.CancelledError:
            logger.info("Sender task cancelled.")
            release_all_inputs()
            if pc:
                await pc.close()
            break
        except Exception as e:
            logger.error(f"Sender unexpected exception: {e}", exc_info=True)
            release_all_inputs()
            if pc:
                await pc.close()
            await asyncio.sleep(reconnect_delay)


def main():
    parser = argparse.ArgumentParser(description="MirrorDroid Desktop WebRTC Sender")
    parser.add_argument("--signaling-url", default=None, help="Full WebSocket signaling URL (ws:// or wss://)")
    parser.add_argument("--host", default=None, help="Signaling Server Host (IP:PORT fallback)")
    parser.add_argument("--session-id", default=None, help="Ephemeral Session ID")
    parser.add_argument("--room", default=None, help="Legacy room code fallback")
    parser.add_argument("--token", default="dev_desktop_token", help="Google ID Token or Dev Token")
    parser.add_argument("--permission", choices=["view", "control"], default="view", help="Remote access permission (view|control)")
    parser.add_argument("--fps", type=int, default=30, help="Target Screen Mirroring FPS (default: 30)")
    parser.add_argument("--ice-servers", default=None, help="JSON array of ICE servers (STUN/TURN)")
    args = parser.parse_args()

    # Resolve URL and Session ID with legacy compatibility
    signaling_url = args.signaling_url
    if not signaling_url:
        host = args.host or "127.0.0.1:8080"
        signaling_url = f"ws://{host}/v1/signaling"

    session_id = args.session_id or args.room or "mirrordroid_default"

    try:
        asyncio.run(run_sender(
            signaling_url=signaling_url,
            session_id=session_id,
            token=args.token,
            permission=args.permission,
            fps=args.fps,
            ice_servers_json=args.ice_servers
        ))
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received. Shutting down sender...")
    finally:
        release_all_inputs()


if __name__ == "__main__":
    main()
