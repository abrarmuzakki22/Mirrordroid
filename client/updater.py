# client/updater.py
# Self-update checker and installer using GitHub Releases API for MirrorDroid.

import json
import logging
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

logger = logging.getLogger("mirrordroid.updater")

APP_VERSION = "1.1.1"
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
    for asset in data.get("assets") or []:
        name = (asset.get("name") or "").lower()
        if name.endswith(".zip") and "portable" in name:
            zip_url = asset.get("browser_download_url")
            break
    if not zip_url:
        for asset in data.get("assets") or []:
            name = (asset.get("name") or "").lower()
            if name.endswith(".zip"):
                zip_url = asset.get("browser_download_url")
                break

    return UpdateInfo(
        current_version=APP_VERSION,
        latest_version=str(tag).lstrip("vV"),
        has_update=is_newer_version(tag, APP_VERSION),
        release_url=html_url,
        zip_download_url=zip_url,
        release_notes=notes[:600],
    )


def get_install_root_dir() -> str:
    """Returns the directory containing MirrorDroid.exe (or project root in dev mode)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def download_and_apply_windows_update(
    zip_url: str,
    progress_cb: Optional[Callable[[int], None]] = None,
) -> bool:
    """
    Downloads the portable ZIP release, extracts it to a temp folder, and launches
    a detached PowerShell updater that replaces files after MirrorDroid exits,
    then restarts MirrorDroid.exe.
    """
    if os.name != "nt" or not zip_url:
        return False

    work_dir = tempfile.mkdtemp(prefix="mirrordroid_update_")
    zip_path = os.path.join(work_dir, "update.zip")
    stage_dir = os.path.join(work_dir, "stage")

    req = urllib.request.Request(zip_url, headers={"User-Agent": f"MirrorDroid/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        with open(zip_path, "wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if progress_cb and total > 0:
                    progress_cb(min(100, int(downloaded * 100 / total)))

    import zipfile
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(stage_dir)

    src_dir = os.path.join(stage_dir, "MirrorDroid")
    if not os.path.isdir(src_dir):
        src_dir = stage_dir

    install_dir = get_install_root_dir()
    exe_path = os.path.join(install_dir, "MirrorDroid.exe")
    pid = os.getpid()

    ps_script = os.path.join(work_dir, "apply_update.ps1")
    with open(ps_script, "w", encoding="utf-8") as f:
        f.write(
            f"$ErrorActionPreference = 'SilentlyContinue'\n"
            f"Wait-Process -Id {pid} -Timeout 15\n"
            f"Start-Sleep -Milliseconds 600\n"
            f"Copy-Item -Path '{src_dir}\\*' -Destination '{install_dir}' -Recurse -Force\n"
            f"if (Test-Path '{exe_path}') {{\n"
            f"    Start-Process -FilePath '{exe_path}'\n"
            f"}}\n"
        )

    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_script],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return True
