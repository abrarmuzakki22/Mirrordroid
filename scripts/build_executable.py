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
    dist_dir = os.path.abspath(dist_dir)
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

    # 4. Synchronize Qt platform plugins & write qt.conf to eliminate plugin initialization failures
    qt_conf_content = "[Paths]\nPrefix = _internal\nPlugins = PySide6/plugins\n"
    with open(os.path.join(dist_dir, "qt.conf"), "w", encoding="utf-8") as f:
        f.write(qt_conf_content)
    with open(os.path.join(internal_dir, "qt.conf"), "w", encoding="utf-8") as f:
        f.write(qt_conf_content)

    for plug_dir in ["platforms", "styles"]:
        src = os.path.join(internal_dir, "PySide6", "plugins", plug_dir)
        if not os.path.isdir(src):
            src = os.path.join(internal_dir, plug_dir)
        if os.path.isdir(src):
            dest = os.path.join(dist_dir, plug_dir)
            os.makedirs(dest, exist_ok=True)
            for f in glob.glob(os.path.join(src, "*.dll")):
                shutil.copy2(f, os.path.join(dest, os.path.basename(f)))
            print(f"  [OK] Synchronized Qt {plug_dir} to root distribution")

    # 5. Smoke test _core.pyd DLL loading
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

    stage_dist = os.path.join(project_root, "dist_stage")
    dist_dir = os.path.join(project_root, "dist", "MirrorDroid")

    print(f"\nBuilding MirrorDroid from {spec_path}...")
    cmd = [
        sys.executable,
        "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath", stage_dist,
        spec_path,
    ]

    result = subprocess.run(cmd, cwd=project_root)
    if result.returncode != 0:
        print("\nERROR: PyInstaller build failed!")
        sys.exit(result.returncode)

    staged_dir = os.path.join(stage_dist, "MirrorDroid")
    post_build_sync(staged_dir)

    # Sync contents into dist/MirrorDroid without deleting the root directory handle
    # (prevents WinError 32 if Windows Explorer or a terminal has dist/MirrorDroid open).
    os.makedirs(dist_dir, exist_ok=True)
    for entry in os.listdir(dist_dir):
        entry_path = os.path.join(dist_dir, entry)
        if os.path.isdir(entry_path) and not os.path.islink(entry_path):
            shutil.rmtree(entry_path, ignore_errors=True)
        else:
            try:
                os.remove(entry_path)
            except OSError:
                pass
    shutil.copytree(staged_dir, dist_dir, dirs_exist_ok=True)
    shutil.rmtree(stage_dist, ignore_errors=True)

    # Maintain root MirrorDroid.exe and _internal junction so running from project root works cleanly
    try:
        root_exe = os.path.join(project_root, "MirrorDroid.exe")
        shutil.copy2(os.path.join(dist_dir, "MirrorDroid.exe"), root_exe)
        root_internal = os.path.join(project_root, "_internal")
        target_internal = os.path.join(dist_dir, "_internal")
        if not os.path.exists(root_internal):
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", root_internal, target_internal], capture_output=True)
            else:
                os.symlink(target_internal, root_internal)
    except Exception as e:
        print(f"  [NOTE] Root shortcut/junction sync notice: {e}")

    print(f"\n[OK] Build successful! Standalone distribution located at:\n  {dist_dir}\n")
    create_portable_zip(dist_dir)


def create_portable_zip(dist_dir: str) -> str:
    """Packages the standalone dist/MirrorDroid folder into a zero-setup portable ZIP."""
    import zipfile

    dist_parent = os.path.dirname(dist_dir)
    readme_path = os.path.join(dist_dir, "CARA_PAKAI.txt")
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write(
            "MirrorDroid Portable (Windows)\n"
            "==============================\n\n"
            "Tidak perlu install Python, ADB, atau setup tambahan!\n\n"
            "Info Penting:\n"
            "- Jika Anda menjalankan Launch_MirrorDroid.bat dari GitHub ZIP,\n"
            "  MirrorDroid.exe dan shortcut Desktop 'MirrorDroid' otomatis dibuat.\n"
            "- Tidak memerlukan root di HP Android.\n\n"
            "Cara Menggunakan:\n"
            "1. Ekstrak seluruh isi file .zip ini ke folder mana saja (atau buka dari Desktop).\n"
            "2. Buka folder 'MirrorDroid' lalu klik 2x 'MirrorDroid.exe'.\n"
            "3. Hubungkan HP Android via kabel USB (USB Debugging aktif) atau Wi-Fi LAN yang sama.\n\n"
            "Jika Anda melewati panduan awal, buka tombol '? Panduan' di pojok kanan atas\n"
            "aplikasi (atau tekan F1 saat mirroring) untuk melihat panduan lengkap kapan saja.\n"
        )

    zip_path = os.path.join(dist_parent, "MirrorDroid-Windows-Portable.zip")
    if os.path.exists(zip_path):
        os.remove(zip_path)

    print(f"Creating portable ZIP archive: {zip_path} ...")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root_dir, _dirs, files in os.walk(dist_dir):
            for fname in files:
                if fname == ".env" or fname.startswith(".env.") and fname != ".env.example":
                    continue
                full_path = os.path.join(root_dir, fname)
                rel_path = os.path.relpath(full_path, dist_parent)
                zf.write(full_path, rel_path)

    size_mb = os.path.getsize(zip_path) / (1024 * 1024)
    print(f"[OK] Portable ZIP ready: {zip_path} ({size_mb:.1f} MB)\n")

    # Lightweight patch ZIP (~6 MB) containing only app binaries & metadata so
    # existing users don't have to re-download ~90 MB of unchanged Qt/FFmpeg DLLs.
    patch_zip_path = os.path.join(dist_parent, "MirrorDroid-AppPatch.zip")
    if os.path.exists(patch_zip_path):
        os.remove(patch_zip_path)
    patch_files = ["MirrorDroid.exe", "mirrordroid-server.jar", "CARA_PAKAI.txt", "qt.conf"]
    print(f"Creating lightweight app patch archive: {patch_zip_path} ...")
    with zipfile.ZipFile(patch_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as pzf:
        for fname in patch_files:
            full_path = os.path.join(dist_dir, fname)
            if os.path.isfile(full_path):
                rel_path = os.path.relpath(full_path, dist_parent)
                pzf.write(full_path, rel_path)
    patch_mb = os.path.getsize(patch_zip_path) / (1024 * 1024)
    print(f"[OK] App patch ZIP ready: {patch_zip_path} ({patch_mb:.1f} MB)\n")
    return zip_path


if __name__ == "__main__":
    if "--zip-only" in sys.argv:
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        dist_dir = os.path.join(project_root, "dist", "MirrorDroid")
        if not os.path.exists(dist_dir):
            print(f"ERROR: {dist_dir} not found. Run without --zip-only first.")
            sys.exit(1)
        create_portable_zip(dist_dir)
    elif check_prerequisites():
        build_package()
    else:
        print("\nPlease install the missing dependencies before building.")
        sys.exit(1)

