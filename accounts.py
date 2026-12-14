"""User accounts and password hashing."""
import base64
import hashlib
import hmac
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

_N, _R, _P = 2**14, 8, 1


@dataclass
class User:
    id: int
    username: str
    display_name: str
    has_password: bool


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "scrypt${}${}".format(base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_password(pw: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        scheme, salt_b64, hash_b64 = stored.split("$")
        if scheme != "scrypt":
            return False
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(hash_b64)
    except ValueError:
        return False
    digest = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=len(expected))
    return hmac.compare_digest(digest, expected)


def _row_to_user(row: sqlite3.Row | None) -> User | None:
    if row is None:
        return None
    return User(row["id"], row["username"], row["display_name"], row["password_hash"] is not None)


def create_user(conn: sqlite3.Connection, username: str, display_name: str, password: str | None) -> User:
    pw_hash = hash_password(password) if password else None
    cur = conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, ?, ?)",
        (username, display_name, pw_hash, _now()),
    )
    return get_user(conn, cur.lastrowid)


def get_user(conn: sqlite3.Connection, user_id: int) -> User | None:
    return _row_to_user(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def get_user_by_username(conn: sqlite3.Connection, username: str) -> User | None:
    return _row_to_user(conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone())


def list_users(conn: sqlite3.Connection) -> list[User]:
    return [_row_to_user(r) for r in conn.execute("SELECT * FROM users ORDER BY id")]


# Used to keep timing similar whether or not the username exists.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def authenticate_password(conn: sqlite3.Connection, username: str, password: str) -> User | None:
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if row is None or row["password_hash"] is None:
        verify_password(password, _DUMMY_HASH)
        return None
    return _row_to_user(row) if verify_password(password, row["password_hash"]) else None


def _require_update(cur: sqlite3.Cursor, username: str) -> None:
    if cur.rowcount == 0:
        raise KeyError(f"No such user: {username}")


def set_password(conn: sqlite3.Connection, username: str, password: str) -> None:
    cur = conn.execute("UPDATE users SET password_hash = ? WHERE username = ?", (hash_password(password), username))
    _require_update(cur, username)


def rename_user(conn: sqlite3.Connection, old: str, new: str) -> None:
    _require_update(conn.execute("UPDATE users SET username = ? WHERE username = ?", (new, old)), old)


def set_display_name(conn: sqlite3.Connection, username: str, name: str) -> None:
    _require_update(conn.execute("UPDATE users SET display_name = ? WHERE username = ?", (name, username)), username)


def migrate_from_env(conn: sqlite3.Connection, username: str | None, password: str | None) -> User | None:
    """Create the original shared .env account once, on an empty database."""
    if not username or not password:
        return None
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
        return None
    return create_user(conn, username, username, password)
