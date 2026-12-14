# Garage Door Opener Web Application

A secure, feature-rich web-based garage door controller running on Raspberry Pi 3B with real-time monitoring, Discord notifications, and CloudFlare Tunnel support.

![Python](https://img.shields.io/badge/python-3.11-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.119.0-green.svg)
![License](https://img.shields.io/badge/license-The%20Unlicense-blue)

### Web Interface
<img width="1008" height="1893" alt="Screenshot_20251012-171100" src="https://github.com/user-attachments/assets/3df3e2f1-9698-491d-9681-62d9ee8b3d3a" />

---

## 📋 Table of Contents

- [Features](#-features)
- [Passkeys, Accounts & Camera](#-passkeys-accounts--camera)
- [Hardware Requirements](#-hardware-requirements)
- [Pin Connections](#-pin-connections)
- [Software Installation](#-software-installation)
- [Configuration](#-configuration)
- [Operations (hardened Pi)](#-operations-hardened-pi)
- [Deployment](#-deployment)
- [Security Features](#-security-features)
- [Door Monitoring](#-door-monitoring)
- [CloudFlare Tunnel Setup](#-cloudflare-tunnel-setup)
- [Usage](#-usage)
- [API Endpoints](#-api-endpoints)
- [Troubleshooting](#-troubleshooting)
- [Maintenance](#-maintenance)

---

## 🚀 Features

### Core Functionality
- ✅ **Web-based Control** - Open/close garage door from any device
- 📊 **Real-time Status** - Live door open/closed indicator with auto-refresh
- 🔔 **Smart Monitoring** - Alerts if door left open for 15+ minutes
- 🔑 **Passkeys** - Sign in with Face ID / fingerprint; phones stay trusted for 30 days after last use
- 👥 **Per-person accounts** - Discord alerts name who opened the door
- 📷 **Live Camera** - USB webcam stream, visible only when signed in
- 🔒 **Enterprise Security** - Brute-force protection, CSRF tokens, server-side sessions
- 🌐 **CloudFlare Tunnel** - Secure remote access via HTTPS
- 📱 **Discord Integration** - Real-time security and status notifications
- 🎨 **Modern UI** - Responsive design with animated status indicators
- 🔄 **Auto-start** - Systemd service starts on boot

### Security Features
- 🛡️ **Rate Limiting** - 5 login attempts/min, 10 door activations/min
- 🚫 **Account Lockout** - 5 failed attempts = 15-minute IP ban
- 🔐 **Session Security** - Revocable server-side sessions (30-day sliding, 180-day max), CSRF protection
- 📝 **Audit Logging** - All actions logged to Discord
- 🌍 **Real IP Detection** - CloudFlare header support (IPv4 preferred)
- 🔑 **Environment Variables** - Secure credential storage

---

## 🔑 Passkeys, Accounts & Camera

### How sign-in works
- **Passkeys (recommended):** open `https://<your RP_ID>`, tap **Sign in with passkey**, confirm with Face ID / fingerprint. Passkeys sync via iCloud Keychain or Google Password Manager.
- **Trusted devices:** a sign-in lasts **30 days after the device was last used** (renewed automatically as you use it), up to **180 days**. Then one passkey tap signs you back in.
- **Password fallback:** every account keeps a password, used to set up a new device. Each password sign-in sends a Discord alert. After a password sign-in on a device with no passkey, the app offers **Trust this phone?** to add one.
- **Local network:** `http://<pi-ip>:3070` still works with **password** sign-in (passkeys need the HTTPS hostname). Passwords travel unencrypted on your LAN in that mode.
- **Settings page:** rename/remove passkeys, see signed-in devices, **Sign out other devices** (e.g. lost phone).

### Accounts (`manage.py`)
Run on the Pi over SSH (safe while the service runs):
```bash
cd ~/garage
venv/bin/python manage.py list                                   # users, passkeys, sessions
venv/bin/python manage.py add-user alex --display-name "Alex"    # prompts for a password
venv/bin/python manage.py add-user alex --generate-password      # prints a random one
venv/bin/python manage.py set-password alex
venv/bin/python manage.py rename-user old new
venv/bin/python manage.py set-display-name alex "Alex"
venv/bin/python manage.py remove-passkey 3
venv/bin/python manage.py revoke-sessions alex                   # or --all
```
On first start with an empty database, the `.env` `USERNAME`/`PASSWORD` account is created automatically (once).

### Camera
- Any USB (UVC) webcam with MJPEG output. Frames are passed through by `ffmpeg` without re-encoding (`sudo apt install ffmpeg v4l-utils`).
- The stream runs only while someone is watching and stops ~10 s after the last viewer leaves; the page pauses it when the tab is hidden.
- `GET /camera/stream` (MJPEG) and `GET /camera/snapshot` (JPEG) require a session and send `Cache-Control: private, no-store`.
- Configure with `CAMERA_DEVICE`, `CAMERA_SIZE` (falls back to 640x480 if the size isn't offered as MJPEG), `CAMERA_FPS`, `CAMERA_QUALITY`.
- Bandwidth: a Logitech C270 at 1280x720, 10 fps, quality 8 is roughly 4 Mbit/s while watching (~2 GB/hour). Lower `CAMERA_FPS` or use `CAMERA_SIZE=640x480` to save mobile data.

### Proxy trust
Forwarding headers (`CF-Connecting-IP`, `X-Forwarded-For`, `X-Forwarded-Proto`, ...) are honored **only** from `TRUSTED_PROXY_IPS` (the machine running `cloudflared`). Anyone else on the LAN is identified by their socket address and treated as plain HTTP.

### Local development (no Pi needed)
```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
GARAGE_FAKE_DOOR=1 CAMERA_FAKE=1 RP_ID=localhost USERNAME=admin PASSWORD=admin .venv/bin/python main.py
```

---

## 🛠️ Hardware Requirements

### Components
| Component | Specification | Amazon Link | Notes |
|-----------|--------------|-------------|-------|
| **Raspberry Pi** | 3B v1.2 or newer | [Buy on Amazon](https://a.co/d/5volc3C) | Tested on 3B and 5, compatible with 4 |
| **Relay Module** | 5V Single Channel | [Buy on Amazon](https://a.co/d/3oeR67d) | For triggering garage door |
| **Magnetic Sensor** | N.O. Reed Switch | [Buy on Amazon](https://a.co/d/gcJET4m) | Detects open/closed state |
| **Power Supply** | 5V 2.5A+ | - | Official Pi adapter recommended |
| **MicroSD Card** | 16GB+ Class 10 | - | For Raspberry Pi OS |
| **Network** | WiFi or Ethernet | - | Internet required for CloudFlare |

### Hardware Photos

#### Raspberry Pi 3B GPIO
![PXL_20251012_212426069](https://github.com/user-attachments/assets/2d739350-f9a2-417d-abcc-65aee0f96d77)

#### Relay Module Connection
![PXL_20251012_212526223](https://github.com/user-attachments/assets/e53d71eb-f204-48a7-a60c-bac221d4313d)
![PXL_20251012_212452964 MP](https://github.com/user-attachments/assets/19971643-4551-4701-b2e5-6d50502007c6)

#### Magnetic Door Sensor
![PXL_20251013_003950805](https://github.com/user-attachments/assets/f850b619-61e0-476e-85c3-d4a29c810820)

### Optional Components
- 🔌 **Screw terminals** - For easy wire connections
- 🧰 **Enclosure** - Protect Pi from dust/moisture
- 💡 **Status LED** - Visual door status indicator

### Raspberry Pi 5 Compatibility

⚠️ **Important**: Raspberry Pi 5 requires different GPIO libraries than Pi 3/4.

#### What Changed
The original `RPi.GPIO` library does not work reliably on Raspberry Pi 5 due to the new RP1 I/O controller. This project uses `rpi-lgpio` as a drop-in replacement that provides the same API but uses the modern `lgpio` library under the hood.

#### Required System Packages for Pi 5
```bash
# Install system dependencies
sudo apt-get update
sudo apt-get install -y swig liblgpio-dev
```

#### Python Package Differences
- **Pi 3B/4**: Uses `RPi.GPIO` (original library)
- **Pi 5**: Uses `rpi-lgpio` (drop-in replacement)

The `requirements.txt` file has been updated to use `rpi-lgpio` which works on **both Pi 3/4 and Pi 5**. No code changes are needed - the API is identical.

#### Installation Notes
If you're upgrading from Pi 3B/4 to Pi 5:
1. Install system dependencies: `sudo apt-get install -y swig liblgpio-dev`
2. Uninstall old library: `pip uninstall RPi.GPIO`
3. Install new library: `pip install rpi-lgpio`
4. No code changes needed - the application works as-is!

---

## 📌 Pin Connections

### GPIO Pinout (BCM Mode)

<img width="2064" height="1185" alt="GPIO-Pinout-Diagram-2" src="https://github.com/user-attachments/assets/01b9dffb-c72b-462c-8a46-fbc4d02456f2" />

```
┌─────────────────────────────────┐
│   Raspberry Pi 3B GPIO Pinout   │
└─────────────────────────────────┘

    3V3  (1) (2)  5V  ← Relay VCC
  GPIO2  (3) (4)  5V
  GPIO3  (5) (6)  GND ← Relay GND
  GPIO4  (7) (8)  GPIO14
    GND  (9) (10) GPIO15
GPIO17  (11) (12) GPIO18  ← RELAY SIGNAL
GPIO27  (13) (14) GND  ← Sensor GND  ← SENSOR SIGNAL
GPIO22  (15) (16) GPIO23
    3V3 (17) (18) GPIO24
GPIO10  (19) (20) GND
  GPIO9 (21) (22) GPIO25
GPIO11  (23) (24) GPIO8
    GND (25) (26) GPIO7
  ...

Legend:
  GPIO17 (Pin 11) → Relay Signal
  GPIO27 (Pin 13) → Door Sensor Signal
  Pin 2/4 → Relay 5V Power
  Pin 6/9/14 → Ground connections
```

### Wiring Diagram

#### Relay Connection
```
Raspberry Pi          Relay Module        Garage Door Opener
─────────────        ──────────────      ───────────────────
Pin 2 (5V)    ──→    VCC
Pin 6 (GND)   ──→    GND
Pin 11 (GPIO17) ──→  IN/Signal
                     COM (Common) ──→    Wall Button Terminal 1
                     NO (Normally Open)→  Wall Button Terminal 2
```

#### Door Sensor Connection (Magnetic Switch)
```
Raspberry Pi          Magnetic Switch     Door/Frame
─────────────        ────────────────    ──────────
Pin 13 (GPIO27) ──→  Switch Terminal 1   [Reed Switch on Door Track]
Pin 14 (GND)    ──→  Switch Terminal 2   [Magnet on Door]

Sensor Configuration: N.O. (Normally Open)
  Door CLOSED → Switch closed (magnet near) → GPIO 27 = LOW (0)
  Door OPEN   → Switch open (magnet far) → GPIO 27 = HIGH (1)

Installation:
  - Mount reed switch on door track/frame
  - Mount magnet on moving door
  - Maintain ≤3" (76mm) gap when door is closed
```

### Pin Configuration in Code

Edit `main.py` lines 54-55 to change pins:
```python
RELAY_PIN = 17   # GPIO pin for relay control
SENSOR_PIN = 27  # GPIO pin for door sensor
```

### Safety Notes
⚠️ **DO NOT connect relay directly to garage motor power!**
⚠️ **Only connect to the wall button terminals (low voltage)**
⚠️ **Test with multimeter before connecting**
⚠️ **Ensure proper polarity for powered sensors**

---

## 💻 Software Installation

### 1. Prepare Raspberry Pi

#### Install Raspberry Pi OS
```bash
# Download Raspberry Pi Imager
# https://www.raspberrypi.com/software/

# Flash Raspberry Pi OS Lite (64-bit) to SD card
# Enable SSH in imager settings
# Set hostname: garage
# Set username: raspi
# Set password: [your password]
```

#### Initial Setup
```bash
# SSH into Pi
ssh raspi@10.0.0.234

# Update system
sudo apt update && sudo apt upgrade -y

# Install required system packages
sudo apt install -y python3-pip python3-venv git

# For Raspberry Pi 5 ONLY - install additional GPIO dependencies
sudo apt install -y swig liblgpio-dev

# Configure GPIO permissions
sudo usermod -a -G gpio raspi
sudo reboot
```

### 2. Clone/Transfer Project

#### Option A: From Git Repository
```bash
cd ~
git clone https://github.com/OlsenSM91/Pi-Garage-Door.git garage
cd garage
```

#### Option B: Transfer via SCP (from your PC)
```bash
# From Windows/Mac/Linux
scp -r "Garage Door Opener Web App/*" raspi@10.0.0.234:~/garage/
```

### 3. Install Python Dependencies

```bash
cd ~/garage

# Create virtual environment
python3 -m venv venv

# Activate virtual environment
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 4. Configure Environment Variables

```bash
cp .envtemplate ~/garage/.env && nano ~/garage/.env
```

```bash
# Public HTTPS hostname used for passkeys (never an IP)
RP_ID="garage.example.com"
RP_ORIGIN="https://garage.example.com"

# LAN IP of the machine running cloudflared
TRUSTED_PROXY_IPS="10.0.0.160"

# First account, created once on an empty database
USERNAME="your_user_here"
PASSWORD="your_password_here"

# Discord Webhook Configuration (optional)
DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/YOUR_WEBHOOK_ID/YOUR_WEBHOOK_TOKEN"
```

`SECRET_KEY` is no longer used (sessions are stored server-side in `garage.db`).

---

## 🔧 Configuration

### Application Settings

Most settings live in `.env` (see `.envtemplate`). Code-level constants:

```python
# main.py — port
uvicorn.run(app, host="0.0.0.0", port=3070)

# door.py — GPIO pins
GpioDoor(relay_pin=17, sensor_pin=27)

# app.py — lockout and door monitoring
LOCKOUT_THRESHOLD = 5
LOCKOUT_DURATION = timedelta(minutes=15)
ALERT_THRESHOLD = timedelta(minutes=15)       # first "left open" alert
REPEAT_ALERT_INTERVAL = timedelta(minutes=30) # repeat alerts

# sessions.py — trusted-device lifetime
IDLE = timedelta(days=30)
ABSOLUTE = timedelta(days=180)
```

### Discord Webhook Setup

1. Open Discord → Server Settings → Integrations → Webhooks
2. Click "New Webhook"
3. Name: "Garage Door Alerts"
4. Select channel for notifications
5. Copy webhook URL
6. Add to `.env` file as `DISCORD_WEBHOOK_URL`

---

## 🛡️ Operations (hardened Pi)

The Pi runs the app from `ops/` tooling rather than the manual setup described under
[Deployment](#-deployment) (kept for reference). One-time setup from a source tree on the Pi:
`sudo bash ops/install.sh`, then `sudo python3 ops/release.py --from <tree>`.

### Layout
| Path | What |
|------|------|
| `/opt/garage/releases/<timestamp>/` | code + its own `venv/` + `requirements.lock` (newest 3 kept) |
| `/opt/garage/current` | symlink to the active release |
| `/var/lib/garage/garage.db` | accounts, passkeys, sessions (owned by `garagedoor`) |
| `/etc/garage/garage.env` | settings and secrets (`root:garagedoor`, 640) |

The app runs as the unprivileged `garagedoor` user (groups `gpio`, `video`) in a sandboxed
`garage-door.service` (`systemd-analyze security garage-door`).

### Deploying code
From the PC, in the repo: `ops/deploy.sh` (default ssh host `garagepi`). It deploys the committed
`HEAD`: builds a new release on the Pi, runs the test suite there, switches `current`, restarts and
health-checks `/healthz`, and switches back automatically if the app doesn't come up. Dependency
versions stay pinned to the running release's `requirements.lock` unless `requirements*.txt` changed.
Every outcome is posted to Discord.

### Accounts
`garage-manage list | add-user | set-password | remove-passkey | revoke-sessions ...`
(wraps `manage.py` as `garagedoor` against `/var/lib/garage/garage.db`).

### Automatic updates
| When | What | Discord |
|------|------|---------|
| daily ~02:30 | `unattended-upgrades`: Debian + security + updates + Raspberry Pi archives | 📦 package list |
| 03:30 (only if needed) | reboot | ✅ boot message once the app answers `/healthz` |
| Sunday ~04:30 | `garage-pydeps-update`: newest Python packages within the `requirements.txt` limits, test-gated, auto-rollback | 🐍 changes, ⚠️ skipped, ❌ rolled back; ℹ️ major versions available (never auto-installed) |

`systemctl list-timers` shows the schedule; `journalctl -u garage-pydeps-update` the last Python run.

### Firewall
nftables allows only SSH (22) and the app (3070) from `10.0.0.0/24`; IPv6 inbound TCP is closed.
Rules live in `/etc/garage/nftables.conf`; to change them, edit that file and run
`sudo garage-firewall-try` — it applies them and flushes them again after 120 s unless you run
`sudo garage-firewall-try confirm` from a **new** SSH session (which also makes them load at boot).
Emergency: on the Pi's own keyboard, `sudo nft flush ruleset` (and `sudo systemctl disable nftables`).

### Rolling back by hand
`ls /opt/garage/releases`, then
`sudo ln -sfn /opt/garage/releases/<older> /opt/garage/current && sudo systemctl restart garage-door`.

### Emergency access
SSH from the home LAN (`PermitRootLogin no`; log in as your user and use sudo), or plug a monitor,
keyboard and mouse into the Pi — the desktop is unchanged. VNC / Raspberry Pi Connect were removed.

---

## 🚀 Deployment

### 1. Create Systemd Service

```bash
# Create service file
sudo nano /etc/systemd/system/garage-door.service
```

Add the following:
```ini
[Unit]
Description=Garage Door Controller Web Application
After=network.target

[Service]
Type=simple
User=raspi
WorkingDirectory=/home/raspi/garage
Environment="PATH=/home/raspi/garage/venv/bin:/usr/local/bin:/usr/bin:/bin"
ExecStart=/home/raspi/garage/venv/bin/python3 /home/raspi/garage/main.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

### 2. Enable and Start Service

```bash
# Reload systemd
sudo systemctl daemon-reload

# Enable service (start on boot)
sudo systemctl enable garage-door.service

# Start service now
sudo systemctl start garage-door.service

# Check status
sudo systemctl status garage-door.service
```

### 3. Verify Installation

```bash
# Check web interface is running
curl http://localhost:3070/login

# Check logs
sudo journalctl -u garage-door.service -f

# Test door sensor reading
python3 -c "import RPi.GPIO as GPIO; GPIO.setmode(GPIO.BCM); GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP); print('Door:', 'OPEN' if GPIO.input(27) else 'CLOSED'); GPIO.cleanup()"
```

### 4. Service Management Commands

```bash
# Start service
sudo systemctl start garage-door.service

# Stop service
sudo systemctl stop garage-door.service

# Restart service
sudo systemctl restart garage-door.service

# View logs (live)
sudo journalctl -u garage-door.service -f

# View logs (recent)
sudo journalctl -u garage-door.service -n 50

# Disable auto-start
sudo systemctl disable garage-door.service
```

---

## 🔒 Security Features

### Brute-Force Protection

#### Rate Limiting
- **Login**: 5 attempts per minute per IP
- **Door Trigger**: 10 activations per minute per IP
- Uses SlowAPI library with in-memory storage

#### Account Lockout
```
Attempt 1-3: Login fails, no alert
Attempt 4:   Discord alert: "⚠️ Multiple Failed Login Attempts"
Attempt 5:   15-minute lockout + Discord alert: "⛔ IP Locked Out"
```

#### Lockout Behavior
- Per-IP tracking (not global)
- Automatic expiry after 15 minutes
- Cleared on successful login
- Works with CloudFlare real IP detection

### Session Security

#### Session Management
- **Storage**: server-side in SQLite (`garage.db`); the cookie holds only a random token (stored hashed)
- **Lifetime**: 30 days after last use (sliding), 180 days maximum
- **Cookie**: `HttpOnly`, `SameSite=Lax`, `Secure` when served over HTTPS
- **Revocable**: per device from Settings, or `manage.py revoke-sessions`

#### CSRF Protection
- Unique token per session
- Required on every state-changing POST (form field or `X-CSRF-Token` header)
- Discord alert on CSRF failure

### Real IP Detection

Forwarding headers are trusted only from `TRUSTED_PROXY_IPS`. From a trusted proxy, the client IP comes from (in order):
1. `CF-Connecting-IPv6`
2. `CF-Connecting-IP`
3. `X-Forwarded-For` (IPv4 preferred)
4. `X-Real-IP`

Otherwise the TCP peer address is used. Rate limits and lockouts key on this IP.

### Discord Alerts

#### Alert Types (Critical Only)
```
🚗 Door Activated       - Every garage door trigger (includes door state)
⚠️ Failed Login (4+)    - Multiple failed attempts warning
⛔ IP Lockout           - Account locked for 15 minutes
🚫 CSRF Attack          - Security token validation failed
❌ Relay Failure        - GPIO/hardware error
⚠️ Door Left Open (15m) - Initial open door warning
🚨 Door Still Open (30m)- Repeat open door warnings
✅ Door Closed          - Confirmation after prolonged open
```

#### Reduced Noise
**Removed alerts** (reduced spam):
- ~~Successful logins~~ (normal usage)
- ~~Logouts~~ (not security events)
- ~~1-3 failed attempts~~ (common typos)

### API Security

#### Disabled in Production
- API documentation disabled (`docs_url=None`)
- OpenAPI schema disabled (`openapi_url=None`)
- ReDoc disabled (`redoc_url=None`)

#### Authentication Required
All endpoints (except `/login`) require valid session:
- `/` - Main control page
- `/trigger` - Garage door activation
- `/status` - Door status check
- `/logout` - Session termination

---

## 🔔 Door Monitoring

### Automatic Monitoring System

#### How It Works
- **Background Task**: Checks door every 60 seconds
- **State Tracking**: Monitors continuous open duration
- **Smart Alerts**: Only alerts after thresholds met
- **Auto-Recovery**: Resets when door closes

### Alert Schedule

```
Time          Status                Action
────────────  ────────────────────  ──────────────────────────
0:00          Door opens            Start tracking (no alert)
1:00          Door open 1 min       Continue monitoring
14:00         Door open 14 min      Continue monitoring
15:00         Door open 15 min      ⚠️ FIRST ALERT
45:00         Door open 45 min      🚨 REPEAT ALERT
75:00         Door open 75 min      🚨 REPEAT ALERT
...           Every 30 minutes      🚨 REPEAT ALERT
XX:XX         Door closes           ✅ CLOSED NOTIFICATION
```

### Discord Alert Examples

#### Initial Alert (15 minutes)
```
⚠️ **Garage Door Left Open**
Duration: `15 minutes`
Opened at: `14:23:45`
Please check if this is intentional!
```

#### Repeat Alert (every 30 minutes)
```
🚨 **Garage Door STILL Open**
Duration: `45 minutes`
Opened at: `14:23:45`
⚠️ Door has been open for over 45 minutes!
```

#### Closed Notification
```
✅ **Garage Door Closed**
Was open for: `52 minutes`
Closed at: `15:15:30`
```

### Configuration

Edit timing in `main.py` lines 54-55:

```python
# Alert after door open for X minutes
ALERT_THRESHOLD = timedelta(minutes=15)

# Repeat alert every X minutes after first alert
REPEAT_ALERT_INTERVAL = timedelta(minutes=30)
```

**Common Configurations:**
```python
# More urgent
ALERT_THRESHOLD = timedelta(minutes=5)
REPEAT_ALERT_INTERVAL = timedelta(minutes=15)

# Less frequent
ALERT_THRESHOLD = timedelta(minutes=30)
REPEAT_ALERT_INTERVAL = timedelta(hours=1)

# Testing (2 minutes)
ALERT_THRESHOLD = timedelta(minutes=2)
REPEAT_ALERT_INTERVAL = timedelta(minutes=5)
```

### Monitoring Logs

```bash
# View monitoring status
sudo journalctl -u garage-door.service | grep "Door monitoring"

# Expected output
Door monitoring background task started
Door monitoring started at 2025-10-12 16:59:42
Sent initial alert: door open for 15 minutes
Sent repeat alert: door open for 45 minutes
Door closed after 52 minutes
```

---

## 🌐 CloudFlare Tunnel Setup

### Why CloudFlare Tunnel?

- ✅ **No Port Forwarding** - Works behind NAT/firewall
- ✅ **Free HTTPS** - Automatic SSL certificates
- ✅ **DDoS Protection** - CloudFlare's network protection
- ✅ **Zero Trust** - Can add CloudFlare Access authentication
- ✅ **Custom Domain** - Use your own domain/subdomain

### Installation

#### 1. Install CloudFlared on Tunnel Server

```bash
# On your tunnel PC (Windows/Mac/Linux)
# Download from: https://developers.cloudflare.com/cloudflare-one/connections/connect-apps/install-and-setup/installation/

# Windows (PowerShell)
winget install --id Cloudflare.cloudflared

# macOS
brew install cloudflare/cloudflare/cloudflared

# Linux
wget https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64.deb
sudo dpkg -i cloudflared-linux-amd64.deb
```

#### 2. Authenticate CloudFlare

```bash
cloudflared tunnel login
# Opens browser to authenticate with CloudFlare account
```

#### 3. Create Tunnel

```bash
# Create tunnel
cloudflared tunnel create garage-door

# Note the Tunnel ID from output
```

#### 4. Configure Tunnel

Create `config.yml`:
```yaml
tunnel: <YOUR_TUNNEL_ID>
credentials-file: /path/to/.cloudflared/<TUNNEL_ID>.json

ingress:
  - hostname: urlurl.here
    service: http://10.0.0.234:3070
    originRequest:
      noTLSVerify: true
  - service: http_status:404
```

#### 5. Create DNS Record

```bash
# Add DNS CNAME record
cloudflared tunnel route dns <TUNNEL_ID> yoururl.here
```

#### 6. Run Tunnel

```bash
# Test run
cloudflared tunnel run garage-door

# Install as service (Linux)
sudo cloudflared service install
sudo systemctl start cloudflared
sudo systemctl enable cloudflared
```

### Verify Setup

1. Visit `https://yoururl.here/login`
2. Trigger door from remote location
3. Check Discord alert shows your real public IPv4 address (not tunnel server IP)

### CloudFlare Settings

#### Security Options

**Enable WAF** (Web Application Firewall):
- CloudFlare Dashboard → Security → WAF → Managed Rules → Enable

**Rate Limiting**:
- CloudFlare Dashboard → Security → Rate Limiting Rules
- Create rule: Block after 20 requests per minute

**IP Access Rules**:
```
# Allow only your country
Action: Allow
Country: United States

# Block known bad actors
Action: Challenge
Threat Score: > 10
```

#### Access Control (Optional)

Add CloudFlare Access for additional authentication layer:
```
CloudFlare Dashboard → Zero Trust → Access → Applications
→ Add an application
→ Self-hosted
→ Application URL: yoururl.here
→ Add policy: Email ends with @yourdomain.com
```

---

## 📱 Usage

### Web Interface

#### Login Page
```
URL: http://10.0.0.234:3070/login

Fields:
  - Username: [from .env]
  - Password: [from .env]

Security Notice:
  "🔒 Protected by rate limiting and brute-force detection.
   Maximum 5 failed attempts before 15-minute lockout."
```

#### Control Page (After Login)
```
┌─────────────────────────────────┐
│   Garage Door Control           │
│   Secure Access Panel           │
├─────────────────────────────────┤
│          🚪 (animated)          │
├─────────────────────────────────┤
│   Door Status Badge:            │
│   🔓 Door is OPEN  (yellow)     │
│   🔒 Door is CLOSED (green)     │
│   (auto-refreshes every 3 sec)  │
├─────────────────────────────────┤
│   [ Activate Garage Door ]      │
│         (large button)          │
├─────────────────────────────────┤
│        [ Logout ]               │
├─────────────────────────────────┤
│ 🔒 Trusted on this device       │
│ 🛡️ All actions logged/monitored │
└─────────────────────────────────┘
```

### Mobile Usage

#### Responsive Design
- Works on phones, tablets, desktop
- Touch-friendly buttons
- Auto-adjusts to screen size

#### Add to Home Screen (iOS)
1. Open Safari → `https://yoururl.here`
2. Tap Share button
3. "Add to Home Screen"
4. Icon appears on home screen like native app

#### Add to Home Screen (Android)
1. Open Chrome → `https://yoururl.here`
2. Tap menu (⋮) → "Add to Home screen"
3. Icon appears in app drawer

### Session Management

- Signed-in devices stay trusted for 30 days after their last use (max 180 days)
- **Sign Out** ends this device's session; **Settings → Sign out other devices** ends the rest

---

## 🔌 API Endpoints

### Authentication Endpoints

#### `GET /login`
Login page HTML

**Response**: HTML form

---

#### `POST /login`
Authenticate user

**Request**:
```http
POST /login HTTP/1.1
Content-Type: application/x-www-form-urlencoded

username=user&password=pass
```

**Response** (Success):
```http
HTTP/1.1 303 See Other
Location: /
Set-Cookie: session=...
```

**Response** (Failure):
```json
{
  "detail": "Invalid credentials. 4 attempts remaining before 15-minute lockout."
}
```

**Rate Limit**: 5 requests/minute per IP

---

#### `GET /logout`
Terminate session

**Response**:
```http
HTTP/1.1 303 See Other
Location: /login
```

---

#### Passkey endpoints (JSON, HTTPS only)
- `POST /webauthn/login/begin` → request options (30/min)
- `POST /webauthn/login/finish` → verifies, sets session (10/min; failures count toward lockout)
- `POST /webauthn/register/begin`, `POST /webauthn/register/finish` → add a passkey (session + `X-CSRF-Token`)

#### Settings
- `GET /settings`
- `POST /settings/passkeys/{id}/rename`, `POST /settings/passkeys/{id}/delete`, `POST /settings/sessions/revoke-others` (form `csrf_token`)

#### Camera
- `GET /camera/stream` — `multipart/x-mixed-replace` MJPEG
- `GET /camera/snapshot` — single JPEG (503 if the camera is unavailable)

### Control Endpoints

#### `GET /`
Main control page (requires auth)

**Response**: HTML control interface

---

#### `POST /trigger`
Activate garage door (requires auth)

**Request**:
```http
POST /trigger HTTP/1.1
Content-Type: application/x-www-form-urlencoded
Cookie: session=...

csrf_token=abc123xyz
```

**Response** (Success):
```json
{
  "status": "success",
  "message": "Garage door triggered"
}
```

**Rate Limit**: 10 requests/minute per IP

---

#### `GET /status`
Get door status (requires auth)

**Response**:
```json
{
  "is_open": true,
  "status": "open",
  "sensor_value": 1
}
```

**Auto-refresh**: Web UI polls every 3 seconds

---

## 🐛 Troubleshooting

### Service Won't Start

#### Check Logs
```bash
sudo journalctl -u garage-door.service -n 50 --no-pager
```

#### Common Errors

**"ModuleNotFoundError: No module named 'fastapi'"**
```bash
# Reinstall dependencies
cd ~/garage
source venv/bin/activate
pip install -r requirements.txt
```

**"Permission denied: GPIO"**
```bash
# Add user to GPIO group
sudo usermod -a -G gpio raspi
sudo reboot
```

**"Missing required environment variables"**
```bash
# Check .env file exists
cat ~/garage/.env

# Verify variables are set
grep -E "SECRET_KEY|USERNAME|PASSWORD" ~/garage/.env
```

**"Address already in use (port 3070)"**
```bash
# Find process using port
sudo lsof -i :3070

# Kill the process
sudo kill -9 <PID>

# Or change port in main.py line 642
```

---

### Web Interface Not Loading

#### Local Network Test
```bash
# From Raspberry Pi
curl http://localhost:3070/login

# From another device on same network
curl http://10.0.0.234:3070/login
```

#### Check Firewall
```bash
# UFW (if installed)
sudo ufw allow 3070/tcp
sudo ufw reload

# iptables
sudo iptables -A INPUT -p tcp --dport 3070 -j ACCEPT
sudo netfilter-persistent save
```

#### Check Service Status
```bash
sudo systemctl status garage-door.service

# Expected: "Active: active (running)"
```

---

### Door Status Always Shows "Loading"

#### Test Sensor Directly
```bash
python3 << 'EOF'
import RPi.GPIO as GPIO
GPIO.setmode(GPIO.BCM)
GPIO.setup(27, GPIO.IN, pull_up_down=GPIO.PUD_UP)
print(f"Sensor state: {GPIO.input(27)} ({'OPEN' if GPIO.input(27) else 'CLOSED'})")
GPIO.cleanup()
EOF
```

#### Check Wiring
- Verify sensor connected to GPIO 27 and GND
- Check for loose connections
- Test with multimeter (continuity test)

#### Adjust Sensor Logic
If sensor logic is inverted (HIGH=closed, LOW=open), edit `main.py` line 128:
```python
# Change this:
is_open = sensor_state == GPIO.HIGH

# To this:
is_open = sensor_state == GPIO.LOW
```

---

### Relay Not Triggering

#### Test Relay Directly
```bash
python3 << 'EOF'
import RPi.GPIO as GPIO
import time
GPIO.setmode(GPIO.BCM)
GPIO.setup(17, GPIO.OUT)
print("Triggering relay...")
GPIO.output(17, GPIO.HIGH)
time.sleep(0.5)
GPIO.output(17, GPIO.LOW)
print("Done")
GPIO.cleanup()
EOF
```

#### Check Relay
- LED on relay module should light during trigger
- Listen for audible "click" sound
- Check relay power (5V and GND connected)

#### Adjust Pulse Duration
If garage door not responding, increase pulse in `main.py` line 226:
```python
# Change from 0.5 to 1.0 seconds
await asyncio.sleep(1.0)
```

---

### Discord Alerts Not Working

#### Test Webhook Manually
```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -d '{"content": "Test alert from garage door controller"}' \
  "YOUR_DISCORD_WEBHOOK_URL"
```

#### Check .env Configuration
```bash
cat ~/garage/.env | grep DISCORD_WEBHOOK_URL
```

#### Check Service Logs
```bash
sudo journalctl -u garage-door.service | grep -i discord
```

---

### CloudFlare Tunnel Issues

#### All IPs Show as Tunnel Server
```bash
# Verify CF-Connecting-IP header is being sent
sudo journalctl -u garage-door.service | grep "CF-Connecting-IP"

# Update cloudflared
cloudflared update

# Check CloudFlare dashboard for tunnel status
```

#### DNS Not Resolving
```bash
# Test DNS
nslookup yoururl.here

# Recreate DNS record
cloudflared tunnel route dns <TUNNEL_ID> yoururl.here
```

---

### Performance Issues

#### High CPU Usage
```bash
# Check CPU usage
top -p $(pgrep -f "python3.*main.py")

# Expected: ~5-10% idle, ~15-20% during operation
```

#### Memory Issues
```bash
# Check memory
free -h

# Expected: ~50MB RAM for application
```

#### Slow Response
```bash
# Check network latency
ping 10.0.0.234

# Check if SD card is slow (re-image if needed)
sudo iotop
```

---

## 🔧 Maintenance

### Regular Maintenance

#### Weekly
```bash
# Check service status
sudo systemctl status garage-door.service

# Review logs for errors
sudo journalctl -u garage-door.service --since "1 week ago" | grep -i error

# Test door sensor and relay
python3 ~/garage/test_hardware.py  # Create simple test script
```

#### Monthly
```bash
# Update system
sudo apt update && sudo apt upgrade -y

# Update Python packages
cd ~/garage
source venv/bin/activate
pip install --upgrade -r requirements.txt

# Restart service
sudo systemctl restart garage-door.service

# Check disk space
df -h

# Clean old logs
sudo journalctl --vacuum-time=30d
```

#### Quarterly
```bash
# Review security logs
sudo journalctl -u garage-door.service | grep -E "Failed|Lockout|CSRF"

# Rotate credentials
# Generate new SECRET_KEY and PASSWORD
python3 -c "import secrets; print(secrets.token_hex(32))"

# Update .env file
nano ~/garage/.env

# Restart service
sudo systemctl restart garage-door.service
```

### Backups

#### Backup Configuration
```bash
# Create backup directory
mkdir -p ~/backups

# Backup application files
tar -czf ~/backups/garage-backup-$(date +%Y%m%d).tar.gz \
  -C ~/garage \
  main.py .env requirements.txt *.md

# Backup to remote server (optional)
scp ~/backups/garage-backup-*.tar.gz user@backup-server:/backups/
```

#### Restore from Backup
```bash
# Extract backup
tar -xzf ~/backups/garage-backup-20251012.tar.gz -C ~/garage-restore/

# Copy files
cp ~/garage-restore/* ~/garage/

# Restart service
sudo systemctl restart garage-door.service
```

### Updates

#### Update Application Code
```bash
# Pull latest from git
cd ~/garage
git pull origin main

# Or transfer updated files via SCP
scp main.py raspi@10.0.0.234:~/garage/

# Install new dependencies (if requirements.txt changed)
source venv/bin/activate
pip install -r requirements.txt

# Restart service
sudo systemctl restart garage-door.service

# Verify
sudo systemctl status garage-door.service
```

#### Update System
```bash
# Update Raspberry Pi OS
sudo apt update
sudo apt upgrade -y
sudo apt autoremove -y

# Reboot if kernel updated
sudo reboot
```

---

## 📊 Monitoring

### System Monitoring

#### Real-Time Logs
```bash
# Follow service logs
sudo journalctl -u garage-door.service -f

# Filter for specific events
sudo journalctl -u garage-door.service -f | grep -E "Door|Alert|Failed"
```

#### Resource Usage
```bash
# CPU and memory
top -p $(pgrep -f "python3.*main.py")

# Network connections
sudo netstat -tulpn | grep 3070

# Disk I/O
sudo iotop -p $(pgrep -f "python3.*main.py")
```

#### System Health
```bash
# Check temperature
vcgencmd measure_temp

# Check power supply voltage
vcgencmd get_throttled

# Result should be: throttled=0x0 (no throttling)
```

### Discord Monitoring

All important events are automatically sent to Discord:
- 🚗 Door activations
- ⚠️ Security events (failed logins, lockouts)
- 🔔 Door left open alerts
- ❌ System errors

### Log Analysis

```bash
# Count events by type
sudo journalctl -u garage-door.service --since "1 week ago" | \
  grep -E "Door|Failed|Lockout" | \
  cut -d':' -f4- | \
  sort | uniq -c | sort -nr

# Failed login attempts by IP
sudo journalctl -u garage-door.service | \
  grep "Failed Login" | \
  grep -oP 'IP: `\K[^`]+' | \
  sort | uniq -c | sort -nr

# Door activation frequency
sudo journalctl -u garage-door.service | \
  grep "Door Activated" | \
  wc -l
```

---

## 💡 Technologies & Concepts

This project integrates several modern technologies and programming concepts:

### Web Framework
- **FastAPI** - Modern, fast web framework for building APIs with Python
  - Automatic OpenAPI documentation
  - Type hints and validation
  - Async request handling

### Hardware Integration
- **GPIO Programming** - Direct hardware control using RPi.GPIO
  - Relay control for garage door activation
  - Magnetic sensor reading for door state detection
- **Embedded Systems** - Running production web server on Raspberry Pi 3B

### Async Programming
- **Python asyncio** - Non-blocking operations for:
  - Door state monitoring (background task)
  - Discord webhook notifications
  - Web request handling

### Security Implementation
- **Authentication** - Session-based login system
- **Rate Limiting** - SlowAPI for brute-force protection
- **CSRF Protection** - Tokens for cross-site request forgery prevention
- **IP Detection** - CloudFlare header parsing for real client IPs

### External Integrations
- **Discord Webhooks** - Real-time notifications via httpx
- **CloudFlare Tunnel** - Secure remote access with automatic HTTPS

### DevOps & Deployment
- **Systemd Services** - Linux daemon management
- **Environment Variables** - python-dotenv for secure configuration
- **Virtual Environments** - Isolated Python dependencies

### Frontend Development
- **Responsive Design** - Mobile-first CSS with animations
- **Real-time Updates** - JavaScript fetch API with auto-refresh
- **Progressive Enhancement** - Works without JavaScript for basic functions

### State Management
- **Background Monitoring** - Continuous door state tracking
- **Event-Driven Alerts** - Time-based notification system
- **Session Persistence** - Server-side session management

---

## 📄 Files Reference

### Project Structure

```
garage/
├── main.py          # Entrypoint (systemd runs this)
├── app.py           # FastAPI app factory: routes, rate limits, lockout, door monitor
├── config.py        # Settings from .env
├── netutil.py       # Real client IP / HTTPS detection (proxy trust)
├── db.py            # SQLite schema
├── accounts.py      # Users + password hashing
├── sessions.py      # Server-side trusted-device sessions
├── passkeys.py      # WebAuthn (py_webauthn)
├── camera.py        # ffmpeg MJPEG hub
├── door.py          # GPIO relay + sensor
├── alerts.py        # Discord webhook
├── templates.py     # HTML pages
├── manage.py        # Admin CLI
├── static/          # app.css, app.js
├── tests/           # pytest suite
├── garage.db        # created at runtime (do not commit)
└── .env             # configuration (do not commit)
```

### Configuration Files

#### `.env`
```bash
RP_ID="..."                # Passkey hostname
RP_ORIGIN="https://..."    # Passkey origin
TRUSTED_PROXY_IPS="..."    # cloudflared host IP
USERNAME="..."             # First account (bootstrap)
PASSWORD="..."             # First account password (bootstrap)
DISCORD_WEBHOOK_URL="..."  # Discord webhook for alerts
```

#### `requirements.txt`
```
fastapi                    # Web framework
uvicorn[standard]          # ASGI server
starlette                  # Web toolkit
python-dotenv              # Environment variable loading
httpx                      # HTTP client for Discord
slowapi                    # Rate limiting
rpi-lgpio                  # GPIO control (Pi 3/4/5 compatible)
webauthn                   # Passkeys
itsdangerous               # Session security
python-multipart           # Form data parsing
```

#### Systemd Service
Location: `/etc/systemd/system/garage-door.service`

---

## 🔐 Security Best Practices

### Recommended Security Measures

1. **Change Default Credentials**
   ```bash
   # Generate strong password
   openssl rand -base64 32

   # Update .env file
   nano ~/garage/.env
   ```

2. **Use HTTPS Only**
   - Access via CloudFlare Tunnel (automatic HTTPS)
   - Or set up Let's Encrypt on local network
   - Set `https_only=True` in main.py line 43

3. **Firewall Configuration**
   ```bash
   # Allow only from specific IPs
   sudo iptables -A INPUT -p tcp --dport 3070 -s YOUR_HOME_IP -j ACCEPT
   sudo iptables -A INPUT -p tcp --dport 3070 -j DROP
   sudo netfilter-persistent save
   ```

4. **Disable SSH Password Auth**
   ```bash
   # Edit SSH config
   sudo nano /etc/ssh/sshd_config

   # Set:
   PasswordAuthentication no
   PubkeyAuthentication yes

   # Restart SSH
   sudo systemctl restart ssh
   ```

5. **Keep System Updated**
   ```bash
   # Auto-update (optional)
   sudo apt install unattended-upgrades
   sudo dpkg-reconfigure -plow unattended-upgrades
   ```

6. **Monitor Failed Access**
   ```bash
   # Check failed login attempts
   sudo journalctl -u garage-door.service | \
     grep "Failed" | tail -20
   ```

7. **Use CloudFlare Access**
   - Add extra authentication layer
   - Require email verification
   - Geo-restrict access

---

## 🆘 Support & Contributing

### Getting Help

- 📖 **Documentation**: Read all `.md` files in project
- 🔍 **Logs**: Check `sudo journalctl -u garage-door.service`
- 💬 **Issues**: Report bugs with log output
- 📧 **Contact**: [Your contact info]

### Contributing

Contributions welcome! Please:
1. Fork the repository
2. Create feature branch
3. Test thoroughly on Raspberry Pi
4. Submit pull request with description

---

## 📝 License

This project is licensed under the MIT License.

---

## ⚠️ Disclaimer

**USE AT YOUR OWN RISK**

This software controls physical hardware (garage door). The authors are not responsible for:
- Property damage
- Security breaches
- Injury or accidents
- Malfunction or errors

**Always test thoroughly before production use!**

**Ensure proper safety measures:**
- Door sensors working correctly
- Emergency manual override accessible
- Proper wiring and insulation
- Regular maintenance checks

---

## 📜 Version History

### v1.0.0 (2025-10-12)
- ✨ Initial release
- 🔐 Enterprise security features
- 🔔 Door monitoring with Discord alerts
- 🌐 CloudFlare Tunnel support
- 📱 Responsive web UI
- 🚀 Systemd service integration

---

## 🎯 Quick Start Summary

```bash
# 1. Flash Raspberry Pi OS and SSH in
ssh raspi@10.0.0.234

# 2. Transfer project files
scp -r garage/* raspi@10.0.0.234:~/garage/

# 3. Install dependencies
cd ~/garage
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 4. Configure .env
nano .env
# Add SECRET_KEY, USERNAME, PASSWORD, DISCORD_WEBHOOK_URL

# 5. Wire hardware
# GPIO 17 → Relay → Garage door button terminals
# GPIO 27 → Door sensor → GND

# 6. Deploy as service
sudo cp garage-door.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now garage-door.service

# 7. Access web interface
# Local: http://10.0.0.234:3070
# Remote: https://yoururl.here (after CloudFlare setup)

# 8. Test and monitor
sudo journalctl -u garage-door.service -f
```

---

## 📞 Emergency Procedures

### Power Failure
- Service auto-starts on boot (systemd)
- Door monitoring resumes automatically
- Sessions cleared (re-login required)

### Internet Outage
- Local network access still works (http://10.0.0.234:3070)
- CloudFlare tunnel unavailable
- Discord alerts will fail (queued/lost)

### Hardware Failure
- **Relay failure**: Use manual button on garage opener
- **Pi failure**: Use garage remote or wall button
- **Power failure**: Garage door manually operable

### Security Breach
```bash
# 1. Immediately change credentials
nano ~/garage/.env

# 2. Restart service
sudo systemctl restart garage-door.service

# 3. Review logs for unauthorized access
sudo journalctl -u garage-door.service | grep -E "Login|Trigger"

# 4. Block suspicious IPs
sudo iptables -A INPUT -s SUSPICIOUS_IP -j DROP

# 5. Rotate Discord webhook
# Create new webhook in Discord
# Update .env with new URL
```

---

**Built with ❤️ by Steven Olsen**

*Secure • Reliable • Open Source*
