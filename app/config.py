"""Configuration. Secrets come from a .env file kept OUTSIDE source control (and ideally outside the project folder).

Lookup order: FACE_ENV_FILE env var -> ../face-attendance-py.env -> ./.env
Real environment variables always win over the file.
"""
from __future__ import annotations

import base64
import os
import re
from pathlib import Path

from dotenv import load_dotenv

_ROOT = Path(__file__).resolve().parent.parent
for _candidate in (os.environ.get("FACE_ENV_FILE"), str(_ROOT.parent / "face-attendance-py.env"), str(_ROOT / ".env")):
    if _candidate and Path(_candidate).is_file():
        load_dotenv(_candidate)
        break

ROOT = _ROOT


def env(key: str, default: str | None = None) -> str | None:
    v = os.environ.get(key)
    return v if v not in (None, "") else default


def env_bool(key: str, default: bool = False) -> bool:
    v = env(key)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


def env_int(key: str, default: int) -> int:
    v = env(key)
    try:
        return int(v) if v is not None else default
    except ValueError:
        return default


def env_float_or_none(key: str) -> float | None:
    v = env(key)
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None


def is_production() -> bool:
    return (env("APP_ENV", "local") or "local").lower() == "production"


def _ident(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", name):
        raise RuntimeError("Invalid table/column name in configuration.")
    return f"`{name}`"


# Existing players table (reused, never modified or duplicated)
def p_tbl() -> str:
    return _ident(env("PLAYER_TABLE", "players"))


def p_id() -> str:
    return _ident(env("PLAYER_ID_COLUMN", "id"))


def p_name() -> str:
    return _ident(env("PLAYER_NAME_COLUMN", "name"))


def enc_key() -> bytes:
    try:
        key = base64.b64decode(env("FACE_ENC_KEY", ""), validate=True)
    except Exception:  # noqa: BLE001
        key = b""
    if len(key) != 32:
        raise RuntimeError("FACE_ENC_KEY missing/invalid (need base64 of 32 random bytes).")
    return key


def session_secret() -> str:
    s = env("SESSION_SECRET", "")
    if len(s) < 32:
        raise RuntimeError("SESSION_SECRET must be set (min 32 chars).")
    return s

