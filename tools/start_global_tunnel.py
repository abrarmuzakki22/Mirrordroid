# tools/start_global_tunnel.py
# High-reliability background Cloudflare Quick Tunnel runner for MirrorDroid
import os
import re
import sys
import time
import urllib.request
import json
import subprocess

TRYCLOUDFLARE_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

def find_cloudflared():
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        os.path.join(local_app, "MirrorDroid", "bin", "cloudflared.exe"),
        r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
        r"C:\Program Files\cloudflared\cloudflared.exe",
        os.path.join(os.path.dirname(__file__), "cloudflared.exe"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None

def update_signaling_global_url(url):
    try:
        data = json.dumps({"globalUrl": url}).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:8080/v1/network-info/global-url",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            print(f"[TUNNEL] Successfully registered global URL: {url}")
            return True
    except Exception as e:
        print(f"[TUNNEL] Failed to register with server.js: {e}")
        return False

def run_tunnel():
    cf_bin = find_cloudflared()
    if not cf_bin:
        print("[TUNNEL] ERROR: cloudflared.exe not found!")
        sys.exit(1)

    print(f"[TUNNEL] Using cloudflared: {cf_bin}")
    cmd = [cf_bin, "tunnel", "--url", "http://127.0.0.1:8080", "--no-autoupdate"]
    creation_flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

    while True:
        print("[TUNNEL] Launching Cloudflare Quick Tunnel...")
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creation_flags
        )

        current_url = None
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                line_str = line.strip()
                if not current_url:
                    match = TRYCLOUDFLARE_RE.search(line_str)
                    if match:
                        current_url = match.group(0)
                        print(f"[TUNNEL] ACTIVE GLOBAL URL: {current_url}")
                        update_signaling_global_url(current_url)
                if proc.poll() is not None:
                    break
        except Exception as e:
            print(f"[TUNNEL] Read error: {e}")
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

        print("[TUNNEL] Tunnel exited, restarting in 3s...")
        time.sleep(3)

if __name__ == "__main__":
    run_tunnel()

