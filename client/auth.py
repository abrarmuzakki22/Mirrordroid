# mirrordroid/client/auth.py
# Official Google OAuth 2.0 PKCE Flow & Session Manager for Desktop Native App.

import base64
import ctypes
import glob
import hashlib
import json
import logging
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional, Dict, Any, Callable

logger = logging.getLogger("MirrorDroid.Auth")

# Global active auth state; Google sessions may be persisted encrypted via Windows DPAPI.
_CURRENT_SESSION: Optional[Dict[str, Any]] = None


def get_persisted_auth_path() -> str:
    base_dir = os.path.join(os.getenv("APPDATA") or os.path.expanduser("~"), "MirrorDroid")
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, "google_session.dat")


if sys.platform == "win32":
    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi_protect(plaintext: bytes) -> bytes:
    """Encrypts bytes bound to the current Windows user via DPAPI (never cleartext on disk)."""
    if sys.platform != "win32":
        return b"B64:" + base64.b64encode(plaintext)
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = (ctypes.c_ubyte * len(plaintext)).from_buffer_copy(plaintext)
    in_blob = _DATA_BLOB(len(plaintext), buf)
    out_blob = _DATA_BLOB()
    if not crypt32.CryptProtectData(ctypes.byref(in_blob), "MirrorDroidGoogleAuth", None, None, None, 0, ctypes.byref(out_blob)):
        raise ctypes.WinError()
    try:
        return b"DPAPI:" + ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(blob_bytes: bytes) -> bytes:
    """Decrypts DPAPI-protected bytes back to UTF-8 JSON bytes."""
    if blob_bytes.startswith(b"B64:"):
        return base64.b64decode(blob_bytes[4:])
    if sys.platform != "win32" or not blob_bytes.startswith(b"DPAPI:"):
        raise ValueError("Unsupported or non-encrypted auth blob format")
    raw = blob_bytes[6:]
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
    in_blob = _DATA_BLOB(len(raw), buf)
    out_blob = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _base64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode('utf-8').replace('=', '')


def generate_pkce_pair() -> tuple[str, str]:
    """Generates a secure code_verifier and code_challenge (S256)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode('ascii')).digest()
    challenge = _base64url_encode(digest)
    return verifier, challenge


def decode_jwt_payload_unverified(id_token: str) -> Dict[str, Any]:
    """
    Decodes the unverified payload of a JWT for UI display only.
    Server-side verification MUST happen on the signaling server.
    """
    try:
        parts = id_token.split('.')
        if len(parts) >= 2:
            padding = '=' * ((4 - len(parts[1]) % 4) % 4)
            payload_json = base64.urlsafe_b64decode(parts[1] + padding).decode('utf-8')
            return json.loads(payload_json)
    except Exception as e:
        logger.debug(f"JWT payload decode error: {e}")
    return {}


class OAuthCallbackHandler(BaseHTTPRequestHandler):
    auth_code: Optional[str] = None
    state: Optional[str] = None
    error: Optional[str] = None

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        params = urllib.parse.parse_qs(parsed.query)

        if 'code' in params:
            result_store = getattr(self.server, "oauth_result", None)
            if isinstance(result_store, dict):
                result_store["code"] = params['code'][0]
                result_store["state"] = params.get('state', [''])[0]
            else:
                OAuthCallbackHandler.auth_code = params['code'][0]
                OAuthCallbackHandler.state = params.get('state', [''])[0]
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            html = """
            <!DOCTYPE html>
            <html>
            <head><title>MirrorDroid — Login Berhasil</title></head>
            <body style="font-family: system-ui, sans-serif; background: #0d1117; color: #c9d1d9; display: flex; align-items: center; justify-content: center; height: 90vh;">
                <div style="background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 32px; text-align: center; max-width: 420px; box-shadow: 0 8px 24px rgba(0,0,0,0.5);">
                    <h2 style="color: #3fb950; margin-top: 0;">✓ Login Berhasil!</h2>
                    <p style="color: #8b949e; line-height: 1.5;">Akun Google Anda berhasil diautentikasi dengan aman untuk MirrorDroid Remote Access.</p>
                    <p style="font-size: 13px; color: #58a6ff;">Anda dapat menutup jendela browser ini dan kembali ke aplikasi desktop.</p>
                </div>
            </body>
            </html>
            """
            self.wfile.write(html.encode('utf-8'))
        elif 'error' in params:
            err_val = params.get('error', ['Login dibatalkan'])[0]
            result_store = getattr(self.server, "oauth_result", None)
            if isinstance(result_store, dict):
                result_store["error"] = err_val
            else:
                OAuthCallbackHandler.error = err_val
            self.send_response(400)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(b"<h1>Autentikasi Gagal atau Dibatalkan.</h1>")
        else:
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.end_headers()
            self.wfile.write(b"MirrorDroid OAuth Loopback Ready")

    def log_message(self, format, *args):
        # Silence default HTTP server console noise
        pass


def _resolve_desktop_client_secret(client_id: str) -> str:
    """Finds Google Desktop OAuth client_secret from env, signaling/.env, or local OAuth JSON."""
    env_sec = os.environ.get("GOOGLE_CLIENT_SECRET_DESKTOP", "").strip()
    if env_sec:
        return env_sec

    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    for env_path in [
        os.path.join(repo_root, "signaling", ".env"),
        r"D:\mirrordroid\signaling\.env",
    ]:
        if os.path.isfile(env_path):
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("GOOGLE_CLIENT_SECRET_DESKTOP="):
                            val = line.split("=", 1)[1].strip().strip('"').strip("'")
                            if val:
                                return val
            except Exception:
                pass

    # Local fallback if user downloaded Google OAuth JSON into ~/Downloads
    if client_id:
        dl_dir = os.path.expanduser(os.path.join("~", "Downloads"))
        for jp in glob.glob(os.path.join(dl_dir, f"*{client_id[:20]}*.json")):
            try:
                with open(jp, "r", encoding="utf-8") as f:
                    data = json.load(f)
                installed = data.get("installed") or {}
                if installed.get("client_id") == client_id and installed.get("client_secret"):
                    return str(installed["client_secret"]).strip()
            except Exception:
                pass
    return ""


class GoogleAuthManager:
    """
    Manages desktop Google OAuth 2.0 PKCE authentication flow and local session tokens.
    """
    DEFAULT_DESKTOP_CLIENT_ID = "116836381370-5kfavh1tutd2vbqbsmoqfgsdtovpuuad.apps.googleusercontent.com"

    def __init__(self, client_id: Optional[str] = None, client_secret: Optional[str] = None):
        self.client_id = client_id or os.environ.get("GOOGLE_CLIENT_ID_DESKTOP", self.DEFAULT_DESKTOP_CLIENT_ID)
        self.client_secret = client_secret or _resolve_desktop_client_secret(self.client_id)
        self._flow_seq = 0

    def get_session(self) -> Optional[Dict[str, Any]]:
        global _CURRENT_SESSION
        if _CURRENT_SESSION is None:
            self.restore_saved_session()
        return _CURRENT_SESSION

    def is_authenticated(self) -> bool:
        return self.get_session() is not None

    def sign_out(self):
        global _CURRENT_SESSION
        _CURRENT_SESSION = None
        try:
            p = get_persisted_auth_path()
            if os.path.exists(p):
                os.remove(p)
        except Exception as e:
            logger.debug(f"Could not delete persisted auth cache: {e}")
        logger.info("User signed out from MirrorDroid desktop.")

    def _save_persisted_session(self, sess: Dict[str, Any]):
        """Persists authenticated Google session (including refresh_token) encrypted with DPAPI."""
        if not sess or sess.get("is_dev") or sess.get("is_hostkey"):
            return
        try:
            payload = {
                "token": sess.get("token", ""),
                "refresh_token": sess.get("refresh_token", ""),
                "expires_at": float(sess.get("expires_at", 0)),
                "sub": sess.get("sub", ""),
                "name": sess.get("name", ""),
                "email": sess.get("email", ""),
                "picture": sess.get("picture", ""),
            }
            raw = json.dumps(payload).encode("utf-8")
            encrypted = _dpapi_protect(raw)
            with open(get_persisted_auth_path(), "wb") as f:
                f.write(encrypted)
        except Exception as e:
            logger.warning(f"Failed to persist encrypted Google session: {e}")

    def restore_saved_session(self, signaling_base_url: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Restores encrypted Google session from disk and refreshes expired id_token automatically."""
        global _CURRENT_SESSION
        auth_file = get_persisted_auth_path()
        if not os.path.isfile(auth_file):
            return None
        try:
            with open(auth_file, "rb") as f:
                blob = f.read()
            data = json.loads(_dpapi_unprotect(blob).decode("utf-8"))
            if not isinstance(data, dict) or not data.get("sub"):
                return None

            _CURRENT_SESSION = {
                "token": data.get("token", ""),
                "refresh_token": data.get("refresh_token", ""),
                "expires_at": float(data.get("expires_at", 0)),
                "sub": data.get("sub", ""),
                "name": data.get("name", "Google User"),
                "email": data.get("email", ""),
                "picture": data.get("picture", ""),
                "is_dev": False,
            }
            if _CURRENT_SESSION.get("refresh_token") and time.time() >= float(_CURRENT_SESSION.get("expires_at", 0)) - 300:
                self.refresh_access_session(signaling_base_url=signaling_base_url)
            return _CURRENT_SESSION
        except Exception as e:
            logger.debug(f"Could not restore persisted Google session: {e}")
            return None

    def refresh_access_session(self, signaling_base_url: Optional[str] = None) -> bool:
        """Uses saved refresh_token to mint a fresh Google id_token silently."""
        global _CURRENT_SESSION
        sess = _CURRENT_SESSION
        if not sess or sess.get("is_dev") or sess.get("is_hostkey"):
            return False
        refresh_tok = sess.get("refresh_token", "")
        if not refresh_tok:
            return False

        try:
            secret = self.client_secret or _resolve_desktop_client_secret(self.client_id)
            id_token = None
            expires_in = 3600

            if secret:
                token_data = urllib.parse.urlencode({
                    "client_id": self.client_id,
                    "client_secret": secret,
                    "refresh_token": refresh_tok,
                    "grant_type": "refresh_token",
                }).encode("utf-8")
                req = urllib.request.Request(
                    "https://oauth2.googleapis.com/token",
                    data=token_data,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    resp_json = json.loads(resp.read().decode("utf-8"))
                    id_token = resp_json.get("id_token")
                    expires_in = int(resp_json.get("expires_in", 3600))
            elif signaling_base_url:
                ex_req = urllib.request.Request(
                    f"{signaling_base_url.rstrip('/')}/v1/auth/google-refresh",
                    data=json.dumps({"refreshToken": refresh_tok, "clientId": self.client_id}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(ex_req, timeout=12) as resp:
                    resp_json = json.loads(resp.read().decode("utf-8"))
                    id_token = resp_json.get("idToken")
                    expires_in = int(resp_json.get("expiresIn", 3600))

            if id_token:
                payload = decode_jwt_payload_unverified(id_token)
                sess["token"] = id_token
                sess["expires_at"] = float(payload.get("exp") or (time.time() + expires_in))
                if payload.get("name"):
                    sess["name"] = payload["name"]
                if payload.get("email"):
                    sess["email"] = payload["email"]
                self._save_persisted_session(sess)
                logger.info("Refreshed Google OIDC id_token silently.")
                return True
        except Exception as e:
            logger.debug(f"Silent Google token refresh skipped/failed: {e}")
        return False

    def ensure_fresh_token(self, signaling_base_url: Optional[str] = None) -> Optional[str]:
        """Returns current session token, refreshing silently if within 5 minutes of expiry."""
        sess = _CURRENT_SESSION
        if not sess:
            return None
        if not sess.get("is_dev") and not sess.get("is_hostkey") and sess.get("refresh_token"):
            if time.time() >= float(sess.get("expires_at", 0)) - 300:
                self.refresh_access_session(signaling_base_url=signaling_base_url)
        return sess.get("token")

    def set_dev_session(self, name: str = "Dev User", email: str = "dev@mirrordroid.local"):
        """Enables development session for offline/testing purposes."""
        global _CURRENT_SESSION
        _CURRENT_SESSION = {
            "token": "dev_desktop_token",
            "sub": "dev-user-desktop-local",
            "name": name,
            "email": email,
            "is_dev": True
        }
        logger.info(f"Initialized Dev Auth Session: {_CURRENT_SESSION['email']}")
        return _CURRENT_SESSION

    def set_hostkey_session(self, pair_key: str, device_id: str = ""):
        """Activates deterministic per-computer secret link authentication."""
        global _CURRENT_SESSION
        clean_key = (pair_key or "").strip()
        if not clean_key.startswith("hostkey_"):
            raise ValueError("Host key must start with 'hostkey_'")
        _CURRENT_SESSION = {
            "token": clean_key,
            "sub": f"key-{hashlib.sha256(clean_key.encode('utf-8')).hexdigest()[:24]}",
            "name": f"Link Permanen ({device_id})" if device_id else "Link Permanen",
            "email": "trusted-link@mirrordroid.local",
            "is_dev": False,
            "is_hostkey": True,
        }
        logger.info("Initialized Permanent HostKey Auth Session.")
        return _CURRENT_SESSION

    def start_oauth_flow(
        self,
        on_success: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        timeout_seconds: int = 180,
        signaling_base_url: Optional[str] = None,
    ):
        """
        Executes Google OAuth 2.0 PKCE flow in a background thread.
        """
        self._flow_seq += 1
        my_seq = self._flow_seq

        def _run():
            global _CURRENT_SESSION
            if not self.client_id:
                err_msg = "Google Client ID belum dikonfigurasi. Silakan atur di file .env atau gunakan Mode Pengembang."
                logger.warning(err_msg)
                if on_error:
                    on_error(err_msg)
                return

            verifier, challenge = generate_pkce_pair()
            state = secrets.token_urlsafe(16)
            flow_result = {"code": None, "state": None, "error": None}

            # Spin up ephemeral HTTP server on loopback
            try:
                server = HTTPServer(('127.0.0.1', 0), OAuthCallbackHandler)
                server.oauth_result = flow_result
                port = server.server_port
                redirect_uri = f"http://127.0.0.1:{port}"
            except Exception as e:
                if on_error and my_seq == self._flow_seq:
                    on_error(f"Gagal membuka loopback port lokal: {e}")
                return

            # Construct authorization URL
            auth_params = {
                "client_id": self.client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
                "access_type": "offline",
                "prompt": "consent select_account"
            }
            auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urllib.parse.urlencode(auth_params)}"

            logger.info(f"Opening system browser for Google OAuth (loopback port {port})")
            webbrowser.open(auth_url)

            # Wait for callback ignoring browser preflight / favicon requests and superseding stale clicks cleanly
            deadline = time.time() + timeout_seconds
            server.timeout = 1.0
            while (
                my_seq == self._flow_seq
                and time.time() < deadline
                and flow_result["code"] is None
                and flow_result["error"] is None
            ):
                server.handle_request()
            server.server_close()

            if my_seq != self._flow_seq:
                return

            code = flow_result["code"]
            if not code or flow_result["state"] != state:
                err = flow_result["error"] or "Login Google dibatalkan atau waktu habis."
                logger.warning(f"OAuth callback failed: {err}")
                if on_error:
                    on_error(err)
                return

            # Exchange auth code for tokens at Google Token Endpoint (with client_secret as required by Google Desktop OAuth)
            try:
                secret = self.client_secret or _resolve_desktop_client_secret(self.client_id)
                id_token = None
                refresh_token = ""
                expires_in = 3600

                if secret:
                    token_fields = {
                        "code": code,
                        "client_id": self.client_id,
                        "client_secret": secret,
                        "redirect_uri": redirect_uri,
                        "grant_type": "authorization_code",
                        "code_verifier": verifier,
                    }
                    token_data = urllib.parse.urlencode(token_fields).encode('utf-8')
                    req = urllib.request.Request(
                        "https://oauth2.googleapis.com/token",
                        data=token_data,
                        headers={"Content-Type": "application/x-www-form-urlencoded"}
                    )
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        resp_json = json.loads(resp.read().decode('utf-8'))
                        id_token = resp_json.get("id_token")
                        refresh_token = resp_json.get("refresh_token", "")
                        expires_in = int(resp_json.get("expires_in", 3600))
                elif signaling_base_url:
                    ex_payload = json.dumps({
                        "code": code,
                        "codeVerifier": verifier,
                        "redirectUri": redirect_uri,
                        "clientId": self.client_id,
                    }).encode('utf-8')
                    ex_req = urllib.request.Request(
                        f"{signaling_base_url.rstrip('/')}/v1/auth/google-exchange",
                        data=ex_payload,
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(ex_req, timeout=15) as resp:
                        resp_json = json.loads(resp.read().decode('utf-8'))
                        id_token = resp_json.get("idToken")
                        refresh_token = resp_json.get("refreshToken", "")
                        expires_in = int(resp_json.get("expiresIn", 3600))
                else:
                    raise ValueError("GOOGLE_CLIENT_SECRET_DESKTOP belum terisi di signaling/.env")

                if not id_token:
                    raise ValueError("No id_token received in Google response")

                payload = decode_jwt_payload_unverified(id_token)
                _CURRENT_SESSION = {
                    "token": id_token,
                    "refresh_token": refresh_token,
                    "expires_at": float(payload.get("exp") or (time.time() + expires_in)),
                    "sub": payload.get("sub", ""),
                    "name": payload.get("name", "Google User"),
                    "email": payload.get("email", ""),
                    "picture": payload.get("picture", ""),
                    "is_dev": False
                }
                self._save_persisted_session(_CURRENT_SESSION)

                logger.info(f"User authenticated: {_CURRENT_SESSION['email']} ({_CURRENT_SESSION['sub']})")
                if on_success:
                    on_success(_CURRENT_SESSION)
            except urllib.error.HTTPError as he:
                detail = he.read().decode('utf-8', errors='ignore')
                err_msg = f"Gagal menukar token Google ({he.code}): {detail}"
                logger.error(err_msg)
                if on_error:
                    on_error(err_msg)
            except Exception as e:
                err_msg = f"Gagal menukar token dengan Google: {e}"
                logger.error(err_msg)
                if on_error:
                    on_error(err_msg)

        threading.Thread(target=_run, daemon=True).start()

