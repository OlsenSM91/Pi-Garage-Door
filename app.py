"""FastAPI application factory."""
import asyncio
import hmac
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Callable

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

import db
import templates
from accounts import User, authenticate_password, migrate_from_env
from config import Settings
from netutil import client_ip, is_https
from sessions import COOKIE, Session, clear_cookie, create_session, lookup_session, revoke, set_cookie

HERE = os.path.dirname(os.path.abspath(__file__))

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


def check_csrf(session: Session, token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(session.csrf_token, token)


async def monitor_door(app: FastAPI) -> None:
    """Alert on Discord when the door is left open too long."""
    door, alerter = app.state.door, app.state.alerter
    open_since: datetime | None = None
    last_alert: datetime | None = None
    while True:
        await asyncio.sleep(60)
        try:
            now = datetime.now()
            if door.is_open():
                if open_since is None:
                    open_since = now
                    continue
                minutes = int((now - open_since).total_seconds() / 60)
                if last_alert is None and now - open_since >= ALERT_THRESHOLD:
                    await alerter.send(
                        f"⚠️ **Garage Door Left Open**\nDuration: `{minutes} minutes`\n"
                        f"Opened at: `{open_since.strftime('%H:%M:%S')}`\nPlease check if this is intentional!"
                    )
                    last_alert = now
                elif last_alert is not None and now - last_alert >= REPEAT_ALERT_INTERVAL:
                    await alerter.send(
                        f"🚨 **Garage Door STILL Open**\nDuration: `{minutes} minutes`\n"
                        f"Opened at: `{open_since.strftime('%H:%M:%S')}`\n"
                        f"⚠️ Door has been open for over {minutes} minutes!"
                    )
                    last_alert = now
            elif open_since is not None:
                if last_alert is not None:
                    minutes = int((now - open_since).total_seconds() / 60)
                    await alerter.send(
                        f"✅ **Garage Door Closed**\nWas open for: `{minutes} minutes`\n"
                        f"Closed at: `{now.strftime('%H:%M:%S')}`"
                    )
                open_since = None
                last_alert = None
        except Exception as e:  # keep monitoring no matter what
            print(f"Error in door monitoring: {e}")


def create_app(settings: Settings, door, camera, alerter, clock: Callable[[], datetime] = utcnow) -> FastAPI:
    conn = db.connect(settings.db_path)
    migrate_from_env(conn, settings.bootstrap_username, settings.bootstrap_password)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(monitor_door(app))
        print("Door monitoring background task started")
        try:
            yield
        finally:
            task.cancel()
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
        return HTMLResponse(templates.login_page(settings.rp_id))

    @app.post("/login")
    @limiter.limit("5/minute")
    async def login(request: Request, username: str = Form(...), password: str = Form(...)):
        ip = ip_of(request)
        if lockout.is_locked(ip):
            alerter.fire(
                f"⛔ **IP Locked Out**\nIP: `{ip}`\nReason: Too many failed sign-in attempts\n"
                f"Lockout expires in 15 minutes"
            )
            return HTMLResponse(
                templates.login_page(settings.rp_id, "Too many failed attempts. Try again in 15 minutes.", username),
                status_code=429,
            )
        user = await asyncio.to_thread(authenticate_password, conn, username, password)
        if user is None:
            count = lockout.record_failure(ip)
            if count >= LOCKOUT_THRESHOLD - 1:
                alerter.fire(
                    f"⚠️ **Multiple Failed Login Attempts**\nIP: `{ip}`\nUsername tried: `{username}`\n"
                    f"Attempts: {count}/{LOCKOUT_THRESHOLD}\nNext failure = lockout"
                )
            remaining = max(LOCKOUT_THRESHOLD - count, 0)
            return HTMLResponse(
                templates.login_page(
                    settings.rp_id,
                    f"Invalid username or password. {remaining} attempts remaining before 15-minute lockout.",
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
        return "/"

    app.state.post_login_redirect = post_login_redirect

    @app.get("/logout")
    async def logout(request: Request):
        session = current_session(request)
        if session:
            revoke(conn, session.id)
        response = RedirectResponse(url="/login", status_code=303)
        clear_cookie(response)
        return response

    @app.get("/", response_class=HTMLResponse)
    async def control(request: Request):
        session = current_session(request)
        if session is None:
            return RedirectResponse(url="/login", status_code=303)
        return HTMLResponse(templates.control_page(session.csrf_token, session.user.display_name))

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
                f"❌ **Relay Trigger Failed**\nIP: `{ip}`\nUser: `{session.user.display_name}`\nError: {e}"
            )
            raise HTTPException(status_code=500, detail="Failed to trigger relay")
        alerter.fire(
            f"🚗 **Garage Door Activated**\nIP: `{ip}`\nUser: `{session.user.display_name}`\n"
            f"Door was: `{'OPEN' if was_open else 'CLOSED'}`"
        )
        return {"status": "success", "message": "Garage door triggered"}

    @app.get("/status")
    async def status(request: Request):
        require_session(request)
        is_open = door.is_open()
        return JSONResponse(
            {"is_open": is_open, "status": "open" if is_open else "closed"},
            headers={"Cache-Control": "no-store"},
        )

    return app
