# mirrordroid/desktop_sender/sender.py
# Real-time WebRTC Screen Broadcaster and Secure Remote Input Injection Engine.

import argparse
import asyncio
import base64
import ctypes
import json
import logging
import os
import struct
import sys
import threading
import time
from typing import Optional, Set
import av
from av import VideoFrame
import mss
import numpy as np
import websockets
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


def ensure_default_desktop():
    """
    Binds the current process to the interactive Windows station (WinSta0)
    and the current thread to the interactive desktop (Default).
    Also sets per-monitor DPI awareness so cursor coordinates match screen pixels 1:1.
    """
    if sys.platform == "win32":
        try:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    ctypes.windll.user32.SetProcessDPIAware()
                except Exception:
                    pass

            user32 = ctypes.windll.user32
            # 1. Bind Process Window Station to interactive WinSta0
            hwinsta = user32.OpenWindowStationW("WinSta0", False, 0x037F)
            if hwinsta:
                user32.SetProcessWindowStation(hwinsta)
            # 2. Bind Thread Desktop to interactive Default
            h_default = user32.OpenDesktopW("Default", 0, False, 0x01FF)
            if h_default:
                user32.SetThreadDesktop(h_default)
        except Exception as e:
            logger.warning(f"Failed to bind process/thread desktop: {e}")


# Ensure window station & desktop are bound immediately at module import
ensure_default_desktop()

mouse = MouseController()
keyboard = KeyboardController()

# Win32 Mouse Event Constants
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000

# Windows SendInput structure definitions (required for DirectX/DirectInput games like Roblox)
if sys.platform == "win32":
    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", ctypes.c_long),
            ("dy", ctypes.c_long),
            ("mouseData", ctypes.c_ulong),
            ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class DUMMYUNIONNAME(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [
            ("type", ctypes.c_ulong),
            ("u", DUMMYUNIONNAME),
        ]

    try:
        SendInput = ctypes.windll.user32.SendInput
        SendInput.argtypes = (ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int)
        SendInput.restype = ctypes.c_uint
    except Exception as e:
        logger.warning(f"Failed to bind SendInput: {e}")


def win32_simulate_scroll(dx: float, dy: float, x: Optional[int] = None, y: Optional[int] = None):
    """
    Simulates high-precision mouse wheel scroll events recognized by Windows Shell,
    browsers, and DirectX / DirectInput games like Roblox.
    Uses SendInput with proper desktop binding and falls back to mouse_event.
    """
    ensure_default_desktop()
    if sys.platform != "win32":
        if x is not None and y is not None:
            mouse.position = (x, y)
        if dx != 0 or dy != 0:
            mouse.scroll(int(round(dx)), int(round(dy)))
        return

    try:
        user32 = ctypes.windll.user32
        sw = max(1, user32.GetSystemMetrics(0))
        sh = max(1, user32.GetSystemMetrics(1))

        # Determine target cursor position
        if x is not None and y is not None:
            target_x = max(0, min(sw - 1, int(round(x))))
            target_y = max(0, min(sh - 1, int(round(y))))
            user32.SetCursorPos(target_x, target_y)
        else:
            class POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            target_x = max(0, min(sw - 1, pt.x))
            target_y = max(0, min(sh - 1, pt.y))

        abs_x = int(round(target_x * 65535.0 / max(1, sw - 1)))
        abs_y = int(round(target_y * 65535.0 / max(1, sh - 1)))

        clamped_dy = max(-50.0, min(50.0, float(dy)))
        clamped_dx = max(-50.0, min(50.0, float(dx)))
        wheel_delta_y = int(round(clamped_dy * 120))
        wheel_delta_x = int(round(clamped_dx * 120))

        # Vertical wheel injection via SendInput (Roblox / games / modern apps)
        if wheel_delta_y != 0:
            inp_y = INPUT()
            inp_y.type = 0  # INPUT_MOUSE
            inp_y.mi.dx = abs_x
            inp_y.mi.dy = abs_y
            inp_y.mi.mouseData = ctypes.c_ulong(wheel_delta_y & 0xFFFFFFFF).value
            inp_y.mi.dwFlags = MOUSEEVENTF_WHEEL | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE
            inp_y.mi.time = 0
            inp_y.mi.dwExtraInfo = 0
            user32.SendInput(1, ctypes.byref(inp_y), ctypes.sizeof(INPUT))
            user32.mouse_event(MOUSEEVENTF_WHEEL | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE, abs_x, abs_y, wheel_delta_y, 0)

        # Horizontal wheel injection via SendInput
        if wheel_delta_x != 0:
            inp_x = INPUT()
            inp_x.type = 0  # INPUT_MOUSE
            inp_x.mi.dx = abs_x
            inp_x.mi.dy = abs_y
            inp_x.mi.mouseData = ctypes.c_ulong(wheel_delta_x & 0xFFFFFFFF).value
            inp_x.mi.dwFlags = MOUSEEVENTF_HWHEEL | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE
            inp_x.mi.time = 0
            inp_x.mi.dwExtraInfo = 0
            user32.SendInput(1, ctypes.byref(inp_x), ctypes.sizeof(INPUT))
            user32.mouse_event(MOUSEEVENTF_HWHEEL | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE, abs_x, abs_y, wheel_delta_x, 0)

    except Exception as e:
        logger.warning(f"win32_simulate_scroll error: {e}")


def win32_simulate_click(x: Optional[int], y: Optional[int], button: str = "left", count: int = 1):
    """
    Simulates high-precision, human-timed Win32 mouse clicks that are 100% recognized
    by Windows Shell (explorer.exe), WinUI, WPF, and legacy Win32 controls without drops.
    Binds thread to default desktop and uses MOUSEEVENTF_ABSOLUTE for guaranteed delivery.
    """
    ensure_default_desktop()
    if sys.platform != "win32":
        if x is not None and y is not None:
            mouse.position = (x, y)
        btn = Button.left if button == "left" else (Button.right if button == "right" else Button.middle)
        for i in range(count):
            mouse.press(btn)
            time.sleep(0.025)
            mouse.release(btn)
            if i < count - 1:
                time.sleep(0.060)
        return

    try:
        user32 = ctypes.windll.user32
        sw = max(1, user32.GetSystemMetrics(0))
        sh = max(1, user32.GetSystemMetrics(1))

        down_flag = MOUSEEVENTF_LEFTDOWN if button == "left" else (MOUSEEVENTF_RIGHTDOWN if button == "right" else MOUSEEVENTF_MIDDLEDOWN)
        up_flag = MOUSEEVENTF_LEFTUP if button == "left" else (MOUSEEVENTF_RIGHTUP if button == "right" else MOUSEEVENTF_MIDDLEUP)

        if x is not None and y is not None:
            target_x = max(0, min(sw - 1, int(round(x))))
            target_y = max(0, min(sh - 1, int(round(y))))
            user32.SetCursorPos(target_x, target_y)
            abs_x = int(round(target_x * 65535.0 / max(1, sw - 1)))
            abs_y = int(round(target_y * 65535.0 / max(1, sh - 1)))
            move_flag = MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE
        else:
            abs_x = 0
            abs_y = 0
            move_flag = 0

        for i in range(count):
            user32.mouse_event(move_flag | down_flag, abs_x, abs_y, 0, 0)
            time.sleep(0.035)
            user32.mouse_event(move_flag | up_flag, abs_x, abs_y, 0, 0)
            if i < count - 1:
                time.sleep(0.050)
        logger.info(f"Simulated click successful: {button} x{count} at ({x}, {y})")
    except Exception as e:
        logger.warning(f"win32_simulate_click error: {e}")


def dispatch_click_async(x: Optional[int], y: Optional[int], button: str = "left", count: int = 1):
    """Dispatches click simulation in a daemon thread so it never delays WebRTC video encoding."""
    threading.Thread(target=win32_simulate_click, args=(x, y, button, count), daemon=True).start()


async def sync_cursor_loop(channel, ws, screen_width: int, screen_height: int):
    """
    Streams the host Windows cursor position to mobile clients (approx 30 Hz).
    Enables mobile users to see the exact mouse indicator moving smoothly in real-time.
    """
    if sys.platform != "win32" or screen_width <= 0 or screen_height <= 0:
        return

    user32 = ctypes.windll.user32

    class POINT(ctypes.Structure):
        _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

    pt = POINT()
    last_norm_x, last_norm_y = -1.0, -1.0

    while True:
        try:
            await asyncio.sleep(0.033)  # ~30 updates/sec
            is_ch_open = channel and getattr(channel, "readyState", "") == "open"
            is_ws_open = ws and getattr(ws, "open", False)
            if not is_ch_open and not is_ws_open:
                if channel and getattr(channel, "readyState", "") in ("closed", "closing"):
                    break
                continue

            if user32.GetCursorPos(ctypes.byref(pt)):
                norm_x = round(max(0.0, min(1.0, pt.x / float(screen_width))), 4)
                norm_y = round(max(0.0, min(1.0, pt.y / float(screen_height))), 4)
                if abs(norm_x - last_norm_x) > 0.001 or abs(norm_y - last_norm_y) > 0.001:
                    last_norm_x, last_norm_y = norm_x, norm_y
                    payload = json.dumps({
                        "type": "cursor_pos",
                        "x": norm_x,
                        "y": norm_y
                    })
                    if is_ch_open:
                        channel.send(payload)
                    elif is_ws_open:
                        await ws.send(payload)
        except asyncio.CancelledError:
            break
        except Exception:
            await asyncio.sleep(0.1)

# Track held inputs for emergency release on session termination or permission downgrade
HELD_MOUSE_BUTTONS: Set[Button] = set()
HELD_KEYS: Set[str] = set()


def release_all_inputs():
    """Safety mechanism: releases all currently held mouse buttons and keys."""
    global HELD_MOUSE_BUTTONS, HELD_KEYS
    try:
        if sys.platform == "win32":
            try:
                ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTUP | MOUSEEVENTF_RIGHTUP | MOUSEEVENTF_MIDDLEUP, 0, 0, 0, 0)
            except Exception:
                pass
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


class ScreenCaptureTrack(VideoStreamTrack):
    """
    Captures the primary monitor using mss with automatic Win32 GDI DIB fallback,
    producing smooth, real-time, low-latency video frames via WebRTC without black screens.
    """
    def __init__(self, fps: int = 45, scale_factor: float = 1.0, max_stream_width: int = 1280):
        super().__init__()
        self.fps = max(1, min(60, fps))
        self.frame_interval = 1.0 / self.fps
        ensure_default_desktop()
        self.sct: Optional[mss.MSS] = None
        self._init_capturer()

        self.last_capture_time = 0.0
        self._last_good_frame: Optional[VideoFrame] = None
        self._consecutive_errors = 0

    def _init_capturer(self):
        """Initializes or re-initializes mss screen capturer after errors."""
        ensure_default_desktop()
        try:
            if self.sct:
                try:
                    self.sct.close()
                except Exception:
                    pass
            self.sct = mss.MSS()
            self.monitor = self.sct.monitors[1] if len(self.sct.monitors) > 1 else self.sct.monitors[0]
            self.width = self.monitor["width"]
            self.height = self.monitor["height"]
        except Exception as e:
            logger.warning(f"mss initialization error: {e}, falling back to system metrics")
            if sys.platform == "win32":
                user32 = ctypes.windll.user32
                self.width = user32.GetSystemMetrics(0)
                self.height = user32.GetSystemMetrics(1)
            else:
                self.width, self.height = 1280, 720
            self.monitor = {"left": 0, "top": 0, "width": self.width, "height": self.height}

        max_stream_width = 1920
        if self.width > max_stream_width:
            ratio = max_stream_width / float(self.width)
            self.stream_width = int(max_stream_width) & ~1
            self.stream_height = max(2, int(round(self.height * ratio)) & ~1)
        else:
            self.stream_width = int(self.width) & ~1
            self.stream_height = int(self.height) & ~1

    def _grab_gdi_fallback(self) -> Optional[np.ndarray]:
        """Direct Win32 GDI DIB capture fallback when mss fails in detached subprocesses."""
        if sys.platform != "win32":
            return None
        try:
            user32 = ctypes.windll.user32
            gdi32 = ctypes.windll.gdi32
            w = self.width
            h = self.height
            hdc_screen = user32.GetDC(0)
            if not hdc_screen:
                return None
            hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
            hbm = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
            gdi32.SelectObject(hdc_mem, hbm)
            gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, 0, 0, 0x00CC0020)
            bmi = ctypes.create_string_buffer(40)
            struct.pack_into('<IiiHHIIIIII', bmi, 0, 40, w, -h, 1, 32, 0, w * h * 4, 0, 0, 0, 0)
            buf = bytearray(w * h * 4)
            ctypes_buf = (ctypes.c_char * len(buf)).from_buffer(buf)
            gdi32.GetDIBits(hdc_mem, hbm, 0, h, ctypes_buf, bmi, 0)
            gdi32.DeleteObject(hbm)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(0, hdc_screen)
            return np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 4))
        except Exception as e:
            logger.warning(f"GDI fallback capture failed: {e}")
            return None

    def grab_raw_np(self) -> Optional[np.ndarray]:
        """Grabs raw BGRA numpy frame from active desktop with automatic capturer recovery."""
        ensure_default_desktop()
        try:
            if self.sct:
                raw_img = self.sct.grab(self.monitor)
                return np.frombuffer(raw_img.raw, dtype=np.uint8).reshape((raw_img.height, raw_img.width, 4))
            return self._grab_gdi_fallback()
        except Exception:
            self._init_capturer()
            return self._grab_gdi_fallback()

    def stop(self):
        """Releases screen capture resources cleanly when track stops."""
        try:
            super().stop()
        except Exception:
            pass
        if self.sct:
            try:
                self.sct.close()
            except Exception:
                pass
            self.sct = None

    async def recv(self):
        # Precise framerate pacing
        now = time.perf_counter()
        elapsed = now - self.last_capture_time
        if elapsed < self.frame_interval:
            await asyncio.sleep(self.frame_interval - elapsed)
        self.last_capture_time = time.perf_counter()

        pts, time_base = await self.next_timestamp()

        def _capture_and_reformat():
            img_np = self.grab_raw_np()
            if img_np is None:
                raise RuntimeError("No capturer available")
            raw_frame = VideoFrame.from_ndarray(img_np, format="bgra")
            return raw_frame.reformat(width=self.stream_width, height=self.stream_height, format="yuv420p")

        # Capture raw frame buffer (BGRA) and convert/scale in executor so asyncio RTP sending is never stalled
        frame = None
        try:
            loop = asyncio.get_running_loop()
            frame = await loop.run_in_executor(None, _capture_and_reformat)
            self._last_good_frame = frame
            self._consecutive_errors = 0
        except Exception as e:
            self._consecutive_errors += 1
            if self._consecutive_errors in (1, 10, 50):
                logger.warning(f"Screen capture exception ({self._consecutive_errors}x): {e}")

            # Try GDI direct fallback on mss failure
            gdi_np = self._grab_gdi_fallback()
            if gdi_np is not None:
                try:
                    raw_frame = VideoFrame.from_ndarray(gdi_np, format="bgra")
                    frame = raw_frame.reformat(width=self.stream_width, height=self.stream_height, format="yuv420p")
                    self._last_good_frame = frame
                    self._consecutive_errors = 0
                except Exception:
                    frame = None

            # Re-init mss capturer if consecutive errors persist
            if frame is None and self._consecutive_errors % 10 == 0:
                self._init_capturer()

            # If capture dropped for this tick, keep the last good frame instead of blanking to black
            if frame is None and self._last_good_frame is not None:
                frame = self._last_good_frame

            # Ultimate fallback if no frame has ever been captured yet: generate a branded test frame
            if frame is None:
                test_np = np.full((self.stream_height, self.stream_width, 3), (35, 25, 20), dtype=np.uint8)
                raw_frame = VideoFrame.from_ndarray(test_np, format="bgr24")
                frame = raw_frame.reformat(width=self.stream_width, height=self.stream_height, format="yuv420p")

        frame.pts = pts
        frame.time_base = time_base
        return frame


class InputController:
    """
    Handles remote input events with explicit permission gating, boundary clamping,
    and rate-limiting protection.
    """
    SPECIAL_KEY_MAP = {
        "backspace": Key.backspace,
        "enter": Key.enter,
        "return": Key.enter,
        "tab": Key.tab,
        "escape": Key.esc,
        "esc": Key.esc,
        "space": Key.space,
        "delete": Key.delete,
        "del": Key.delete,
        "up": Key.up,
        "down": Key.down,
        "left": Key.left,
        "right": Key.right,
        "home": Key.home,
        "end": Key.end,
        "pageup": Key.page_up,
        "pagedown": Key.page_down,
        "win": Key.cmd,
        "cmd": Key.cmd,
        "meta": Key.cmd,
        "ctrl": Key.ctrl,
        "control": Key.ctrl,
        "alt": Key.alt,
        "shift": Key.shift,
        "f1": Key.f1,
        "f2": Key.f2,
        "f3": Key.f3,
        "f4": Key.f4,
        "f5": Key.f5,
        "f6": Key.f6,
        "f7": Key.f7,
        "f8": Key.f8,
        "f9": Key.f9,
        "f10": Key.f10,
        "f11": Key.f11,
        "f12": Key.f12,
    }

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

    def _tap_special_key(self, key_name: str):
        mapped = self.SPECIAL_KEY_MAP.get(str(key_name or "").strip().lower())
        if mapped is not None:
            keyboard.press(mapped)
            keyboard.release(mapped)

    def _type_text_chunk(self, text: str):
        if not text:
            return
        normalized = text[:500].replace("\r\n", "\n").replace("\r", "\n")
        for idx, segment in enumerate(normalized.split("\n")):
            if idx > 0:
                self._tap_special_key("enter")
            if segment:
                parts = segment.split("\t")
                for p_idx, part in enumerate(parts):
                    if p_idx > 0:
                        self._tap_special_key("tab")
                    if part:
                        keyboard.type(part)

    def _execute_hotkey(self, keys):
        if not isinstance(keys, list) or not keys or len(keys) > 4:
            return
        resolved = []
        for raw in keys:
            token = str(raw or "").strip().lower()
            if not token:
                continue
            if token in self.SPECIAL_KEY_MAP:
                resolved.append(self.SPECIAL_KEY_MAP[token])
            elif len(token) == 1:
                resolved.append(token)
        if not resolved:
            return
        pressed = []
        try:
            for k in resolved:
                keyboard.press(k)
                pressed.append(k)
        finally:
            for k in reversed(pressed):
                try:
                    keyboard.release(k)
                except Exception:
                    pass

    def _send_win32_mouse_input(self, flags: int, abs_x: int = 0, abs_y: int = 0):
        """Sends a mouse input event via Win32 SendInput on the active desktop."""
        ensure_default_desktop()
        inp = INPUT()
        inp.type = 0  # INPUT_MOUSE
        inp.mi.dx = abs_x
        inp.mi.dy = abs_y
        inp.mi.mouseData = 0
        inp.mi.dwFlags = flags
        inp.mi.time = 0
        inp.mi.dwExtraInfo = 0
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def _release_held_button(self, target_btn: Button, up_flag: int):
        """Releases a tracked held mouse button before dispatching a fresh click."""
        if target_btn not in HELD_MOUSE_BUTTONS:
            return
        try:
            if sys.platform == "win32":
                self._send_win32_mouse_input(up_flag)
            else:
                mouse.release(target_btn)
        except Exception:
            pass
        HELD_MOUSE_BUTTONS.discard(target_btn)

    def handle_command(self, cmd: dict):
        if self.permission != "control":
            # Gated: Session is view-only, drop input command silently
            return

        # Rate limiter (max 300 events/sec for fluid trackpad gesture movement)
        now = time.time()
        if now - self._last_event_time > 1.0:
            self._last_event_time = now
            self._event_count = 0
        self._event_count += 1
        if self._event_count > 300:
            return

        msg_type = cmd.get("type")
        if not msg_type:
            return

        try:
            if msg_type == "move_rel":
                dx = float(cmd.get("dx", 0.0))
                dy = float(cmd.get("dy", 0.0))
                dx = max(-150.0, min(150.0, dx))
                dy = max(-150.0, min(150.0, dy))
                mouse.move(int(round(dx)), int(round(dy)))
                return
            # Coordinate normalization and bounding box clamping [0.0, 1.0]
            target_x, target_y = None, None
            if "x" in cmd and "y" in cmd and cmd["x"] is not None and cmd["y"] is not None:
                try:
                    norm_x = max(0.0, min(1.0, float(cmd["x"])))
                    norm_y = max(0.0, min(1.0, float(cmd["y"])))
                    target_x = max(0, min(self.width - 1, int(norm_x * self.width)))
                    target_y = max(0, min(self.height - 1, int(norm_y * self.height)))
                except Exception:
                    pass

            has_coords = target_x is not None and target_y is not None
            abs_x = int(round(target_x * 65535.0 / max(1, self.width - 1))) if has_coords else 0
            abs_y = int(round(target_y * 65535.0 / max(1, self.height - 1))) if has_coords else 0
            move_flag = (MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE) if has_coords else 0

            if msg_type == "mouse_button":
                btn_name = str(cmd.get("button", "left")).lower()
                action = str(cmd.get("action", "click")).lower()
                target_btn = Button.left if btn_name == "left" else (Button.right if btn_name == "right" else Button.middle)
                down_flag = MOUSEEVENTF_LEFTDOWN if btn_name == "left" else (MOUSEEVENTF_RIGHTDOWN if btn_name == "right" else MOUSEEVENTF_MIDDLEDOWN)
                up_flag = MOUSEEVENTF_LEFTUP if btn_name == "left" else (MOUSEEVENTF_RIGHTUP if btn_name == "right" else MOUSEEVENTF_MIDDLEUP)

                if has_coords:
                    if sys.platform == "win32":
                        ensure_default_desktop()
                        ctypes.windll.user32.SetCursorPos(target_x, target_y)
                    else:
                        mouse.position = (target_x, target_y)

                if action == "down":
                    if sys.platform == "win32":
                        self._send_win32_mouse_input(move_flag | down_flag, abs_x, abs_y)
                    else:
                        mouse.press(target_btn)
                    HELD_MOUSE_BUTTONS.add(target_btn)
                elif action == "up":
                    if sys.platform == "win32":
                        self._send_win32_mouse_input(move_flag | up_flag, abs_x, abs_y)
                    else:
                        mouse.release(target_btn)
                    HELD_MOUSE_BUTTONS.discard(target_btn)
                elif action == "click":
                    self._release_held_button(target_btn, up_flag)
                    dispatch_click_async(target_x, target_y, button=btn_name, count=1)
                elif action == "double_click":
                    self._release_held_button(target_btn, up_flag)
                    dispatch_click_async(target_x, target_y, button=btn_name, count=2)
                return

            if msg_type == "scroll":
                raw_dy = float(cmd.get("dy", 0.0))
                raw_dx = float(cmd.get("dx", 0.0))
                win32_simulate_scroll(raw_dx, raw_dy, target_x, target_y)
                return

            if msg_type == "down":
                if sys.platform == "win32":
                    if has_coords:
                        ensure_default_desktop()
                        ctypes.windll.user32.SetCursorPos(target_x, target_y)
                    self._send_win32_mouse_input(move_flag | MOUSEEVENTF_LEFTDOWN, abs_x, abs_y)
                else:
                    if has_coords:
                        mouse.position = (target_x, target_y)
                    mouse.press(Button.left)
                HELD_MOUSE_BUTTONS.add(Button.left)
            elif msg_type == "move":
                if not has_coords:
                    return
                if sys.platform == "win32":
                    ensure_default_desktop()
                    ctypes.windll.user32.SetCursorPos(target_x, target_y)
                    self._send_win32_mouse_input(MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_MOVE, abs_x, abs_y)
                else:
                    mouse.position = (target_x, target_y)
            elif msg_type == "up":
                if sys.platform == "win32":
                    if has_coords:
                        ensure_default_desktop()
                        ctypes.windll.user32.SetCursorPos(target_x, target_y)
                    self._send_win32_mouse_input(move_flag | MOUSEEVENTF_LEFTUP, abs_x, abs_y)
                else:
                    if has_coords:
                        mouse.position = (target_x, target_y)
                    mouse.release(Button.left)
                HELD_MOUSE_BUTTONS.discard(Button.left)
            elif msg_type == "click":
                self._release_held_button(Button.left, MOUSEEVENTF_LEFTUP)
                dispatch_click_async(target_x, target_y, button="left", count=1)
            elif msg_type == "double_click":
                self._release_held_button(Button.left, MOUSEEVENTF_LEFTUP)
                dispatch_click_async(target_x, target_y, button="left", count=2)
            elif msg_type == "right_click":
                self._release_held_button(Button.left, MOUSEEVENTF_LEFTUP)
                dispatch_click_async(target_x, target_y, button="right", count=1)
            elif msg_type == "middle_click":
                dispatch_click_async(target_x, target_y, button="middle", count=1)
            elif msg_type == "scroll":
                raw_dy = float(cmd.get("dy", 0.0))
                raw_dx = float(cmd.get("dx", 0.0))
                win32_simulate_scroll(raw_dx, raw_dy, target_x, target_y)
            elif msg_type == "key":
                char = cmd.get("key")
                if char and isinstance(char, str) and len(char) <= 10:
                    keyboard.type(char)
            elif msg_type == "text":
                txt = cmd.get("text")
                if isinstance(txt, str) and txt:
                    self._type_text_chunk(txt)
            elif msg_type == "special_key":
                key_name = cmd.get("key")
                if isinstance(key_name, str) and key_name:
                    self._tap_special_key(key_name)
            elif msg_type == "hotkey":
                self._execute_hotkey(cmd.get("keys"))
            elif msg_type == "system_power":
                action = str(cmd.get("action", "")).lower()
                if action == "lock":
                    if sys.platform == "win32":
                        ctypes.windll.user32.LockWorkStation()
                elif action == "show_desktop":
                    self._execute_hotkey(["cmd", "d"])
                elif action == "task_manager":
                    self._execute_hotkey(["ctrl", "shift", "esc"])
                elif action == "minimize_all":
                    self._execute_hotkey(["cmd", "m"])
                elif action == "close_window":
                    self._execute_hotkey(["alt", "f4"])
                elif action == "restart":
                    if sys.platform == "win32":
                        os.system("shutdown /r /t 3")
                elif action == "shutdown":
                    if sys.platform == "win32":
                        os.system("shutdown /s /t 3")
        except Exception as e:
            logger.debug(f"Input execution error: {e}")


async def build_rtc_configuration(ice_servers_config) -> RTCConfiguration:
    """Builds RTCConfiguration supporting fast Google/Cloudflare STUN and configured TURN relay."""
    rtc_servers = []

    if isinstance(ice_servers_config, list) and len(ice_servers_config) > 0:
        for entry in ice_servers_config:
            if isinstance(entry, dict):
                urls = entry.get("urls")
                if isinstance(urls, str):
                    urls = [urls]
                username = entry.get("username")
                credential = entry.get("credential")
                if urls:
                    rtc_servers.append(RTCIceServer(urls=urls, username=username, credential=credential))

    if not rtc_servers:
        # Fast global STUN clusters (symmetric 4G CGNAT automatically uses WS frame relay without dead-TURN stall)
        rtc_servers.append(RTCIceServer(urls=[
            "stun:stun.l.google.com:19302",
            "stun:stun1.l.google.com:19302",
            "stun:stun2.l.google.com:19302",
            "stun:stun.cloudflare.com:3478",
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

                # Send automatic screen resolution info immediately to signaling server
                await ws.send(json.dumps({
                    "type": "screen_info",
                    "width": track.width,
                    "height": track.height,
                    "stream_width": track.stream_width,
                    "stream_height": track.stream_height
                }))

                input_controller = InputController(track.width, track.height, permission=permission)

                cursor_sync_task: Optional[asyncio.Task] = None

                # DataChannel for Control and Telemetry
                channel = pc.createDataChannel("control")

                @channel.on("open")
                def on_channel_open():
                    nonlocal cursor_sync_task
                    logger.info("Control DataChannel OPEN. Ready for telemetry / input.")
                    channel.send(json.dumps({
                        "type": "status",
                        "permission": input_controller.permission,
                        "resolution": {"width": track.width, "height": track.height}
                    }))
                    channel.send(json.dumps({
                        "type": "screen_info",
                        "width": track.width,
                        "height": track.height
                    }))
                    cursor_sync_task = asyncio.create_task(sync_cursor_loop(channel, ws, track.width, track.height))

                @channel.on("close")
                def on_channel_close():
                    nonlocal cursor_sync_task
                    if cursor_sync_task and not cursor_sync_task.done():
                        cursor_sync_task.cancel()

                @channel.on("message")
                def on_channel_message(message):
                    try:
                        cmd = json.loads(message)
                        if cmd.get("type") == "ping":
                            channel.send(json.dumps({"type": "pong", "time": time.time()}))
                            return
                        if cmd.get("type") == "get_screen_info":
                            channel.send(json.dumps({
                                "type": "screen_info",
                                "width": track.width,
                                "height": track.height
                            }))
                            return
                        input_controller.handle_command(cmd)
                    except Exception as err:
                        logger.debug(f"DataChannel message parse error: {err}")

                # Monitor ICE Connection State
                @pc.on("iceconnectionstatechange")
                def on_ice_state_change():
                    state = pc.iceConnectionState
                    logger.info(f"ICE Connection State: {state}")
                    if state in ("failed", "disconnected"):
                        logger.warning(f"ICE Connection {state}. Ensuring cellular WS relay stays active.")
                        relay_ack_event.set()
                        if _is_ws_open(ws):
                            asyncio.create_task(ws.send(json.dumps({"type": "ice_state", "state": state})))

                @pc.on("connectionstatechange")
                def on_connection_state_change():
                    logger.info(f"PeerConnection State: {pc.connectionState}")

                def _is_ws_open(sock) -> bool:
                    if hasattr(sock, "state"):
                        return getattr(sock.state, "name", "") == "OPEN"
                    return bool(getattr(sock, "open", False))

                # Signaling candidate forwarding
                @pc.on("icecandidate")
                async def on_local_ice_candidate(candidate):
                    if candidate and _is_ws_open(ws):
                        from aiortc.sdp import candidate_to_sdp
                        cand_str = getattr(candidate, "candidate", None) or f"candidate:{candidate_to_sdp(candidate)}"
                        await ws.send(json.dumps({
                            "type": "candidate",
                            "candidate": {
                                "candidate": cand_str,
                                "sdpMid": candidate.sdpMid,
                                "sdpMLineIndex": candidate.sdpMLineIndex,
                            }
                        }))

                async def process_candidate(c_data):
                    try:
                        cand_raw = c_data.get("candidate")
                        if cand_raw:
                            if cand_raw.startswith("a="):
                                cand_raw = cand_raw[2:]
                            c_obj = candidate_from_sdp(cand_raw)
                            c_obj.sdpMid = c_data.get("sdpMid")
                            c_obj.sdpMLineIndex = c_data.get("sdpMLineIndex")
                            await pc.addIceCandidate(c_obj)
                    except Exception as ce:
                        logger.debug(f"Error adding remote ICE candidate: {ce}")

                relay_task: Optional[asyncio.Task] = None
                relay_ack_event = asyncio.Event()
                relay_ack_event.set()

                async def run_ws_relay():
                    """
                    Streams lightweight, flow-controlled MJPEG frames over WebSocket when WebRTC ICE is checking,
                    failed, or blocked (such as 4G cellular CGNAT symmetric NAT traversal).
                    Encodes off the event loop with adaptive resolution/backpressure so 4G buffers never bloat.
                    Pauses automatically whenever direct WebRTC P2P connects.
                    """
                    logger.info("Initializing adaptive WebSocket Screen Relay fallback (for 4G/CGNAT traversal)...")
                    codec = None
                    codec_lock = threading.Lock()
                    try:
                        src_w = max(2, int(track.width))
                        src_h = max(2, int(track.height))
                        scale_w = min(960, src_w) & ~1
                        scale_h = max(2, int(round(src_h * (scale_w / float(src_w)))) & ~1)
                        codec = av.CodecContext.create('mjpeg', 'w')
                        codec.width = scale_w
                        codec.height = scale_h
                        codec.pix_fmt = 'yuvj420p'
                        codec.options = {'qscale': '6'}
                        codec.open()
                    except Exception as e:
                        logger.warning(f"Failed to create PyAV MJPEG relay codec: {e}")
                        return

                    def _capture_and_encode_b64() -> Optional[str]:
                        with codec_lock:
                            img_np = track.grab_raw_np()
                            if img_np is None:
                                return None
                            raw_frame = VideoFrame.from_ndarray(img_np, format="bgra")
                            scaled = raw_frame.reformat(width=codec.width, height=codec.height, format="yuvj420p")
                            packets = codec.encode(scaled)
                            data_bytes = b"".join(bytes(p) for p in packets)
                            if not data_bytes:
                                return None
                            return base64.b64encode(data_bytes).decode('ascii')

                    min_fps = 6.0
                    max_fps = 24.0
                    relay_fps = 18.0
                    frame_seq = 0
                    consecutive_timeouts = 0

                    # Start immediately without pause so mobile viewer sees live desktop at once
                    await asyncio.sleep(0.05)

                    try:
                        while _is_ws_open(ws):
                            if pc and pc.iceConnectionState in ("connected", "completed"):
                                await asyncio.sleep(0.5)
                                continue

                            # Adaptive backpressure: wait for frame_ack so slow 4G links never pile up frames
                            wait_cap = 0.65 if consecutive_timeouts == 0 else min(1.5, 0.65 + 0.35 * consecutive_timeouts)
                            ack_t0 = time.monotonic()
                            try:
                                await asyncio.wait_for(relay_ack_event.wait(), timeout=wait_cap)
                                consecutive_timeouts = 0
                                rtt = time.monotonic() - ack_t0
                                if rtt < 0.09:
                                    relay_fps = min(max_fps, relay_fps + 1.0)
                                elif rtt > 0.22:
                                    relay_fps = max(min_fps, relay_fps - 2.0)
                            except asyncio.TimeoutError:
                                consecutive_timeouts = min(4, consecutive_timeouts + 1)
                                relay_fps = max(min_fps, relay_fps - 2.5)
                            relay_ack_event.clear()

                            if pc and pc.iceConnectionState in ("connected", "completed"):
                                continue

                            t0 = time.monotonic()
                            try:
                                b64 = await asyncio.to_thread(_capture_and_encode_b64)
                                if b64 and _is_ws_open(ws):
                                    frame_seq += 1
                                    await ws.send(json.dumps({
                                        "type": "relay_frame",
                                        "id": frame_seq,
                                        "image": b64,
                                        "w": track.width,
                                        "h": track.height
                                    }))
                            except Exception as e:
                                logger.debug(f"Relay stream encode error: {e}")

                            relay_interval = 1.0 / max(1.0, relay_fps)
                            rem = relay_interval - (time.monotonic() - t0)
                            if rem > 0.005:
                                await asyncio.sleep(rem)
                            else:
                                await asyncio.sleep(0.005)
                    finally:
                        if codec:
                            with codec_lock:
                                try:
                                    codec.close()
                                except Exception:
                                    pass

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
                            if relay_task is None or relay_task.done():
                                relay_task = asyncio.create_task(run_ws_relay())

                    elif msg_type == "auth_error":
                        logger.error(f"Signaling Authentication Refused: {data.get('message')}")
                        if relay_task and not relay_task.done():
                            relay_task.cancel()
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
                        if relay_task is None or relay_task.done():
                            relay_task = asyncio.create_task(run_ws_relay())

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

                        # Start WebSocket Relay Fallback task for 4G CGNAT traversal
                        if relay_task is None or relay_task.done():
                            relay_task = asyncio.create_task(run_ws_relay())

                    elif msg_type == "candidate" and data.get("candidate"):
                        c = data["candidate"]
                        if not remote_description_set:
                            # Buffer until remote description is set
                            ice_candidate_queue.append(c)
                        else:
                            await process_candidate(c)

                    elif msg_type == "frame_ack":
                        relay_ack_event.set()

                    elif msg_type == "control":
                        cmd = data.get("command")
                        if cmd:
                            input_controller.handle_command(cmd)

                    elif msg_type == "get_screen_info":
                        await ws.send(json.dumps({
                            "type": "screen_info",
                            "width": track.width,
                            "height": track.height,
                            "stream_width": track.stream_width,
                            "stream_height": track.stream_height
                        }))

                    elif msg_type == "permission_update":
                        new_perm = data.get("permission", "view")
                        input_controller.set_permission(new_perm)

                    elif msg_type == "session_terminated":
                        reason = data.get("reason", "session ended")
                        logger.warning(f"Session terminated ({reason}). Releasing inputs and exiting.")
                        return

                    elif msg_type == "peer_disconnected":
                        reason = data.get("reason", "peer closed")
                        logger.warning(f"Peer disconnected ({reason}). Releasing inputs and waiting for reconnect...")
                        break

        except (websockets.ConnectionClosedError, ConnectionRefusedError) as e:
            logger.warning(f"Signaling disconnected ({e}). Retrying in {reconnect_delay}s...")
            await asyncio.sleep(reconnect_delay)
        except asyncio.CancelledError:
            logger.info("Sender task cancelled.")
            break
        except Exception as e:
            logger.error(f"Sender unexpected exception: {e}", exc_info=True)
            await asyncio.sleep(reconnect_delay)
        finally:
            if 'cursor_sync_task' in locals() and cursor_sync_task and not cursor_sync_task.done():
                cursor_sync_task.cancel()
            if 'relay_task' in locals() and relay_task and not relay_task.done():
                relay_task.cancel()
            release_all_inputs()
            if 'track' in locals() and track:
                track.stop()
            if pc:
                await pc.close()


def main():
    parser = argparse.ArgumentParser(description="MirrorDroid Desktop WebRTC Sender")
    parser.add_argument("--signaling-url", default=None, help="Full WebSocket signaling URL (ws:// or wss://)")
    parser.add_argument("--host", default=None, help="Signaling Server Host (IP:PORT fallback)")
    parser.add_argument("--session-id", default=None, help="Ephemeral Session ID")
    parser.add_argument("--room", default=None, help="Legacy room code fallback")
    parser.add_argument("--token", default="dev_desktop_token", help="Google ID Token or Dev Token")
    parser.add_argument("--permission", choices=["view", "control"], default="control", help="Remote access permission (view|control)")
    parser.add_argument("--fps", type=int, default=45, help="Target Screen Mirroring FPS (default: 45)")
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
