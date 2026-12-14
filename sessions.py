"""Server-side "trusted device" sessions.

The cookie holds only a random token; the database stores its SHA-256 hash.
30-day sliding idle timeout, 180-day absolute cap.
"""
import hashlib
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from starlette.responses import Response

from accounts import User, get_user

COOKIE = "gd_session"
IDLE = timedelta(days=30)
ABSOLUTE = timedelta(days=180)
SLIDE_EVERY = timedelta(hours=1)


@dataclass
class Session:
    id: int
    user: User
    csrf_token: str
    created_at: datetime
    expires_at: datetime
    auth_method: str


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _expiry(created: datetime, last_seen: datetime) -> datetime:
    return min(last_seen + IDLE, created + ABSOLUTE)


def create_session(
    conn: sqlite3.Connection, user_id: int, auth_method: str, ip: str, user_agent: str, now: datetime
) -> tuple[str, Session]:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    expires = _expiry(now, now)
    cur = conn.execute(
        "INSERT INTO sessions (token_hash, user_id, csrf_token, created_at, last_seen_at, expires_at,"
        " user_agent, ip, auth_method) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (_hash(token), user_id, csrf, now.isoformat(), now.isoformat(), expires.isoformat(),
         (user_agent or "")[:300], ip or "", auth_method),
    )
    return token, Session(cur.lastrowid, get_user(conn, user_id), csrf, now, expires, auth_method)


def lookup_session(conn: sqlite3.Connection, token: str | None, now: datetime) -> Session | None:
    if not token:
        return None
    row = conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (_hash(token),)).fetchone()
    if row is None:
        return None
    expires = datetime.fromisoformat(row["expires_at"])
    if now >= expires:
        conn.execute("DELETE FROM sessions WHERE id = ?", (row["id"],))
        return None
    created = datetime.fromisoformat(row["created_at"])
    last_seen = datetime.fromisoformat(row["last_seen_at"])
    if now - last_seen >= SLIDE_EVERY:
        expires = _expiry(created, now)
        conn.execute(
            "UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE id = ?",
            (now.isoformat(), expires.isoformat(), row["id"]),
        )
    user = get_user(conn, row["user_id"])
    if user is None:
        return None
    return Session(row["id"], user, row["csrf_token"], created, expires, row["auth_method"])


def revoke(conn: sqlite3.Connection, session_id: int) -> None:
    conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


def revoke_others(conn: sqlite3.Connection, user_id: int, keep_session_id: int) -> int:
    return conn.execute(
        "DELETE FROM sessions WHERE user_id = ? AND id != ?", (user_id, keep_session_id)
    ).rowcount


def revoke_all(conn: sqlite3.Connection, user_id: int | None) -> int:
    if user_id is None:
        return conn.execute("DELETE FROM sessions").rowcount
    return conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,)).rowcount


def list_sessions(conn: sqlite3.Connection, user_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, created_at, last_seen_at, expires_at, user_agent, ip, auth_method"
        " FROM sessions WHERE user_id = ? ORDER BY last_seen_at DESC",
        (user_id,),
    ).fetchall()


def set_cookie(response: Response, token: str, secure: bool) -> None:
    response.set_cookie(
        COOKIE, token, max_age=int(ABSOLUTE.total_seconds()), path="/",
        httponly=True, secure=secure, samesite="lax",
    )


def clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/")
