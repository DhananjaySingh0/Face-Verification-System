"""MySQL access with PyMySQL. Always parameterised queries (%s), never string-built values."""
from __future__ import annotations

from contextlib import contextmanager

import pymysql
import pymysql.cursors

from .config import env, env_int


def _connect(autocommit: bool):
    return pymysql.connect(
        host=env("DB_HOST", "127.0.0.1"),
        port=env_int("DB_PORT", 3306),
        user=env("DB_USER", ""),
        password=env("DB_PASS", ""),
        database=env("DB_NAME", ""),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=autocommit,
        connect_timeout=5,
        init_command=f"SET time_zone = '{env('DB_TIMEZONE_OFFSET', '+05:30')}'",
    )


@contextmanager
def conn():
    """Autocommit connection for simple reads / single statements."""
    c = _connect(True)
    try:
        yield c
    finally:
        c.close()


@contextmanager
def tx():
    """Transaction: commits on success, rolls back on any exception."""
    c = _connect(False)
    try:
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def fetch_all(sql: str, params: tuple | list = ()) -> list[dict]:
    with conn() as c, c.cursor() as cur:
        cur.execute(sql, params)
        return list(cur.fetchall())


def fetch_one(sql: str, params: tuple | list = ()) -> dict | None:
    with conn() as c, c.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def execute(sql: str, params: tuple | list = ()) -> int:
    with conn() as c, c.cursor() as cur:
        cur.execute(sql, params)
        return cur.rowcount
