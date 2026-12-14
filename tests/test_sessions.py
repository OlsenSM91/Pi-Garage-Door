from datetime import datetime, timedelta, timezone

import pytest

from accounts import create_user
from sessions import create_session, list_sessions, lookup_session, revoke, revoke_all, revoke_others

T0 = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def user(conn):
    return create_user(conn, "wife", "Wife", "pw")


def test_session_valid_for_29_days_idle(conn, user):
    tok, _ = create_session(conn, user.id, "passkey", "1.1.1.1", "ua", T0)
    s = lookup_session(conn, tok, T0 + timedelta(days=29))
    assert s and s.user.username == "wife" and s.auth_method == "passkey" and s.csrf_token


def test_session_expires_after_31_days_idle(conn, user):
    tok, _ = create_session(conn, user.id, "passkey", "ip", "ua", T0)
    assert lookup_session(conn, tok, T0 + timedelta(days=31)) is None


def test_session_slides_with_use_until_absolute_cap(conn, user):
    tok, _ = create_session(conn, user.id, "passkey", "ip", "ua", T0)
    for d in range(20, 180, 20):
        assert lookup_session(conn, tok, T0 + timedelta(days=d)), d
    assert lookup_session(conn, tok, T0 + timedelta(days=181)) is None


def test_no_30_minute_expiry(conn, user):
    tok, _ = create_session(conn, user.id, "password", "ip", "ua", T0)
    assert lookup_session(conn, tok, T0 + timedelta(minutes=45))


def test_unknown_or_missing_token(conn, user):
    assert lookup_session(conn, None, T0) is None
    assert lookup_session(conn, "garbage", T0) is None


def test_revoke_single(conn, user):
    tok, s = create_session(conn, user.id, "passkey", "ip", "ua", T0)
    revoke(conn, s.id)
    assert lookup_session(conn, tok, T0) is None


def test_revoke_others_keeps_current(conn, user):
    a, sa = create_session(conn, user.id, "passkey", "ip", "ua", T0)
    b, _ = create_session(conn, user.id, "passkey", "ip", "ua", T0)
    assert revoke_others(conn, user.id, sa.id) == 1
    assert lookup_session(conn, a, T0) and lookup_session(conn, b, T0) is None


def test_revoke_all_users(conn, user):
    other = create_user(conn, "steven", "Steven", "pw")
    create_session(conn, user.id, "passkey", "ip", "ua", T0)
    create_session(conn, other.id, "passkey", "ip", "ua", T0)
    assert revoke_all(conn, user.id) == 1
    assert revoke_all(conn, None) == 1
    assert list_sessions(conn, other.id) == []


def test_token_not_stored_raw(conn, user):
    tok, _ = create_session(conn, user.id, "passkey", "ip", "ua", T0)
    assert tok not in str([tuple(r) for r in conn.execute("select * from sessions")])
