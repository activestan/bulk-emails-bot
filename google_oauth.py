"""
Minimal Google OAuth 2.0 + Gmail API client.

We deliberately avoid the heavy `google-api-python-client` dependency and just
hit the REST endpoints directly with aiohttp.

Scopes used:
    https://www.googleapis.com/auth/gmail.send   -> send mail only (least privilege)
    https://www.googleapis.com/auth/userinfo.email  -> know which Google account connected
"""
from __future__ import annotations

import base64
import os
import secrets
import time
from email.message import EmailMessage
from urllib.parse import urlencode

import aiohttp

CLIENT_ID     = os.getenv("GOOGLE_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
REDIRECT_URI  = (os.getenv("PUBLIC_BASE_URL", "").rstrip("/") + "/google/callback")

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/userinfo.email",
    "openid",
]

AUTH_URL  = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO  = "https://openidconnect.googleapis.com/v1/userinfo"
GMAIL_SEND = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


# ───────────────── state token store (in-memory) ─────────────────
# Maps a one-time `state` value -> telegram user id. The state is included in
# the Google auth URL and returned via the callback, letting us tie the OAuth
# response back to the right Telegram user without trusting query params.
_STATE: dict[str, tuple[int, float]] = {}
_STATE_TTL = 15 * 60  # 15 minutes


def new_state(tg_id: int) -> str:
    _gc_state()
    s = secrets.token_urlsafe(24)
    _STATE[s] = (tg_id, time.time())
    return s


def consume_state(state: str) -> int | None:
    _gc_state()
    item = _STATE.pop(state, None)
    return item[0] if item else None


def _gc_state():
    now = time.time()
    expired = [k for k, (_, t) in _STATE.items() if now - t > _STATE_TTL]
    for k in expired:
        _STATE.pop(k, None)


# ───────────────── auth URL ─────────────────
def build_auth_url(state: str) -> str:
    qs = urlencode({
        "client_id":     CLIENT_ID,
        "redirect_uri":  REDIRECT_URI,
        "response_type": "code",
        "scope":         " ".join(SCOPES),
        "access_type":   "offline",     # so we get a refresh_token
        "prompt":        "consent",     # force consent so refresh_token is returned each time
        "state":         state,
        "include_granted_scopes": "true",
    })
    return f"{AUTH_URL}?{qs}"


# ───────────────── code → tokens ─────────────────
async def exchange_code(code: str) -> dict:
    """Returns {access_token, refresh_token, expires_in, id_token, ...}"""
    data = {
        "code":          code,
        "client_id":     CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "redirect_uri":  REDIRECT_URI,
        "grant_type":    "authorization_code",
    }
    async with aiohttp.ClientSession() as s:
        async with s.post(TOKEN_URL, data=data, timeout=30) as r:
            j = await r.json()
            if "access_token" not in j:
                raise RuntimeError(f"Token exchange failed: {j}")
            return j


async def get_user_email(access_token: str) -> str:
    async with aiohttp.ClientSession() as s:
        async with s.get(USERINFO, headers={"Authorization": f"Bearer {access_token}"}, timeout=30) as r:
            j = await r.json()
            return j.get("email", "")


# ───────────────── refresh_token → access_token ─────────────────
async def refresh_access_token(refresh_token: str) -> str:
    data = {
        "refresh_token": refresh_token,
        "client_id":     CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "grant_type":    "refresh_token",
    }
    async with aiohttp.ClientSession() as s:
        async with s.post(TOKEN_URL, data=data, timeout=30) as r:
            j = await r.json()
            if "access_token" not in j:
                raise RuntimeError(f"Refresh failed: {j}")
            return j["access_token"]


# ───────────────── send one email via Gmail API ─────────────────
async def gmail_send(
    *, access_token: str, from_addr: str, from_name: str, to_addr: str,
    subject: str, body_html: str, body_text: str,
) -> None:
    msg = EmailMessage()
    msg["From"]    = f"{from_name} <{from_addr}>" if from_name else from_addr
    msg["To"]      = to_addr
    msg["Subject"] = subject
    msg.set_content(body_text or "Please view this message in an HTML compatible client.")
    if body_html:
        msg.add_alternative(body_html, subtype="html")
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii").rstrip("=")

    payload = {"raw": raw}
    headers = {"Authorization": f"Bearer {access_token}",
               "Content-Type": "application/json"}
    async with aiohttp.ClientSession() as s:
        async with s.post(GMAIL_SEND, json=payload, headers=headers, timeout=30) as r:
            if r.status >= 300:
                err = await r.text()
                raise RuntimeError(f"Gmail API {r.status}: {err[:200]}")
