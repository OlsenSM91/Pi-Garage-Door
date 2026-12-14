"""Admin CLI for the garage app. Run on the Pi over SSH, e.g.:

    cd ~/garage && venv/bin/python manage.py list
    venv/bin/python manage.py add-user steven --display-name Steven
    venv/bin/python manage.py set-password steven
    venv/bin/python manage.py revoke-sessions --all

Safe to run while the service is running.
"""
import argparse
import getpass as _getpass
import os
import secrets
import sqlite3
import sys

import accounts
import db
from config import resolve_path
import passkeys
import sessions

SYSTEM_ENV = "/etc/garage/garage.env"  # installed layout (see ops/install.sh)


def _prompt_password(getpass, out) -> str | None:
    first = getpass("New password: ")
    second = getpass("Repeat password: ")
    if first != second:
        print("Passwords do not match.", file=out)
        return None
    if not first:
        print("Password cannot be empty.", file=out)
        return None
    return first


def _new_password(args, getpass, out) -> str | None:
    if args.generate_password:
        return secrets.token_urlsafe(12)
    return _prompt_password(getpass, out)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="manage.py", description="Garage app admin")
    p.add_argument("--db", help="database path (default: DB_PATH from .env or garage.db)")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add-user", help="create an account")
    a.add_argument("username")
    a.add_argument("--display-name")
    a.add_argument("--generate-password", action="store_true")
    s = sub.add_parser("set-password", help="set or reset a password")
    s.add_argument("username")
    s.add_argument("--generate-password", action="store_true")
    r = sub.add_parser("rename-user")
    r.add_argument("old")
    r.add_argument("new")
    d = sub.add_parser("set-display-name")
    d.add_argument("username")
    d.add_argument("name")
    sub.add_parser("list", help="users, passkeys and sessions")
    rp = sub.add_parser("remove-passkey")
    rp.add_argument("id", type=int)
    rv = sub.add_parser("revoke-sessions", help="sign out devices")
    g = rv.add_mutually_exclusive_group(required=True)
    g.add_argument("username", nargs="?")
    g.add_argument("--all", action="store_true")
    return p


def run(args, conn: sqlite3.Connection, getpass, out) -> int:
    try:
        if args.cmd == "add-user":
            if accounts.get_user_by_username(conn, args.username):
                print(f"User {args.username} already exists.", file=out)
                return 1
            pw = _new_password(args, getpass, out)
            if pw is None:
                return 1
            accounts.create_user(conn, args.username, args.display_name or args.username, pw)
            print(f"Created user {args.username}.", file=out)
            if args.generate_password:
                print(f"Password: {pw}", file=out)
        elif args.cmd == "set-password":
            if not accounts.get_user_by_username(conn, args.username):
                raise KeyError(f"No such user: {args.username}")
            pw = _new_password(args, getpass, out)
            if pw is None:
                return 1
            accounts.set_password(conn, args.username, pw)
            print(f"Password updated for {args.username}.", file=out)
            if args.generate_password:
                print(f"Password: {pw}", file=out)
        elif args.cmd == "rename-user":
            accounts.rename_user(conn, args.old, args.new)
            print(f"Renamed {args.old} -> {args.new}.", file=out)
        elif args.cmd == "set-display-name":
            accounts.set_display_name(conn, args.username, args.name)
            print(f"Display name for {args.username} is now {args.name}.", file=out)
        elif args.cmd == "list":
            for u in accounts.list_users(conn):
                pw = "password set" if u.has_password else "no password"
                print(f"[{u.id}] {u.username} ({u.display_name}) - {pw}", file=out)
                for c in passkeys.list_credentials(conn, u.id):
                    print(f"    passkey #{c['id']}: {c['label']}  added {c['created_at'][:10]}"
                          f"  last used {(c['last_used_at'] or 'never')[:10]}", file=out)
                for s in sessions.list_sessions(conn, u.id):
                    print(f"    session #{s['id']}: {s['auth_method']}  {s['ip']}  last seen {s['last_seen_at'][:16]}"
                          f"  {s['user_agent'][:60]}", file=out)
        elif args.cmd == "remove-passkey":
            row = passkeys.get_credential(conn, args.id)
            if row is None:
                print(f"No passkey #{args.id}.", file=out)
                return 1
            passkeys.delete_credential(conn, row["user_id"], args.id)
            print(f"Removed passkey #{args.id} ({row['label']}).", file=out)
        elif args.cmd == "revoke-sessions":
            if args.all:
                n = sessions.revoke_all(conn, None)
            else:
                u = accounts.get_user_by_username(conn, args.username)
                if u is None:
                    raise KeyError(f"No such user: {args.username}")
                n = sessions.revoke_all(conn, u.id)
            print(f"Signed out {n} session(s).", file=out)
    except KeyError as e:
        print(e.args[0] if e.args else str(e), file=out)
        return 1
    except sqlite3.IntegrityError as e:
        print(f"Error: {e} (name already exists?)", file=out)
        return 1
    return 0


def main(argv: list[str], conn: sqlite3.Connection | None = None, getpass=_getpass.getpass, out=sys.stdout) -> int:
    args = _parser().parse_args(argv)
    own = conn is None
    if own:
        from dotenv import load_dotenv

        load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
        if os.access(SYSTEM_ENV, os.R_OK):
            load_dotenv(SYSTEM_ENV)
        path = args.db or os.getenv("DB_PATH") or "garage.db"
        conn = db.connect(resolve_path(path, os.path.dirname(os.path.abspath(__file__))))
    try:
        return run(args, conn, getpass, out)
    finally:
        if own:
            conn.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
