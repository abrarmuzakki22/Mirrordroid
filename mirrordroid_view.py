# mirrordroid_view.py
# Phase 2 CLI entry point: Real-time screen mirroring GUI.
# Pushes the MirrorDroid server, forwards sockets, connects,
# decodes H.264 via PyAV, and renders live 60 FPS feed in PySide6 window.

import argparse
import atexit
import logging
import os
import signal
import sys
import threading
import time
from typing import Optional

# Ensure Windows finds DLLs for bundled PyAV (av.libs) and NumPy (numpy.libs) when frozen with PyInstaller
if sys.platform == "win32":
    search_dirs = []
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        search_dirs.append(exe_dir)
        search_dirs.append(os.path.join(exe_dir, "_internal"))
    if hasattr(sys, "_MEIPASS"):
        search_dirs.append(sys._MEIPASS)
    search_dirs.append(os.path.dirname(os.path.abspath(__file__)))

    for base in search_dirs:
        if not os.path.isdir(base):
            continue
        for p in [os.path.join(base, "PySide6", "plugins"), os.path.join(base, "plugins")]:
            if os.path.isdir(p) and "QT_PLUGIN_PATH" not in os.environ:
                os.environ["QT_PLUGIN_PATH"] = p
        for sub in ["av.libs", "numpy.libs", "shiboken6", "PySide6", ""]:
            d = os.path.join(base, sub) if sub else base
            if os.path.isdir(d):
                try:
                    os.add_dll_directory(d)
                except Exception:
                    pass
                if d not in os.environ.get("PATH", ""):
                    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")

from client.adb import AdbError, AdbManager, DeviceState
from client.control import ControlSender
from client.session import allocate_device_ports, register_window
from client.stream import VideoStreamReader
from client.ui import DevicePicker, MainWindow
from client.usb_repair import repair_adb_usb

PYSIDE_IMPORT_ERROR = None
try:
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtGui import QIcon
    PYSIDE_AVAILABLE = True
except Exception as e:
    import traceback
    PYSIDE_IMPORT_ERROR = traceback.format_exc()
    PYSIDE_AVAILABLE = False

logger = logging.getLogger("mirrordroid.view")


def setup_file_logging() -> Optional[str]:
    """Adds a rotating log file so the packaged windowed app leaves diagnostics."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(
            os.path.expanduser("~"), "AppData", "Local")
        log_dir = os.path.join(base, "MirrorDroid", "logs")
    else:
        log_dir = os.path.join(os.path.expanduser("~"), ".local", "state", "mirrordroid")

    try:
        os.makedirs(log_dir, exist_ok=True)
        from logging.handlers import RotatingFileHandler

        log_path = os.path.join(log_dir, "mirrordroid.log")
        handler = RotatingFileHandler(
            log_path, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(name)s] %(levelname)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        ))
        logging.getLogger().addHandler(handler)
        logger.info(f"Log file: {log_path}")
        return log_path
    except Exception as e:
        logger.warning(f"Could not enable file logging: {e}")
        return None


VIDEO_LOCAL_PORT = 27183
CONTROL_LOCAL_PORT = 27184
AUDIO_LOCAL_PORT = 27185


def find_server_jar() -> str:
    """Finds the server JAR file."""
    base_dirs = []
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            base_dirs.append(sys._MEIPASS)
        base_dirs.append(os.path.dirname(sys.executable))
    base_dirs.append(os.path.dirname(os.path.abspath(__file__)))
    base_dirs.append(os.getcwd())

    candidates = []
    for b in base_dirs:
        candidates.extend([
            os.path.join(b, "server", "build", "libs", "mirrordroid-server.jar"),
            os.path.join(b, "mirrordroid-server.jar"),
            os.path.join(b, "server", "mirrordroid-server.jar"),
        ])
    for p in candidates:
        if os.path.isfile(p):
            return os.path.abspath(p)

    raise FileNotFoundError(
        "mirrordroid-server.jar not found! Please build the server JAR or run with --demo for simulated feed."
    )



def build_apk_mirror_window(video_sock, control_sock, peer_ip: str, adb, on_switch_to_remote_pc=None):
    """Build an embedded MainWindow for an incoming MirrorDroid Mobile APK mirror session."""
    from client.control_manager import ControlManager

    reader = None
    controller = None
    try:
        reader = VideoStreamReader.from_connected_socket(video_sock, host=peer_ip, port=27190)
        handshake = reader.read_handshake(timeout_sec=8.0)
        controller = ControlManager.from_connected_socket(control_sock, host=peer_ip, port=27191)
        return MainWindow(
            handshake=handshake,
            reader=reader,
            controller=controller,
            audio_reader=None,
            audio_handshake=None,
            adb=adb,
            serial=None,
            on_switch_to_remote_pc=on_switch_to_remote_pc,
            embedded_in_workspace=True,
        )
    except Exception:
        if controller is not None:
            try:
                controller.close()
            except Exception:
                pass
        else:
            try:
                control_sock.close()
            except Exception:
                pass
        if reader is not None:
            try:
                reader.close()
            except Exception:
                pass
        else:
            try:
                video_sock.close()
            except Exception:
                pass
        raise


def main():
    parser = argparse.ArgumentParser(
        description="MirrorDroid: Real-time Android screen & audio mirroring GUI",
    )
    parser.add_argument(
        "--serial", "-s", default=None,
        help="Device serial number (default: auto-detect or show device picker)",
    )
    parser.add_argument(
        "--max-size", "-m", type=int, default=1280,
        help="Max screen dimension in pixels (0=native, default: 1280 for potato-laptop mode)",
    )
    parser.add_argument(
        "--bit-rate", "-b", type=int, default=8_000_000,
        help="Video bitrate in bits/sec (default: 8000000 for high quality 60fps)",
    )
    parser.add_argument(
        "--max-fps", "-f", type=int, default=60,
        help="Maximum frames per second (default: 60 for low latency gaming)",
    )
    parser.add_argument(
        "--no-control", action="store_true",
        help="Disable reverse control channel",
    )
    parser.add_argument(
        "--audio", action="store_true", default=False,
        help="Enable experimental audio streaming (default: disabled)",
    )
    parser.add_argument(
        "--no-audio", action="store_true", default=False,
        help="Disable audio streaming",
    )
    parser.add_argument(
        "--audio-dup", action="store_true", default=True,
        help="Duplicate audio: play on Windows PC and keep playing on Android device (default: True)",
    )
    parser.add_argument(
        "--no-audio-dup", action="store_false", dest="audio_dup",
        help="Mute device speakers while streaming audio to Windows PC",
    )
    parser.add_argument(
        "--audio-codec", type=int, default=1, choices=[1, 2],
        help="Audio codec: 1=Opus (default), 2=PCM",
    )
    parser.add_argument(
        "--demo", action="store_true",
        help="Run in demo/mock mode with synthetic 60 FPS live video and audio stream",
    )
    parser.add_argument(
        "--remote-pc", action="store_true",
        help="Launch Unified Workspace pre-selected on Remote PC (Screen Laptop) tab",
    )
    parser.add_argument(
        "--background", action="store_true",
        help="Run silently in Windows System Tray with automatic Remote PC availability",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Enable verbose debug logging",
    )

    args = parser.parse_args()

    # Logging setup
    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    setup_file_logging()

    if not PYSIDE_AVAILABLE:
        err_msg = f"ERROR: PySide6 could not be loaded:\n{PYSIDE_IMPORT_ERROR}"
        print(err_msg)
        logger.error(err_msg)
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(
                    0,
                    f"MirrorDroid cannot start because PySide6 failed to load:\n\n{PYSIDE_IMPORT_ERROR}",
                    "MirrorDroid Startup Error",
                    0x10  # MB_ICONERROR
                )
            except Exception:
                pass
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setApplicationName("MirrorDroid")

    # Set application icon across all windows and dialogs
    for icon_candidate in [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.png"),
        os.path.join(getattr(sys, "_MEIPASS", ""), "assets", "icon.png"),
        os.path.join(os.path.dirname(sys.executable), "assets", "icon.png"),
        os.path.join(os.path.dirname(sys.executable), "_internal", "assets", "icon.png"),
    ]:
        if icon_candidate and os.path.exists(icon_candidate):
            app.setWindowIcon(QIcon(icon_candidate))
            break

    from client.ui.unified_shell import UnifiedWorkspaceWindow, try_notify_running_instance

    ipc_cmd = "PING" if args.background else ("SHOW_REMOTE" if args.remote_pc else "SHOW_PHONE")
    if try_notify_running_instance(ipc_cmd):
        sys.exit(0)

    app.setQuitOnLastWindowClosed(False)

    from client.settings import SettingsManager
    settings_mgr = SettingsManager()
    saved = settings_mgr.load()

    # Apply saved settings when not explicitly overridden via CLI
    bit_rate = args.bit_rate if args.bit_rate != 8_000_000 else saved.bit_rate
    max_fps = args.max_fps if args.max_fps != 60 else saved.max_fps
    max_size = args.max_size if args.max_size != 1280 else saved.max_size
    if args.no_audio:
        audio_enabled = False
    elif args.audio:
        audio_enabled = True
    else:
        audio_enabled = saved.audio_enabled  # True by default
    audio_dup = False if args.audio_dup is False else saved.audio_dup

    adb = AdbManager()
    active_serial = args.serial
    server_process = None
    workspace_ref = None
    cleanup_done = False

    def cleanup():
        nonlocal server_process, cleanup_done
        if cleanup_done:
            return
        cleanup_done = True
        logger.info("Cleaning up MirrorDroid session...")
        if workspace_ref is not None:
            try:
                workspace_ref.remote_panel.shutdown_service()
            except Exception:
                pass
        if active_serial:
            try:
                adb.kill_server(active_serial)
                adb.remove_all_forwards(active_serial)
            except Exception:
                pass
        if server_process:
            try:
                server_process.terminate()
                server_process.wait(timeout=2)
            except Exception:
                try:
                    server_process.kill()
                except Exception:
                    pass
            server_process = None

    atexit.register(cleanup)

    def sigint_handler(sig, frame):
        cleanup()
        sys.exit(0)
    signal.signal(signal.SIGINT, sigint_handler)

    def create_demo_window(on_switch_to_remote_pc=None):
        print("\n  [MirrorDroid] Starting DEMO mode inside Unified Workspace...\n")
        from client.mock import MockMirrorDroidServer
        mock_server = MockMirrorDroidServer(
            host="127.0.0.1",
            video_port=VIDEO_LOCAL_PORT,
            control_port=CONTROL_LOCAL_PORT,
            audio_port=AUDIO_LOCAL_PORT,
            width=720,
            height=1280,
            fps=max_fps,
        )
        mock_server.start()
        atexit.register(mock_server.stop)

        reader = VideoStreamReader(host="127.0.0.1", port=VIDEO_LOCAL_PORT)
        handshake = reader.connect_and_read_handshake(timeout=5.0)

        controller = None
        if not args.no_control:
            from client.control_manager import ControlManager
            controller = ControlManager(host="127.0.0.1", port=CONTROL_LOCAL_PORT)
            controller.connect(timeout=2.0)

        audio_reader = None
        audio_handshake = None
        if audio_enabled:
            try:
                from client.audio import AudioStreamReader
                audio_reader = AudioStreamReader(host="127.0.0.1", port=AUDIO_LOCAL_PORT)
                audio_handshake = audio_reader.connect_and_read_handshake(timeout=5.0)
            except Exception as e:
                logger.warning(f"Could not connect demo audio: {e}")

        return MainWindow(
            handshake=handshake,
            reader=reader,
            controller=controller,
            audio_reader=audio_reader,
            audio_handshake=audio_handshake,
            on_switch_to_remote_pc=on_switch_to_remote_pc,
            embedded_in_workspace=True,
        )

    def create_apk_mirror_window(video_sock, control_sock, peer_ip: str, on_switch_to_remote_pc=None):
        return build_apk_mirror_window(
            video_sock,
            control_sock,
            peer_ip,
            adb=adb,
            on_switch_to_remote_pc=on_switch_to_remote_pc,
        )

    def create_phone_window(target_serial: str, extra_serials=None, on_switch_to_remote_pc=None):
        nonlocal active_serial, server_process
        active_serial = target_serial
        serial = target_serial

        fresh_start = settings_mgr.load()
        cur_bit_rate = args.bit_rate if args.bit_rate != 8_000_000 else fresh_start.bit_rate
        cur_max_fps = args.max_fps if args.max_fps != 60 else fresh_start.max_fps
        cur_max_size = args.max_size if args.max_size != 1280 else fresh_start.max_size
        cur_audio_enabled = not args.no_audio and (args.audio or fresh_start.audio_enabled)
        cur_audio_dup = False if args.audio_dup is False else fresh_start.audio_dup
        cur_audio_codec = args.audio_codec if args.audio_codec != 1 else fresh_start.audio_codec
        cur_audio_bit_rate = fresh_start.audio_bit_rate

        settings_mgr.current.last_serial = serial
        if ":" in serial:
            settings_mgr.current.last_wifi_ip = serial
        settings_mgr.save()

        try:
            adb.ensure_adb()
            adb.start_server()
            server_jar = find_server_jar()
            actual_video_port = None
            actual_control_port = None
            actual_audio_port = None
            reader = None
            handshake = None
            last_start_error = None
            direct_lan_connected = False
            is_wifi_device = ":" in serial
            target_ip = serial.split(":")[0] if is_wifi_device else None
            device = None

            for start_attempt in range(1, 4):
                try:
                    device = adb.wait_for_device(serial, timeout=6.0)
                    if device is None:
                        raise ConnectionError(f"{serial} is not visible via ADB — check the USB cable")
                    if device.state != DeviceState.DEVICE:
                        raise ConnectionError(f"{serial} is {device.state.value}: {device.state_message}")

                    adb.push_server(serial, server_jar)

                    is_wifi_device = ":" in serial or (device and device.is_wifi)
                    target_ip = serial.split(":")[0] if is_wifi_device else None

                    video_port_alloc, control_port_alloc, audio_port_alloc = allocate_device_ports(serial, adb)

                    try:
                        actual_video_port = adb.forward(serial, video_port_alloc, adb.SOCKET_NAME_VIDEO)
                    except Exception as fe:
                        if is_wifi_device:
                            actual_video_port = video_port_alloc
                        else:
                            raise

                    actual_control_port = None
                    if not args.no_control:
                        try:
                            actual_control_port = adb.forward(serial, control_port_alloc, adb.SOCKET_NAME_CONTROL)
                        except Exception:
                            if is_wifi_device:
                                actual_control_port = control_port_alloc
                            else:
                                raise

                    actual_audio_port = None
                    try:
                        actual_audio_port = adb.forward(serial, audio_port_alloc, adb.SOCKET_NAME_AUDIO)
                    except Exception:
                        actual_audio_port = None

                    adb.kill_server(serial)
                    time.sleep(0.8)
                    server_process = adb.launch_server(
                        serial,
                        max_size=cur_max_size,
                        bit_rate=cur_bit_rate,
                        max_fps=cur_max_fps,
                        control=not args.no_control,
                        audio=cur_audio_enabled,
                        audio_codec=cur_audio_codec,
                        audio_bit_rate=cur_audio_bit_rate,
                        audio_dup=cur_audio_dup,
                        audio_source=fresh_start.audio_source,
                    )
                    time.sleep(0.6)

                    if server_process.poll() is not None:
                        raise ConnectionError("MirrorDroid Android server exited unexpectedly.")

                    if is_wifi_device and target_ip:
                        direct_reader = None
                        try:
                            direct_reader = VideoStreamReader(host=target_ip, port=VIDEO_LOCAL_PORT)
                            handshake = direct_reader.connect_and_read_handshake(timeout=5.0)
                            reader = direct_reader
                            direct_lan_connected = True
                        except Exception:
                            if direct_reader:
                                try:
                                    direct_reader.close()
                                except Exception:
                                    pass

                    if not direct_lan_connected:
                        reader = VideoStreamReader(host="127.0.0.1", port=actual_video_port)
                        handshake = reader.connect_and_read_handshake(timeout=15.0)
                    break
                except (AdbError, ConnectionError) as e:
                    last_start_error = e
                    if reader is not None:
                        reader.close()
                        reader = None
                    if start_attempt < 3:
                        time.sleep(1.0)
            else:
                raise last_start_error

            controller = None
            if not args.no_control:
                if direct_lan_connected and target_ip:
                    try:
                        from client.control_manager import ControlManager
                        controller = ControlManager(host=target_ip, port=CONTROL_LOCAL_PORT)
                        controller.connect(timeout=3.0)
                        if not controller.is_connected:
                            controller.close()
                            controller = None
                    except Exception:
                        controller = None
                if controller is None and actual_control_port:
                    try:
                        from client.control_manager import ControlManager
                        controller = ControlManager(host="127.0.0.1", port=actual_control_port)
                        controller.connect(timeout=5.0)
                    except Exception:
                        pass

            audio_reader = None
            audio_handshake = None
            if cur_audio_enabled:
                if target_ip:
                    try:
                        from client.audio import AudioStreamReader
                        audio_reader = AudioStreamReader(host=target_ip, port=AUDIO_LOCAL_PORT)
                        audio_handshake = audio_reader.connect_and_read_handshake(timeout=5.0)
                    except Exception:
                        if audio_reader:
                            audio_reader.close()
                        audio_reader = None

                if audio_reader is None and (actual_audio_port or not is_wifi_device):
                    forward_port = actual_audio_port or AUDIO_LOCAL_PORT
                    try:
                        from client.audio import AudioStreamReader
                        audio_reader = AudioStreamReader(host="127.0.0.1", port=forward_port)
                        audio_handshake = audio_reader.connect_and_read_handshake(timeout=5.0)
                    except Exception:
                        if audio_reader:
                            audio_reader.close()
                        audio_reader = None
                        audio_handshake = None

            reconnect_state = {"attempt": 0, "last_reconnect_time": 0.0, "in_progress": False}

            def reconnect_session():
                nonlocal server_process
                if reconnect_state["in_progress"]:
                    time.sleep(0.5)
                    return None, None, None
                reconnect_state["in_progress"] = True
                try:
                    now = time.monotonic()
                    if now - reconnect_state["last_reconnect_time"] < 2.0:
                        time.sleep(2.0 - (now - reconnect_state["last_reconnect_time"]))
                    reconnect_state["last_reconnect_time"] = time.monotonic()

                    reconnect_state["attempt"] += 1
                    attempt = reconnect_state["attempt"]
                    adb.stop_local_shell()
                    dev_obj = adb.wait_for_device(serial, timeout=3.0)
                    if dev_obj is None or dev_obj.state == DeviceState.OFFLINE:
                        dev_obj = adb.wait_for_device(serial, timeout=5.0)
                    if dev_obj is None:
                        if is_wifi_device:
                            raise ConnectionError(f"{serial} is not reachable via Wi-Fi network - check connection")
                        else:
                            raise ConnectionError(f"{serial} is not visible via ADB - check the USB cable")
                    if dev_obj.state != DeviceState.DEVICE:
                        raise ConnectionError(f"{serial} is {dev_obj.state.value}: {dev_obj.state_message}")

                    adb.kill_server(serial)
                    time.sleep(0.7)
                    v_port = actual_video_port or VIDEO_LOCAL_PORT
                    c_port = actual_control_port or CONTROL_LOCAL_PORT
                    a_port = actual_audio_port or AUDIO_LOCAL_PORT
                    try:
                        video_port = adb.forward(serial, v_port, adb.SOCKET_NAME_VIDEO)
                    except Exception:
                        if is_wifi_device:
                            video_port = v_port
                        else:
                            raise

                    control_port = None
                    if not args.no_control:
                        try:
                            control_port = adb.forward(serial, c_port, adb.SOCKET_NAME_CONTROL)
                        except Exception:
                            if is_wifi_device:
                                control_port = c_port
                            else:
                                raise

                    if cur_audio_enabled:
                        try:
                            adb.forward(serial, a_port, adb.SOCKET_NAME_AUDIO)
                        except Exception:
                            pass

                    if attempt > 1:
                        try:
                            adb.push_server(serial, find_server_jar())
                        except Exception:
                            pass

                    fresh_cfg = settings_mgr.load()
                    reconn_audio = not args.no_audio and (args.audio or fresh_cfg.audio_enabled)
                    reconn_dup = False if args.audio_dup is False else fresh_cfg.audio_dup
                    reconn_br = args.bit_rate if args.bit_rate != 8_000_000 else fresh_cfg.bit_rate
                    reconn_fps = args.max_fps if args.max_fps != 60 else fresh_cfg.max_fps
                    reconn_size = args.max_size if args.max_size != 1280 else fresh_cfg.max_size
                    reconn_codec = args.audio_codec if args.audio_codec != 1 else fresh_cfg.audio_codec

                    server_process = adb.launch_server(
                        serial,
                        max_size=reconn_size,
                        bit_rate=reconn_br,
                        max_fps=reconn_fps,
                        control=not args.no_control,
                        audio=reconn_audio,
                        audio_codec=reconn_codec,
                        audio_bit_rate=fresh_cfg.audio_bit_rate,
                        audio_dup=reconn_dup,
                        audio_source=fresh_cfg.audio_source,
                    )
                    time.sleep(0.4)

                    new_ctrl = None
                    if is_wifi_device and target_ip:
                        new_reader = VideoStreamReader(host=target_ip, port=VIDEO_LOCAL_PORT)
                        new_hs = new_reader.connect_and_read_handshake(timeout=8.0)
                        if not args.no_control:
                            try:
                                from client.control_manager import ControlManager
                                new_ctrl = ControlManager(host=target_ip, port=CONTROL_LOCAL_PORT)
                                new_ctrl.connect(timeout=3.0)
                                if not new_ctrl.is_connected:
                                    new_ctrl.close()
                                    new_ctrl = None
                            except Exception:
                                new_ctrl = None
                    else:
                        new_reader = VideoStreamReader(host="127.0.0.1", port=video_port)
                        try:
                            new_hs = new_reader.connect_and_read_handshake(timeout=15.0)
                        except Exception:
                            new_reader.close()
                            raise

                        if not args.no_control and control_port:
                            try:
                                from client.control_manager import ControlManager
                                new_ctrl = ControlManager(host="127.0.0.1", port=control_port)
                                new_ctrl.connect(timeout=4.0)
                                if not new_ctrl.is_connected:
                                    new_ctrl.close()
                                    new_ctrl = None
                            except Exception:
                                new_ctrl = None

                    reconnect_state["attempt"] = 0
                    return new_reader, new_hs, new_ctrl
                finally:
                    reconnect_state["in_progress"] = False

            def repair_usb_link():
                return repair_adb_usb(serial)

            def probe_device_visible() -> bool:
                d_obj = adb.wait_for_device(serial, timeout=8.0, scan_timeout=5)
                return d_obj is not None and d_obj.state == DeviceState.DEVICE

            is_wifi_session = ":" in serial or (device and device.is_wifi)
            win = MainWindow(
                handshake=handshake,
                reader=reader,
                controller=controller,
                audio_reader=audio_reader,
                audio_handshake=audio_handshake,
                reconnect_callback=reconnect_session,
                usb_repair_callback=repair_usb_link if (sys.platform == "win32" and not is_wifi_session) else None,
                device_probe_callback=probe_device_visible,
                serial=serial,
                adb=adb,
                on_switch_to_remote_pc=on_switch_to_remote_pc,
                embedded_in_workspace=True,
            )

            if extra_serials:
                from PySide6.QtCore import QTimer
                for extra_s in extra_serials:
                    QTimer.singleShot(1200, lambda s=extra_s, w=win: w._launch_dual_screen(s))

            return win
        except Exception as err:
            logger.error(f"Failed connecting phone {serial}: {err}")
            if PYSIDE_AVAILABLE:
                QMessageBox.warning(workspace_ref, "MirrorDroid - Koneksi HP Gagal", str(err))
            return None

    try:
        initial_tab = 1 if (args.remote_pc or args.background) else 0
        workspace_ref = UnifiedWorkspaceWindow(
            adb_manager=adb,
            connect_phone_fn=create_phone_window,
            connect_demo_fn=create_demo_window,
            connect_apk_fn=create_apk_mirror_window,
            initial_tab=initial_tab,
            background_mode=args.background,
            auto_connect_single_phone=not (args.background or args.remote_pc or args.demo or args.serial),
        )

        if not args.background:
            workspace_ref.show()
            if args.demo:
                workspace_ref.start_demo_immediately()
            elif args.serial:
                from PySide6.QtCore import QTimer
                QTimer.singleShot(150, lambda s=args.serial: workspace_ref._launch_phone_session(s, []))

        sys.exit(app.exec())
    except Exception as e:
        logger.exception(f"Unexpected error: {e}")
        if PYSIDE_AVAILABLE and app and not args.background:
            QMessageBox.critical(None, "MirrorDroid - Error", f"Unexpected error occurred:\n{e}")
        sys.exit(1)
    finally:
        try:
            cleanup()
        except Exception:
            pass
        try:
            os._exit(0)
        except Exception:
            pass


if __name__ == "__main__":
    main()
