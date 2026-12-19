#!/usr/bin/env python3
# android_client/build_apk.py
# Zero-Gradle standalone builder for MirrorDroidMobile.apk using tools/aapt2, javac, r8 (D8), and Google apksig.

import glob
import os
import shutil
import struct
import subprocess
import sys
import urllib.request
import zipfile

ANDROID_CLIENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(ANDROID_CLIENT_DIR, ".."))
TOOLS_DIR = os.path.join(PROJECT_ROOT, "tools")
BUILD_DIR = os.path.join(ANDROID_CLIENT_DIR, "build")
RES_DIR = os.path.join(ANDROID_CLIENT_DIR, "res")
SRC_DIR = os.path.join(ANDROID_CLIENT_DIR, "src")
GEN_DIR = os.path.join(BUILD_DIR, "gen")
CLASSES_DIR = os.path.join(BUILD_DIR, "classes")
SIGNER_CLASSES_DIR = os.path.join(BUILD_DIR, "signer_classes")
DEX_DIR = os.path.join(BUILD_DIR, "dex")
OUTPUT_APK = os.path.join(PROJECT_ROOT, "MirrorDroidMobile.apk")

APKSIG_URL = "https://dl.google.com/dl/android/maven2/com/android/tools/build/apksig/8.2.2/apksig-8.2.2.jar"


def find_jdk_tool(name: str) -> str:
    ext = ".exe" if os.name == "nt" else ""
    tools_jdk = glob.glob(os.path.join(TOOLS_DIR, "jdk*", "bin"))
    for d in tools_jdk + [
        r"C:\Program Files\Eclipse Adoptium\jdk-17.0.21.102-hotspot\bin",
        r"C:\Program Files\Eclipse Adoptium\jdk-17.0.20.101-hotspot\bin",
        r"C:\Program Files\Java\jdk-17\bin",
        r"C:\Program Files\Microsoft\jdk-17\bin",
    ]:
        p = os.path.join(d, name + ext)
        if os.path.isfile(p):
            return p
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(f"JDK tool '{name}' not found.")


def ensure_file(url: str, dest: str, label: str):
    if os.path.isfile(dest) and os.path.getsize(dest) > 0:
        return
    print(f"[*] Downloading {label}...")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "MirrorDroid-APK-Builder/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out)


def sync_launcher_icon():
    icon_src = os.path.join(PROJECT_ROOT, "assets", "icon.png")
    icon_dst = os.path.join(RES_DIR, "mipmap-xxhdpi", "ic_launcher.png")
    os.makedirs(os.path.dirname(icon_dst), exist_ok=True)
    if os.path.isfile(icon_src):
        shutil.copyfile(icon_src, icon_dst)


def ensure_debug_keystore(keytool: str, ks_path: str):
    if os.path.isfile(ks_path):
        return
    print("[*] Generating debug keystore...")
    subprocess.run(
        [
            keytool, "-genkeypair", "-v",
            "-keystore", ks_path,
            "-storetype", "PKCS12",
            "-storepass", "android",
            "-alias", "mirrordroid",
            "-keypass", "android",
            "-keyalg", "RSA",
            "-keysize", "2048",
            "-validity", "10000",
            "-dname", "CN=MirrorDroid,O=MirrorDroid,C=ID",
        ],
        check=True,
    )


def repack_with_dex_and_align(base_apk: str, dex_file: str, aligned_apk: str):
    """Merges classes.dex into APK and 4-byte aligns STORED entries (required by Android 11+ resources.arsc)."""
    merged_tmp = aligned_apk + ".raw.zip"
    with zipfile.ZipFile(base_apk, "r") as zin, zipfile.ZipFile(merged_tmp, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            new_info = zipfile.ZipInfo(item.filename, date_time=(2026, 1, 1, 0, 0, 0))
            if item.filename == "resources.arsc":
                new_info.compress_type = zipfile.ZIP_STORED
            else:
                new_info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(new_info, data)
        with open(dex_file, "rb") as fdex:
            dex_info = zipfile.ZipInfo("classes.dex", date_time=(2026, 1, 1, 0, 0, 0))
            dex_info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(dex_info, fdex.read())

    # 4-byte align uncompressed (ZIP_STORED) local file data offsets (equivalent to zipalign -p 4)
    with zipfile.ZipFile(merged_tmp, "r") as zin, zipfile.ZipFile(aligned_apk, "w") as zout:
        offset = 0
        for item in zin.infolist():
            data = zin.read(item.filename)
            new_info = zipfile.ZipInfo(item.filename, date_time=(2026, 1, 1, 0, 0, 0))
            new_info.compress_type = item.compress_type
            fname_len = len(item.filename.encode("utf-8"))
            if item.compress_type == zipfile.ZIP_STORED:
                header_len = 30 + fname_len
                rem = (offset + header_len) % 4
                pad = (4 - rem) % 4
                if pad:
                    new_info.extra = b"\x00" * pad
            zout.writestr(new_info, data)
            actual_extra = len(new_info.extra or b"")
            compressed_size = zout.getinfo(item.filename).compress_size
            offset += 30 + fname_len + actual_extra + compressed_size


def build():
    print("=" * 60)
    print(" MirrorDroid Mobile Native APK Builder")
    print("=" * 60)

    javac = find_jdk_tool("javac")
    java = find_jdk_tool("java")
    keytool = find_jdk_tool("keytool")
    aapt2 = os.path.join(TOOLS_DIR, "aapt2", "aapt2.exe")
    android_jar = os.path.join(TOOLS_DIR, "android-34.jar")
    if not os.path.isfile(android_jar):
        sdk_root = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or ""
        if sdk_root:
            for api in ("android-34", "android-35", "android-33"):
                cand = os.path.join(sdk_root, "platforms", api, "android.jar")
                if os.path.isfile(cand):
                    android_jar = cand
                    break
        if not os.path.isfile(android_jar):
            plat_zip = os.path.join(TOOLS_DIR, "platform-34.zip")
            ensure_file("https://dl.google.com/android/repository/platform-34-ext7_r02.zip", plat_zip, "android-34.jar")
            with zipfile.ZipFile(plat_zip, "r") as zf:
                for member in zf.namelist():
                    if member.endswith("/android.jar"):
                        with zf.open(member) as src, open(android_jar, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        break
            if os.path.isfile(plat_zip):
                os.remove(plat_zip)

    r8_jar = os.path.join(TOOLS_DIR, "r8.jar")
    if not os.path.isfile(r8_jar):
        sdk_root = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or ""
        if sdk_root:
            d8_cands = sorted(glob.glob(os.path.join(sdk_root, "build-tools", "*", "lib", "d8.jar")), reverse=True)
            if d8_cands:
                r8_jar = d8_cands[0]
        if not os.path.isfile(r8_jar):
            ensure_file("https://dl.google.com/dl/android/maven2/com/android/tools/r8/8.2.47/r8-8.2.47.jar", r8_jar, "r8.jar")
    apksig_jar = os.path.join(TOOLS_DIR, "apksig-8.2.2.jar")
    user_android_debug = os.path.expanduser(os.path.join("~", ".android", "debug.keystore"))
    if os.path.isfile(user_android_debug):
        keystore_path = user_android_debug
        key_alias = "androiddebugkey"
    else:
        keystore_path = os.path.join(TOOLS_DIR, "mirrordroid-debug.p12")
        key_alias = "mirrordroid"

    if not os.path.isfile(aapt2) or not os.path.isfile(android_jar) or not os.path.isfile(r8_jar):
        raise RuntimeError("Missing aapt2.exe, android-34.jar, or r8.jar in tools/")

    ensure_file(APKSIG_URL, apksig_jar, "apksig-8.2.2.jar")
    if keystore_path != user_android_debug:
        ensure_debug_keystore(keytool, keystore_path)
    sync_launcher_icon()

    if os.path.exists(BUILD_DIR):
        shutil.rmtree(BUILD_DIR)
    for d in (BUILD_DIR, GEN_DIR, CLASSES_DIR, SIGNER_CLASSES_DIR, DEX_DIR):
        os.makedirs(d, exist_ok=True)

    # 1. Compile Android resources with aapt2
    res_flat_zip = os.path.join(BUILD_DIR, "compiled_res.zip")
    print("[1/5] Compiling resources via aapt2...")
    subprocess.run([aapt2, "compile", "--dir", RES_DIR, "-o", res_flat_zip], check=True)

    base_apk = os.path.join(BUILD_DIR, "base.apk")
    manifest_path = os.path.join(ANDROID_CLIENT_DIR, "AndroidManifest.xml")
    print("[2/5] Linking resources and generating R.java...")
    subprocess.run(
        [
            aapt2, "link",
            "-I", android_jar,
            "--manifest", manifest_path,
            "--java", GEN_DIR,
            "-o", base_apk,
            res_flat_zip,
        ],
        check=True,
    )

    # 2. Compile Java source + generated R.java
    print("[3/5] Compiling Java sources...")
    java_files = glob.glob(os.path.join(SRC_DIR, "**", "*.java"), recursive=True) + glob.glob(
        os.path.join(GEN_DIR, "**", "*.java"), recursive=True
    )
    subprocess.run(
        [javac, "-cp", android_jar, "-d", CLASSES_DIR, "-source", "1.8", "-target", "1.8", "-encoding", "UTF-8"]
        + java_files,
        check=True,
    )

    # 3. DEX with D8 (r8.jar)
    print("[4/5] Compiling DEX with D8...")
    class_files = glob.glob(os.path.join(CLASSES_DIR, "**", "*.class"), recursive=True)
    subprocess.run(
        [java, "-cp", r8_jar, "com.android.tools.r8.D8", "--min-api", "24", "--lib", android_jar, "--output", DEX_DIR]
        + class_files,
        check=True,
    )

    # 4. Merge classes.dex + 4-byte align + sign (v1+v2+v3)
    print("[5/5] Aligning & signing APK (v1+v2+v3)...")
    aligned_apk = os.path.join(BUILD_DIR, "aligned-unsigned.apk")
    repack_with_dex_and_align(base_apk, os.path.join(DEX_DIR, "classes.dex"), aligned_apk)

    signer_java = os.path.join(ANDROID_CLIENT_DIR, "ApkSignerTool.java")
    subprocess.run(
        [javac, "-cp", apksig_jar, "-d", SIGNER_CLASSES_DIR, "-source", "1.8", "-target", "1.8", signer_java],
        check=True,
    )
    cp_sep = ";" if os.name == "nt" else ":"
    subprocess.run(
        [
            java,
            "-cp",
            f"{SIGNER_CLASSES_DIR}{cp_sep}{apksig_jar}",
            "ApkSignerTool",
            aligned_apk,
            OUTPUT_APK,
            keystore_path,
            "android",
            key_alias,
        ],
        check=True,
    )

    public_apk = os.path.join(PROJECT_ROOT, "signaling", "public", "MirrorDroid-Mobile.apk")
    os.makedirs(os.path.dirname(public_apk), exist_ok=True)
    shutil.copy2(OUTPUT_APK, public_apk)
    print(f"\n[OK] MirrorDroidMobile.apk built cleanly: {OUTPUT_APK} ({os.path.getsize(OUTPUT_APK)} bytes)")
    print(f"[OK] Synced downloadable APK to: {public_apk}")


if __name__ == "__main__":
    build()

