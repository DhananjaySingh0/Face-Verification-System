"""Passwords, login throttle, CSRF, security headers, template encryption."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque

import numpy as np
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Form, Header, Request
from starlette.middleware.base import BaseHTTPMiddleware

from . import config

_ph = PasswordHasher()
_DUMMY_HASH = _ph.hash("not-a-real-password")  # equalises timing for unknown usernames


# ------------------------------------------------------------------ passwords
def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(stored_hash: str | None, password: str) -> bool:
    try:
        return _ph.verify(stored_hash or _DUMMY_HASH, password) and stored_hash is not None
    except (VerificationError, InvalidHashError):
        return False


# --------------------------------------------------------------- login throttle
_fails: dict[str, deque] = defaultdict(deque)  # in-memory: fine for ONE worker; see README


def throttled(key: str, limit: int = 5, window: int = 600) -> bool:
    q, now = _fails[key], time.time()
    while q and now - q[0] > window:
        q.popleft()
    return len(q) >= limit


def record_failure(key: str) -> None:
    _fails[key].append(time.time())


def clear_failures(key: str) -> None:
    _fails.pop(key, None)


# ------------------------------------------------------------------------ CSRF
def csrf_token(request: Request) -> str:
    tok = request.session.get("csrf")
    if not tok:
        tok = secrets.token_hex(32)
        request.session["csrf"] = tok
    return tok


class ApiError(Exception):
    def __init__(self, status: int, error: str, message: str):
        super().__init__(message)
        self.status, self.error, self.message = status, error, message


def require_csrf(request: Request, x_csrf_token: str | None = Header(None), csrf: str | None = Form(None)) -> None:
    sent = x_csrf_token or csrf or ""
    expected = request.session.get("csrf", "")
    if not sent or not expected or not hmac.compare_digest(sent, expected):
        raise ApiError(403, "csrf_failed", "Session expired. Reload the page.")


# ------------------------------------------------------------- security headers
class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self'; "
            "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if config.is_production():
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        return resp


# ------------------------------------------------- template encryption (AES-256-GCM)
def encrypt_embedding(embedding, player_id: int) -> bytes:
    """float32 bytes -> AES-GCM. The player id is authenticated data: a blob copied to another player fails."""
    plain = np.asarray(embedding, dtype="<f4").tobytes()
    nonce = os.urandom(12)
    return nonce + AESGCM(config.enc_key()).encrypt(nonce, plain, f"player:{player_id}".encode())


def decrypt_embedding(blob: bytes, player_id: int) -> np.ndarray:
    if len(blob) < 13:
        raise ValueError("template blob too short")
    plain = AESGCM(config.enc_key()).decrypt(blob[:12], blob[12:], f"player:{player_id}".encode())
    return np.frombuffer(plain, dtype="<f4").astype(np.float64)


def ip_hash(ip: str) -> str:
    return hmac.new(config.enc_key(), ip.encode(), hashlib.sha256).hexdigest()
