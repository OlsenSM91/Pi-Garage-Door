import io
from datetime import datetime, timezone

from accounts import authenticate_password, create_user, get_user_by_username
from manage import main
from sessions import create_session, list_sessions

T0 = datetime(2026, 12, 13, tzinfo=timezone.utc)


def run(conn, *argv, getpass=lambda _: "x"):
    out = io.StringIO()
    code = main(list(argv), conn=conn, getpass=getpass, out=out)
    return code, out.getvalue()


def test_add_user_with_prompted_password(conn):
    code, _ = run(conn, "add-user", "steven", "--display-name", "Steven", getpass=lambda _: "pw1")
    assert code == 0
    assert authenticate_password(conn, "steven", "pw1").display_name == "Steven"


def test_add_user_password_mismatch_fails(conn):
    answers = iter(["a", "b"])
    code, out = run(conn, "add-user", "x", getpass=lambda _: next(answers))
    assert code != 0 and "match" in out and get_user_by_username(conn, "x") is None


def test_add_user_duplicate_fails_cleanly(conn):
    create_user(conn, "steven", "Steven", "a")
    code, out = run(conn, "add-user", "steven", getpass=lambda _: "pw")
    assert code != 0 and "exists" in out


def test_generate_password_printed_once(conn):
    code, out = run(conn, "add-user", "steven", "--generate-password")
    pw = out.strip().splitlines()[-1].split(": ", 1)[1]
    assert code == 0 and authenticate_password(conn, "steven", pw)


def test_set_password(conn):
    create_user(conn, "wife", "wife", "old")
    assert run(conn, "set-password", "wife", getpass=lambda _: "new")[0] == 0
    assert authenticate_password(conn, "wife", "new")


def test_set_password_unknown_user(conn):
    code, out = run(conn, "set-password", "ghost", getpass=lambda _: "new")
    assert code != 0 and "No such user" in out


def test_rename_and_display_name(conn):
    create_user(conn, "wife", "wife", "pw")
    assert run(conn, "rename-user", "wife", "jen")[0] == 0
    assert run(conn, "set-display-name", "jen", "Jen")[0] == 0
    assert get_user_by_username(conn, "jen").display_name == "Jen"


def test_revoke_sessions_all(conn):
    u = create_user(conn, "wife", "wife", "pw")
    create_session(conn, u.id, "password", "ip", "ua", T0)
    code, out = run(conn, "revoke-sessions", "--all")
    assert code == 0 and "1" in out and list_sessions(conn, u.id) == []


def test_revoke_sessions_for_user(conn):
    u = create_user(conn, "wife", "wife", "pw")
    create_session(conn, u.id, "password", "ip", "ua", T0)
    assert run(conn, "revoke-sessions", "wife")[0] == 0
    assert list_sessions(conn, u.id) == []


def test_list_shows_users_passkeys_sessions(conn):
    u = create_user(conn, "wife", "Wife", "pw")
    conn.execute("INSERT INTO credentials (user_id, credential_id, public_key, label, created_at)"
                 " VALUES (?, x'01', x'02', 'Wife iPhone', '2026-12-13T00:00:00+00:00')", (u.id,))
    create_session(conn, u.id, "passkey", "1.2.3.4", "iPhone", T0)
    code, out = run(conn, "list")
    assert code == 0 and "wife" in out and "Wife iPhone" in out and "passkey" in out


def test_remove_passkey(conn):
    u = create_user(conn, "wife", "Wife", "pw")
    conn.execute("INSERT INTO credentials (user_id, credential_id, public_key, label, created_at)"
                 " VALUES (?, x'01', x'02', 'Wife iPhone', '2026-12-13T00:00:00+00:00')", (u.id,))
    cid = conn.execute("SELECT id FROM credentials").fetchone()[0]
    assert run(conn, "remove-passkey", str(cid))[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM credentials").fetchone()[0] == 0
    assert run(conn, "remove-passkey", str(cid))[0] != 0
