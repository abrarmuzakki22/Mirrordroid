# client/tunnel.py
# Network & Global Tunnel Manager for MirrorDroid Remote Access.
# Dynamically detects active LAN IPs across Wi-Fi changes and provides a zero-config
# HTTPS/WSS global tunnel via Cloudflare Quick Tunnel (with OpenSSH fallback).

import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from typing import Callable, List, Optional

logger = logging.getLogger("MirrorDroid.Tunnel")

TRYCLOUDFLARE_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
LOCALHOST_RUN_RE = re.compile(r"https://[a-zA-Z0-9-]+\.lhr\.life")


def get_primary_lan_ip() -> str:
    """Returns the current primary LAN IPv4 address using active default routing."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.0)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
            return ip
    except Exception:
        pass

    ips = get_lan_ips()
    return ips[0] if ips else "127.0.0.1"


def get_lan_ips() -> List[str]:
    """Enumerates active non-loopback IPv4 addresses on this machine, primary first."""
    results: List[str] = []

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        primary = s.getsockname()[0]
        s.close()
        if primary and not primary.startswith("127.") and not primary.startswith("169.254."):
            results.append(primary)
    except Exception:
        pass

    try:
        _, _, addr_list = socket.gethostbyname_ex(socket.gethostname())
        for ip in addr_list:
            if ip.startswith("127.") or ip.startswith("169.254."):
                continue
            if ip not in results:
                results.append(ip)
    except Exception:
        pass

    return results


def _get_cloudflared_storage_path() -> str:
    """Returns writable per-user binary location outside the workspace repository."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "MirrorDroid", "bin", "cloudflared.exe")
    return os.path.join(os.path.expanduser("~"), ".local", "share", "mirrordroid", "bin", "cloudflared")


def _get_cloudflared_download_url() -> Optional[str]:
    """Selects official GitHub Releases binary URL for the current platform."""
    sys_name = platform.system().lower()
    arch = platform.machine().lower()
    is_arm = "arm" in arch or "aarch64" in arch

    if sys_name == "windows":
        return (
            "https://github.com/cloudflare/cloudflared/releases/latest/download/"
            + ("cloudflared-windows-386.exe" if "32" in arch and "64" not in arch else "cloudflared-windows-amd64.exe")
        )
    if sys_name == "linux":
        suffix = "arm64" if is_arm else "amd64"
        return f"https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-{suffix}"
    if sys_name == "darwin":
        suffix = "arm64" if is_arm else "amd64"
        return f"https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-darwin-{suffix}.tgz"
    return None


def find_cloudflared() -> Optional[str]:
    """Locates an existing cloudflared executable on PATH or standard install directories."""
    on_path = shutil.which("cloudflared")
    if on_path and os.path.isfile(on_path):
        return on_path

    candidates = [
        _get_cloudflared_storage_path(),
        r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
        r"C:\Program Files\cloudflared\cloudflared.exe",
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "cloudflared.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


class TunnelManager:
    """
    Manages a background zero-config HTTPS/WSS tunnel exposing the local signaling
    server globally without router port forwarding or fixed IPs.
    """

    def __init__(self):
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.public_url: Optional[str] = None
        self.provider: Optional[str] = None
        self._lock = threading.Lock()

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def ensure_cloudflared(self, on_status: Optional[Callable[[str], None]] = None) -> Optional[str]:
        """Returns path to cloudflared binary, downloading into AppData if needed."""
        existing = find_cloudflared()
        if existing:
            return existing

        url = _get_cloudflared_download_url()
        if not url or url.endswith(".tgz"):
            return None

        dest = _get_cloudflared_storage_path()
        tmp = dest + ".tmp"
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if on_status:
                on_status("Mengunduh komponen Tunnel Global (cloudflared) pertama kali (~35MB)...")
            logger.info(f"Downloading cloudflared from {url} to {dest}")
            req = urllib.request.Request(url, headers={"User-Agent": "MirrorDroid/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as out:
                shutil.copyfileobj(resp, out)
            os.replace(tmp, dest)
            if os.name != "nt":
                os.chmod(dest, 0o755)
            return dest
        except Exception as e:
            logger.warning(f"Failed to download cloudflared binary: {e}")
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            return None

    def start(
        self,
        local_port: int = 8080,
        on_url: Optional[Callable[[str, str], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
    ):
        """Starts the global tunnel asynchronously in a background daemon thread."""
        self.stop()
        self._stop_event.clear()
        self.public_url = None
        self.provider = None

        def _worker():
            backoff_sec = 2.0
            has_connected_once = False
            while not self._stop_event.is_set():
                connected_url: Optional[str] = None
                cf_bin = self.ensure_cloudflared(on_status=on_status)
                if self._stop_event.is_set():
                    return

                if cf_bin:
                    if on_status:
                        on_status("Menghubungkan Tunnel Global (Cloudflare HTTPS)...")
                    connected_url = self._run_provider(
                        cmd=[cf_bin, "tunnel", "--url", f"http://127.0.0.1:{local_port}", "--no-autoupdate"],
                        url_regex=TRYCLOUDFLARE_RE,
                        provider_name="cloudflared",
                        timeout_sec=18.0,
                        on_url=on_url,
                    )
                    if self._stop_event.is_set():
                        return

                if not connected_url:
                    logger.warning("Cloudflare quick tunnel unavailable or exited; attempting SSH fallback.")
                    ssh_bin = shutil.which("ssh")
                    if ssh_bin and not self._stop_event.is_set():
                        if on_status:
                            on_status("Mencoba jalur cadangan Tunnel Global (OpenSSH)...")
                        connected_url = self._run_provider(
                            cmd=[
                                ssh_bin,
                                "-o", "StrictHostKeyChecking=no",
                                "-o", "UserKnownHostsFile=/dev/null" if os.name != "nt" else "UserKnownHostsFile=NUL",
                                "-o", "ServerAliveInterval=30",
                                "-o", "BatchMode=yes",
                                "-R", f"80:127.0.0.1:{local_port}",
                                "nokey@localhost.run",
                            ],
                            url_regex=LOCALHOST_RUN_RE,
                            provider_name="localhost.run",
                            timeout_sec=15.0,
                            on_url=on_url,
                        )
                        if self._stop_event.is_set():
                            return

                if connected_url:
                    # Tunnel was active and later exited (Wi-Fi switch / Cloudflare reset): auto-recover.
                    has_connected_once = True
                    backoff_sec = 2.0
                    self.public_url = None
                    self.provider = None
                    logger.warning(f"Global tunnel ({connected_url}) disconnected; reconnecting in {backoff_sec:.0f}s...")
                    if on_status:
                        on_status("Tunnel Global terputus, menyambungkan ulang...")
                    if self._stop_event.wait(backoff_sec):
                        return
                    continue

                if has_connected_once:
                    if on_status:
                        on_status(f"Mencoba ulang Tunnel Global dalam {int(backoff_sec)}d...")
                    if self._stop_event.wait(backoff_sec):
                        return
                    backoff_sec = min(15.0, backoff_sec * 1.5)
                    continue

                if not self._stop_event.is_set() and on_error:
                    on_error("Gagal membuka Tunnel Global otomatis. Pastikan koneksi internet aktif.")
                return

        self._thread = threading.Thread(target=_worker, daemon=True)
        self._thread.start()

    def start_named_cloudflare(
        self,
        tunnel_token: str,
        fixed_url: str,
        on_url: Optional[Callable[[str, str], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
    ):
        """Runs a permanent Cloudflare Zero-Trust Named Tunnel bound to a fixed domain."""
        self.stop()
        self._stop_event.clear()
        clean_token = (tunnel_token or "").strip()
        clean_url = (fixed_url or "").strip().rstrip("/")
        if not clean_token or not clean_url:
            if on_error:
                on_error("Token Cloudflare Tunnel dan Domain Permanen wajib diisi.")
            return

        def _worker():
            has_connected_once = False
            while not self._stop_event.is_set():
                cf_bin = self.ensure_cloudflared(on_status=on_status)
                if self._stop_event.is_set():
                    return
                if not cf_bin:
                    if on_error:
                        on_error("Gagal menyiapkan cloudflared untuk Tunnel Permanen.")
                    return

                if on_status:
                    on_status(f"Menghubungkan Tunnel Permanen ke {clean_url}...")
                creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
                try:
                    proc = subprocess.Popen(
                        [cf_bin, "tunnel", "--no-autoupdate", "run", "--token", clean_token],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        bufsize=1,
                        creationflags=creation_flags,
                    )
                except Exception as e:
                    if on_error and not has_connected_once:
                        on_error(f"Gagal menjalankan Cloudflare Tunnel Permanen: {e}")
                        return
                    if self._stop_event.wait(3.0):
                        return
                    continue

                with self._lock:
                    self._proc = proc

                connected_emitted = False
                invalid_token = False
                try:
                    assert proc.stdout is not None
                    for line in proc.stdout:
                        if self._stop_event.is_set():
                            break
                        low = line.lower()
                        if not connected_emitted and ("registered tunnel connection" in low or ("connection" in low and "registered" in low)):
                            connected_emitted = True
                            has_connected_once = True
                            self.public_url = clean_url
                            self.provider = "cloudflared-named"
                            logger.info(f"Permanent Cloudflare tunnel ready: {clean_url}")
                            if on_url:
                                on_url(clean_url, "cloudflared-named")
                        elif "provided token is not valid" in low or "failed to parse token" in low:
                            invalid_token = True
                            if on_error:
                                on_error("Token Cloudflare Tunnel tidak valid. Periksa kembali token Anda.")
                            break
                except Exception as e:
                    logger.debug(f"Named tunnel stream ended: {e}")
                finally:
                    self._terminate_proc(proc)

                if self._stop_event.is_set() or invalid_token:
                    return
                if not connected_emitted and not has_connected_once:
                    if on_error:
                        on_error("Tunnel Permanen terputus sebelum aktif. Pastikan token dan domain sudah benar.")
                    return
                logger.warning("Named Cloudflare tunnel disconnected; reconnecting in 3s...")
                if self._stop_event.wait(3.0):
                    return

        self._thread = threading.Thread(target=_worker, daemon=True)
        self._thread.start()

    def _run_provider(
        self,
        cmd: List[str],
        url_regex: re.Pattern,
        provider_name: str,
        timeout_sec: float,
        on_url: Optional[Callable[[str, str], None]],
    ) -> Optional[str]:
        """Spawns tunnel subprocess and streams output until stopped or URL disappears."""
        creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creation_flags,
            )
        except Exception as e:
            logger.warning(f"Failed to spawn {provider_name}: {e}")
            return None

        with self._lock:
            self._proc = proc

        deadline = time.time() + timeout_sec
        found_url: Optional[str] = None

        def _on_startup_timeout():
            if not found_url and not self._stop_event.is_set():
                logger.warning(f"Tunnel provider {provider_name} startup timed out after {timeout_sec}s.")
                self._terminate_proc(proc)

        startup_timer = threading.Timer(timeout_sec, _on_startup_timeout)
        startup_timer.daemon = True
        startup_timer.start()

        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if self._stop_event.is_set():
                    break
                if not found_url:
                    match = url_regex.search(line)
                    if match:
                        found_url = match.group(0)
                        startup_timer.cancel()
                        # Wait for Cloudflare authoritative DNS (1.1.1.1 DoH) before publishing URL so
                        # OS/carrier resolvers never negative-cache NXDOMAIN on a brand-new trycloudflare host.
                        try:
                            parsed_host = urllib.parse.urlparse(found_url).hostname
                        except Exception:
                            parsed_host = None
                        if parsed_host and parsed_host.endswith(".trycloudflare.com"):
                            self._stop_event.wait(2.0)
                            dns_deadline = time.time() + 12.0
                            while time.time() < dns_deadline and not self._stop_event.is_set():
                                try:
                                    import json as _json
                                    doh_req = urllib.request.Request(
                                        f"https://1.1.1.1/dns-query?name={urllib.parse.quote(parsed_host)}&type=A",
                                        headers={"Accept": "application/dns-json", "User-Agent": "MirrorDroid/1.0"},
                                    )
                                    with urllib.request.urlopen(doh_req, timeout=2.5) as doh_resp:
                                        doh_data = _json.loads(doh_resp.read().decode("utf-8"))
                                        if doh_data.get("Status") == 0 and doh_data.get("Answer"):
                                            break
                                except Exception:
                                    pass
                                self._stop_event.wait(0.6)
                        self.public_url = found_url
                        self.provider = provider_name
                        logger.info(f"Global tunnel ready ({provider_name}): {found_url}")
                        if on_url:
                            on_url(found_url, provider_name)
        except Exception as e:
            logger.debug(f"Tunnel stream read ended ({provider_name}): {e}")
        finally:
            startup_timer.cancel()
            if not found_url:
                self._terminate_proc(proc)

        # Keep reference until process actually exits if URL was found
        if found_url:
            proc.wait()
        return found_url

    def _terminate_proc(self, proc: Optional[subprocess.Popen]):
        if not proc:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception:
            pass

    def stop(self):
        """Stops any active tunnel subprocess and resets state."""
        self._stop_event.set()
        with self._lock:
            proc = self._proc
            self._proc = None
        self._terminate_proc(proc)
        self.public_url = None
        self.provider = None
