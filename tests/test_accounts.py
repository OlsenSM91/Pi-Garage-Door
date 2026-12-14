import sqlite3

import pytest

from accounts import (
    authenticate_password,
    create_user,
    get_user_by_username,
    hash_password,
    list_users,
    migrate_from_env,
    rename_user,
    set_display_name,
    set_password,
    verify_password,
)


def test_password_roundtrip():
    h = hash_password("pw")
    assert h.startswith("scrypt$")
    assert verify_password("pw", h)
    assert not verify_password("nope", h)
    assert not verify_password("pw", None)


def test_hash_is_salted():
    assert hash_password("pw") != hash_password("pw")


def test_migrate_only_when_empty(conn):
    assert migrate_from_env(conn, "wife", "wifepass").username == "wife"
    assert migrate_from_env(conn, "other", "x") is None
    assert authenticate_password(conn, "wife", "wifepass")
    assert get_user_by_username(conn, "wife").display_name == "wife"


def test_migrate_skipped_without_credentials(conn):
    assert migrate_from_env(conn, None, None) is None
    assert list_users(conn) == []


def test_duplicate_username_rejected(conn):
    create_user(conn, "steven", "Steven", "a")
    with pytest.raises(sqlite3.IntegrityError):
        create_user(conn, "steven", "S", "b")


def test_authenticate_wrong_password_or_user(conn):
    create_user(conn, "steven", "Steven", "a")
    assert authenticate_password(conn, "steven", "b") is None
    assert authenticate_password(conn, "nobody", "a") is None


def test_set_password_rename_and_display_name(conn):
    create_user(conn, "steven", "Steven", "a")
    set_password(conn, "steven", "new")
    assert authenticate_password(conn, "steven", "new")
    rename_user(conn, "steven", "steve")
    set_display_name(conn, "steve", "Steve O")
    u = get_user_by_username(conn, "steve")
    assert u.display_name == "Steve O" and u.has_password
    assert get_user_by_username(conn, "steven") is None
