#!/usr/bin/env python3
# scripts/build_executable.py
# Automated packaging script for MirrorDroid desktop standalone executable.

import os
import shutil
import subprocess
import sys
import time


def check_prerequisites():
    """Checks that all required dependencies for packaging are available."""
    print("Checking packaging prerequisites...")
    try:
        import PySide6
        print(f"  [OK] PySide6 {PySide6.__version__}")
    except ImportError:
        print("  [X] PySide6 missing! Run: pip install PySide6")
        return False

    try:
        import av
        print(f"  [OK] PyAV {av.__version__}")
    except ImportError:
        print("  [X] PyAV missing! Run: pip install av")
        return False

    try:
        import PyInstaller
        print(f"  [OK] PyInstaller {PyInstaller.__version__}")
    except ImportError:
        print("  [X] PyInstaller missing! Run: pip install pyinstaller")
        return False

    return True


def post_build_sync(dist_dir: str):
    """Guarantees that all required C-extension DLLs (PyAV, NumPy) and assets are present in dist."""
    import glob
    print("\nRunning post-build verification and DLL synchronization...")
    internal_dir = os.path.join(dist_dir, "_internal")
    os.makedirs(internal_dir, exist_ok=True)

    # 1. Sync PyAV DLLs (av.libs only — a second copy at the bundle root just doubles the size)
    try:
        import av
        av_libs_src = os.path.join(os.path.dirname(os.path.dirname(av.__file__)), "av.libs")
        if os.path.isdir(av_libs_src):
            av_libs_dest = os.path.join(internal_dir, "av.libs")
            os.makedirs(av_libs_dest, exist_ok=True)
            for dll in glob.glob(os.path.join(av_libs_src, "*.dll")):
                fname = os.path.basename(dll)
                shutil.copy2(dll, os.path.join(av_libs_dest, fname))
            print(f"  [OK] Synchronized all PyAV FFmpeg DLLs from {av_libs_src}")
    except Exception as e:
        print(f"  [WARNING] Could not sync av.libs: {e}")

    # 2. Sync NumPy DLLs (numpy.libs only)
    try:
        import numpy
        np_libs_src = os.path.join(os.path.dirname(os.path.dirname(numpy.__file__)), "numpy.libs")
        if os.path.isdir(np_libs_src):
            np_libs_dest = os.path.join(internal_dir, "numpy.libs")
            os.makedirs(np_libs_dest, exist_ok=True)
            for dll in glob.glob(os.path.join(np_libs_src, "*.dll")):
                fname = os.path.basename(dll)
                shutil.copy2(dll, os.path.join(np_libs_dest, fname))
            print(f"  [OK] Synchronized all NumPy BLAS DLLs from {np_libs_src}")
    except Exception as e:
        print(f"  [WARNING] Could not sync numpy.libs: {e}")

    # 3. Verify server JAR
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    jar_src = os.path.join(project_root, "mirrordroid-server.jar")
    if os.path.exists(jar_src):
        shutil.copy2(jar_src, os.path.join(dist_dir, "mirrordroid-server.jar"))
        shutil.copy2(jar_src, os.path.join(internal_dir, "mirrordroid-server.jar"))
        print(f"  [OK] Bundled mirrordroid-server.jar ({os.path.getsize(jar_src):,} bytes)")

    # 4. Smoke test _core.pyd DLL loading
    try:
        import ctypes
        core_pyd = os.path.join(internal_dir, "av", "_core.pyd")
        if os.path.exists(core_pyd):
            cookie1 = os.add_dll_directory(internal_dir)
            cookie2 = os.add_dll_directory(os.path.join(internal_dir, "av.libs"))
            ctypes.WinDLL(core_pyd)
            print("  [OK] Smoke test PASSED: av._core.pyd loads with zero DLL errors!")
    except Exception as e:
        print(f"  [ERROR] Smoke test FAILED: {e}")
        sys.exit(1)


def build_package():
    """Executes PyInstaller build using mirrordroid.spec."""
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    spec_path = os.path.join(project_root, "mirrordroid.spec")

    if not os.path.exists(spec_path):
        print(f"ERROR: Specification file not found at {spec_path}")
        sys.exit(1)

    # Ensure no previous instance or bundled adb daemon is locking files in dist/
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/IM", "MirrorDroid.exe"], capture_output=True)
        subprocess.run(["taskkill", "/F", "/IM", "adb.exe"], capture_output=True)
        time.sleep(1.2)

    print(f"\nBuilding MirrorDroid from {spec_path}...")
    cmd = [
        sys.executable,
        "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        spec_path,
    ]

    result = subprocess.run(cmd, cwd=project_root)
    if result.returncode != 0:
        print("\nERROR: PyInstaller build failed!")
        sys.exit(result.returncode)

    dist_dir = os.path.join(project_root, "dist", "MirrorDroid")
    post_build_sync(dist_dir)
    print(f"\n[OK] Build successful! Standalone distribution located at:\n  {dist_dir}\n")


if __name__ == "__main__":
    if check_prerequisites():
        build_package()
    else:
        print("\nPlease install the missing dependencies before building.")
        sys.exit(1)

