#!/usr/bin/env python3
# server/build_server.py
# Automated zero-dependency builder for mirrordroid-server.jar.
# Downloads android.jar stub and r8.jar (D8 dex compiler), compiles Java sources,
# runs D8, and packages classes.dex into mirrordroid-server.jar.

import glob
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TOOLS_DIR = os.path.join(PROJECT_ROOT, "tools")
SERVER_DIR = os.path.join(PROJECT_ROOT, "server")
SRC_DIR = os.path.join(SERVER_DIR, "src")
BUILD_DIR = os.path.join(SERVER_DIR, "build")
CLASSES_DIR = os.path.join(BUILD_DIR, "classes")
DEX_DIR = os.path.join(BUILD_DIR, "dex")
OUTPUT_JAR = os.path.join(BUILD_DIR, "libs", "mirrordroid-server.jar")
ROOT_JAR = os.path.join(PROJECT_ROOT, "mirrordroid-server.jar")

ANDROID_JAR_URL = "https://raw.githubusercontent.com/Sable/android-platforms/master/android-34/android.jar"
R8_JAR_URL = "https://dl.google.com/dl/android/maven2/com/android/tools/r8/8.2.33/r8-8.2.33.jar"


def find_jdk():
    """Finds javac and java executables."""
    # Check known paths
    tools_jdk = glob.glob(os.path.join(TOOLS_DIR, "jdk*", "bin"))
    known_jdk_dirs = tools_jdk + [
        r"C:\Program Files\Eclipse Adoptium\jdk-17.0.21.102-hotspot\bin",
        r"C:\Program Files\Eclipse Adoptium\jdk-17.0.20.101-hotspot\bin",
        r"C:\Program Files\Java\jdk-17\bin",
        r"C:\Program Files\Microsoft\jdk-17\bin",
    ]
    for d in known_jdk_dirs:
        javac = os.path.join(d, "javac.exe" if os.name == "nt" else "javac")
        java = os.path.join(d, "java.exe" if os.name == "nt" else "java")
        if os.path.exists(javac) and os.path.exists(java):
            return javac, java

    # Check PATH
    javac = shutil.which("javac")
    java = shutil.which("java")
    if javac and java:
        return javac, java

    raise RuntimeError("JDK not found! Please install JDK 17 or ensure javac and java are in PATH.")


def download_file(url: str, dest_path: str, name: str):
    """Downloads a file if not already present."""
    if os.path.isfile(dest_path) and os.path.getsize(dest_path) > 0:
        print(f"  [+] {name} already downloaded ({os.path.getsize(dest_path)} bytes)")
        return

    print(f"  [*] Downloading {name}...")
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (MirrorDroid Builder)"})
    with urllib.request.urlopen(req) as resp, open(dest_path, "wb") as f:
        total = int(resp.headers.get("Content-Length", 0))
        downloaded = 0
        while True:
            chunk = resp.read(64 * 1024)
            if not chunk:
                break
            f.write(chunk)
            downloaded += len(chunk)
            if total > 0:
                percent = (downloaded / total) * 100
                print(f"\r    {downloaded / 1024 / 1024:.1f} MB / {total / 1024 / 1024:.1f} MB ({percent:.0f}%)", end="", flush=True)
    print("\n  [+] Download complete.")


def build():
    print("=" * 60)
    print(" MirrorDroid Server Builder (Zero-Dependency)")
    print("=" * 60)

    # 1. Locate JDK
    javac, java = find_jdk()
    print(f"\n[1/5] Located JDK:")
    print(f"  javac: {javac}")
    print(f"  java:  {java}")

    # 2. Download build tools (android.jar + r8.jar)
    print(f"\n[2/5] Checking Build Dependencies in tools/:")
    os.makedirs(TOOLS_DIR, exist_ok=True)
    android_jar = os.path.join(TOOLS_DIR, "android-34.jar")
    r8_jar = os.path.join(TOOLS_DIR, "r8.jar")

    download_file(ANDROID_JAR_URL, android_jar, "android-34.jar")
    download_file(R8_JAR_URL, r8_jar, "r8.jar (D8 compiler)")

    # 3. Clean and prepare build directories
    print(f"\n[3/5] Compiling Java source files with javac...")
    if os.path.exists(BUILD_DIR):
        shutil.rmtree(BUILD_DIR)
    os.makedirs(CLASSES_DIR, exist_ok=True)
    os.makedirs(DEX_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(OUTPUT_JAR), exist_ok=True)

    java_sources = glob.glob(os.path.join(SRC_DIR, "**", "*.java"), recursive=True)
    print(f"  Found {len(java_sources)} Java source files in src/")

    javac_cmd = [
        javac,
        "-cp", android_jar,
        "-d", CLASSES_DIR,
        "-source", "1.8",
        "-target", "1.8",
        "-encoding", "UTF-8",
    ] + java_sources

    ret = subprocess.run(javac_cmd)
    if ret.returncode != 0:
        print("ERROR: javac compilation failed!")
        sys.exit(ret.returncode)
    print("  [+] Java classes compiled successfully.")

    # 4. Run D8 to convert .class to classes.dex
    print(f"\n[4/5] Converting bytecode to Dalvik DEX via D8...")
    class_files = glob.glob(os.path.join(CLASSES_DIR, "**", "*.class"), recursive=True)

    d8_cmd = [
        java,
        "-cp", r8_jar,
        "com.android.tools.r8.D8",
        "--output", DEX_DIR,
        "--min-api", "21",
        "--lib", android_jar,
    ] + class_files

    ret = subprocess.run(d8_cmd)
    if ret.returncode != 0:
        print("ERROR: D8 DEX conversion failed!")
        sys.exit(ret.returncode)
    print("  [+] classes.dex generated successfully.")

    # 5. Package classes.dex into mirrordroid-server.jar
    print(f"\n[5/5] Packaging mirrordroid-server.jar...")
    dex_path = os.path.join(DEX_DIR, "classes.dex")
    if not os.path.exists(dex_path):
        print("ERROR: classes.dex not found!")
        sys.exit(1)

    dist_root = os.path.join(PROJECT_ROOT, "dist", "MirrorDroid")
    targets = [OUTPUT_JAR, ROOT_JAR, os.path.join(SERVER_DIR, "mirrordroid-server.jar")]
    if os.path.isdir(dist_root):
        targets.extend([
            os.path.join(dist_root, "mirrordroid-server.jar"),
            os.path.join(dist_root, "_internal", "mirrordroid-server.jar"),
            os.path.join(dist_root, "_internal", "server", "mirrordroid-server.jar"),
            os.path.join(dist_root, "_internal", "server", "build", "libs", "mirrordroid-server.jar"),
        ])

    for target in targets:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(dex_path, "classes.dex")
        print(f"  [+] Output JAR created: {target} ({os.path.getsize(target)} bytes)")

    print("\n" + "=" * 60)
    print(" BUILD SUCCESSFUL! Server JAR is ready for deployment.")
    print("=" * 60)
    print("\nYou can now launch MirrorDroid with your phone connected:")
    print("  python mirrordroid_view.py\n")


if __name__ == "__main__":
    build()
