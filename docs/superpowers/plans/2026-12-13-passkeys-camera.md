# Passkey Login + Live Camera Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the garage app per-user accounts with passkey sign-in and long-lived trusted-device sessions, plus an authenticated live MJPEG view of the USB webcam.

**Architecture:** Split the single-file FastAPI app into small modules behind an app factory (`create_app(settings, door, camera, alerter)`) so everything is testable on Windows without GPIO or a camera. SQLite (stdlib) stores users, passkeys, and server-side sessions. WebAuthn via `webauthn` (py_webauthn 3.x). Camera is one shared on-demand `ffmpeg` MJPEG passthrough process.

**Tech Stack:** Python 3.13 on Pi (3.11 locally for tests), FastAPI 0.136 / Starlette 1.0, uvicorn, slowapi, httpx, `webauthn==3.0.1`, `rpi-lgpio`, sqlite3, ffmpeg, pytest. Vanilla JS, no build step.

**Spec:** `docs/superpowers/specs/2026-12-13-passkeys-camera-design.md`

## Global Constraints

- RP ID and origin come only from `.env`: `RP_ID=garage.example.com`, `RP_ORIGIN=https://garage.example.com`. Never derived from request headers.
- `TRUSTED_PROXY_IPS` default `10.0.0.160`. Forwarding headers (`CF-Connecting-IP`, `CF-Connecting-IPv6`, `X-Forwarded-For`, `X-Real-IP`, `X-Forwarded-Proto`, `CF-Visitor`) are honored only when the socket peer is in that list.
- Single uvicorn worker; `main.py` stays the systemd entrypoint (`venv/bin/python3 main.py`, port 3070, host `0.0.0.0`). Do not change the unit file.
- Session cookie `gd_session`: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` only when the request is HTTPS via a trusted proxy. 30-day sliding idle timeout (renew at most once per hour), 180-day absolute cap. Token stored as SHA-256 hash.
- Passwords: `hashlib.scrypt` (n=2**14, r=8, p=1, 16-byte salt), `hmac.compare_digest`.
- WebAuthn: resident key REQUIRED, user verification REQUIRED, attestation none, challenge single-use with 300 s TTL.
- Lockout: 5 failures per real client IP within 15 min → 15-min lockout (unchanged values). Password and passkey `login/finish` failures both count; `login/begin` never counts.
- Camera endpoints require a session, return `Cache-Control: private, no-store`; snapshot path has no file extension. ffmpeg stops 10 s after the last viewer leaves. Defaults `CAMERA_DEVICE=/dev/video0`, `CAMERA_SIZE=1280x720` (fallback `640x480` if not offered as MJPG), `CAMERA_FPS=10`.
- Existing look: dark slate (`#0F172A`/`#1E293B`), green accent `#22C55E`, Plus Jakarta Sans. Keep it.
- Migration: on empty DB, the `.env` `USERNAME`/`PASSWORD` account is created unchanged (this is Steven's wife's account). Steven gets a new account `steven` / "Steven" during rollout.
- Every password login sends a Discord alert; so do passkey added/removed and sessions revoked. Alerts name the user's display name.
- `.env`, `garage.db`, `venv/` are never committed or overwritten on deploy.

## Review Focus

1. **Phone locks or switches apps mid-stream** → server notices the disconnect and ffmpeg stops ~10 s later; no orphaned process. (Task 8 `test_hub_stops_after_last_viewer_disconnects`)
2. **LAN device forges `X-Forwarded-Proto: https` / `CF-Connecting-IP`** → headers ignored: not treated as HTTPS, real socket IP used for lockout. (Task 2 `test_untrusted_peer_headers_ignored`)
3. **Session expires or is revoked while the control page is open and polling `/status`** → `/status` returns 401 and the page navigates to `/login` instead of showing "Status Error" forever. (Task 4 `test_status_401_when_session_revoked`; JS redirect on 401)
4. **Passkey removed in Settings but still offered by the phone** → `login/finish` returns 401 JSON "This passkey is no longer registered", counts as a failure, never 500. (Task 5 `test_login_with_deleted_credential_rejected`)
5. **Camera unplugged or ffmpeg crashes** → `/camera/snapshot` returns 503, stream ends cleanly, door controls unaffected, next viewer retries. (Task 8 `test_snapshot_503_when_camera_fails`)

---

## File Structure

| File | Responsibility |
|---|---|
| `config.py` | `Settings` dataclass + `load_settings(env)` |
| `netutil.py` | Real client IP and HTTPS detection with proxy trust |
| `db.py` | SQLite connection + schema |
| `accounts.py` | Password hashing, user CRUD, `.env` migration |
| `sessions.py` | Server-side sessions, sliding expiry, cookie helpers |
| `door.py` | `Door` protocol, `GpioDoor` (real), `FakeDoor` (tests/dev) |
| `alerts.py` | Discord alerter |
| `passkeys.py` | WebAuthn options/verification + challenge store + credential storage |
| `camera.py` | MJPEG splitter, size picker, `CameraHub` |
| `templates.py` | HTML for login, control, settings pages |
| `static/app.js` | WebAuthn browser helpers, camera panel, status polling |
| `app.py` | `create_app(...)`: routes, rate limits, lockout, monitor task |
| `main.py` | Thin entrypoint: load settings, real door/camera, `uvicorn.run` |
| `manage.py` | CLI: users, passwords, passkeys, sessions |
| `tests/` | pytest suite; `tests/softauthn.py` software authenticator |

---

### Task 1: Project scaffolding and config

**Files:**
- Create: `config.py`, `requirements-dev.txt`, `.gitignore`, `tests/conftest.py`, `tests/test_config.py`, `pytest.ini`
- Modify: `requirements.txt` (add `webauthn==3.0.1`), `.envtemplate`

**Interfaces:**
- Produces: `@dataclass(frozen=True) class Settings: rp_id: str; rp_origin: str; rp_name: str = "Garage Control"; trusted_proxy_ips: frozenset[str]; db_path: str = "garage.db"; discord_webhook_url: str | None; bootstrap_username: str | None; bootstrap_password: str | None; camera_device: str = "/dev/video0"; camera_size: str = "1280x720"; camera_fps: int = 10`
- Produces: `load_settings(env: Mapping[str, str]) -> Settings`
- Produces fixture `settings(tmp_path) -> Settings` (rp_id `garage.example.com`, db in tmp_path, trusted `{"10.0.0.160"}`, bootstrap `wife`/`wifepass`).

- [ ] **Step 1: Set up a local venv** — `py -3 -m venv .venv && .venv/Scripts/pip install -r requirements-dev.txt`. `requirements-dev.txt` = `-r` of requirements minus `rpi-lgpio`, plus `pytest`, `pytest-asyncio`, `cryptography`, `cbor2`. `.gitignore`: `.env`, `garage.db*`, `venv/`, `.venv/`, `__pycache__/`. `pytest.ini`: `asyncio_mode = auto`, `testpaths = tests`.
- [ ] **Step 2: Write failing tests**

```python
def test_defaults():
    s = load_settings({"RP_ID": "garage.example.com", "RP_ORIGIN": "https://garage.example.com"})
    assert s.trusted_proxy_ips == frozenset({"10.0.0.160"})
    assert (s.camera_size, s.camera_fps, s.db_path) == ("1280x720", 10, "garage.db")

def test_trusted_proxies_parsed():
    s = load_settings({"RP_ID": "x", "RP_ORIGIN": "https://x", "TRUSTED_PROXY_IPS": "10.0.0.160, 127.0.0.1"})
    assert s.trusted_proxy_ips == frozenset({"10.0.0.160", "127.0.0.1"})

def test_missing_rp_id_raises():
    with pytest.raises(ValueError, match="RP_ID"):
        load_settings({})
```
- [ ] **Step 3: Run** `.venv/Scripts/pytest tests/test_config.py -v` → FAIL (no module `config`).
- [ ] **Step 4: Implement `load_settings`.** `bootstrap_*` read from `USERNAME`/`PASSWORD`. `RP_ORIGIN` defaults to `https://{RP_ID}` when absent. Update `.envtemplate` with every key and a comment.
- [ ] **Step 5: Run tests** → PASS.
- [ ] **Step 6: Commit** `feat: settings module and test scaffolding`

### Task 2: Client IP and HTTPS detection

**Files:** Create `netutil.py`, `tests/test_netutil.py`

**Interfaces:**
- Produces: `client_ip(request: Request, trusted: frozenset[str]) -> str` and `is_https(request: Request, trusted: frozenset[str]) -> bool`.
- Preserve the existing selection logic from current `get_real_client_ip` (CF-Connecting-IPv6 first, then CF-Connecting-IP, XFF prefer IPv4, X-Real-IP, IPv4-mapped simplification) but only when `request.client.host in trusted`. Drop the debug `print`s.
- `is_https`: trusted peer AND (`X-Forwarded-Proto` == `https` OR `CF-Visitor` JSON scheme == `https`).

- [ ] **Step 1: Failing tests** (build Starlette `Request` from a scope dict with `client` and `headers`):

```python
def test_trusted_peer_uses_cf_ip(): assert client_ip(req("10.0.0.160", {"CF-Connecting-IP": "203.0.113.9"}), T) == "203.0.113.9"
def test_trusted_peer_prefers_cf_ipv6(): assert client_ip(req("10.0.0.160", {"CF-Connecting-IPv6": "2001:db8::1", "CF-Connecting-IP": "240.0.0.1"}), T) == "2001:db8::1"
def test_untrusted_peer_headers_ignored():
    r = req("10.0.0.55", {"CF-Connecting-IP": "1.2.3.4", "X-Forwarded-Proto": "https"})
    assert client_ip(r, T) == "10.0.0.55" and is_https(r, T) is False
def test_https_via_tunnel(): assert is_https(req("10.0.0.160", {"X-Forwarded-Proto": "https"}), T)
def test_https_via_cf_visitor(): assert is_https(req("10.0.0.160", {"CF-Visitor": '{"scheme":"https"}'}), T)
def test_direct_lan_http(): assert is_https(req("10.0.0.55", {}), T) is False
```
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS. **Step 5: Commit** `feat: proxy-aware client IP and https detection`

### Task 3: Database, accounts, sessions

**Files:** Create `db.py`, `accounts.py`, `sessions.py`, `tests/test_accounts.py`, `tests/test_sessions.py`

**Interfaces:**
- `db.connect(path: str) -> sqlite3.Connection` (row_factory `sqlite3.Row`, `PRAGMA foreign_keys=ON`, WAL, creates schema idempotently). Tables per spec: `users(id, username UNIQUE, display_name, password_hash NULL, created_at)`, `credentials(id, user_id FK CASCADE, credential_id BLOB UNIQUE, public_key BLOB, sign_count INT, transports TEXT, label TEXT, created_at, last_used_at)`, `sessions(id INTEGER PK, token_hash TEXT UNIQUE, user_id FK CASCADE, csrf_token TEXT, created_at, last_seen_at, expires_at, user_agent, ip, auth_method)`. Timestamps are ISO-8601 UTC strings.
- `accounts.hash_password(pw: str) -> str` (format `scrypt$<salt_b64>$<hash_b64>`), `verify_password(pw: str, stored: str | None) -> bool`
- `@dataclass class User: id: int; username: str; display_name: str; has_password: bool`
- `accounts.create_user(conn, username, display_name, password: str | None) -> User`, `get_user(conn, user_id) -> User | None`, `get_user_by_username(conn, username) -> User | None`, `authenticate_password(conn, username, password) -> User | None`, `set_password(conn, username, password)`, `rename_user(conn, old, new)`, `set_display_name(conn, username, name)`, `list_users(conn) -> list[User]`, `migrate_from_env(conn, username: str | None, password: str | None) -> User | None` (only when `users` is empty and both given; display_name = username).
- `@dataclass class Session: id: int; user: User; csrf_token: str; created_at: datetime; expires_at: datetime; auth_method: str`
- `sessions.create_session(conn, user_id, auth_method, ip, user_agent, now: datetime) -> tuple[str, Session]` (returns raw token)
- `sessions.lookup_session(conn, token: str | None, now: datetime) -> Session | None` — returns None if missing/expired; slides `last_seen_at`/`expires_at` only if `last_seen_at` is ≥1 h old. `expires_at = min(last_seen + 30d, created + 180d)`.
- `sessions.revoke(conn, session_id)`, `revoke_others(conn, user_id, keep_session_id) -> int`, `revoke_all(conn, user_id: int | None) -> int`, `list_sessions(conn, user_id) -> list[sqlite3.Row]`
- `sessions.set_cookie(response, token, secure: bool)` (max_age 180 days) / `clear_cookie(response)`; constants `COOKIE = "gd_session"`, `IDLE = timedelta(days=30)`, `ABSOLUTE = timedelta(days=180)`.

- [ ] **Step 1: Failing tests**

```python
def test_password_roundtrip(): h = hash_password("pw"); assert verify_password("pw", h) and not verify_password("nope", h) and not verify_password("pw", None)
def test_migrate_only_when_empty(conn):
    assert migrate_from_env(conn, "wife", "wifepass").username == "wife"
    assert migrate_from_env(conn, "other", "x") is None
    assert authenticate_password(conn, "wife", "wifepass")
def test_duplicate_username_rejected(conn): create_user(conn, "steven", "Steven", "a"); pytest.raises(sqlite3.IntegrityError, create_user, conn, "steven", "S", "b")

def test_session_valid_for_29_days_idle(conn, user):
    tok, _ = create_session(conn, user.id, "passkey", "1.1.1.1", "ua", T0)
    assert lookup_session(conn, tok, T0 + timedelta(days=29))
def test_session_expires_after_31_days_idle(conn, user):
    tok, _ = create_session(conn, user.id, "passkey", "ip", "ua", T0)
    assert lookup_session(conn, tok, T0 + timedelta(days=31)) is None
def test_session_slides_with_use_until_absolute_cap(conn, user):
    tok, _ = create_session(conn, user.id, "passkey", "ip", "ua", T0)
    for d in range(20, 180, 20): assert lookup_session(conn, tok, T0 + timedelta(days=d))
    assert lookup_session(conn, tok, T0 + timedelta(days=181)) is None
def test_no_30_minute_expiry(conn, user):
    tok, _ = create_session(conn, user.id, "password", "ip", "ua", T0)
    assert lookup_session(conn, tok, T0 + timedelta(minutes=45))
def test_revoke_others_keeps_current(conn, user):
    a, sa = create_session(conn, user.id, "passkey", "ip", "ua", T0); b, _ = create_session(conn, user.id, "passkey", "ip", "ua", T0)
    assert revoke_others(conn, user.id, sa.id) == 1 and lookup_session(conn, a, T0) and lookup_session(conn, b, T0) is None
def test_token_not_stored_raw(conn, user):
    tok, _ = create_session(conn, user.id, "passkey", "ip", "ua", T0)
    assert tok not in str([tuple(r) for r in conn.execute("select * from sessions")])
```
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS. **Step 5: Commit** `feat: sqlite accounts and server-side sessions`

### Task 4: App factory with password login, door, alerts (replaces `main.py` internals)

**Files:** Create `door.py`, `alerts.py`, `templates.py`, `app.py`, `static/app.js`, `tests/test_app_auth.py`, `tests/test_door.py`; Modify `main.py` (becomes thin entrypoint).

**Interfaces:**
- Consumes: Tasks 1–3.
- `door.Door` protocol: `is_open() -> bool`, `async pulse(seconds: float = 0.5)`. `GpioDoor(relay_pin=17, sensor_pin=27)` holds the existing GPIO setup/cleanup (import `RPi.GPIO` lazily inside it). `FakeDoor(open=False)` records `pulses: int`.
- `alerts.Alerter(webhook_url: str | None)`: `async send(message: str)` (existing Discord format incl. timestamp); `fire(message)` schedules `send` as a task. Tests pass a `RecordingAlerter` with `.messages: list[str]`.
- `app.create_app(settings: Settings, door: Door, camera: CameraHub | None, alerter: Alerter, clock: Callable[[], datetime] = utcnow) -> FastAPI`. State on `app.state`: `settings, conn, door, camera, alerter, clock, lockout`.
- `app.current_session(request) -> Session | None` (reads cookie, calls `lookup_session`, refreshes nothing else).
- `app.Lockout` class wrapping the existing failed-attempts dict: `is_locked(ip) -> bool`, `record_failure(ip) -> int`, `clear(ip)`. Same thresholds.
- Helper `issue_session(request, response, user, method) -> Session` (create + set cookie with `secure=is_https(...)`), used by Task 5.
- Routes: `GET /login`, `POST /login` (form `username`,`password`; 5/minute), `GET /logout`, `GET /`, `POST /trigger` (form `csrf_token`; 10/minute), `GET /status`. slowapi `Limiter(key_func=lambda r: client_ip(r, settings.trusted_proxy_ips))`. Lifespan: `migrate_from_env`, start door monitor (existing logic moved verbatim, but using `door.is_open()` and `alerter`), close conn.
- Remove `SessionMiddleware`; `SECRET_KEY` no longer required (ignore if present). Keep `TrustedHostMiddleware` out (not used today).
- `templates.py`: move existing `get_login_page_html()` / `get_control_page_html(csrf_token)` here unchanged in look; control page gains `user_display_name` and settings link; footer text: "Trusted on this device · All actions monitored". Move inline control-page JS to `static/app.js` (mount `StaticFiles` at `/static`). `/status` 401 → `location.href = "/login"`.
- `main.py`: `settings = load_settings(os.environ)` after `load_dotenv()`; `app = create_app(settings, GpioDoor(), CameraHub(...), Alerter(...))`; `uvicorn.run(app, host="0.0.0.0", port=3070, proxy_headers=False)`. `CameraHub` import arrives in Task 8 — until then pass `None`.

- [ ] **Step 1: Failing tests** (fixture `client` = `TestClient(create_app(settings, FakeDoor(), None, RecordingAlerter()), client=("10.0.0.160", 50000))`; helper `login(client, user, pw, headers)`):

```python
def test_root_redirects_to_login(client): assert client.get("/", follow_redirects=False).headers["location"] == "/login"
def test_password_login_via_tunnel_sets_secure_cookie(client):
    r = client.post("/login", data={"username": "wife", "password": "wifepass"}, headers=TUNNEL, follow_redirects=False)
    assert r.status_code == 303 and "Secure" in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]
def test_password_login_on_lan_sets_non_secure_cookie(lan_client):
    r = lan_client.post("/login", data={"username": "wife", "password": "wifepass"}, follow_redirects=False)
    assert r.status_code == 303 and "Secure" not in r.headers["set-cookie"]
def test_password_login_alerts_with_display_name(client, alerter): login(client, "wife", "wifepass"); assert any("Password login" in m and "wife" in m for m in alerter.messages)
def test_trigger_requires_csrf(authed_client, door):
    assert authed_client.post("/trigger", data={"csrf_token": "bad"}).status_code == 403 and door.pulses == 0
def test_trigger_pulses_and_alerts_user(authed_client, door, alerter, csrf):
    assert authed_client.post("/trigger", data={"csrf_token": csrf}).status_code == 200 and door.pulses == 1
    assert any("wife" in m and "Activated" in m for m in alerter.messages)
def test_status_401_when_session_revoked(authed_client, conn):
    revoke_all(conn, None); assert authed_client.get("/status").status_code == 401
def test_lockout_is_per_real_client_ip(client):
    for _ in range(5): client.post("/login", data={"username": "wife", "password": "x"}, headers={**TUNNEL, "CF-Connecting-IP": "198.51.100.1"})
    ok = client.post("/login", data={"username": "wife", "password": "wifepass"}, headers={**TUNNEL, "CF-Connecting-IP": "198.51.100.2"}, follow_redirects=False)
    assert ok.status_code == 303
def test_logout_revokes_session(authed_client): authed_client.get("/logout"); assert authed_client.get("/status").status_code == 401
```
`TUNNEL = {"X-Forwarded-Proto": "https", "CF-Connecting-IP": "203.0.113.5"}`. Note: rate limiter must be reset between tests (`limiter.reset()` in fixture) and the 5/minute limit must not mask the lockout test — lockout test uses two distinct real IPs so each IP stays within its own limit.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run full suite** → PASS.
- [ ] **Step 5: Smoke run locally:** `RP_ID=localhost USERNAME=wife PASSWORD=wifepass GARAGE_FAKE_DOOR=1 .venv/Scripts/python main.py` — `main.py` uses `FakeDoor` when `GARAGE_FAKE_DOOR=1`. Open http://localhost:3070, log in, press button, see status. Stop it.
- [ ] **Step 6: Commit** `refactor: app factory, per-user password login, server-side sessions`

### Task 5: Passkey registration and sign-in

**Files:** Create `passkeys.py`, `tests/softauthn.py`, `tests/test_passkeys.py`; Modify `app.py`, `templates.py`, `static/app.js`

**Interfaces:**
- `passkeys.ChallengeStore(ttl=300)`: `put(challenge: bytes, user_id: int | None) -> str` (returns id), `pop(id: str, now) -> tuple[bytes, int | None] | None` (single-use, expired → None). Cookie `gd_chal` (HttpOnly, Lax, max_age 300) carries the id.
- `passkeys.registration_options(settings, user: User, existing_ids: list[bytes]) -> tuple[str, bytes]` (options JSON, challenge) — user handle = `str(user.id).encode()`.
- `passkeys.verify_registration(settings, credential: dict, challenge: bytes) -> VerifiedRegistration` (py_webauthn; `require_user_verification=True`).
- `passkeys.authentication_options(settings) -> tuple[str, bytes]` (empty allow list, UV required).
- `passkeys.verify_authentication(settings, conn, credential: dict, challenge: bytes) -> User` raising `PasskeyError(message)`; looks up by `credential["rawId"]`, verifies, updates `sign_count`/`last_used_at`.
- `passkeys.add_credential(conn, user_id, verified, transports: list[str], label: str)`, `list_credentials(conn, user_id)`, `rename_credential(conn, user_id, cred_row_id, label)`, `delete_credential(conn, user_id, cred_row_id) -> bool` (scoped to user).
- Routes (all JSON): `POST /webauthn/register/begin`, `POST /webauthn/register/finish` body `{credential, label}` — both require session + header `X-CSRF-Token`. `POST /webauthn/login/begin` (30/minute, never a lockout failure), `POST /webauthn/login/finish` (10/minute; failure → `Lockout.record_failure`, 401 `{"detail": ...}`; success → `issue_session(..., "passkey")`, `{"ok": true, "redirect": "/"}`). All four return 400 `{"detail": "Passkeys need https://garage.example.com"}` when `not is_https(request)`.
- `POST /login` success redirects to `/?enroll=1` when the user has zero passkeys and the request is HTTPS.
- `tests/softauthn.py`: `SoftAuthenticator(rp_id, origin)` with `create(options: dict) -> dict` and `get(options: dict) -> dict` producing WebAuthn JSON (base64url fields) the server's py_webauthn accepts: EC P-256 key via `cryptography`, COSE key via `cbor2`, attestation `none`, flags UP|UV|AT (create) / UP|UV (get), `rpIdHash = sha256(rp_id)`, clientDataJSON with `type`, `challenge`, `origin`. Stores credentials so `get` can sign with them; `sign_count` stays 0 (like synced passkeys).
- UI: login page — large "Sign in with passkey" button calling `signInWithPasskey()`; on load, if `window.isSecureContext && location.hostname === RP_ID && PublicKeyCredential.isConditionalMediationAvailable?.()`, start a conditional request (`mediation: "conditional"`, username field `autocomplete="username webauthn"`). Password form collapsed under "Use password instead"; shown expanded and passkey UI hidden when not secure context / hostname ≠ RP_ID (RP_ID rendered into the page). Control page with `?enroll=1`: dismissible banner "Trust this phone? Add a passkey so you never type a password here again." → `registerPasskey(label)` where label defaults to a UA-derived guess (e.g. "iPhone", "Android phone").

- [ ] **Step 1: Failing tests**

```python
def test_register_then_sign_in_with_passkey(authed_tunnel_client, tunnel_client, soft, conn):
    opts = authed_tunnel_client.post("/webauthn/register/begin", headers=CSRF).json()
    assert opts["authenticatorSelection"]["residentKey"] == "required" and opts["authenticatorSelection"]["userVerification"] == "required"
    r = authed_tunnel_client.post("/webauthn/register/finish", json={"credential": soft.create(opts), "label": "Wife iPhone"}, headers=CSRF)
    assert r.status_code == 200 and len(list_credentials(conn, WIFE_ID)) == 1
    lo = tunnel_client.post("/webauthn/login/begin").json(); assert lo.get("allowCredentials", []) == []
    fin = tunnel_client.post("/webauthn/login/finish", json=soft.get(lo))
    assert fin.json()["ok"] and tunnel_client.get("/status").status_code == 200
def test_challenge_single_use(...):  # replaying the same login/finish body → 401
def test_wrong_origin_rejected(...):  # SoftAuthenticator(origin="https://evil.example") → 401, failure counted
def test_login_with_deleted_credential_rejected(...):  # delete_credential then get() → 401 "no longer registered", not 500
def test_register_requires_csrf(...):  # no X-CSRF-Token → 403
def test_passkey_endpoints_refuse_plain_http(lan_client): assert lan_client.post("/webauthn/login/begin").status_code == 400
def test_login_begin_never_locks_out(tunnel_client): [tunnel_client.post("/webauthn/login/begin") for _ in range(10)]; assert login(tunnel_client, "wife", "wifepass").status_code == 303
def test_password_login_without_passkey_prompts_enroll(tunnel_client): assert login(tunnel_client, "wife", "wifepass").headers["location"] == "/?enroll=1"
def test_passkey_added_alert(...):  # alerter has "Passkey added" + display name + label
```
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** server side, then UI. **Step 4: Run full suite** → PASS.
- [ ] **Step 5: Commit** `feat: passkey registration and sign-in`

### Task 6: Settings page

**Files:** Modify `app.py`, `templates.py`, `static/app.js`; Create `tests/test_settings.py`

**Interfaces:**
- `GET /settings` (session required): user's passkeys (label, created, last used, rename/remove), "Add a passkey" (hidden on non-HTTPS), active sessions (device UA summary, IP, last seen, "this device" marker), "Sign out other devices".
- Form POSTs with `csrf_token`, each 303 back to `/settings`: `/settings/passkeys/{cred_id}/rename` (`label`, max 60 chars), `/settings/passkeys/{cred_id}/delete`, `/settings/sessions/revoke-others`.
- Alerts: "Passkey removed", "Signed out other devices (N)".

- [ ] **Step 1: Failing tests**

```python
def test_settings_requires_login(client): assert client.get("/settings", follow_redirects=False).headers["location"] == "/login"
def test_cannot_delete_other_users_passkey(...):  # steven posts delete for wife's cred id → 404, credential still present
def test_delete_passkey_alerts(...)
def test_revoke_others_keeps_current_device(...):  # two clients for same user; after revoke, other gets 401 on /status, current 200
def test_rename_label_truncated_to_60(...)
def test_settings_post_requires_csrf(...):  # 403
```
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS. **Step 5: Commit** `feat: settings page for passkeys and devices`

### Task 7: `manage.py` CLI

**Files:** Create `manage.py`, `tests/test_manage.py`

**Interfaces:**
- `main(argv: list[str], conn=None, getpass=getpass.getpass, out=sys.stdout) -> int`, using `argparse` subcommands: `add-user USERNAME [--display-name NAME] [--generate-password]` (prompts twice unless `--generate-password`, which prints a `secrets.token_urlsafe(12)` password once), `set-password USERNAME [--generate-password]`, `rename-user OLD NEW`, `set-display-name USERNAME NAME`, `list`, `remove-passkey ID`, `revoke-sessions (USERNAME | --all)`. DB path from `.env` (`load_dotenv` + `load_settings`), overridable with `--db`.
- Runs while the service is running (SQLite WAL makes this safe).

- [ ] **Step 1: Failing tests**

```python
def test_add_user_with_prompted_password(conn): assert main(["add-user", "steven", "--display-name", "Steven"], conn=conn, getpass=lambda _: "pw1") == 0; assert authenticate_password(conn, "steven", "pw1")
def test_add_user_password_mismatch_fails(conn): it = iter(["a", "b"]); assert main(["add-user", "x"], conn=conn, getpass=lambda _: next(it)) != 0
def test_generate_password_printed_once(conn, capsys_out): ...  # output contains the password and it authenticates
def test_revoke_sessions_all(conn): ...
def test_list_shows_users_passkeys_sessions(conn): ...
```
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS. **Step 5: Commit** `feat: manage.py admin CLI`

### Task 8: Camera

**Files:** Create `camera.py`, `tests/test_camera.py`, `tests/fake_ffmpeg.py`; Modify `app.py`, `main.py`, `templates.py`, `static/app.js`

**Interfaces:**
- `MjpegSplitter.feed(chunk: bytes) -> list[bytes]` — returns complete JPEGs (`FF D8` … `FF D9`), buffers partials, discards garbage before SOI.
- `pick_size(v4l2_formats_ext: str, preferred: str, fallback: str = "640x480") -> str` — parses `v4l2-ctl --list-formats-ext` output; returns `preferred` only if listed under the `'MJPG'` section.
- `CameraHub(command: list[str], idle_timeout: float = 10.0)`; `CameraHub.for_device(device, size, fps) -> CameraHub` (runs `v4l2-ctl` once, `pick_size`, builds `ffmpeg -hide_banner -loglevel error -f v4l2 -input_format mjpeg -video_size WxH -framerate FPS -i DEVICE -c:v copy -f mjpeg pipe:1`). Methods: `async frames() -> AsyncIterator[bytes]` (registers viewer, starts process if needed, yields each new latest frame, unregisters in `finally`), `async snapshot(timeout: float = 3.0) -> bytes | None`, `running: bool`, `async close()`. Uses `asyncio.create_subprocess_exec`; one reader task; `asyncio.Condition` for new-frame notification; idle stop task after last viewer leaves; process death → `running=False`, viewers' iterators end.
- `tests/fake_ffmpeg.py`: writes a small valid JPEG to stdout every 50 ms forever; with arg `--die-after N` exits after N frames; with `--fail` exits 1 immediately.
- Routes: `GET /camera/stream` → `StreamingResponse(media_type="multipart/x-mixed-replace; boundary=frame")`, each part `--frame\r\nContent-Type: image/jpeg\r\nContent-Length: N\r\n\r\n<jpeg>\r\n`; stops when `await request.is_disconnected()`. `GET /camera/snapshot` → `Response(image/jpeg)` or 503 `{"detail": "Camera unavailable"}`. Both 401 without session; both send `Cache-Control: private, no-store`. If `app.state.camera is None` → 503.
- UI: camera panel on control page under the status card: `<img>` with `src="/camera/stream"` set only while `document.visibilityState === "visible"` (cleared on hidden), poster from `/camera/snapshot`; on `img` error show "Camera unavailable" and retry every 10 s; tap → fullscreen (`requestFullscreen` with webkit fallback).

- [ ] **Step 1: Failing tests**

```python
def test_splitter_handles_split_and_garbage(): s = MjpegSplitter(); assert s.feed(b"xx" + J1[:5]) == [] and s.feed(J1[5:] + J2) == [J1, J2]
def test_pick_size_prefers_mjpg_size(): assert pick_size(C270_OUTPUT, "1280x720") == "1280x720"
def test_pick_size_falls_back_when_only_yuyv_has_it(): assert pick_size(YUYV_ONLY_720, "1280x720") == "640x480"
async def test_two_viewers_share_one_process(hub): ...  # both receive frames, hub spawned exactly once
async def test_hub_stops_after_last_viewer_disconnects(): hub = CameraHub(FAKE, idle_timeout=0.2); consume 2 frames then break; await asyncio.sleep(0.5); assert not hub.running
def test_snapshot_503_when_camera_fails(client):  # app built with CameraHub([python, fake_ffmpeg.py, "--fail"])
    assert client.get("/camera/snapshot").status_code == 503 and client.get("/status").status_code == 200
async def test_viewer_iterator_ends_when_process_dies(): ...  # --die-after 3 → async for ends, no hang (wrap in asyncio.wait_for 2s)
def test_camera_requires_login(client):
    for p in ("/camera/stream", "/camera/snapshot"):
        r = client.get(p); assert r.status_code == 401 and "no-store" in r.headers["cache-control"]
def test_snapshot_authed_returns_jpeg(...): assert r.headers["content-type"] == "image/jpeg" and r.content[:2] == b"\xff\xd8"
```
`C270_OUTPUT`: paste real output from `ssh garagepi v4l2-ctl --list-formats-ext -d /dev/video0` into `tests/data/c270_formats.txt` (Step 0).
- [ ] **Step 0: Capture fixture** `ssh garagepi 'v4l2-ctl --list-formats-ext -d /dev/video0' > tests/data/c270_formats.txt`
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** hub, routes, UI; wire `CameraHub.for_device(...)` in `main.py` (skip with `GARAGE_FAKE_DOOR=1` unless `CAMERA_FAKE=1`, which uses `tests/fake_ffmpeg.py`). **Step 4: Run full suite** → PASS.
- [ ] **Step 5: Commit** `feat: authenticated live MJPEG camera`

### Task 9: Docs, deploy, and rollout

**Files:** Modify `README.md` (passkeys, camera, `manage.py`, `.env` keys, LAN password fallback, deploy steps), `.envtemplate`

- [ ] **Step 1: Update docs; run full suite locally** → all PASS. Commit `docs: passkeys, camera, admin CLI`.
- [ ] **Step 2: Back up Pi:** `ssh garagepi 'cp -a ~/garage ~/garage.bak-20261213'`.
- [ ] **Step 3: Copy code** (excluding `.env`, `venv`, `.venv`, `garage.db*`, `.git`, `tests`, `docs`): `tar czf - --exclude=... . | ssh garagepi 'tar xzf - -C ~/garage'`. Append to Pi `.env`: `RP_ID=garage.example.com`, `RP_ORIGIN=https://garage.example.com`, `TRUSTED_PROXY_IPS=10.0.0.160` (only if keys absent). `ssh garagepi '~/garage/venv/bin/pip install -r ~/garage/requirements.txt'`.
- [ ] **Step 4: Restart and check:** `ssh garagepi 'sudo systemctl restart garage-door && sleep 3 && systemctl is-active garage-door && journalctl -u garage-door -n 30 --no-pager'` → `active`, no tracebacks; `garage.db` exists with 1 user (`python manage.py list`).
- [ ] **Step 5: Verify through the tunnel (unauthenticated):** `curl -sI https://garage.example.com/camera/snapshot` → 401, `cache-control: private, no-store`, no `cf-cache-status: HIT`; `curl -s -X POST https://garage.example.com/webauthn/login/begin` → JSON with `rpId` `garage.example.com`. LAN: `curl -sI http://10.0.0.110:3070/login` → 200.
- [ ] **Step 6: Verify stream through tunnel** (log in with curl into a cookie jar using Steven's password from Step 7 — so run Step 7 first if needed; this sends one expected "Password login" Discord alert): `curl -s --max-time 5 -b jar https://garage.example.com/camera/stream | grep -c -- --frame` → ≥ 10 frames in 5 s (proves Cloudflare isn't buffering). If 0–1, switch the UI to snapshot polling at 4 fps (spec fallback), redeploy, re-check. Then confirm ffmpeg exits ~10 s after: `ssh garagepi pgrep ffmpeg` → none.
- [ ] **Step 7: Create Steven's account:** Steven runs `! ssh -t garagepi 'cd ~/garage && venv/bin/python manage.py add-user steven --display-name Steven'` and types his password (or builder uses `--generate-password` and relays it).
- [ ] **Step 8: Hand off phone enrollment to Steven** (manual, both phones): sign in at https://garage.example.com with password → "Trust this phone?" → add passkey → sign out → "Sign in with passkey" works with Face ID/fingerprint; door and camera work; Discord shows correct names. Rollback if needed: `ssh garagepi 'rm -rf ~/garage && mv ~/garage.bak-20261213 ~/garage && sudo systemctl restart garage-door'`.
