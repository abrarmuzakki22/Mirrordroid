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

    # Demo / Mock Mode helper
    def run_demo():
        print("\n  [MirrorDroid] Starting in DEMO mode with synthetic 60 FPS live stream...\n")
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

        window = MainWindow(
            handshake=handshake,
            reader=reader,
            controller=controller,
            audio_reader=audio_reader,
            audio_handshake=audio_handshake,
        )
        window.show()
        sys.exit(app.exec())

    if args.demo:
        run_demo()

    # Real Device Mode
    adb = AdbManager()
    serial = args.serial
    server_process = None

    cleanup_done = False

    def cleanup():
        nonlocal server_process, cleanup_done
        if cleanup_done:
            return
        cleanup_done = True
        logger.info("Cleaning up MirrorDroid session...")
        if serial:
            try:
                adb.kill_server(serial)
                adb.remove_all_forwards(serial)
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

    # Graceful Ctrl+C handling
    def sigint_handler(sig, frame):
        cleanup()
        sys.exit(0)
    signal.signal(signal.SIGINT, sigint_handler)

    try:
        # Step 1: Ensure ADB
        print("[1/5] Checking ADB...")
        adb.ensure_adb()
        adb.start_server()

        # Step 2: Device selection
        extra_serials = []
        if not serial:
            # Reconnect all known wireless devices so multi-device setups are detected immediately
            if hasattr(settings_mgr.current, 'known_wifi_ips'):
                for saved_ip in settings_mgr.current.known_wifi_ips:
                    try:
                        adb.connect_tcp(saved_ip, timeout=2)
                    except Exception:
                        pass

            devices = adb.list_devices(auto_recover=True)
            ready_devices = [d for d in devices if d.state == DeviceState.DEVICE]

            if len(ready_devices) == 1:
                serial = ready_devices[0].serial
                print(f"[2/5] Auto-selected device: {serial} ({ready_devices[0].display_name})")
            else:
                picker = DevicePicker(adb)
                if picker.exec() != DevicePicker.DialogCode.Accepted:
                    print("Device selection cancelled. Exiting.")
                    sys.exit(0)
                if picker.is_demo_requested:
                    run_demo()
                if picker.is_open_all_requested and getattr(picker, 'all_ready_devices', None):
                    serial = picker.all_ready_devices[0].serial
                    extra_serials = [d.serial for d in picker.all_ready_devices[1:]]
                    print(f"[2/5] Dual screen: launching {serial} and {len(extra_serials)} other device(s)")
                elif picker.selected_device:
                    serial = picker.selected_device.serial
                    if picker.is_dual_screen_requested and getattr(picker, 'all_ready_devices', None):
                        extra_serials = [d.serial for d in picker.all_ready_devices if d.serial != serial][:1]
                    print(f"[2/5] Selected device from picker: {serial}")
                else:
                    print("No device selected. Exiting.")
                    sys.exit(0)

        # Sync audio preferences from settings manager
        audio_enabled = not args.no_audio and (args.audio or settings_mgr.current.audio_enabled)
        audio_dup = False if args.audio_dup is False else settings_mgr.current.audio_dup

        # Save last used serial and Wi-Fi IP
        settings_mgr.current.last_serial = serial
        if ":" in serial:
            settings_mgr.current.last_wifi_ip = serial
        settings_mgr.save()

        # Steps 3-5: push the server, set up forwards, launch it, and wait for
        # the video handshake. USB can re-enumerate for a second right after
        # the host daemon starts; retry a few times instead of aborting startup.
        server_jar = find_server_jar()
        actual_video_port = None
        actual_control_port = None
        actual_audio_port = None
        reader = None
        handshake = None
        last_start_error = None

        for start_attempt in range(1, 4):
            try:
                device = adb.wait_for_device(serial, timeout=6.0)
                if device is None:
                    raise ConnectionError(
                        f"{serial} is not visible via ADB — check the USB cable"
                    )
                if device.state != DeviceState.DEVICE:
                    raise ConnectionError(
                        f"{serial} is {device.state.value}: {device.state_message}"
                    )

                print(f"[3/5] Pushing server JAR (attempt {start_attempt}/3)...")
                adb.push_server(serial, server_jar)

                print("[4/5] Setting up port forwards...")
                is_wifi_device = ":" in serial or (device and device.is_wifi)
                target_ip = serial.split(":")[0] if is_wifi_device else None

                video_port_alloc, control_port_alloc, audio_port_alloc = allocate_device_ports(serial, adb)

                try:
                    actual_video_port = adb.forward(serial, video_port_alloc, adb.SOCKET_NAME_VIDEO)
                except Exception as fe:
                    if is_wifi_device:
                        logger.warning(f"ADB video forward skipped on Wi-Fi ({fe}), relying on Direct LAN")
                        actual_video_port = video_port_alloc
                    else:
                        raise

                actual_control_port = None
                if not args.no_control:
                    try:
                        actual_control_port = adb.forward(serial, control_port_alloc, adb.SOCKET_NAME_CONTROL)
                    except Exception as fe:
                        if is_wifi_device:
                            logger.warning(f"ADB control forward skipped on Wi-Fi ({fe}), relying on Direct LAN")
                            actual_control_port = control_port_alloc
                        else:
                            raise

                actual_audio_port = None
                try:
                    actual_audio_port = adb.forward(serial, audio_port_alloc, adb.SOCKET_NAME_AUDIO)
                except Exception as fe:
                    if is_wifi_device:
                        logger.info(f"ADB audio forward skipped on Wi-Fi ({fe}), relying on Direct LAN port {audio_port_alloc}")
                        actual_audio_port = None
                    else:
                        logger.warning(f"ADB audio forward failed: {fe}")

                print("[5/5] Launching server on Android device...")
                adb.kill_server(serial)
                time.sleep(0.8)
                server_process = adb.launch_server(
                    serial,
                    max_size=max_size,
                    bit_rate=bit_rate,
                    max_fps=max_fps,
                    control=not args.no_control,
                    audio=audio_enabled,
                    audio_codec=args.audio_codec,
                    audio_dup=audio_dup,
                    audio_source=settings_mgr.current.audio_source,
                )
                time.sleep(0.6)

                if server_process.poll() is not None:
                    try:
                        stdout, stderr = server_process.communicate(timeout=2)
                        stdout = stdout.decode('utf-8', errors='replace') if stdout else ''
                        stderr = stderr.decode('utf-8', errors='replace') if stderr else ''
                    except Exception:
                        stdout, stderr = '', ''
                    print(f"Server exited unexpectedly!\nstdout: {stdout}\nstderr: {stderr}")
                    if PYSIDE_AVAILABLE and app:
                        QMessageBox.critical(None, "MirrorDroid - Server Error", f"Server exited unexpectedly!\n\n{stderr or stdout}")
                    sys.exit(1)

                # Video Reader Connection:
                # Direct LAN TCP check: If serial is Wi-Fi (IP:port), try connecting
                # directly to the phone's LAN IP on port 27183 for zero-overhead streaming!
                is_wifi_device = ":" in serial or (device and device.is_wifi)
                target_ip = serial.split(":")[0] if is_wifi_device else None
                direct_lan_connected = False

                if is_wifi_device and target_ip:
                    direct_reader = None
                    try:
                        logger.info(f"Probing Direct LAN connection to {target_ip}:{VIDEO_LOCAL_PORT}...")
                        direct_reader = VideoStreamReader(host=target_ip, port=VIDEO_LOCAL_PORT)
                        handshake = direct_reader.connect_and_read_handshake(timeout=5.0)
                        reader = direct_reader
                        direct_lan_connected = True
                        logger.info("Direct LAN streaming active (ultra-low latency mode, bypassing ADB tunnel)!")
                    except Exception as e:
                        if direct_reader:
                            try:
                                direct_reader.close()
                            except Exception:
                                pass
                        logger.info(f"Direct LAN probe failed ({e}), using ADB tunnel fallback")

                if not direct_lan_connected:
                    reader = VideoStreamReader(host="127.0.0.1", port=actual_video_port)
                    handshake = reader.connect_and_read_handshake(timeout=15.0)
                break
            except (AdbError, ConnectionError) as e:
                last_start_error = e
                logger.warning(f"Startup attempt {start_attempt}/3 failed: {e}")
                if reader is not None:
                    reader.close()
                    reader = None
                if start_attempt < 3:
                    time.sleep(1.0)
        else:
            raise last_start_error

        # Optional control connection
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
                except Exception as e:
                    logger.warning(f"Could not connect control manager: {e}")

        # Optional audio connection (Direct LAN Wi-Fi or USB ADB forward)
        audio_reader = None
        audio_handshake = None
        if audio_enabled:
            # 1. Try Direct Wi-Fi LAN audio connection first if target_ip is known
            if target_ip:
                try:
                    from client.audio import AudioStreamReader
                    audio_reader = AudioStreamReader(host=target_ip, port=AUDIO_LOCAL_PORT)
                    audio_handshake = audio_reader.connect_and_read_handshake(timeout=5.0)
                    logger.info(f"Connected to audio stream directly over Wi-Fi (LAN): {target_ip}:{AUDIO_LOCAL_PORT}")
                except Exception as e:
                    logger.info(f"Direct Wi-Fi audio connection not ready ({e}); trying local ADB forward...")
                    if audio_reader:
                        audio_reader.close()
                    audio_reader = None

            # 2. Fallback to ADB forwarded port (USB or Wi-Fi with confirmed ADB tunnel)
            if audio_reader is None and (actual_audio_port or not is_wifi_device):
                forward_port = actual_audio_port or AUDIO_LOCAL_PORT
                try:
                    from client.audio import AudioStreamReader
                    logger.info(f"Connecting to audio stream over ADB tunnel: 127.0.0.1:{forward_port}...")
                    audio_reader = AudioStreamReader(host="127.0.0.1", port=forward_port)
                    audio_handshake = audio_reader.connect_and_read_handshake(timeout=5.0)
                    logger.info("Connected to audio stream over ADB forward tunnel.")
                except Exception as e:
                    logger.warning(f"Could not connect audio stream over ADB tunnel: {e}")
                    if audio_reader:
                        audio_reader.close()
                    audio_reader = None
                    audio_handshake = None

        reconnect_state = {"attempt": 0}

        def reconnect_session():
            """
            Rebuilds the session after an unexpected disconnect.

            Fast path: when ADB still sees the phone, only the device-side
            server is relaunched on the existing forwarded ports (~1-2s).
            When the phone is invisible, the first attempt waits passively
            before touching the daemon: USB usually re-enumerates on its own
            in a few seconds, and a needless daemon restart resets every
            transport and lengthens the outage. Later attempts use a
            rate-limited daemon restart to release stale USB transports.
            Transport-level `adb reconnect` is deliberately avoided: it
            resets devices and makes enumeration take longer, which is what
            turned short drops into minute-long outages.
            """
            nonlocal server_process

            reconnect_state["attempt"] += 1
            attempt = reconnect_state["attempt"]

            # A dead host-side shell can pin a stale USB transport inside the
            # daemon, so release it before probing.
            adb.stop_local_shell()

            # A short poll returns the device immediately when present and
            # gives a moment to detect USB state without resetting the host daemon.
            device = adb.wait_for_device(serial, timeout=3.0)
            if device is None or device.state == DeviceState.OFFLINE:
                # Keep waiting passively: killing the host daemon resets WinUSB
                # handles and disconnects devices (especially MediaTek / Transsion).
                device = adb.wait_for_device(serial, timeout=5.0)

            if device is None:
                raise ConnectionError(
                    f"{serial} is not visible via ADB — check the USB cable"
                )
            if device.state != DeviceState.DEVICE:
                raise ConnectionError(
                    f"{serial} is {device.state.value}: {device.state_message}"
                )

            adb.kill_server(serial)
            time.sleep(0.3)
            v_port = actual_video_port or VIDEO_LOCAL_PORT
            c_port = actual_control_port or CONTROL_LOCAL_PORT
            a_port = actual_audio_port or AUDIO_LOCAL_PORT
            try:
                video_port = adb.forward(serial, v_port, adb.SOCKET_NAME_VIDEO)
            except Exception as fe:
                if is_wifi_device:
                    video_port = v_port
                else:
                    raise

            control_port = None
            if not args.no_control:
                try:
                    control_port = adb.forward(serial, c_port, adb.SOCKET_NAME_CONTROL)
                except Exception as fe:
                    if is_wifi_device:
                        control_port = c_port
                    else:
                        raise

            if audio_enabled:
                try:
                    adb.forward(serial, a_port, adb.SOCKET_NAME_AUDIO)
                except Exception:
                    pass

            # The JAR was pushed at startup. Re-pushing costs seconds and is
            # only needed after a reboot or a failed relaunch.
            if attempt > 1:
                try:
                    adb.push_server(serial, find_server_jar())
                except Exception as e:
                    logger.warning(f"Could not refresh server JAR before relaunch: {e}")

            server_process = adb.launch_server(
                serial,
                max_size=max_size,
                bit_rate=bit_rate,
                max_fps=max_fps,
                control=not args.no_control,
                audio=audio_enabled,
                audio_codec=args.audio_codec,
                audio_dup=audio_dup,
                audio_source=settings_mgr.current.audio_source,
            )
            time.sleep(0.4)

            controller = None
            if is_wifi_device and target_ip:
                reader = VideoStreamReader(host=target_ip, port=VIDEO_LOCAL_PORT)
                handshake = reader.connect_and_read_handshake(timeout=8.0)
                if not args.no_control:
                    try:
                        from client.control_manager import ControlManager
                        controller = ControlManager(host=target_ip, port=CONTROL_LOCAL_PORT)
                        controller.connect(timeout=3.0)
                        if not controller.is_connected:
                            controller.close()
                            controller = None
                    except Exception:
                        controller = None
            else:
                reader = VideoStreamReader(host="127.0.0.1", port=video_port)
                try:
                    handshake = reader.connect_and_read_handshake(timeout=15.0)
                except Exception:
                    reader.close()
                    raise

                if not args.no_control and control_port:
                    try:
                        from client.control_manager import ControlManager
                        controller = ControlManager(host="127.0.0.1", port=control_port)
                        controller.connect(timeout=4.0)
                        if not controller.is_connected:
                            controller.close()
                            controller = None
                    except Exception as e:
                        logger.warning(f"Reconnected without control channel: {e}")
                        controller = None

            reconnect_state["attempt"] = 0
            logger.info("Session reconnected successfully.")
            return reader, handshake, controller

        def repair_usb_link():
            """Restarts this phone's USB device node (needs UAC approval)."""
            return repair_adb_usb(serial)

        def probe_device_visible() -> bool:
            """ADB presence check used to classify a stream interruption."""
            device = adb.wait_for_device(serial, timeout=8.0, scan_timeout=5)
            return device is not None and device.state == DeviceState.DEVICE

        # Launch UI
        is_wifi_session = ":" in serial or (device and device.is_wifi)
        window = MainWindow(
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
        )
        window.show()

        if 'extra_serials' in locals() and extra_serials:
            from PySide6.QtCore import QTimer
            for extra_s in extra_serials:
                QTimer.singleShot(1200, lambda s=extra_s: window._launch_dual_screen(s))

        sys.exit(app.exec())

    except FileNotFoundError as e:
        logger.error(f"{e}")
        if PYSIDE_AVAILABLE and app:
            QMessageBox.critical(None, "MirrorDroid - Error", f"{e}\n\nTip: You can run in Demo Mode.")
        else:
            print(f"\n{e}\nTip: Run with --demo to test the full live viewing interface.")
        sys.exit(1)
    except AdbError as e:
        logger.error(f"ADB Error: {e}")
        message = str(e).lower()
        if "unauthorized" in message:
            hint = (
                "The phone is connected but this computer is not authorized.\n\n"
                "Unlock the phone and tap 'Allow' on the 'Allow USB debugging?' "
                "dialog (enable 'Always allow from this computer'), then retry."
            )
        elif "timeout" in message or "protocol fault" in message:
            hint = (
                "The ADB daemon is not responding. MirrorDroid already tried to "
                "restart it.\n\nUnplug and replug the USB cable, then retry."
            )
        else:
            hint = "Please check the USB debugging connection."
        if PYSIDE_AVAILABLE and app:
            QMessageBox.critical(None, "MirrorDroid - ADB Error", f"ADB Error:\n{e}\n\n{hint}")
        else:
            print(f"\nADB Error: {e}\n{hint}")
        sys.exit(1)
    except Exception as e:
        logger.exception(f"Unexpected error: {e}")
        if PYSIDE_AVAILABLE and app:
            QMessageBox.critical(None, "MirrorDroid - Error", f"Unexpected error occurred:\n{e}")
        else:
            print(f"\nUnexpected error: {e}")
        sys.exit(1)
    finally:
        cleanup()
        try:
            os._exit(0)
        except Exception:
            pass


if __name__ == "__main__":
    main()
