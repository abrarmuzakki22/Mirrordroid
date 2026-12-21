# client/updater.py
# Self-update checker and installer using GitHub Releases API for MirrorDroid.
# Supports lightweight app patches (~6 MB), persistent download caching,
# HTTP Range resume, and reliable robocopy-based replacement with logging.

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

logger = logging.getLogger("mirrordroid.updater")

APP_VERSION = "1.1.5"
GITHUB_REPO = "abrarmuzakki22/Mirrordroid"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"


@dataclass
class UpdateInfo:
    current_version: str
    latest_version: str
    has_update: bool
    release_url: str
    zip_download_url: Optional[str] = None
    patch_download_url: Optional[str] = None
    release_notes: str = ""


def parse_version(tag: str) -> Tuple[int, ...]:
    """Parses semantic version tags like 'v1.2.3' or '1.2.3' into integer tuples."""
    cleaned = (tag or "").strip().lstrip("vV").split("-", 1)[0]
    parts = []
    for seg in cleaned.split("."):
        digits = "".join(ch for ch in seg if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) if parts else (0,)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    """Returns True if latest version tuple is strictly greater than current."""
    a = parse_version(latest)
    b = parse_version(current)
    max_len = max(len(a), len(b))
    a_pad = a + (0,) * (max_len - len(a))
    b_pad = b + (0,) * (max_len - len(b))
    return a_pad > b_pad


def get_update_cache_dir() -> str:
    """Returns a persistent folder for caching/resuming downloaded updates."""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    path = os.path.join(base, "MirrorDroid", "updates")
    os.makedirs(path, exist_ok=True)
    return path


def get_updater_log_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    log_dir = os.path.join(base, "MirrorDroid", "logs")
    os.makedirs(log_dir, exist_ok=True)
    return os.path.join(log_dir, "updater.log")


def _cleanup_old_cache(cache_dir: str, keep_prefix: str):
    """Removes stale cached zips from previous versions while keeping the current target."""
    try:
        for fname in os.listdir(cache_dir):
            if fname.startswith(keep_prefix):
                continue
            if fname.endswith((".zip", ".part")):
                try:
                    os.remove(os.path.join(cache_dir, fname))
                except OSError:
                    pass
    except OSError:
        pass


def check_for_updates(timeout: float = 8.0) -> UpdateInfo:
    """Queries GitHub Releases API for the latest MirrorDroid release."""
    req = urllib.request.Request(
        RELEASES_API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"MirrorDroid/{APP_VERSION}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    tag = data.get("tag_name") or data.get("name") or APP_VERSION
    html_url = data.get("html_url") or RELEASES_PAGE_URL
    notes = (data.get("body") or "").strip()
    zip_url = None
    patch_url = None
    for asset in data.get("assets") or []:
        name = (asset.get("name") or "").lower()
        url = asset.get("browser_download_url")
        if name.endswith(".zip") and "apppatch" in name:
            patch_url = url
        elif name.endswith(".zip") and "portable" in name:
            zip_url = url
    if not zip_url:
        for asset in data.get("assets") or []:
            name = (asset.get("name") or "").lower()
            if name.endswith(".zip") and "apppatch" not in name:
                zip_url = asset.get("browser_download_url")
                break

    return UpdateInfo(
        current_version=APP_VERSION,
        latest_version=str(tag).lstrip("vV"),
        has_update=is_newer_version(tag, APP_VERSION),
        release_url=html_url,
        zip_download_url=zip_url,
        patch_download_url=patch_url,
        release_notes=notes[:600],
    )


def get_install_root_dir() -> str:
    """Returns the directory containing MirrorDroid.exe (or project root in dev mode)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def choose_best_update_url(info: UpdateInfo, install_dir: Optional[str] = None) -> Tuple[Optional[str], bool]:
    """
    Chooses the smallest safe update artifact for the current installation:
    - Uses MirrorDroid-AppPatch.zip (~6 MB) for same major.minor updates when _internal exists.
    - Falls back to full MirrorDroid-Windows-Portable.zip (~94 MB) otherwise.
    Returns (url, is_patch).
    """
    if install_dir is None:
        install_dir = get_install_root_dir()
        if not getattr(sys, "frozen", False):
            dist_candidate = os.path.join(install_dir, "dist", "MirrorDroid")
            if os.path.isdir(dist_candidate):
                install_dir = dist_candidate

    cur_v = parse_version(info.current_version)
    lat_v = parse_version(info.latest_version)
    cur_mm = (cur_v + (0, 0))[:2]
    lat_mm = (lat_v + (0, 0))[:2]
    has_runtime = os.path.isdir(os.path.join(install_dir, "_internal"))

    if info.patch_download_url and has_runtime and cur_mm == lat_mm:
        return info.patch_download_url, True
    return info.zip_download_url, False


def _is_valid_zip(path: str) -> bool:
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return False
    try:
        with zipfile.ZipFile(path, "r") as zf:
            return zf.testzip() is None
    except Exception:
        return False


def _cache_paths_for_url(zip_url: str, version: str, cache_dir: str) -> Tuple[str, str, str]:
    safe_ver = "".join(ch if ch.isalnum() or ch in ".-_" else "_" for ch in (version or "latest"))
    digest = hashlib.sha256(zip_url.encode("utf-8")).hexdigest()[:8]
    prefix = f"MirrorDroid-{safe_ver}-{digest}"
    zip_path = os.path.join(cache_dir, f"{prefix}.zip")
    part_path = zip_path + ".part"
    return prefix, zip_path, part_path


def download_and_apply_windows_update(
    zip_url: str,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
    version: str = "",
    cache_dir: Optional[str] = None,
    launch_updater: bool = True,
) -> bool:
    """
    Downloads (or resumes / reuses from persistent cache) the update ZIP,
    extracts it, and launches a detached PowerShell updater using robocopy
    with retries and logging to reliably replace locked files.
    progress_cb receives (downloaded_bytes, total_bytes, status_message).
    """
    if os.name != "nt" or not zip_url:
        return False

    cdir = cache_dir or get_update_cache_dir()
    os.makedirs(cdir, exist_ok=True)
    prefix, zip_path, part_path = _cache_paths_for_url(zip_url, version, cdir)
    _cleanup_old_cache(cdir, keep_prefix=prefix)
    stage_dir = os.path.join(cdir, f"stage_{prefix}")

    try:
        # 1. Reuse already-downloaded valid ZIP (no forced re-download!)
        if _is_valid_zip(zip_path):
            sz = os.path.getsize(zip_path)
            if progress_cb:
                progress_cb(sz, sz, "Menggunakan file pembaruan dari cache...")
        else:
            if os.path.exists(zip_path):
                try:
                    os.remove(zip_path)
                except OSError:
                    pass

            existing_bytes = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
            headers = {"User-Agent": f"MirrorDroid/{APP_VERSION}"}
            if existing_bytes > 0:
                headers["Range"] = f"bytes={existing_bytes}-"
                if progress_cb:
                    progress_cb(existing_bytes, 0, "Melanjutkan unduhan sebelumnya...")
            elif progress_cb:
                progress_cb(0, 0, "Menghubungkan ke server GitHub...")

            req = urllib.request.Request(zip_url, headers=headers)
            resumed = False
            try:
                resp = urllib.request.urlopen(req, timeout=60)
            except urllib.error.HTTPError as he:
                if he.code == 416 and existing_bytes > 0:
                    # Server says range already satisfied -> promote .part and verify
                    os.replace(part_path, zip_path)
                    if not _is_valid_zip(zip_path):
                        os.remove(zip_path)
                        raise
                    resp = None
                else:
                    raise

            if resp is not None:
                with resp:
                    status = getattr(resp, "status", 200)
                    content_len = int(resp.headers.get("Content-Length") or 0)
                    if status == 206 and existing_bytes > 0:
                        resumed = True
                        total = existing_bytes + content_len if content_len > 0 else 0
                        cr = resp.headers.get("Content-Range") or ""
                        if "/" in cr:
                            tail = cr.rsplit("/", 1)[-1].strip()
                            if tail.isdigit():
                                total = int(tail)
                        downloaded = existing_bytes
                        mode = "ab"
                    else:
                        total = content_len
                        downloaded = 0
                        mode = "wb"

                    last_report = 0.0
                    label = "Melanjutkan unduhan..." if resumed else "Mengunduh pembaruan..."
                    if progress_cb:
                        progress_cb(downloaded, total, label)

                    with open(part_path, mode) as out:
                        while True:
                            if cancel_event and cancel_event.is_set():
                                raise InterruptedError("Unduhan dibatalkan oleh pengguna.")
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            out.write(chunk)
                            downloaded += len(chunk)
                            now = time.monotonic()
                            if progress_cb and (now - last_report >= 0.08 or (total > 0 and downloaded >= total)):
                                last_report = now
                                progress_cb(downloaded, total, label)

                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Unduhan dibatalkan oleh pengguna.")

                os.replace(part_path, zip_path)

            if not _is_valid_zip(zip_path):
                try:
                    os.remove(zip_path)
                except OSError:
                    pass
                raise zipfile.BadZipFile("File pembaruan tidak lengkap atau rusak.")

        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Unduhan dibatalkan oleh pengguna.")

        total_sz = os.path.getsize(zip_path)
        if progress_cb:
            progress_cb(total_sz, total_sz, "Mengekstrak paket pembaruan...")

        if os.path.isdir(stage_dir):
            shutil.rmtree(stage_dir, ignore_errors=True)
        os.makedirs(stage_dir, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(stage_dir)

        src_dir = os.path.join(stage_dir, "MirrorDroid")
        if not os.path.isdir(src_dir):
            src_dir = stage_dir

        install_dir = get_install_root_dir()
        if not getattr(sys, "frozen", False):
            dist_candidate = os.path.join(install_dir, "dist", "MirrorDroid")
            if os.path.isdir(dist_candidate):
                install_dir = dist_candidate
        exe_path = os.path.join(install_dir, "MirrorDroid.exe")
        pid = os.getpid()
        log_path = get_updater_log_path()

        ps_script = os.path.join(cdir, "apply_update.ps1")
        with open(ps_script, "w", encoding="utf-8") as f:
            f.write(
                f"$ErrorActionPreference = 'Continue'\n"
                f"$log = '{log_path}'\n"
                f"\"[$(Get-Date -Format 's')] Updating '{install_dir}' from '{src_dir}'\" | Add-Content -Path $log\n"
                f"Wait-Process -Id {pid} -Timeout 20 -ErrorAction SilentlyContinue\n"
                f"Get-Process MirrorDroid, adb, cloudflared -ErrorAction SilentlyContinue | "
                f"Where-Object {{ $_.Path -and $_.Path -like '{install_dir}*' }} | "
                f"Stop-Process -Force -ErrorAction SilentlyContinue\n"
                f"Start-Sleep -Milliseconds 800\n"
                f"$rc = 0\n"
                f"robocopy '{src_dir}' '{install_dir}' /E /IS /IT /R:10 /W:1 /NFL /NDL /NJH /NJS | Out-Null\n"
                f"$rc = $LASTEXITCODE\n"
                f"\"[$(Get-Date -Format 's')] robocopy exit code: $rc\" | Add-Content -Path $log\n"
                f"if ($rc -lt 8) {{\n"
                f"    Remove-Item -Path '{stage_dir}' -Recurse -Force -ErrorAction SilentlyContinue\n"
                f"    Remove-Item -Path '{zip_path}' -Force -ErrorAction SilentlyContinue\n"
                f"}} else {{\n"
                f"    \"[$(Get-Date -Format 's')] Update copy failed (rc=$rc); keeping cached zip '{zip_path}'\" | Add-Content -Path $log\n"
                f"}}\n"
                f"if (Test-Path '{exe_path}') {{\n"
                f"    Start-Process -FilePath '{exe_path}' -WorkingDirectory '{install_dir}'\n"
                f"}}\n"
            )

        if launch_updater:
            subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_script],
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        return True
    except InterruptedError:
        # Keep .part file so the next attempt resumes instead of re-downloading from 0!
        shutil.rmtree(stage_dir, ignore_errors=True)
        return False
    except Exception:
        # Keep valid .part file for resume; stage dir can be recreated cleanly.
        shutil.rmtree(stage_dir, ignore_errors=True)
        raise
