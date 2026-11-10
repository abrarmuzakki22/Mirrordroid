# mirrordroid/client/auth.py
# Official Google OAuth 2.0 PKCE Flow & Session Manager for Desktop Native App.

import base64
import hashlib
import json
import logging
import os
import secrets
import threading
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Optional, Dict, Any, Callable

logger = logging.getLogger("MirrorDroid.Auth")

# Global in-memory auth state (never persisted to disk in cleartext)
_CURRENT_SESSION: Optional[Dict[str, Any]] = None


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
        params = urllib.parse.parse_qs(parsed.query)

        if 'code' in params:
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
        else:
            OAuthCallbackHandler.error = params.get('error', ['Login dibatalkan'])[0]
            self.send_response(400)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(b"<h1>Autentikasi Gagal atau Dibatalkan.</h1>")

    def log_message(self, format, *args):
        # Silence default HTTP server console noise
        pass


class GoogleAuthManager:
    """
    Manages desktop Google OAuth 2.0 PKCE authentication flow and local session tokens.
    """
    DEFAULT_DESKTOP_CLIENT_ID = "116836381370-5kfavh1tutd2vbqbsmoqfgsdtovpuuad.apps.googleusercontent.com"

    def __init__(self, client_id: Optional[str] = None):
        self.client_id = client_id or os.environ.get("GOOGLE_CLIENT_ID_DESKTOP", self.DEFAULT_DESKTOP_CLIENT_ID)

    def get_session(self) -> Optional[Dict[str, Any]]:
        global _CURRENT_SESSION
        return _CURRENT_SESSION

    def is_authenticated(self) -> bool:
        return _CURRENT_SESSION is not None

    def sign_out(self):
        global _CURRENT_SESSION
        _CURRENT_SESSION = None
        logger.info("User signed out from MirrorDroid desktop.")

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

    def start_oauth_flow(
        self,
        on_success: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        timeout_seconds: int = 120
    ):
        """
        Executes Google OAuth 2.0 PKCE flow in a background thread.
        """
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

            OAuthCallbackHandler.auth_code = None
            OAuthCallbackHandler.state = None
            OAuthCallbackHandler.error = None

            # Spin up ephemeral HTTP server on loopback
            try:
                server = HTTPServer(('127.0.0.1', 0), OAuthCallbackHandler)
                port = server.server_port
                redirect_uri = f"http://127.0.0.1:{port}"
            except Exception as e:
                if on_error:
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
                "prompt": "select_account"
            }
            auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urllib.parse.urlencode(auth_params)}"

            logger.info(f"Opening system browser for Google OAuth: {auth_url}")
            webbrowser.open(auth_url)

            # Wait for callback or timeout
            server.timeout = timeout_seconds
            server.handle_request()
            server.server_close()

            code = OAuthCallbackHandler.auth_code
            if not code or OAuthCallbackHandler.state != state:
                err = OAuthCallbackHandler.error or "Login Google dibatalkan atau waktu habis."
                logger.warning(f"OAuth callback failed: {err}")
                if on_error:
                    on_error(err)
                return

            # Exchange auth code for tokens at Google Token Endpoint
            try:
                token_data = urllib.parse.urlencode({
                    "code": code,
                    "client_id": self.client_id,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                    "code_verifier": verifier
                }).encode('utf-8')

                req = urllib.request.Request(
                    "https://oauth2.googleapis.com/token",
                    data=token_data,
                    headers={"Content-Type": "application/x-www-form-urlencoded"}
                )

                with urllib.request.urlopen(req, timeout=15) as resp:
                    resp_json = json.loads(resp.read().decode('utf-8'))
                    id_token = resp_json.get("id_token")
                    if not id_token:
                        raise ValueError("No id_token received in Google response")

                    payload = decode_jwt_payload_unverified(id_token)
                    _CURRENT_SESSION = {
                        "token": id_token,
                        "sub": payload.get("sub", ""),
                        "name": payload.get("name", "Google User"),
                        "email": payload.get("email", ""),
                        "picture": payload.get("picture", ""),
                        "is_dev": False
                    }

                    logger.info(f"User authenticated: {_CURRENT_SESSION['email']} ({_CURRENT_SESSION['sub']})")
                    if on_success:
                        on_success(_CURRENT_SESSION)
            except Exception as e:
                err_msg = f"Gagal menukar token dengan Google: {e}"
                logger.error(err_msg)
                if on_error:
                    on_error(err_msg)

        threading.Thread(target=_run, daemon=True).start()

