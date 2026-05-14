from fastapi import FastAPI, Depends, HTTPException, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from starlette.middleware.sessions import SessionMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from contextlib import asynccontextmanager
import RPi.GPIO as GPIO
import os
from dotenv import load_dotenv
from datetime import datetime, timedelta
import httpx
import asyncio
from typing import Dict
import secrets

# Load environment variables
load_dotenv()

# Environment configuration
SECRET_KEY = os.getenv("SECRET_KEY")
USERNAME = os.getenv("USERNAME")
PASSWORD = os.getenv("PASSWORD")
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")

if not all([SECRET_KEY, USERNAME, PASSWORD]):
    raise ValueError("Missing required environment variables: SECRET_KEY, USERNAME, PASSWORD")

# Set up FastAPI app temporarily (will add lifespan later)
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

# Rate limiter for brute-force protection
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Session middleware with secure settings
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    max_age=28800,  # 8 hour session timeout
    same_site="strict",
    https_only=False  # Set to True when using HTTPS
)

# Track failed login attempts per IP
failed_attempts: Dict[str, list] = {}
LOCKOUT_THRESHOLD = 5
LOCKOUT_DURATION = timedelta(minutes=15)

# Door monitoring state
door_open_since: datetime | None = None
last_alert_sent: datetime | None = None
ALERT_THRESHOLD = timedelta(minutes=15)  # Alert after 15 minutes open
REPEAT_ALERT_INTERVAL = timedelta(minutes=30)  # Repeat alert every 30 minutes

# Set up GPIO
GPIO.setmode(GPIO.BCM)
GPIO.setwarnings(False)  # Disable GPIO warnings
RELAY_PIN = 17  # Relay control pin
SENSOR_PIN = 27  # Door open/close sensor pin (change if needed)
GPIO.setup(RELAY_PIN, GPIO.OUT)
GPIO.output(RELAY_PIN, GPIO.LOW)
GPIO.setup(SENSOR_PIN, GPIO.IN, pull_up_down=GPIO.PUD_UP)  # Input with pull-up resistor

def get_real_client_ip(request: Request) -> str:
    """Extract real client IP from CloudFlare headers or fallback to direct connection (IPv4 preferred)"""
    import ipaddress
    import re

    def is_ipv6(ip_str: str) -> bool:
        """Check if IP string is IPv6"""
        try:
            addr = ipaddress.ip_address(ip_str)
            return addr.version == 6
        except:
            return False

    def simplify_ipv6(ip_str: str) -> str:
        """Convert IPv6 to short form for cleaner display"""
        try:
            addr = ipaddress.ip_address(ip_str)
            if addr.version == 6:
                # Check if it's IPv4-mapped IPv6 (::ffff:192.168.1.1)
                if ip_str.startswith("::ffff:"):
                    return ip_str.replace("::ffff:", "")
                # Return compressed IPv6 format
                return addr.compressed
            return ip_str
        except:
            return ip_str

    def extract_best_ip(ip_list: str) -> str:
        """Extract best IP from comma-separated list (prefer IPv4, simplify IPv6)"""
        if not ip_list:
            return "unknown"

        ips = [ip.strip() for ip in ip_list.split(",")]

        # First pass: look for IPv4
        for ip in ips:
            if ip and not is_ipv6(ip):
                return ip

        # Second pass: if only IPv6, return first one simplified
        for ip in ips:
            if ip:
                return simplify_ipv6(ip)

        return "unknown"

    # CloudFlare IPv6 header (real IPv6 if present - CloudFlare Pseudo IPv4 feature)
    # Check this FIRST because CF-Connecting-IP might contain fake pseudo IPv4
    cf_ipv6 = request.headers.get("CF-Connecting-IPv6")
    cf_pseudo_ipv4 = request.headers.get("CF-Pseudo-IPv4")

    if cf_ipv6:
        result = simplify_ipv6(cf_ipv6)
        if cf_pseudo_ipv4:
            print(f"[IP Detection] CF-Connecting-IPv6: {cf_ipv6} -> {result} (Pseudo IPv4: {cf_pseudo_ipv4})")
        else:
            print(f"[IP Detection] CF-Connecting-IPv6: {cf_ipv6} -> {result}")
        return result

    # CloudFlare passes real IP in CF-Connecting-IP header
    # Note: This might be pseudo IPv4 (Class E: 240.0.0.0/4) if user is on IPv6
    cf_ip = request.headers.get("CF-Connecting-IP")
    if cf_ip:
        result = extract_best_ip(cf_ip)
        # Check if it's a pseudo IPv4 (Class E starts with 240-255)
        if result.startswith(("240.", "241.", "242.", "243.", "244.", "245.", "246.", "247.",
                              "248.", "249.", "250.", "251.", "252.", "253.", "254.", "255.")):
            print(f"[IP Detection] CF-Connecting-IP: {cf_ip} (Pseudo IPv4 - real IPv6 not provided)")
        else:
            print(f"[IP Detection] CF-Connecting-IP: {cf_ip} -> {result}")
        return result

    # X-Forwarded-For as fallback for other proxies
    x_forwarded = request.headers.get("X-Forwarded-For")
    if x_forwarded:
        result = extract_best_ip(x_forwarded)
        print(f"[IP Detection] X-Forwarded-For: {x_forwarded} -> {result}")
        return result

    # X-Real-IP as another fallback
    x_real_ip = request.headers.get("X-Real-IP")
    if x_real_ip:
        result = extract_best_ip(x_real_ip)
        print(f"[IP Detection] X-Real-IP: {x_real_ip} -> {result}")
        return result

    # Direct connection IP (no proxy)
    if request.client:
        client_ip = request.client.host
        result = simplify_ipv6(client_ip)
        print(f"[IP Detection] Direct connection: {client_ip} -> {result}")
        return result

    print("[IP Detection] No IP found, returning unknown")
    return "unknown"

def get_door_status() -> dict:
    """Read the door sensor and return status"""
    # Assumes sensor is LOW when door is closed, HIGH when open
    # Adjust logic if your sensor works differently
    sensor_state = GPIO.input(SENSOR_PIN)
    is_open = sensor_state == GPIO.HIGH
    return {
        "is_open": is_open,
        "status": "open" if is_open else "closed",
        "sensor_value": sensor_state
    }

# Discord notification helper
async def send_discord_alert(message: str):
    """Send security alerts to Discord webhook"""
    if not DISCORD_WEBHOOK_URL:
        return

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                DISCORD_WEBHOOK_URL,
                json={
                    "content": f"🚨 **Garage Door Security Alert**\n{message}\n*Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}*"
                }
            )
    except Exception as e:
        print(f"Failed to send Discord alert: {e}")

# Check if IP is locked out
def is_ip_locked_out(ip: str) -> bool:
    """Check if an IP address is currently locked out"""
    if ip not in failed_attempts:
        return False

    # Clean up old attempts
    cutoff_time = datetime.now() - LOCKOUT_DURATION
    failed_attempts[ip] = [attempt for attempt in failed_attempts[ip] if attempt > cutoff_time]

    return len(failed_attempts[ip]) >= LOCKOUT_THRESHOLD

# Record failed login attempt
def record_failed_attempt(ip: str):
    """Record a failed login attempt for an IP"""
    if ip not in failed_attempts:
        failed_attempts[ip] = []
    failed_attempts[ip].append(datetime.now())

# Dependency for authentication
def get_current_user(request: Request):
    from fastapi.responses import RedirectResponse

    if not request.session.get("user"):
        # Redirect to login instead of showing error
        return None

    # Check session expiry
    session_created = request.session.get("created_at")
    if session_created:
        created = datetime.fromisoformat(session_created)
        if datetime.now() - created > timedelta(minutes=30):
            request.session.clear()
            return None

    return request.session.get("user")

# Login page
@app.get("/login", response_class=HTMLResponse)
async def login_page():
    return HTMLResponse(get_login_page_html())

# Login route with rate limiting and brute-force protection
@app.post("/login")
@limiter.limit("5/minute")  # Max 5 login attempts per minute per IP
async def login(request: Request, username: str = Form(...), password: str = Form(...)):
    client_ip = get_real_client_ip(request)

    # Check if IP is locked out
    if is_ip_locked_out(client_ip):
        # Send Discord alert for lockout (CRITICAL)
        asyncio.create_task(send_discord_alert(
            f"⛔ **IP Locked Out**\nIP: `{client_ip}`\nReason: Too many failed login attempts\nLockout expires in 15 minutes"
        ))
        raise HTTPException(status_code=429, detail="Too many failed attempts. Try again in 15 minutes.")

    # Validate credentials
    if username == USERNAME and password == PASSWORD:
        # Successful login - clear failed attempts
        if client_ip in failed_attempts:
            del failed_attempts[client_ip]

        # Create session with CSRF token
        request.session["user"] = username
        request.session["created_at"] = datetime.now().isoformat()
        request.session["csrf_token"] = secrets.token_urlsafe(32)

        # NO ALERT for successful login (reduces noise)

        return RedirectResponse(url="/", status_code=303)
    else:
        # Failed login
        record_failed_attempt(client_ip)
        remaining_attempts = LOCKOUT_THRESHOLD - len(failed_attempts.get(client_ip, []))

        # Alert on Discord ONLY after 4 failed attempts (about to be locked out)
        if len(failed_attempts.get(client_ip, [])) >= 4:
            asyncio.create_task(send_discord_alert(
                f"⚠️ **Multiple Failed Login Attempts**\nIP: `{client_ip}`\nUsername tried: `{username}`\nAttempts: {len(failed_attempts[client_ip])}/{LOCKOUT_THRESHOLD}\nNext failure = lockout"
            ))

        raise HTTPException(
            status_code=401,
            detail=f"Invalid credentials. {remaining_attempts} attempts remaining before 15-minute lockout."
        )

# Logout route
@app.get("/logout")
async def logout(request: Request):
    # NO ALERT for logout (reduces noise)
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)

# Main control page
@app.get("/", response_class=HTMLResponse)
async def get_control_page(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    csrf_token = request.session.get("csrf_token", "")
    return HTMLResponse(get_control_page_html(csrf_token))

# Trigger relay route with CSRF protection and rate limiting
@app.post("/trigger")
@limiter.limit("10/minute")  # Prevent spam - max 10 triggers per minute
async def trigger_relay(request: Request, csrf_token: str = Form(...)):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=303)
    client_ip = get_real_client_ip(request)

    # CSRF validation
    session_token = request.session.get("csrf_token")
    if not session_token or csrf_token != session_token:
        # CSRF attack alert (CRITICAL)
        asyncio.create_task(send_discord_alert(
            f"🚫 **CSRF Attack Detected**\nIP: `{client_ip}`\nUser: `{user}`"
        ))
        raise HTTPException(status_code=403, detail="Invalid security token")

    # Trigger relay
    try:
        door_before = get_door_status()
        GPIO.output(RELAY_PIN, GPIO.HIGH)
        await asyncio.sleep(0.5)  # 500ms pulse for garage door opener
        GPIO.output(RELAY_PIN, GPIO.LOW)

        # Send Discord alert with door state
        asyncio.create_task(send_discord_alert(
            f"🚗 **Garage Door Activated**\nIP: `{client_ip}`\nUser: `{user}`\nDoor was: `{door_before['status'].upper()}`"
        ))

        return {"status": "success", "message": "Garage door triggered"}
    except Exception as e:
        # Relay failure alert (CRITICAL)
        asyncio.create_task(send_discord_alert(
            f"❌ **Relay Trigger Failed**\nIP: `{client_ip}`\nUser: `{user}`\nError: {str(e)}"
        ))
        raise HTTPException(status_code=500, detail="Failed to trigger relay")

# Door status endpoint
@app.get("/status")
async def door_status(request: Request):
    """Get current door status - requires authentication"""
    user = get_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    status = get_door_status()
    return status

# Background task to monitor door status
async def monitor_door_status():
    """Background task that monitors if door is left open for too long"""
    global door_open_since, last_alert_sent

    while True:
        try:
            await asyncio.sleep(60)  # Check every minute

            status = get_door_status()
            current_time = datetime.now()

            if status["is_open"]:
                # Door is open
                if door_open_since is None:
                    # Door just opened, start tracking
                    door_open_since = current_time
                    print(f"Door monitoring started at {current_time}")
                else:
                    # Door has been open for some time
                    open_duration = current_time - door_open_since

                    # Check if we need to send initial alert (15 minutes)
                    if open_duration >= ALERT_THRESHOLD and last_alert_sent is None:
                        minutes_open = int(open_duration.total_seconds() / 60)
                        await send_discord_alert(
                            f"⚠️ **Garage Door Left Open**\n"
                            f"Duration: `{minutes_open} minutes`\n"
                            f"Opened at: `{door_open_since.strftime('%H:%M:%S')}`\n"
                            f"Please check if this is intentional!"
                        )
                        last_alert_sent = current_time
                        print(f"Sent initial alert: door open for {minutes_open} minutes")

                    # Check if we need to send repeat alert (every 30 minutes after first)
                    elif last_alert_sent is not None:
                        time_since_last_alert = current_time - last_alert_sent
                        if time_since_last_alert >= REPEAT_ALERT_INTERVAL:
                            minutes_open = int(open_duration.total_seconds() / 60)
                            await send_discord_alert(
                                f"🚨 **Garage Door STILL Open**\n"
                                f"Duration: `{minutes_open} minutes`\n"
                                f"Opened at: `{door_open_since.strftime('%H:%M:%S')}`\n"
                                f"⚠️ Door has been open for over {minutes_open} minutes!"
                            )
                            last_alert_sent = current_time
                            print(f"Sent repeat alert: door open for {minutes_open} minutes")
            else:
                # Door is closed
                if door_open_since is not None:
                    # Door was open but now closed
                    open_duration = current_time - door_open_since
                    minutes_open = int(open_duration.total_seconds() / 60)

                    # Only send closed notification if door was open long enough to trigger alerts
                    if last_alert_sent is not None:
                        await send_discord_alert(
                            f"✅ **Garage Door Closed**\n"
                            f"Was open for: `{minutes_open} minutes`\n"
                            f"Closed at: `{current_time.strftime('%H:%M:%S')}`"
                        )
                        print(f"Door closed after {minutes_open} minutes")

                    # Reset tracking
                    door_open_since = None
                    last_alert_sent = None

        except Exception as e:
            print(f"Error in door monitoring: {e}")
            # Continue monitoring even if there's an error
            await asyncio.sleep(60)

# Startup event to launch background task
@app.on_event("startup")
async def startup_event():
    """Start background tasks when application starts"""
    asyncio.create_task(monitor_door_status())
    print("Door monitoring background task started")

# Ensure cleanup on exit
import atexit

def cleanup_gpio():
    GPIO.cleanup()

atexit.register(cleanup_gpio)

# HTML Templates embedded in Python
def get_login_page_html():
    return """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Garage Control</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
        *, *::before, *::after { margin: 0; padding: 0; box-sizing: border-box; }
        :root {
            --bg: #0F172A;
            --surface: #1E293B;
            --accent: #22C55E;
            --accent-glow: rgba(34,197,94,0.2);
            --text: #F8FAFC;
            --muted: #94A3B8;
            --border: #334155;
        }
        body {
            font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
            background: var(--bg);
            min-height: 100dvh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 24px;
        }
        body::before {
            content: '';
            position: fixed;
            inset: 0;
            background-image: radial-gradient(#334155 1px, transparent 1px);
            background-size: 28px 28px;
            opacity: 0.18;
            pointer-events: none;
        }
        .card {
            width: 100%;
            max-width: 400px;
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 24px;
            padding: 40px 32px;
            box-shadow: 0 32px 80px rgba(0,0,0,0.5);
            position: relative;
            z-index: 1;
        }
        .brand {
            text-align: center;
            margin-bottom: 32px;
        }
        .logo {
            width: 60px;
            height: 60px;
            background: rgba(34,197,94,0.08);
            border: 1.5px solid rgba(34,197,94,0.22);
            border-radius: 18px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            margin-bottom: 16px;
        }
        .brand h1 {
            font-size: 22px;
            font-weight: 700;
            color: var(--text);
            letter-spacing: -0.3px;
        }
        .brand p {
            font-size: 13px;
            color: var(--muted);
            margin-top: 4px;
        }
        .field { margin-bottom: 20px; }
        label {
            display: block;
            font-size: 11px;
            font-weight: 600;
            color: var(--muted);
            letter-spacing: 0.7px;
            text-transform: uppercase;
            margin-bottom: 8px;
        }
        input[type=text], input[type=password] {
            width: 100%;
            background: #0A1628;
            border: 1.5px solid var(--border);
            border-radius: 10px;
            padding: 13px 16px;
            font-size: 15px;
            font-family: inherit;
            color: var(--text);
            outline: none;
            transition: border-color 0.2s, box-shadow 0.2s;
            -webkit-appearance: none;
        }
        input:focus {
            border-color: var(--accent);
            box-shadow: 0 0 0 3px var(--accent-glow);
        }
        input::placeholder { color: #364A63; }
        .pw-wrap { position: relative; }
        .pw-wrap input { padding-right: 48px; }
        .pw-toggle {
            position: absolute;
            right: 12px;
            top: 50%;
            transform: translateY(-50%);
            background: none;
            border: none;
            cursor: pointer;
            color: #475569;
            display: flex;
            padding: 6px;
            border-radius: 6px;
            transition: color 0.15s;
        }
        .pw-toggle:hover { color: var(--muted); }
        .pw-toggle:focus-visible { outline: 2px solid var(--accent); }
        .btn-login {
            width: 100%;
            margin-top: 8px;
            padding: 15px;
            background: var(--accent);
            color: #061406;
            border: none;
            border-radius: 12px;
            font-size: 15px;
            font-weight: 700;
            font-family: inherit;
            cursor: pointer;
            transition: background 0.2s, box-shadow 0.2s, transform 0.1s;
        }
        .btn-login:hover {
            background: #16a34a;
            box-shadow: 0 0 28px rgba(34,197,94,0.28);
        }
        .btn-login:active { transform: scale(0.98); }
        .btn-login:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
        .notice {
            margin-top: 24px;
            display: flex;
            gap: 10px;
            padding: 12px 14px;
            background: rgba(255,255,255,0.02);
            border: 1px solid rgba(255,255,255,0.05);
            border-radius: 10px;
        }
        .notice p { font-size: 12px; color: #475569; line-height: 1.6; }
    </style>
</head>
<body>
    <div class="card">
        <div class="brand">
            <div class="logo" aria-hidden="true">
                <svg width="30" height="30" viewBox="0 0 24 24" fill="none">
                    <rect x="2" y="3" width="20" height="17" rx="1.5" stroke="#22C55E" stroke-width="1.75"/>
                    <line x1="2" y1="8.5" x2="22" y2="8.5" stroke="#22C55E" stroke-width="1.5"/>
                    <line x1="2" y1="13" x2="22" y2="13" stroke="#22C55E" stroke-width="1.5"/>
                    <circle cx="12" cy="18" r="1.25" fill="#22C55E"/>
                </svg>
            </div>
            <h1>Garage Control</h1>
            <p>Sign in to continue</p>
        </div>
        <form action="/login" method="post">
            <div class="field">
                <label for="username">Username</label>
                <input type="text" id="username" name="username" required autocomplete="username" placeholder="Your username">
            </div>
            <div class="field">
                <label for="password">Password</label>
                <div class="pw-wrap">
                    <input type="password" id="password" name="password" required autocomplete="current-password" placeholder="Your password">
                    <button type="button" class="pw-toggle" id="pwBtn" aria-label="Show password">
                        <svg id="iconShow" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                            <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>
                        </svg>
                        <svg id="iconHide" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="display:none">
                            <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/>
                            <line x1="1" y1="1" x2="23" y2="23"/>
                        </svg>
                    </button>
                </div>
            </div>
            <button type="submit" class="btn-login">Sign In</button>
        </form>
        <div class="notice">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#475569" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0;margin-top:1px" aria-hidden="true">
                <rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>
            </svg>
            <p>Rate limiting &amp; brute-force protection active. Max 5 failed attempts before 15-minute lockout.</p>
        </div>
    </div>
    <script>
        const pwBtn = document.getElementById('pwBtn');
        const pwInput = document.getElementById('password');
        const iconShow = document.getElementById('iconShow');
        const iconHide = document.getElementById('iconHide');
        pwBtn.addEventListener('click', () => {
            const vis = pwInput.type === 'text';
            pwInput.type = vis ? 'password' : 'text';
            iconShow.style.display = vis ? '' : 'none';
            iconHide.style.display = vis ? 'none' : '';
            pwBtn.setAttribute('aria-label', vis ? 'Show password' : 'Hide password');
        });
    </script>
</body>
</html>"""

def get_control_page_html(csrf_token: str):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Garage Control</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
        *, *::before, *::after {{ margin: 0; padding: 0; box-sizing: border-box; }}
        :root {{
            --bg: #0F172A;
            --surface: #1E293B;
            --accent: #22C55E;
            --accent-glow: rgba(34,197,94,0.2);
            --amber: #F59E0B;
            --text: #F8FAFC;
            --muted: #94A3B8;
            --border: #334155;
            --red: #EF4444;
        }}
        body {{
            font-family: 'Plus Jakarta Sans', -apple-system, sans-serif;
            background: var(--bg);
            min-height: 100dvh;
            display: flex;
            flex-direction: column;
        }}
        body::before {{
            content: '';
            position: fixed;
            inset: 0;
            background-image: radial-gradient(#334155 1px, transparent 1px);
            background-size: 28px 28px;
            opacity: 0.15;
            pointer-events: none;
        }}
        .topbar {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 18px 20px;
            border-bottom: 1px solid rgba(255,255,255,0.05);
            position: relative;
            z-index: 2;
        }}
        .topbar-left {{
            display: flex;
            align-items: center;
            gap: 10px;
        }}
        .logo-wrap {{
            width: 36px;
            height: 36px;
            background: rgba(34,197,94,0.08);
            border: 1px solid rgba(34,197,94,0.2);
            border-radius: 10px;
            display: flex;
            align-items: center;
            justify-content: center;
        }}
        .topbar h1 {{
            font-size: 17px;
            font-weight: 700;
            color: var(--text);
            letter-spacing: -0.2px;
        }}
        .btn-signout {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 8px 14px;
            border: 1px solid var(--border);
            border-radius: 8px;
            background: rgba(255,255,255,0.03);
            color: var(--muted);
            font-size: 13px;
            font-weight: 500;
            font-family: inherit;
            text-decoration: none;
            transition: background 0.15s, border-color 0.15s, color 0.15s;
        }}
        .btn-signout:hover {{
            background: rgba(239,68,68,0.08);
            border-color: rgba(239,68,68,0.3);
            color: var(--red);
        }}
        .btn-signout:focus-visible {{ outline: 2px solid var(--red); outline-offset: 2px; }}
        main {{
            flex: 1;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            padding: 28px 20px;
            gap: 16px;
            position: relative;
            z-index: 1;
        }}
        .status-card {{
            width: 100%;
            max-width: 440px;
            background: var(--surface);
            border: 2px solid var(--border);
            border-radius: 20px;
            padding: 24px 22px;
            display: flex;
            align-items: center;
            gap: 18px;
            transition: border-color 0.4s ease, box-shadow 0.4s ease;
        }}
        .status-card.state-closed {{
            border-color: rgba(34,197,94,0.45);
            box-shadow: 0 0 30px rgba(34,197,94,0.07);
        }}
        .status-card.state-open {{
            border-color: var(--amber);
            animation: pulse-open 2.5s ease-in-out infinite;
        }}
        @keyframes pulse-open {{
            0%, 100% {{ box-shadow: 0 0 30px rgba(245,158,11,0.12); }}
            50% {{ box-shadow: 0 0 50px rgba(245,158,11,0.24); }}
        }}
        @media (prefers-reduced-motion: reduce) {{
            .status-card.state-open {{ animation: none; box-shadow: 0 0 30px rgba(245,158,11,0.15); }}
        }}
        .s-icon {{
            width: 54px;
            height: 54px;
            border-radius: 14px;
            display: flex;
            align-items: center;
            justify-content: center;
            flex-shrink: 0;
            transition: background 0.4s;
        }}
        .state-closed .s-icon {{ background: rgba(34,197,94,0.1); }}
        .state-open .s-icon {{ background: rgba(245,158,11,0.1); }}
        .state-loading .s-icon {{ background: rgba(255,255,255,0.04); }}
        .s-info {{ flex: 1; min-width: 0; }}
        .s-badge {{
            font-size: 10px;
            font-weight: 700;
            letter-spacing: 0.8px;
            text-transform: uppercase;
            margin-bottom: 5px;
            display: block;
            transition: color 0.4s;
        }}
        .state-closed .s-badge {{ color: var(--accent); }}
        .state-open .s-badge {{ color: var(--amber); }}
        .state-loading .s-badge {{ color: var(--muted); }}
        .s-title {{
            font-size: 20px;
            font-weight: 700;
            color: var(--text);
            letter-spacing: -0.3px;
        }}
        .s-hint {{
            font-size: 13px;
            color: var(--muted);
            margin-top: 3px;
        }}
        .trigger-wrap {{
            width: 100%;
            max-width: 440px;
        }}
        .btn-trigger {{
            width: 100%;
            padding: 18px 24px;
            background: var(--accent);
            color: #051606;
            border: none;
            border-radius: 16px;
            font-size: 16px;
            font-weight: 700;
            font-family: inherit;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 10px;
            transition: background 0.2s, box-shadow 0.2s, transform 0.1s;
        }}
        .btn-trigger:hover {{
            background: #16a34a;
            box-shadow: 0 0 32px rgba(34,197,94,0.28);
        }}
        .btn-trigger:active {{ transform: scale(0.98); }}
        .btn-trigger:disabled {{
            background: rgba(255,255,255,0.06);
            color: #475569;
            cursor: not-allowed;
            transform: none;
            box-shadow: none;
        }}
        .btn-trigger:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
        @keyframes spin {{ to {{ transform: rotate(360deg); }} }}
        .spin {{ animation: spin 0.9s linear infinite; }}
        .toast {{
            position: fixed;
            top: -80px;
            left: 50%;
            transform: translateX(-50%);
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 11px 18px;
            display: flex;
            align-items: center;
            gap: 9px;
            font-size: 14px;
            font-weight: 500;
            color: var(--text);
            white-space: nowrap;
            box-shadow: 0 8px 32px rgba(0,0,0,0.5);
            transition: top 0.3s cubic-bezier(0.34,1.56,0.64,1), opacity 0.3s;
            opacity: 0;
            z-index: 50;
        }}
        .toast.visible {{ top: 20px; opacity: 1; }}
        .toast.ok {{ border-color: rgba(34,197,94,0.4); }}
        .toast.err {{ border-color: rgba(239,68,68,0.4); }}
        footer {{
            text-align: center;
            padding: 12px 20px 24px;
            font-size: 12px;
            color: #3B526B;
            position: relative;
            z-index: 1;
        }}
    </style>
</head>
<body>
    <header class="topbar">
        <div class="topbar-left">
            <div class="logo-wrap" aria-hidden="true">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
                    <rect x="2" y="3" width="20" height="17" rx="1.5" stroke="#22C55E" stroke-width="1.75"/>
                    <line x1="2" y1="8.5" x2="22" y2="8.5" stroke="#22C55E" stroke-width="1.5"/>
                    <line x1="2" y1="13" x2="22" y2="13" stroke="#22C55E" stroke-width="1.5"/>
                    <circle cx="12" cy="18" r="1.25" fill="#22C55E"/>
                </svg>
            </div>
            <h1>Garage Control</h1>
        </div>
        <a href="/logout" class="btn-signout">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>
            </svg>
            Sign Out
        </a>
    </header>

    <main>
        <div id="sCard" class="status-card state-loading" role="status" aria-live="polite" aria-atomic="true">
            <div class="s-icon" id="sIcon">
                <svg class="spin" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#475569" stroke-width="2" stroke-linecap="round" aria-hidden="true">
                    <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/>
                </svg>
            </div>
            <div class="s-info">
                <span class="s-badge" id="sBadge">Checking</span>
                <div class="s-title" id="sTitle">Door Status</div>
                <div class="s-hint" id="sHint">Please wait&hellip;</div>
            </div>
        </div>

        <div class="trigger-wrap">
            <form id="tForm" action="/trigger" method="post">
                <input type="hidden" name="csrf_token" value="{csrf_token}">
                <button type="submit" id="tBtn" class="btn-trigger">
                    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/>
                    </svg>
                    <span id="tLabel">Activate Door</span>
                </button>
            </form>
        </div>
    </main>

    <div id="toast" class="toast" role="alert" aria-atomic="true" aria-live="polite"></div>

    <footer>Session expires in 8 hours &nbsp;&middot;&nbsp; All actions monitored</footer>

    <script>
        const sCard = document.getElementById('sCard');
        const sIcon = document.getElementById('sIcon');
        const sBadge = document.getElementById('sBadge');
        const sTitle = document.getElementById('sTitle');
        const sHint = document.getElementById('sHint');
        const tBtn = document.getElementById('tBtn');
        const tLabel = document.getElementById('tLabel');
        const tForm = document.getElementById('tForm');
        const toastEl = document.getElementById('toast');

        const SVG_CLOSED = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#22C55E" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>';
        const SVG_OPEN = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#F59E0B" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/></svg>';
        const SVG_SPIN = '<svg class="spin" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#475569" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg>';
        const BTN_DEFAULT = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/></svg><span>Activate Door</span>';
        const BTN_BUSY = '<svg class="spin" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg><span>Activating...</span>';

        let toastTimer;

        function showToast(msg, type) {{
            clearTimeout(toastTimer);
            const icon = type === 'ok'
                ? '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#22C55E" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>'
                : '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#EF4444" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';
            toastEl.innerHTML = icon + msg;
            toastEl.className = 'toast visible ' + type;
            toastTimer = setTimeout(() => {{ toastEl.className = 'toast ' + type; }}, 3500);
        }}

        async function updateStatus() {{
            try {{
                const r = await fetch('/status');
                if (r.ok) {{
                    const d = await r.json();
                    if (d.is_open) {{
                        sCard.className = 'status-card state-open';
                        sIcon.innerHTML = SVG_OPEN;
                        sBadge.textContent = 'Warning';
                        sTitle.textContent = 'Door is Open';
                        sHint.textContent = 'Tap to close the garage';
                    }} else {{
                        sCard.className = 'status-card state-closed';
                        sIcon.innerHTML = SVG_CLOSED;
                        sBadge.textContent = 'Secured';
                        sTitle.textContent = 'Door is Closed';
                        sHint.textContent = 'Tap to open the garage';
                    }}
                }} else {{
                    sCard.className = 'status-card state-loading';
                    sIcon.innerHTML = SVG_SPIN;
                    sBadge.textContent = 'Unavailable';
                    sTitle.textContent = 'Status Error';
                    sHint.textContent = 'Could not read sensor';
                }}
            }} catch (e) {{
                sCard.className = 'status-card state-loading';
                sIcon.innerHTML = SVG_SPIN;
                sBadge.textContent = 'Offline';
                sTitle.textContent = 'No Connection';
                sHint.textContent = 'Check your network';
            }}
        }}

        updateStatus();
        setInterval(updateStatus, 3000);

        tForm.addEventListener('submit', async (e) => {{
            e.preventDefault();
            tBtn.disabled = true;
            tBtn.innerHTML = BTN_BUSY;
            try {{
                const r = await fetch('/trigger', {{ method: 'POST', body: new FormData(tForm) }});
                if (r.ok) {{
                    showToast('Door activated', 'ok');
                    setTimeout(updateStatus, 600);
                }} else {{
                    const d = await r.json();
                    showToast(d.detail || 'Failed to trigger', 'err');
                }}
            }} catch (e) {{
                showToast('Connection error', 'err');
            }} finally {{
                setTimeout(() => {{
                    tBtn.disabled = false;
                    tBtn.innerHTML = BTN_DEFAULT;
                }}, 2000);
            }}
        }});
    </script>
</body>
</html>"""

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=3070)