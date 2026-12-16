# mirrordroid/desktop_sender/sender.py
# Real-time WebRTC Screen Broadcaster and Remote Input Injection Server.

import argparse
import asyncio
import json
import logging
import sys
import time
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
from pynput.mouse import Controller as MouseController, Button
from pynput.keyboard import Controller as KeyboardController

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("MirrorDroid.Sender")

mouse = MouseController()
keyboard = KeyboardController()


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
        except Exception as grab_err:
            ensure_default_desktop()
            black_np = np.zeros((self.height, self.width, 3), dtype=np.uint8)
            frame = VideoFrame.from_ndarray(black_np, format="bgr24")

        frame.pts = pts
        frame.time_base = time_base
        return frame


async def run_sender(signaling_host: str, room_id: str, token: str, fps: int = 30):
    ws_url = f"ws://{signaling_host}/ws?token={token}&role=sender&room={room_id}"
    logger.info(f"Connecting to Signaling Server: {ws_url}")

    while True:
        try:
            async with websockets.connect(ws_url, ping_interval=20, ping_timeout=10) as ws:
                logger.info(f"Registered in Room '{room_id}' as SENDER. Awaiting Mobile Client...")

                config = RTCConfiguration(iceServers=[
                    RTCIceServer(urls=[
                        "stun:stun.l.google.com:19302",
                        "stun:stun1.l.google.com:19302",
                        "stun:stun2.l.google.com:19302",
                        "stun:stun3.l.google.com:19302",
                        "stun:stun4.l.google.com:19302",
                    ]),
                ])
                pc = RTCPeerConnection(configuration=config)
                track = ScreenCaptureTrack(fps=fps)
                pc.addTrack(track)

                # Remote Touch / Mouse Control DataChannel
                channel = pc.createDataChannel("control")

                @channel.on("open")
                def on_channel_open():
                    logger.info("Control DataChannel OPEN! Mobile touch control active.")

                @channel.on("message")
                def on_message(message):
                    try:
                        cmd = json.loads(message)
                        msg_type = cmd.get("type")

                        if msg_type == "ping":
                            channel.send(json.dumps({"type": "pong"}))
                            return

                        # Translate normalized 0.0-1.0 coordinate to actual laptop pixel
                        norm_x = float(cmd.get("x", 0.0))
                        norm_y = float(cmd.get("y", 0.0))
                        target_x = int(norm_x * track.width)
                        target_y = int(norm_y * track.height)

                        if msg_type == "down":
                            mouse.position = (target_x, target_y)
                            mouse.press(Button.left)
                        elif msg_type == "move":
                            mouse.position = (target_x, target_y)
                        elif msg_type == "up":
                            mouse.position = (target_x, target_y)
                            mouse.release(Button.left)
                        elif msg_type == "right_click":
                            mouse.position = (target_x, target_y)
                            mouse.click(Button.right)
                        elif msg_type == "scroll":
                            dy = int(cmd.get("dy", 0))
                            mouse.scroll(0, dy)
                        elif msg_type == "key":
                            char = cmd.get("key")
                            if char:
                                keyboard.type(char)
                    except Exception as err:
                        logger.error(f"Error executing remote control command: {err}")

                @pc.on("icecandidate")
                async def on_ice_candidate(candidate):
                    if candidate:
                        await ws.send(json.dumps({
                            "type": "candidate",
                            "candidate": {
                                "candidate": candidate.candidate,
                                "sdpMid": candidate.sdpMid,
                                "sdpMLineIndex": candidate.sdpMLineIndex,
                            }
                        }))

                # Signaling event loop
                async for msg in ws:
                    data = json.loads(msg)
                    msg_type = data.get("type")

                    if msg_type in ("room_joined", "peer_ready"):
                        # If receiver is ready and we are stable, initiate SDP Offer
                        if (data.get("counterpartReady") or msg_type == "peer_ready") and pc.signalingState == "stable":
                            logger.info("Mobile Receiver detected! Generating WebRTC SDP Offer...")
                            offer = await pc.createOffer()
                            await pc.setLocalDescription(offer)
                            await ws.send(json.dumps({
                                "type": "offer",
                                "sdp": pc.localDescription.sdp
                            }))

                    elif msg_type == "answer":
                        logger.info("Received SDP Answer from Mobile! WebRTC P2P Handshake finalizing...")
                        answer = RTCSessionDescription(sdp=data["sdp"], type=data["type"])
                        await pc.setRemoteDescription(answer)
                        logger.info("STREAMING LIVE to Mobile!")

                    elif msg_type == "candidate" and data.get("candidate"):
                        c = data["candidate"]
                        if isinstance(c, dict) and c.get("candidate"):
                            from aiortc.sdp import candidate_from_sdp
                            try:
                                cand_obj = candidate_from_sdp(c["candidate"])
                                cand_obj.sdpMid = c.get("sdpMid")
                                cand_obj.sdpMLineIndex = c.get("sdpMLineIndex")
                                await pc.addIceCandidate(cand_obj)
                            except Exception as ce:
                                logger.debug(f"Candidate parsing ignored: {ce}")

                    elif msg_type == "peer_disconnected":
                        logger.warning("Mobile peer disconnected. Resetting PeerConnection...")
                        await pc.close()
                        break

        except (websockets.ConnectionClosedError, ConnectionRefusedError) as e:
            logger.warning(f"Signaling connection lost ({e}). Retrying in 2 seconds...")
            await asyncio.sleep(2.0)
        except Exception as e:
            logger.error(f"Unexpected error: {e}", exc_info=True)
            await asyncio.sleep(2.0)


def main():
    parser = argparse.ArgumentParser(description="MirrorDroid Desktop WebRTC Sender")
    parser.add_argument("--host", default="127.0.0.1:8080", help="Signaling Server Host (IP:PORT)")
    parser.add_argument("--room", default="mirrordroid_default", help="Room Code / Pairing Key")
    parser.add_argument("--token", default="dev_token_lan", help="Google ID Token or Dev Token")
    parser.add_argument("--fps", type=int, default=30, help="Target Screen Mirroring FPS (default: 30)")
    args = parser.parse_args()

    print("=======================================================")
    print(" MirrorDroid Desktop WebRTC Sender")
    print(f" Target Signaling: ws://{args.host}")
    print(f" Room Code:        {args.room}")
    print(f" Target FPS:       {args.fps}")
    print("=======================================================")

    asyncio.run(run_sender(args.host, args.room, args.token, args.fps))


if __name__ == "__main__":
    main()
