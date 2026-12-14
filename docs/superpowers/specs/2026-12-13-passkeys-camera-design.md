# Garage Door: Passkey Login + Live Camera — Design

Date: 2026-12-13
Repo: `OlsenSM91/Pi-Garage-Door` (single-file FastAPI app, `main.py`)
Deployed at: Pi 5 `garagepi` (10.0.0.110, user `garage`, `~/garage`, systemd `garage-door.service`, port 3070), published as `https://garage.example.com` via a token-managed Cloudflare Tunnel running on a separate Windows host. Deployed `main.py` is identical to repo `main`.

## Intent

Two people (Steven and his wife) use their phones to open the garage. Today they get logged out constantly and type a shared username/password each time. They want:

1. **Passkey login.** Each phone becomes a trusted device via passkey. Opening the page should normally just work; when re-auth is needed it is one Face ID / fingerprint tap, never a typed password.
2. **Live webcam view** (Logitech C270 newly attached, `/dev/video0`), visible only to logged-in users.

Root cause of the constant logins today: `get_current_user` expires sessions after 30 minutes (`main.py:238`) even though the cookie lives 8 hours and the footer claims 8 hours.

## Goals

- Separate accounts for each person, both with full access (door + camera). No roles.
- Passkey (WebAuthn) registration and sign-in, discoverable credentials, so the login page needs no username.
- Long-lived trusted-device sessions with sliding renewal.
- Live camera view on the authenticated UI, protected by the same session.
- Discord alerts name the actual person (`User: steven`), plus alerts for security-relevant account changes.
- Keep existing protections: rate limiting, IP lockout, CSRF on `/trigger`, Discord alerting, door-left-open monitor.

## Non-goals

- Roles, permissions, guest or temporary access.
- Recording, motion detection, snapshots history, audio.
- Passkeys on LAN IP (`http://10.0.0.110:3070`). Passkeys require the HTTPS domain. (LAN-IP access itself **is** a goal; see below.)
- Native app, push notifications, Cloudflare Access.

## Anti-goals (failure even if it "works")

- Any path where an unauthenticated request can trigger the door or view the camera (including the stream URL being fetchable without a session).
- Users being prompted to sign in frequently.
- Getting locked out with no recovery. Recovery must always be possible over SSH on the Pi.
- Camera running (and consuming bandwidth/CPU) when nobody is watching; phone burning cellular data on a backgrounded tab.

## Constraints

- Pi 5, 4 GB, Debian 13, Python 3.13 venv; FastAPI 0.136 / Starlette 1.0 / uvicorn 0.46. Service user `garage` is in `video` and `gpio` groups.
- TLS terminates at Cloudflare; the app sees plain HTTP. Browser-facing origin is `https://garage.example.com`.
- WebAuthn RP ID = `garage.example.com`, expected origin = `https://garage.example.com`. Both come from `.env` (`RP_ID`, `RP_ORIGIN`), never derived from request headers.
- Camera: C270 supports native MJPG (640x480 confirmed; C270 typically up to 1280x960). `/usr/bin/ffmpeg` installed. Pi 5 has no hardware H.264 encoder, so MJPEG passthrough (`-c:v copy`) is the cheap path.
- Stream must survive the Cloudflare Tunnel.
- The app runs as a single process (`python main.py` → `uvicorn.run`, one worker), so in-memory state (shared camera process, lockout counters, rate limiter) is valid. Keep it single-worker.
- The Pi has no firewall (empty nftables ruleset); port 3070 is reachable from the whole LAN, not only from the tunnel host (Windows box, `10.0.0.160`). The build machine has SSH to the Pi and can test through the real tunnel.

## Approaches considered

**Login**
1. **WebAuthn built into the existing FastAPI app** (`webauthn` / py_webauthn library, SQLite storage, long-lived server-side sessions). **Chosen.** One service, keeps existing alerts/lockout, true passkeys.
2. Cloudflare Access in front of the app. No code, but not passkeys (Google/OTP login), still periodic login screens, app must trust Access headers. Rejected.
3. Authelia/Authentik on the Pi as forward-auth. Supports passkeys but is a second system plus reverse proxy for two users. Rejected as overkill.

**Camera**
- **A. MJPEG stream served by the app itself**, `ffmpeg` capturing on demand. **Chosen.** Same session protects it; no new service.
- B. Dedicated streamer (MediaMTX/ustreamer) proxied through the app. Smoother, but another service and WebRTC through Cloudflare is harder. Rejected.

## Design

### Data (SQLite, `garage.db` beside `main.py`, stdlib `sqlite3`)

- `users`: id, username (unique), display_name, password_hash (nullable), created_at.
- `credentials`: id, user_id, credential_id (unique, bytes), public_key (bytes), sign_count, transports, label (e.g. "Steven's iPhone"), created_at, last_used_at.
- `sessions`: id (random 32-byte token, stored hashed), user_id, created_at, last_seen_at, expires_at, user_agent, ip, auth_method (`passkey`/`password`).

### Accounts and bootstrap

- On first start with an empty DB, migrate the existing `.env` `USERNAME`/`PASSWORD` into a user with a hashed password (stdlib `hashlib.scrypt` with per-user salt, constant-time compare). After migration, `.env` `USERNAME`/`PASSWORD` are no longer required for startup.
- **Decided by Steven:** the migrated account (existing username and password, unchanged) becomes **his wife's** account, so she can set up her phone with the login she already knows. Display name defaults to the username (changeable via `manage.py`). A **new account `steven`** (display name "Steven") is created with its own new password during rollout. Steven stops using the old shared login.
- A CLI on the Pi (`python manage.py ...`, run over SSH) for: `add-user <username> [--display-name]` (prompts for password), `set-password`, `list` (users, passkeys, sessions), `remove-passkey <id>`, `revoke-sessions <username|--all>`. This is the recovery path.
- Password login remains as the fallback for a brand-new device; after a password login on a device with no passkey for that user, the app prompts "Trust this phone with a passkey?".

### Passkeys

- Registration (logged-in only): `POST /webauthn/register/begin` → options (resident key **required**, user verification **required**, exclude existing credentials for the user, attestation `none`); `POST /webauthn/register/finish` → verify and store. Challenge kept in the server-side session, single-use, ~5 min TTL.
- Sign-in: `POST /webauthn/login/begin` → options with empty `allowCredentials` (discoverable); `POST /webauthn/login/finish` → look up credential by ID, verify signature, check challenge, origin, RP ID, UV flag, update sign_count/last_used_at, create session.
- Login page also enables conditional mediation (passkey autofill) where supported, but the primary UI is a single large "Sign in with passkey" button; the password form is collapsed under "Use password instead".
- Passkey sign-in *failures* (`login/finish` rejected) count toward the existing IP lockout; `login/begin` is rate-limited generously and never counts as a failure (the login page may call it on every load for autofill).

### Client IP and proxy trust (builder's-check finding; my call)

- Today `get_real_client_ip` trusts `CF-Connecting-IP` / `X-Forwarded-For` from any caller, and slowapi keys on the socket address, which behind the tunnel is always `10.0.0.160` — so all users share one rate-limit bucket and one user's failures could lock out the other.
- Change: trust forwarding headers **only** when the socket peer is in `TRUSTED_PROXY_IPS` (`.env`, default `10.0.0.160`); otherwise use the socket address. Use this same resolved IP for slowapi's `key_func`, the lockout table, and alerts.
- No firewall changes on the Pi (out of scope; header trust fix removes the spoofing risk).
- Client side: small vanilla JS using `navigator.credentials.create/get` with base64url conversions; no frontend build step (keep the embedded-HTML style of the app).

### Sessions ("trusted device")

- Replace Starlette's cookie-stored `SessionMiddleware` session for auth with a server-side session: cookie holds only the random token; DB holds the rest. This enables revoking a lost phone.
- Cookie: `HttpOnly`, `Secure` (over HTTPS; see LAN access below), `SameSite=Lax` (Strict breaks opening from a Discord link or some home-screen launches), `Path=/`.
- Lifetime: **30-day sliding idle timeout** (renewed on use, at most once per hour to limit DB writes), **180-day absolute cap**, after which one passkey tap re-establishes it. Remove the 30-minute check.
- **Direct LAN access (decided by Steven):** `http://10.0.0.110:3070` must keep working with **password login** as the fallback (door, camera, everything). Because browsers drop `Secure` cookies on plain HTTP, the cookie's `Secure` flag is set per request: `Secure` when the request came through a trusted proxy (peer in `TRUSTED_PROXY_IPS` and `X-Forwarded-Proto: https` / Cloudflare headers present), not `Secure` for direct LAN HTTP. The login page hides the passkey button and autofill when `window.isSecureContext` is false or `location.hostname` ≠ `RP_ID`, showing the password form directly. Same lockout, rate limiting, and "password login used" alert apply. Passwords travel unencrypted on the LAN in this mode; accepted for a home network.
- CSRF token stored on the server-side session; `/trigger` and all state-changing POSTs (passkey add/remove, sign-out-others) require it.
- `/logout` revokes the current session.

### Settings page (`/settings`)

- List my passkeys (label, created, last used) with rename and remove. Every user keeps a password as a permanent fallback (per the chosen approach), so removing all passkeys cannot lock anyone out; no "last passkey" guard needed.
- "Add a passkey" button.
- List my active sessions/devices with "Sign out other devices".

### Camera

- One shared capture process: `ffmpeg -f v4l2 -input_format mjpeg -video_size <W>x<H> -framerate <FPS> -i /dev/video0 -c:v copy -f mjpeg pipe:1`, started when the first viewer connects and stopped ~10 s after the last viewer disconnects. A reader task splits stdout into JPEG frames (SOI/EOI markers) and keeps the latest frame; viewers receive the latest frame (slow viewers drop frames, never buffer).
- Defaults: 1280x720 if the camera offers it in MJPG, else 640x480; ~10 fps. Configurable via `.env` (`CAMERA_DEVICE`, `CAMERA_SIZE`, `CAMERA_FPS`).
- Endpoints (session required, 401 otherwise, `Cache-Control: no-store`):
  - `GET /camera/stream` → `multipart/x-mixed-replace` MJPEG.
  - `GET /camera/snapshot` → latest single frame, `image/jpeg` (fallback and poster). Deliberately **no `.jpg` extension**, and responses carry `Cache-Control: private, no-store`, because Cloudflare caches `.jpg` URLs by default and a cached frame could be served to unauthenticated visitors. Implementation verifies through the tunnel that an unauthenticated request gets 401 (`cf-cache-status` not `HIT`).
- UI: camera panel on the main control page below the door status card, so you see the door while pressing the button. Tap to go full-screen. Stream stops when the tab is hidden (`visibilitychange`) and resumes when visible.
- Failure handling: if the device is missing or ffmpeg dies, the panel shows "Camera unavailable" and the app retries on next viewer; the door controls are unaffected.
- Risk: if Cloudflare buffers the multipart response, fall back to client polling `/camera/snapshot` at ~3–5 fps. Verify through the real tunnel during implementation.

### Alerts

- Existing door/lockout/CSRF alerts now include the real username.
- New: passkey registered, passkey removed, password login used (so passkey bypass is visible), sessions revoked.

### Other changes in scope

- Footer text reflects the real trusted-device behavior.
- Replace deprecated `@app.on_event("startup")` with the lifespan handler (the file already imports `asynccontextmanager`).
- Add `webauthn` to `requirements.txt`; update `.envtemplate` (`RP_ID`, `RP_ORIGIN`, camera vars) and README.

### Deployment

- The Pi's `~/garage` is not a git checkout. Deploy by copying the updated files over SSH, preserving `.env` and `venv/`; install new requirements into the venv; restart `garage-door.service`. Keep a backup of the current `main.py` for rollback.
- Rollout: deploy (wife's account auto-migrates from `.env`), run `manage.py add-user steven --display-name Steven` (Steven types his new password interactively over SSH, or the builder generates one and hands it to him), then each person signs in once with their password and registers a passkey on their phone.
- `manage.py` also gets `rename-user` / `set-display-name` so names can be fixed later without touching the DB.

## Left to the builder

- Code organization (it may be reasonable to split `main.py` into a few modules, e.g. auth, camera, templates); keep it simple to deploy.
- Exact UI styling, matched to the existing dark slate/green look.
- Tests: pytest with GPIO and ffmpeg faked; WebAuthn verification logic tested with library-generated fixtures where practical; manual end-to-end passkey test on a real phone through the tunnel.
