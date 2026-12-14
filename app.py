"""FastAPI application factory."""
import asyncio
import hmac
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Callable

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

import db
from alerts import sanitize
from camera import BOUNDARY, multipart_stream
import passkeys
import templates
from accounts import User, authenticate_password, migrate_from_env
from config import Settings, resolve_path
from netutil import client_ip, is_https
from sessions import (
    COOKIE,
    Session,
    clear_cookie,
    create_session,
    list_sessions,
    lookup_session,
    revoke,
    revoke_others,
    set_cookie,
)

HERE = os.path.dirname(os.path.abspath(__file__))

# Open MJPEG streams never finish on their own; don't let them stall restarts.
UVICORN_OPTIONS = {"host": "0.0.0.0", "port": 3070, "proxy_headers": False, "timeout_graceful_shutdown": 3}

LOCKOUT_THRESHOLD = 5
LOCKOUT_DURATION = timedelta(minutes=15)
ALERT_THRESHOLD = timedelta(minutes=15)
REPEAT_ALERT_INTERVAL = timedelta(minutes=30)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Lockout:
    """Failed sign-in attempts per real client IP."""

    def __init__(self, clock: Callable[[], datetime]):
        self.clock = clock
        self.failures: dict[str, list[datetime]] = {}

    def _prune(self, ip: str) -> list[datetime]:
        cutoff = self.clock() - LOCKOUT_DURATION
        attempts = [t for t in self.failures.get(ip, []) if t > cutoff]
        if attempts:
            self.failures[ip] = attempts
        else:
            self.failures.pop(ip, None)
        return attempts

    def is_locked(self, ip: str) -> bool:
        return len(self._prune(ip)) >= LOCKOUT_THRESHOLD

    def record_failure(self, ip: str) -> int:
        attempts = self._prune(ip)
        attempts.append(self.clock())
        self.failures[ip] = attempts
        return len(attempts)

    def clear(self, ip: str) -> None:
        self.failures.pop(ip, None)


def current_session(request: Request) -> Session | None:
    state = request.app.state
    return lookup_session(state.conn, request.cookies.get(COOKIE), state.clock())


def issue_session(request: Request, response, user: User, method: str) -> Session:
    state = request.app.state
    settings: Settings = state.settings
    token, session = create_session(
        state.conn, user.id, method, client_ip(request, settings.trusted_proxy_ips),
        request.headers.get("user-agent", ""), state.clock(),
    )
    set_cookie(response, token, secure=is_https(request, settings.trusted_proxy_ips))
    return session


NO_STORE_HTML = {"Cache-Control": "private, no-store"}


def html(content: str, status_code: int = 200) -> HTMLResponse:
    """HTML pages embed CSRF tokens: never cache them."""
    return HTMLResponse(content, status_code=status_code, headers=NO_STORE_HTML)


HACKER_HANDLES = {"zerocool", "acidburn", "crashoverride"}  # Hackers (1995) easter egg


def check_csrf(session: Session, token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(session.csrf_token.encode(), token.encode())


async def monitor_door(app: FastAPI) -> None:
    """Alert on Discord when the door is left open too long."""
    door, alerter, camera = app.state.door, app.state.alerter, app.state.camera
    open_since: datetime | None = None
    last_alert: datetime | None = None
    while True:
        await asyncio.sleep(60)
        try:
            now = datetime.now()
            if door.is_open():
                # /status may have started the clock already (it sees the door more often)
                if app.state.open_since is None:
                    app.state.open_since = now
                    continue
                open_since = app.state.open_since
                minutes = int((now - open_since).total_seconds() / 60)
                if last_alert is None and now - open_since >= ALERT_THRESHOLD:
                    await alerter.send_with_photo(
                        f"⚠️ **Garage Door Left Open**\nDuration: `{minutes} minutes`\n"
                        f"Opened at: `{open_since.strftime('%H:%M:%S')}`\nPlease check if this is intentional!",
                        camera,
                    )
                    last_alert = now
                elif last_alert is not None and now - last_alert >= REPEAT_ALERT_INTERVAL:
                    await alerter.send_with_photo(
                        f"🚨 **Garage Door STILL Open**\nDuration: `{minutes} minutes`\n"
                        f"Opened at: `{open_since.strftime('%H:%M:%S')}`\n"
                        f"⚠️ Door has been open for over {minutes} minutes!",
                        camera,
                    )
                    last_alert = now
            else:
                if last_alert is not None and open_since is not None:
                    minutes = int((now - open_since).total_seconds() / 60)
                    await alerter.send_with_photo(
                        f"✅ **Garage Door Closed**\nWas open for: `{minutes} minutes`\n"
                        f"Closed at: `{now.strftime('%H:%M:%S')}`",
                        camera,
                    )
                open_since = app.state.open_since = None
                last_alert = None
        except Exception as e:  # keep monitoring no matter what
            print(f"Error in door monitoring: {e}")


def create_app(settings: Settings, door, camera, alerter, clock: Callable[[], datetime] = utcnow) -> FastAPI:
    conn = db.connect(resolve_path(settings.db_path, HERE))
    migrate_from_env(conn, settings.bootstrap_username, settings.bootstrap_password)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(monitor_door(app))
        print("Door monitoring background task started")
        try:
            yield
        finally:
            task.cancel()
            await alerter.aclose()  # before the camera goes away: pending alerts go out text-only
            if camera is not None:
                await camera.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    trusted = settings.trusted_proxy_ips
    limiter = Limiter(key_func=lambda request: client_ip(request, trusted))
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.state.settings = settings
    app.state.conn = conn
    app.state.door = door
    app.state.camera = camera
    app.state.open_since = None  # set by monitor_door when it first sees the door open
    app.state.alerter = alerter
    app.state.clock = clock
    app.state.lockout = lockout = Lockout(clock)
    app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")

    def ip_of(request: Request) -> str:
        return client_ip(request, trusted)

    def require_session(request: Request) -> Session:
        session = current_session(request)
        if session is None:
            raise HTTPException(status_code=401, detail="Unauthorized")
        return session

    app.state.require_session = require_session

    # ---------- pages ----------
    @app.get("/login", response_class=HTMLResponse)
    async def login_page(request: Request):
        if current_session(request):
            return RedirectResponse("/", status_code=303)
        return html(templates.login_page(settings.rp_id))

    @app.post("/login")
    @limiter.limit("5/minute")
    async def login(request: Request, username: str = Form(...), password: str = Form(...)):
        ip = ip_of(request)
        if lockout.is_locked(ip):
            alerter.fire(
                f"⛔ **IP Locked Out**\nIP: `{ip}`\nReason: Too many failed sign-in attempts\n"
                f"Lockout expires in 15 minutes"
            )
            return html(
                templates.login_page(settings.rp_id, "Too many failed attempts. Try again in 15 minutes.", username),
                status_code=429,
            )
        user = await asyncio.to_thread(authenticate_password, conn, username, password)
        if user is None:
            count = lockout.record_failure(ip)
            if count >= LOCKOUT_THRESHOLD - 1:
                alerter.fire(
                    f"⚠️ **Multiple Failed Login Attempts**\nIP: `{ip}`\nUsername tried: `{sanitize(username)}`\n"
                    f"Attempts: {count}/{LOCKOUT_THRESHOLD}\nNext failure = lockout"
                )
            remaining = max(LOCKOUT_THRESHOLD - count, 0)
            handle = username.strip().lower()
            lead = f"Nice try, {handle}." if handle in HACKER_HANDLES else "Invalid username or password."
            return html(
                templates.login_page(
                    settings.rp_id,
                    f"{lead} {remaining} attempts remaining before 15-minute lockout.",
                    username,
                ),
                status_code=401,
            )
        lockout.clear(ip)
        response = RedirectResponse(url=post_login_redirect(request, user), status_code=303)
        issue_session(request, response, user, "password")
        alerter.fire(f"🔑 **Password login**\nUser: `{user.display_name}`\nIP: `{ip}`")
        return response

    def post_login_redirect(request: Request, user: User) -> str:
        if is_https(request, trusted) and not passkeys.credential_ids(conn, user.id):
            return "/?enroll=1"
        return "/"

    # ---------- passkeys ----------
    challenges = passkeys.ChallengeStore(clock)
    app.state.challenges = challenges

    def require_https(request: Request) -> None:
        if not is_https(request, trusted):
            raise HTTPException(status_code=400, detail=f"Passkeys need {settings.rp_origin}")

    def require_csrf_header(request: Request, session: Session) -> None:
        if not check_csrf(session, request.headers.get("x-csrf-token")):
            alerter.fire(
                f"🚫 **CSRF Attack Detected**\nIP: `{ip_of(request)}`\nUser: `{session.user.display_name}`"
            )
            raise HTTPException(status_code=403, detail="Invalid security token")

    def options_response(request: Request, options_json: str, challenge: bytes, user_id: int | None) -> Response:
        response = Response(content=options_json, media_type="application/json",
                            headers={"Cache-Control": "no-store"})
        response.set_cookie(
            passkeys.CHALLENGE_COOKIE, challenges.put(challenge, user_id), max_age=300, path="/webauthn",
            httponly=True, secure=True, samesite="strict",
        )
        return response

    async def json_body(request: Request) -> dict:
        try:
            data = await request.json()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid request body")
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="Invalid request body")
        return data

    @app.post("/webauthn/register/begin")
    async def register_begin(request: Request):
        require_https(request)
        session = require_session(request)
        require_csrf_header(request, session)
        options_json, challenge = passkeys.registration_options(
            settings, session.user, passkeys.credential_ids(conn, session.user.id)
        )
        return options_response(request, options_json, challenge, session.user.id)

    @app.post("/webauthn/register/finish")
    async def register_finish(request: Request):
        require_https(request)
        session = require_session(request)
        require_csrf_header(request, session)
        data = await json_body(request)
        pending = challenges.pop(request.cookies.get(passkeys.CHALLENGE_COOKIE))
        if pending is None or pending[1] != session.user.id:
            raise HTTPException(status_code=400, detail="Registration expired. Please try again.")
        credential = data.get("credential")
        if not isinstance(credential, dict):
            raise HTTPException(status_code=400, detail="Invalid request body")
        try:
            verified = passkeys.verify_registration(settings, credential, pending[0])
        except passkeys.PasskeyError as e:
            raise HTTPException(status_code=400, detail=str(e))
        label = str(data.get("label") or "").strip() or passkeys.guess_device_label(
            request.headers.get("user-agent", "")
        )
        transports = (credential.get("response") or {}).get("transports") or []
        passkeys.add_credential(conn, session.user.id, verified, transports, label)
        alerter.fire(
            f"🔐 **Passkey added**\nUser: `{session.user.display_name}`\nDevice: `{label[:passkeys.LABEL_MAX]}`\n"
            f"IP: `{ip_of(request)}`"
        )
        response = JSONResponse({"ok": True})
        response.delete_cookie(passkeys.CHALLENGE_COOKIE, path="/webauthn")
        return response

    @app.post("/webauthn/login/begin")
    @limiter.limit("30/minute")
    async def login_begin(request: Request):
        require_https(request)
        options_json, challenge = passkeys.authentication_options(settings)
        return options_response(request, options_json, challenge, None)

    @app.post("/webauthn/login/finish")
    @limiter.limit("10/minute")
    async def login_finish(request: Request):
        require_https(request)
        ip = ip_of(request)
        if lockout.is_locked(ip):
            raise HTTPException(status_code=429, detail="Too many failed attempts. Try again in 15 minutes.")
        data = await json_body(request)
        pending = challenges.pop(request.cookies.get(passkeys.CHALLENGE_COOKIE))
        try:
            if pending is None:
                raise passkeys.PasskeyError("Sign-in expired. Please try again.")
            user = passkeys.verify_authentication(settings, conn, data, pending[0])
        except passkeys.PasskeyError as e:
            count = lockout.record_failure(ip)
            if count >= LOCKOUT_THRESHOLD - 1:
                alerter.fire(
                    f"⚠️ **Multiple Failed Passkey Sign-ins**\nIP: `{ip}`\n"
                    f"Attempts: {count}/{LOCKOUT_THRESHOLD}\nNext failure = lockout"
                )
            raise HTTPException(status_code=401, detail=str(e))
        lockout.clear(ip)
        response = JSONResponse({"ok": True, "redirect": "/"})
        response.delete_cookie(passkeys.CHALLENGE_COOKIE, path="/webauthn")
        issue_session(request, response, user, "passkey")
        return response

    @app.get("/logout")
    async def logout_get():
        # Signing out changes state, so it is POST-only (with CSRF). Old links land on the app.
        return RedirectResponse(url="/", status_code=303)

    @app.post("/logout")
    async def logout(request: Request, csrf_token: str = Form("")):
        session = current_session(request)
        if session is not None:
            if not check_csrf(session, csrf_token):
                raise HTTPException(status_code=403, detail="Invalid security token")
            revoke(conn, session.id)
        response = RedirectResponse(url="/login", status_code=303)
        clear_cookie(response)
        return response

    @app.get("/healthz")
    async def healthz():
        return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})

    @app.get("/", response_class=HTMLResponse)
    async def control(request: Request):
        session = current_session(request)
        if session is None:
            return RedirectResponse(url="/login", status_code=303)
        show_enroll = (
            request.query_params.get("enroll") == "1"
            and is_https(request, trusted)
            and not passkeys.credential_ids(conn, session.user.id)
        )
        return html(templates.control_page(
            session.csrf_token, session.user.display_name, show_enroll, settings.rp_id
        ))

    # ---------- settings ----------
    def form_session(request: Request, csrf_token: str) -> Session:
        session = require_session(request)
        if not check_csrf(session, csrf_token):
            alerter.fire(
                f"🚫 **CSRF Attack Detected**\nIP: `{ip_of(request)}`\nUser: `{session.user.display_name}`"
            )
            raise HTTPException(status_code=403, detail="Invalid security token")
        return session

    @app.get("/settings", response_class=HTMLResponse)
    async def settings_page(request: Request):
        session = current_session(request)
        if session is None:
            return RedirectResponse(url="/login", status_code=303)
        return html(templates.settings_page(
            session.csrf_token,
            session.user.display_name,
            passkeys.list_credentials(conn, session.user.id),
            list_sessions(conn, session.user.id),
            session.id,
            is_https(request, trusted),
            settings.rp_origin,
            passkeys.guess_device_label,
            settings.rp_id,
        ))

    @app.post("/settings/passkeys/{cred_id}/rename")
    async def rename_passkey(request: Request, cred_id: int, csrf_token: str = Form(""), label: str = Form("")):
        session = form_session(request, csrf_token)
        if not passkeys.rename_credential(conn, session.user.id, cred_id, label):
            raise HTTPException(status_code=404, detail="Passkey not found")
        return RedirectResponse(url="/settings", status_code=303)

    @app.post("/settings/passkeys/{cred_id}/delete")
    async def delete_passkey(request: Request, cred_id: int, csrf_token: str = Form("")):
        session = form_session(request, csrf_token)
        cred = passkeys.get_credential(conn, cred_id)
        if cred is None or not passkeys.delete_credential(conn, session.user.id, cred_id):
            raise HTTPException(status_code=404, detail="Passkey not found")
        alerter.fire(
            f"🗑️ **Passkey removed**\nUser: `{session.user.display_name}`\nDevice: `{cred['label']}`\n"
            f"IP: `{ip_of(request)}`"
        )
        return RedirectResponse(url="/settings", status_code=303)

    @app.post("/settings/sessions/revoke-others")
    async def revoke_other_sessions(request: Request, csrf_token: str = Form("")):
        session = form_session(request, csrf_token)
        count = revoke_others(conn, session.user.id, session.id)
        alerter.fire(
            f"🚪 **Signed out other devices ({count})**\nUser: `{session.user.display_name}`\nIP: `{ip_of(request)}`"
        )
        return RedirectResponse(url="/settings", status_code=303)

    # ---------- camera ----------
    NO_STORE = {"Cache-Control": "private, no-store"}

    def camera_session(request: Request) -> Session:
        session = current_session(request)
        if session is None:
            raise HTTPException(status_code=401, detail="Unauthorized", headers=NO_STORE)
        return session

    def camera_unavailable() -> JSONResponse:
        return JSONResponse({"detail": "Camera unavailable"}, status_code=503, headers=NO_STORE)

    @app.get("/camera/stream")
    async def camera_stream(request: Request):
        camera_session(request)
        if camera is None:
            return camera_unavailable()
        return StreamingResponse(
            multipart_stream(camera, request.is_disconnected, lambda: current_session(request) is not None),
            media_type=f"multipart/x-mixed-replace; boundary={BOUNDARY}",
            headers={**NO_STORE, "X-Accel-Buffering": "no"},
        )

    @app.get("/camera/snapshot")
    async def camera_snapshot(request: Request):
        camera_session(request)
        if camera is None:
            return camera_unavailable()
        frame = await camera.snapshot()
        if frame is None:
            return camera_unavailable()
        return Response(content=frame, media_type="image/jpeg", headers=NO_STORE)

    # ---------- door ----------
    @app.post("/trigger")
    @limiter.limit("10/minute")
    async def trigger(request: Request, csrf_token: str = Form("")):
        session = require_session(request)
        ip = ip_of(request)
        if not check_csrf(session, csrf_token):
            alerter.fire(f"🚫 **CSRF Attack Detected**\nIP: `{ip}`\nUser: `{session.user.display_name}`")
            raise HTTPException(status_code=403, detail="Invalid security token")
        try:
            was_open = door.is_open()
            await door.pulse(0.5)
        except Exception as e:
            alerter.fire(
                f"❌ **Relay Trigger Failed**\nIP: `{ip}`\nUser: `{session.user.display_name}`\nError: {e}",
                camera=camera,
            )
            raise HTTPException(status_code=500, detail="Failed to trigger relay")
        alerter.fire(
            f"🚗 **Garage Door Activated**\nIP: `{ip}`\nUser: `{session.user.display_name}`\n"
            f"Door was: `{'OPEN' if was_open else 'CLOSED'}`\n"
            f"Pressed at: `{datetime.now().strftime('%H:%M:%S')}`",
            camera=camera,
            delay=settings.alert_photo_delay,
        )
        return {"status": "success", "message": "Garage door triggered"}

    @app.get("/status")
    async def status(request: Request):
        require_session(request)
        is_open = door.is_open()
        now = datetime.now()
        if is_open and app.state.open_since is None:
            app.state.open_since = now  # start the clock as soon as anyone sees it open
        elif not is_open:  # monitor_door keeps its own copy for the "closed" alert
            app.state.open_since = None
        since = app.state.open_since
        open_minutes = int((now - since).total_seconds() // 60) if is_open and since else None
        return JSONResponse(
            {
                "is_open": is_open,
                "open_minutes": open_minutes,
                "status": "open" if is_open else "closed",
                "camera_running": bool(camera is not None and camera.running),
            },
            headers={"Cache-Control": "no-store"},
        )

    return app
