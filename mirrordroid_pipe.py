# mirrordroid_pipe.py
# Phase 1 entry point: Push server, launch it, forward sockets, dump raw H.264.
#
# This script demonstrates the full Phase 1 pipeline:
# 1. Find/download ADB
# 2. List devices, pick the first ready one
# 3. Push the server JAR to the device
# 4. Set up ADB port forwarding
# 5. Launch the server via app_process
# 6. Connect to the video socket
# 7. Read the handshake
# 8. Dump raw H.264 to a file
#
# Usage:
#   python mirrordroid_pipe.py [--output FILE] [--duration SECONDS] [--serial SERIAL]
#                              [--max-size SIZE] [--bit-rate RATE] [--verbose]
#
# Acceptance test:
#   ffplay output.h264
#   The file should play back and show the device screen.

import argparse
import atexit
import logging
import os
import signal
import sys
import threading
import time

# Add parent dir to path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from client.adb import AdbManager, AdbError, DeviceState
from client.stream import VideoStreamReader, H264FileDumper


# Ports for ADB forwarding
VIDEO_LOCAL_PORT = 27183
CONTROL_LOCAL_PORT = 27184


def find_server_jar() -> str:
    """Finds the pre-built server JAR."""
    # Look in several locations
    candidates = [
        os.path.join(os.path.dirname(__file__), "server", "build",
                     "mirrordroid-server.jar"),
        os.path.join(os.path.dirname(__file__), "mirrordroid-server.jar"),
        os.path.join(os.path.dirname(__file__), "server",
                     "mirrordroid-server.jar"),
    ]

    for path in candidates:
        if os.path.isfile(path):
            return path

    # Not found — print instructions
    print("\n" + "=" * 60)
    print("ERROR: Server JAR not found!")
    print("=" * 60)
    print("\nYou need to build the server first.")
    print("\nOption 1 — Build with Gradle (requires Java SDK + Android SDK):")
    print("  cd server")
    print("  gradle assembleServer")
    print("\nOption 2 — Use the pre-built JAR:")
    print("  Place 'mirrordroid-server.jar' in the project root.")
    print("\nLooked in:")
    for p in candidates:
        print(f"  {p}")
    print()
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser(
        description="MirrorDroid Phase 1: Pipe raw H.264 from device to file",
    )
    parser.add_argument(
        "--output", "-o", default="output.h264",
        help="Output file for raw H.264 stream (default: output.h264)",
    )
    parser.add_argument(
        "--duration", "-d", type=int, default=10,
        help="Recording duration in seconds (default: 10, 0=unlimited)",
    )
    parser.add_argument(
        "--serial", "-s", default=None,
        help="Device serial number (default: auto-detect first device)",
    )
    parser.add_argument(
        "--max-size", type=int, default=0,
        help="Max screen dimension in pixels (0=native, e.g. 1024)",
    )
    parser.add_argument(
        "--bit-rate", type=int, default=8_000_000,
        help="Video bitrate in bits/sec (default: 8000000)",
    )
    parser.add_argument(
        "--max-fps", type=int, default=60,
        help="Maximum frames per second (default: 60)",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true",
        help="Enable verbose logging",
    )

    args = parser.parse_args()

    # Set up logging
    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("mirrordroid.pipe")

    print(r"""
  __  __ _                      ____            _     _
 |  \/  (_)_ __ _ __ ___  _ __ |  _ \ _ __ ___ (_) __| |
 | |\/| | | '__| '__/ _ \| '__|| | | | '__/ _ \| |/ _` |
 | |  | | | |  | | | (_) | |  | |_| | | | (_) | | (_| |
 |_|  |_|_|_|  |_|  \___/|_|  |____/|_|  \___/|_|\__,_|
                                           Phase 1: Pipe
    """)

    adb = AdbManager()
    serial = args.serial
    server_process = None

    def cleanup():
        """Cleanup function called on exit."""
        nonlocal server_process
        logger.info("Cleaning up...")

        if serial:
            adb.kill_server(serial)
            adb.remove_all_forwards(serial)

        if server_process:
            try:
                server_process.terminate()
                server_process.wait(timeout=3)
            except Exception:
                try:
                    server_process.kill()
                except Exception:
                    pass

    atexit.register(cleanup)

    # Handle Ctrl+C gracefully
    stop_event = threading.Event()

    def signal_handler(sig, frame):
        logger.info("\nInterrupted. Stopping...")
        stop_event.set()

    signal.signal(signal.SIGINT, signal_handler)
    if hasattr(signal, 'SIGBREAK'):
        signal.signal(signal.SIGBREAK, signal_handler)

    try:
        # Step 1: Find ADB
        print("[1/6] Finding ADB...")
        adb_path = adb.ensure_adb()
        print(f"      ADB: {adb_path}")

        # Start the ADB server
        adb.start_server()

        # Step 2: Find device
        print("[2/6] Looking for devices...")
        devices = adb.list_devices(auto_recover=True)

        if not devices:
            print("\n  No devices found!")
            print("  - Connect your phone via USB")
            print("  - Enable USB Debugging in Developer Options")
            print("  - Accept the authorization dialog on your phone")
            sys.exit(1)

        print(f"      Found {len(devices)} device(s):")
        for d in devices:
            state_icon = "✓" if d.state == DeviceState.DEVICE else "✗"
            print(f"      {state_icon} {d.serial} - {d.display_name} "
                  f"[{d.state.value}]")
            if d.state != DeviceState.DEVICE:
                print(f"        → {d.state_message}")

        # Pick device
        if serial:
            device = next((d for d in devices if d.serial == serial), None)
            if not device:
                print(f"\n  Device '{serial}' not found!")
                sys.exit(1)
        else:
            ready = [d for d in devices if d.state == DeviceState.DEVICE]
            if not ready:
                print("\n  No authorized devices found!")
                print("  Check the messages above for each device.")
                sys.exit(1)
            device = ready[0]
            serial = device.serial

        print(f"      Using: {device.serial} ({device.display_name})")

        # Step 3: Find and push server JAR
        print("[3/6] Pushing server to device...")
        server_jar = find_server_jar()
        print(f"      JAR: {server_jar}")
        adb.push_server(serial, server_jar)
        print("      Server pushed.")

        # Step 4: Set up port forwarding
        print("[4/6] Setting up port forwarding...")
        adb.forward(serial, VIDEO_LOCAL_PORT, adb.SOCKET_NAME_VIDEO)
        adb.forward(serial, CONTROL_LOCAL_PORT, adb.SOCKET_NAME_CONTROL)
        print(f"      Video:   localhost:{VIDEO_LOCAL_PORT} → "
              f"{adb.SOCKET_NAME_VIDEO}")
        print(f"      Control: localhost:{CONTROL_LOCAL_PORT} → "
              f"{adb.SOCKET_NAME_CONTROL}")

        # Step 5: Launch server
        print("[5/6] Launching server on device...")
        server_process = adb.launch_server(
            serial,
            max_size=args.max_size,
            bit_rate=args.bit_rate,
            max_fps=args.max_fps,
        )

        # Give the server a moment to start
        time.sleep(1)

        # Check if server is still running
        if server_process.poll() is not None:
            stdout = server_process.stdout.read().decode('utf-8', errors='replace')
            stderr = server_process.stderr.read().decode('utf-8', errors='replace')
            print(f"\n  Server failed to start!")
            if stdout:
                print(f"  stdout: {stdout}")
            if stderr:
                print(f"  stderr: {stderr}")
            sys.exit(1)

        print("      Server launched.")

        # Print server output in background
        def read_server_output():
            try:
                for line in server_process.stdout:
                    text = line.decode('utf-8', errors='replace').rstrip()
                    if text:
                        logger.debug(f"[SERVER] {text}")
            except Exception:
                pass

        output_thread = threading.Thread(
            target=read_server_output, daemon=True, name="server-output"
        )
        output_thread.start()

        # Step 6: Connect and dump H.264
        print(f"[6/6] Connecting and dumping H.264 to {args.output}...")
        reader = VideoStreamReader(host="127.0.0.1", port=VIDEO_LOCAL_PORT)
        reader.connect()

        handshake = reader.read_handshake()
        print(f"      Device: {handshake.device_name}")
        print(f"      Resolution: {handshake.width}x{handshake.height}")
        print(f"      Codec: {'H.264' if handshake.codec_id == 1 else 'H.265' if handshake.codec_id == 2 else 'AV1'}")

        dumper = H264FileDumper(args.output)

        duration_str = f"{args.duration}s" if args.duration > 0 else "unlimited"
        print(f"\n  ● Recording ({duration_str})... Press Ctrl+C to stop.\n")

        start_time = time.time()
        packet_count = 0
        total_bytes = 0

        try:
            while not stop_event.is_set():
                # Check duration
                if args.duration > 0:
                    elapsed = time.time() - start_time
                    if elapsed >= args.duration:
                        break

                packet = reader.read_packet()
                if packet is None:
                    print("  Stream ended (server disconnected).")
                    break

                if packet.data:
                    dumper.write_packet(packet)
                    packet_count += 1
                    total_bytes += len(packet.data)

                    # Progress indicator
                    if packet_count % 60 == 0:
                        elapsed = time.time() - start_time
                        fps = packet_count / elapsed if elapsed > 0 else 0
                        size_kb = total_bytes / 1024
                        print(f"  {elapsed:.1f}s | {packet_count} packets | "
                              f"{fps:.0f} pkt/s | {size_kb:.0f} KiB",
                              end="\r")

        except KeyboardInterrupt:
            pass

        # Done
        elapsed = time.time() - start_time
        print(f"\n\n  Recording complete!")
        print(f"  Duration:  {elapsed:.1f}s")
        print(f"  Packets:   {packet_count}")
        print(f"  Size:      {total_bytes / 1024:.0f} KiB")
        print(f"  Output:    {os.path.abspath(args.output)}")
        print(f"\n  Verify with:")
        print(f"    ffplay {args.output}")
        print()

        dumper.close()
        reader.close()

    except AdbError as e:
        print(f"\n  ADB Error: {e}")
        sys.exit(1)
    except ConnectionError as e:
        print(f"\n  Connection Error: {e}")
        print("  The server may not have started correctly.")
        print("  Try running with --verbose for more details.")
        sys.exit(1)
    except Exception as e:
        logger.exception(f"Unexpected error: {e}")
        sys.exit(1)
    finally:
        cleanup()


if __name__ == "__main__":
    main()
