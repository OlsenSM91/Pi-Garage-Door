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
    max_age=1800,  # 30 minute session timeout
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
    <title>Login - Garage Door Control</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        }
        .login-container {
            background: white;
            padding: 40px;
            border-radius: 16px;
            box-shadow: 0 10px 40px rgba(0, 0, 0, 0.2);
            width: 90%;
            max-width: 400px;
        }
        .login-header {
            text-align: center;
            margin-bottom: 30px;
        }
        .login-header h1 {
            color: #333;
            font-size: 28px;
            margin-bottom: 8px;
        }
        .login-header p {
            color: #666;
            font-size: 14px;
        }
        .form-group {
            margin-bottom: 20px;
        }
        .form-group label {
            display: block;
            margin-bottom: 8px;
            color: #333;
            font-weight: 500;
            font-size: 14px;
        }
        .form-group input {
            width: 100%;
            padding: 12px 16px;
            border: 2px solid #e0e0e0;
            border-radius: 8px;
            font-size: 16px;
            transition: border-color 0.3s;
        }
        .form-group input:focus {
            outline: none;
            border-color: #667eea;
        }
        .btn-login {
            width: 100%;
            padding: 14px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            border: none;
            border-radius: 8px;
            font-size: 16px;
            font-weight: 600;
            cursor: pointer;
            transition: transform 0.2s, box-shadow 0.2s;
        }
        .btn-login:hover {
            transform: translateY(-2px);
            box-shadow: 0 6px 20px rgba(102, 126, 234, 0.4);
        }
        .btn-login:active {
            transform: translateY(0);
        }
        .security-notice {
            margin-top: 20px;
            padding: 12px;
            background-color: #f8f9fa;
            border-left: 4px solid #667eea;
            border-radius: 4px;
            font-size: 13px;
            color: #666;
        }
    </style>
</head>
<body>
    <div class="login-container">
        <div class="login-header">
            <h1>🚗 Garage Door Control</h1>
            <p>Secure Access Portal</p>
        </div>
        <form action="/login" method="post">
            <div class="form-group">
                <label for="username">Username</label>
                <input type="text" id="username" name="username" required autocomplete="username">
            </div>
            <div class="form-group">
                <label for="password">Password</label>
                <input type="password" id="password" name="password" required autocomplete="current-password">
            </div>
            <button type="submit" class="btn-login">Login</button>
        </form>
        <div class="security-notice">
            🔒 Protected by rate limiting and brute-force detection. Maximum 5 failed attempts before 15-minute lockout.
        </div>
    </div>
</body>
</html>"""

def get_control_page_html(csrf_token: str):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Garage Door Control</title>
    <style>
        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
        }}
        .container {{
            background: white;
            padding: 40px;
            border-radius: 16px;
            box-shadow: 0 10px 40px rgba(0, 0, 0, 0.2);
            text-align: center;
            width: 90%;
            max-width: 450px;
        }}
        .header {{
            margin-bottom: 30px;
        }}
        .header h1 {{
            color: #333;
            font-size: 32px;
            margin-bottom: 8px;
        }}
        .header p {{
            color: #666;
            font-size: 14px;
        }}
        .door-icon {{
            font-size: 80px;
            margin: 20px 0;
            animation: pulse 2s infinite;
        }}
        @keyframes pulse {{
            0%, 100% {{ transform: scale(1); }}
            50% {{ transform: scale(1.05); }}
        }}
        .btn-trigger {{
            width: 100%;
            padding: 20px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            border: none;
            border-radius: 12px;
            font-size: 20px;
            font-weight: 600;
            cursor: pointer;
            transition: transform 0.2s, box-shadow 0.2s;
            margin-bottom: 15px;
        }}
        .btn-trigger:hover {{
            transform: translateY(-2px);
            box-shadow: 0 8px 25px rgba(102, 126, 234, 0.4);
        }}
        .btn-trigger:active {{
            transform: translateY(0);
        }}
        .btn-trigger:disabled {{
            background: #ccc;
            cursor: not-allowed;
            transform: none;
        }}
        .btn-logout {{
            width: 100%;
            padding: 12px;
            background: white;
            color: #667eea;
            border: 2px solid #667eea;
            border-radius: 8px;
            font-size: 14px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.2s;
        }}
        .btn-logout:hover {{
            background: #667eea;
            color: white;
        }}
        .status-message {{
            margin: 20px 0;
            padding: 12px;
            border-radius: 8px;
            font-weight: 500;
            display: none;
        }}
        .status-message.success {{
            background-color: #d4edda;
            color: #155724;
            border: 1px solid #c3e6cb;
        }}
        .status-message.error {{
            background-color: #f8d7da;
            color: #721c24;
            border: 1px solid #f5c6cb;
        }}
        .security-info {{
            margin-top: 20px;
            padding: 12px;
            background-color: #f8f9fa;
            border-radius: 8px;
            font-size: 12px;
            color: #666;
        }}
        .door-status {{
            margin: 20px 0;
            padding: 16px;
            border-radius: 12px;
            font-size: 18px;
            font-weight: 600;
            text-align: center;
            transition: all 0.3s;
        }}
        .door-status.open {{
            background-color: #fff3cd;
            color: #856404;
            border: 2px solid #ffc107;
        }}
        .door-status.closed {{
            background-color: #d4edda;
            color: #155724;
            border: 2px solid #28a745;
        }}
        .door-status.loading {{
            background-color: #e7e7e7;
            color: #666;
            border: 2px solid #ccc;
        }}
        .status-icon {{
            font-size: 24px;
            margin-right: 8px;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>Garage Door Control</h1>
            <p>Secure Access Panel</p>
        </div>

        <div class="door-icon">🚪</div>

        <div id="doorStatus" class="door-status loading">
            <span class="status-icon">⏳</span>
            <span id="doorStatusText">Checking door status...</span>
        </div>

        <div id="statusMessage" class="status-message"></div>

        <form id="triggerForm" action="/trigger" method="post">
            <input type="hidden" name="csrf_token" value="{csrf_token}">
            <button type="submit" class="btn-trigger" id="triggerBtn">
                Activate Garage Door
            </button>
        </form>

        <a href="/logout" style="text-decoration: none;">
            <button type="button" class="btn-logout">Logout</button>
        </a>

        <div class="security-info">
            🔒 Session expires in 30 minutes<br>
            🛡️ All actions are logged and monitored
        </div>
    </div>

    <script>
        const form = document.getElementById('triggerForm');
        const btn = document.getElementById('triggerBtn');
        const statusMsg = document.getElementById('statusMessage');
        const doorStatus = document.getElementById('doorStatus');
        const doorStatusText = document.getElementById('doorStatusText');

        // Function to update door status
        async function updateDoorStatus() {{
            try {{
                const response = await fetch('/status');
                if (response.ok) {{
                    const data = await response.json();
                    const isOpen = data.is_open;

                    doorStatus.className = 'door-status ' + (isOpen ? 'open' : 'closed');

                    if (isOpen) {{
                        doorStatusText.innerHTML = '<span class="status-icon">🔓</span>Door is OPEN';
                    }} else {{
                        doorStatusText.innerHTML = '<span class="status-icon">🔒</span>Door is CLOSED';
                    }}
                }} else {{
                    doorStatus.className = 'door-status loading';
                    doorStatusText.innerHTML = '<span class="status-icon">❌</span>Status unavailable';
                }}
            }} catch (error) {{
                doorStatus.className = 'door-status loading';
                doorStatusText.innerHTML = '<span class="status-icon">❌</span>Connection error';
            }}
        }}

        // Update status on page load
        updateDoorStatus();

        // Auto-refresh status every 3 seconds
        setInterval(updateDoorStatus, 3000);

        form.addEventListener('submit', async (e) => {{
            e.preventDefault();

            btn.disabled = true;
            btn.textContent = 'Activating...';
            statusMsg.style.display = 'none';

            try {{
                const formData = new FormData(form);
                const response = await fetch('/trigger', {{
                    method: 'POST',
                    body: formData
                }});

                if (response.ok) {{
                    statusMsg.textContent = '✅ Garage door activated successfully!';
                    statusMsg.className = 'status-message success';
                    statusMsg.style.display = 'block';

                    // Immediately update door status
                    setTimeout(() => {{
                        updateDoorStatus();
                    }}, 500);

                    setTimeout(() => {{
                        btn.disabled = false;
                        btn.textContent = 'Activate Garage Door';
                    }}, 2000);
                }} else {{
                    const data = await response.json();
                    throw new Error(data.detail || 'Failed to trigger');
                }}
            }} catch (error) {{
                statusMsg.textContent = '❌ Error: ' + error.message;
                statusMsg.className = 'status-message error';
                statusMsg.style.display = 'block';

                btn.disabled = false;
                btn.textContent = 'Activate Garage Door';
            }}
        }});
    </script>
</body>
</html>"""

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=3070)