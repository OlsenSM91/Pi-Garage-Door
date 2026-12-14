"""Passkeys (WebAuthn) via py_webauthn."""
import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from webauthn import (
    base64url_to_bytes,
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)
from webauthn.registration.verify_registration_response import VerifiedRegistration

from accounts import User, get_user
from config import Settings

CHALLENGE_COOKIE = "gd_chal"
LABEL_MAX = 60


class PasskeyError(Exception):
    """A sign-in/registration attempt that must be rejected (shown to the user)."""


class ChallengeStore:
    """Single-use WebAuthn challenges, kept in memory (single-worker app)."""

    def __init__(self, clock: Callable[[], datetime], ttl: int = 300):
        self.clock = clock
        self.ttl = timedelta(seconds=ttl)
        self._items: dict[str, tuple[bytes, int | None, datetime]] = {}

    def put(self, challenge: bytes, user_id: int | None) -> str:
        now = self.clock()
        # opportunistic cleanup so the dict can't grow without bound
        for k in [k for k, (_, _, exp) in self._items.items() if exp <= now]:
            del self._items[k]
        cid = secrets.token_urlsafe(24)
        self._items[cid] = (challenge, user_id, now + self.ttl)
        return cid

    def pop(self, cid: str | None) -> tuple[bytes, int | None] | None:
        if not cid:
            return None
        item = self._items.pop(cid, None)
        if item is None or item[2] <= self.clock():
            return None
        return item[0], item[1]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def guess_device_label(user_agent: str) -> str:
    ua = user_agent or ""
    for needle, label in (
        ("iPhone", "iPhone"),
        ("iPad", "iPad"),
        ("Android", "Android phone"),
        ("Macintosh", "Mac"),
        ("Windows", "Windows PC"),
        ("CrOS", "Chromebook"),
        ("Linux", "Linux computer"),
    ):
        if needle in ua:
            return label
    return "Passkey"


def registration_options(settings: Settings, user: User, existing_ids: list[bytes]) -> tuple[str, bytes]:
    opts = generate_registration_options(
        rp_id=settings.rp_id,
        rp_name=settings.rp_name,
        user_id=str(user.id).encode(),
        user_name=user.username,
        user_display_name=user.display_name,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=cid) for cid in existing_ids],
    )
    return options_to_json(opts), opts.challenge


def verify_registration(settings: Settings, credential: dict[str, Any], challenge: bytes) -> VerifiedRegistration:
    try:
        return verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=settings.rp_id,
            expected_origin=settings.rp_origin,
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError) as e:
        raise PasskeyError(f"Passkey registration failed: {e}") from e


def authentication_options(settings: Settings) -> tuple[str, bytes]:
    opts = generate_authentication_options(
        rp_id=settings.rp_id,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return options_to_json(opts), opts.challenge


def verify_authentication(
    settings: Settings, conn: sqlite3.Connection, credential: dict[str, Any], challenge: bytes
) -> User:
    try:
        raw_id = base64url_to_bytes(credential["rawId"])
    except (KeyError, TypeError, ValueError) as e:
        raise PasskeyError("Malformed passkey response") from e
    row = conn.execute("SELECT * FROM credentials WHERE credential_id = ?", (raw_id,)).fetchone()
    if row is None:
        raise PasskeyError("This passkey is no longer registered. Sign in with your password and add it again.")
    response = credential.get("response")
    if not isinstance(response, dict):
        raise PasskeyError("Malformed passkey response")
    handle = response.get("userHandle")
    if handle:
        try:
            if base64url_to_bytes(handle) != str(row["user_id"]).encode():
                raise PasskeyError("Passkey does not match its account")
        except ValueError as e:
            raise PasskeyError("Malformed passkey response") from e
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=settings.rp_id,
            expected_origin=settings.rp_origin,
            credential_public_key=row["public_key"],
            credential_current_sign_count=row["sign_count"],
            require_user_verification=True,
        )
    except (WebAuthnException, ValueError, KeyError, TypeError) as e:
        raise PasskeyError("Passkey verification failed") from e
    conn.execute(
        "UPDATE credentials SET sign_count = ?, last_used_at = ? WHERE id = ?",
        (verified.new_sign_count, _now(), row["id"]),
    )
    user = get_user(conn, row["user_id"])
    if user is None:
        raise PasskeyError("Account no longer exists")
    return user


def add_credential(
    conn: sqlite3.Connection, user_id: int, verified: VerifiedRegistration, transports: list[str], label: str
) -> int:
    cur = conn.execute(
        "INSERT INTO credentials (user_id, credential_id, public_key, sign_count, transports, label, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, verified.credential_id, verified.credential_public_key, verified.sign_count,
         json.dumps(transports or []), label[:LABEL_MAX], _now()),
    )
    return cur.lastrowid  # type: ignore[return-value]


def list_credentials(conn: sqlite3.Connection, user_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT id, credential_id, label, created_at, last_used_at, transports FROM credentials"
        " WHERE user_id = ? ORDER BY created_at",
        (user_id,),
    ).fetchall()


def credential_ids(conn: sqlite3.Connection, user_id: int) -> list[bytes]:
    return [r["credential_id"] for r in list_credentials(conn, user_id)]


def rename_credential(conn: sqlite3.Connection, user_id: int, cred_row_id: int, label: str) -> bool:
    cur = conn.execute(
        "UPDATE credentials SET label = ? WHERE id = ? AND user_id = ?",
        (label.strip()[:LABEL_MAX] or "Passkey", cred_row_id, user_id),
    )
    return cur.rowcount > 0


def delete_credential(conn: sqlite3.Connection, user_id: int, cred_row_id: int) -> bool:
    cur = conn.execute("DELETE FROM credentials WHERE id = ? AND user_id = ?", (cred_row_id, user_id))
    return cur.rowcount > 0


def get_credential(conn: sqlite3.Connection, cred_row_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM credentials WHERE id = ?", (cred_row_id,)).fetchone()
