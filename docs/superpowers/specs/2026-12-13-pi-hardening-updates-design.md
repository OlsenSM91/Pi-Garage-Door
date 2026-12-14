# Garage Pi: Hardening and Self-Updating — Design

Date: 2026-12-13
Project 1 of 4 (then: Discord alert photos → camera open/closed verification → UI redesign).

## Intent

The Pi (Raspberry Pi 5, Debian 13 "trixie", Wi-Fi `wlan0` 10.0.0.110/24, headless in the garage) exists only to run the garage door app. Steven manages it over SSH and only uses the desktop in rare emergencies. He wants it to **look after itself**: stay fully patched, reboot when an update requires it, run nothing the garage doesn't need, and tell him on Discord what it did. The GPIO relay already survives reboots without triggering the door (tested by Steven).

## Security check (2026-12-13)

Read-only intrusion check before hardening found no sign of compromise: remote-access packages (RealVNC, wayvnc, Pi Connect) were installed at OS image build (2026-04-20) and never enabled; `vnc` is their nologin system user; only `root` (no SSH keys) and `garage` (one key: Steven's PC) can log in; all 32 retained SSH logins came from 10.0.0.160 with 0 failures; no extra sudoers, cron jobs, unpackaged units or executables; security-critical packages pass `dpkg --verify`. Seven non-critical files differ from package checksums; six last changed at image build (before Steven set the Pi up), the seventh (Pi 4 boot file `start4db.elf`, unused on Pi 5) at its package install on setup day; the full upgrade replaces them.

## Current state (measured 2026-12-13)

- 462 pending apt upgrades; package lists last refreshed 2026-12-12; `unattended-upgrades` not installed.
- 26 outdated Python packages in `~/garage/venv` (e.g. FastAPI 0.136.1 → 0.168.0). `requirements.txt` is unpinned except `webauthn==3.0.1`.
- sshd: key-only (`PasswordAuthentication no`), but `PermitRootLogin without-password`.
- Running but unneeded: `lightdm` (desktop), `rpcbind` + `nfs-blkmap` (port 111 on all interfaces), `avahi-daemon`, `bluetooth`.
- No firewall (empty nftables ruleset).
- `garage-door.service` runs as user `garage`, which has `NOPASSWD: ALL` sudo; no systemd sandboxing.
- apt origins: `o=Debian,n=trixie`, `o=Debian,n=trixie-security`, `o=Debian,n=trixie-updates`, `o=Raspberry Pi Foundation,n=trixie`.

## Goals

1. Automatic OS updates from all four origins, with automatic reboot at night when required.
2. Discord notifications: what was updated, reboot scheduled, Pi back up after reboot, app healthy.
3. Weekly self-update of Python dependencies inside safe version limits, gated by the test suite and a live health check, with automatic rollback.
4. Remove attack surface: unused network services off, remote-desktop software removed, no root SSH, firewall. The local desktop stays (Steven's emergency tool: monitor + keyboard + mouse).
5. The internet-facing app runs without any path to root.
6. Fix the deferred minor findings from the passkey/camera review.

## Non-goals

- Camera photos in alerts, CV door verification, UI redesign (projects 2–4).
- Auto-deploying app code from GitHub (rejected: makes the public GitHub account a remote control for the door).
- Automatic major-version upgrades of Python packages (reported, not installed).
- Changing Steven's own SSH account (`garage`, passwordless sudo) — it's his admin account.
- Off-site backups, monitoring dashboards.

## Anti-goals

- The door becoming unreachable because of an automated update (a broken venv left in place, a firewall locking out SSH, the app not starting after reboot without anyone being told).
- Discord noise: no message when nothing happened (no "0 packages updated" daily spam).
- Reboots in the daytime.
- Locking Steven out of SSH.

## Approaches considered

**OS updates:** Debian `unattended-upgrades` (chosen; standard, handles dpkg locking, conffile prompts, reboot-required). A custom cron `apt full-upgrade` would re-implement it less safely.

**Python dependencies:**
- A. Dependabot PRs + CI, Steven merges and deploys. Safe but not hands-off.
- **B. Weekly on-Pi self-update with test gate and automatic rollback (chosen by Steven).**
- C. Auto-merge + Pi pulls `main` nightly. Rejected: GitHub account compromise = door compromise.

## Design

### 1. Dedicated service user (my call — biggest security win)

- New system user `garagedoor` (no login shell, no password, no sudo), groups `gpio`, `video`.
- App moves to `/opt/garage` owned by `root:garagedoor`, mode 750; code read-only to the app. Layout: `/opt/garage/releases/<YYYYMMDD-HHMMSS>/` (code + its own `venv/` + `requirements.lock`), `/opt/garage/current` → active release (symlink). Keep the newest 3 releases. Writable state in `/var/lib/garage` (owned `garagedoor`, 700): `garage.db*`. lgpio's notify FIFO needs a writable working directory → `WorkingDirectory=/var/lib/garage`.
- `.env` moves to `/etc/garage/garage.env` (`root:garagedoor`, 640). App reads it via systemd `EnvironmentFile=` (plus `load_dotenv()` remains harmless if absent). `DB_PATH=/var/lib/garage/garage.db`.
- The current `~/garage/garage.db` (accounts, passkeys, sessions) is migrated, so no one re-enrolls.
- `manage.py` usage becomes: `sudo -u garagedoor /opt/garage/current/venv/bin/python /opt/garage/current/manage.py ...`; a wrapper `/usr/local/bin/garage-manage` hides this.
- `~/garage` is left as-is (stopped) for one week as rollback, then removed manually; `~/garage.bak-20261213` likewise.

### 2. systemd unit hardening (`/etc/systemd/system/garage-door.service`)

`User=garagedoor`, `Group=garagedoor`, `SupplementaryGroups=gpio video`, `EnvironmentFile=/etc/garage/garage.env`, `WorkingDirectory=/var/lib/garage`, `ExecStart=/opt/garage/current/venv/bin/python /opt/garage/current/main.py`, `Restart=always`, `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ReadWritePaths=/var/lib/garage`, `ProtectHome=yes`, `PrivateTmp=yes`, `ProtectKernelTunables/Modules/Logs=yes`, `ProtectControlGroups=yes`, `RestrictNamespaces=yes`, `LockPersonality=yes`, `RestrictRealtime=yes`, `RestrictSUIDSGID=yes`, `CapabilityBoundingSet=` (empty), `DeviceAllow=` not used (needs `/dev/gpiochip*`, `/dev/video*`; rely on group permissions; `PrivateDevices` must stay off). `SystemCallFilter=@system-service`. Builder verifies the app (GPIO, camera via ffmpeg subprocess, SQLite) works under each restriction; drop any restriction that breaks GPIO/camera and record why.

### 3. Attack-surface removal

- **Desktop stays enabled** (decided with Steven): his emergency access is a monitor, keyboard and mouse plugged into the Pi showing the desktop. The desktop has no network listeners; physical access is already full trust.
- **Remote-desktop software removed** (Steven never uses it): `apt purge realvnc-vnc-server wayvnc rpi-connect rpi-connect-lite` — unless the purge would remove a desktop metapackage (check with `apt -s purge` first); in that case `systemctl mask` their system and global user units instead and record it.
- Disable + mask: `rpcbind.service`, `rpcbind.socket`, `nfs-blkmap.service`; disable: `avahi-daemon.service`/`.socket`, `bluetooth.service`. (`garagepi5.local` mDNS name stops resolving; Steven's SSH config uses the IP.)
- `/etc/ssh/sshd_config.d/10-hardening.conf`: `PermitRootLogin no` (key/password auth settings unchanged). Validate with `sshd -t` before reload.

### 4. Firewall (nftables, `/etc/nftables.conf`, `nftables.service` enabled)

- `inet filter input` policy drop: accept `lo`, `ct state established,related`, ICMP/ICMPv6 essentials (incl. IPv6 ND), TCP 22 and 3070 from `10.0.0.0/24` only. IPv6: accept only link-local ND/ICMPv6; no inbound TCP.
- Output/forward: accept (no change).
- **Lockout protection:** first application uses a timed auto-revert (apply; if not confirmed by a second SSH command within 120 s, `nft flush ruleset` restores the previous empty state). Only after confirmation is `nftables.service` enabled.
- The cloudflared host (10.0.0.160) is inside the allowed subnet.
- Steven's only access paths (confirmed): SSH from the home LAN, and a local monitor/keyboard. No VPN, no off-LAN SSH, no IPv6 access, no VNC/Pi Connect.

### 5. OS auto-updates

- Install `unattended-upgrades`, `apt-listchanges` not needed.
- `/etc/apt/apt.conf.d/52garage-unattended`: `Origins-Pattern` for the four origins above; `Automatic-Reboot "true"`; `Automatic-Reboot-WithUsers "true"`; `Automatic-Reboot-Time "03:30"`; `Remove-Unused-Kernel-Packages "true"`; `Remove-Unused-Dependencies "true"`; `Dpkg::Options { "--force-confdef"; "--force-confold"; }`.
- `/etc/apt/apt.conf.d/20auto-upgrades`: `Update-Package-Lists "1"`, `Unattended-Upgrade "1"`, `AutocleanInterval "7"`.
- Default `apt-daily.timer` / `apt-daily-upgrade.timer` schedules kept (upgrade runs ~06:00 + random delay); the reboot itself waits until 03:30 the next night. (Builder may move `apt-daily-upgrade.timer` to ~02:30 via drop-in so a same-night reboot happens; my call: do this.)
- Initial catch-up of the 462 packages is done during rollout, manually, followed by a supervised reboot.

### 6. Discord notifications (`ops/notify.py`, stdlib only — runs as root outside the app venv)

Reads `DISCORD_WEBHOOK_URL` from `/etc/garage/garage.env`. Sends with `allowed_mentions: {"parse": []}`.

- **After each unattended-upgrades run** (`apt-daily-upgrade.service` drop-in `ExecStartPost=-/opt/garage/ops/notify.py os-updates`): parse the newest run in `/var/log/unattended-upgrades/unattended-upgrades.log` (+ `/var/log/dpkg.log` for versions). If packages were upgraded: "🛠️ Updated N packages: a, b, c… (+k more)". If `/var/run/reboot-required` exists: "🔁 Reboot scheduled for 03:30 (kernel/firmware update)". If nothing was upgraded: no message. If unattended-upgrades reported errors: "⚠️ OS update problem: <first error line>".
- **After boot** (`garage-boot-notify.service`, oneshot, `After=network-online.target garage-door.service`, `Wants=network-online.target`): waits up to 120 s for `http://127.0.0.1:3070/healthz` to return 200, then "✅ Pi rebooted at HH:MM — garage app is up (kernel X.Y)". If not healthy: "❌ Pi rebooted but the garage app isn't responding".

### 7. Python dependency self-update

- **Version limits:** `requirements.txt` becomes ranges capped below the next major version, starting from the versions currently known-good, e.g. `fastapi>=0.136,<1`, `uvicorn[standard]>=0.46,<1`, `starlette>=1,<2`, `webauthn>=3.0.1,<4`, `slowapi>=0.1.9,<0.2`, `httpx>=0.28,<1`, `python-dotenv>=1.2,<2`, `python-multipart>=0.0.20,<0.1`, `rpi-lgpio>=0.6,<1`. (0.x packages are capped at the next 0.y where upstream treats minors as breaking — builder decides per package from changelogs; FastAPI 0.x minors are allowed.) `requirements.lock` (output of `pip freeze`) records the exact versions currently running.
- **Releases, not bare venvs** (see §1 layout). One shared routine, `ops/release.py`, is used by both code deploys and the weekly dependency job:
  `release.py --from <dir>` builds `/opt/garage/releases/<ts>/` from a source tree, creates its venv (`pip install -r requirements.txt` + dev reqs), runs the test gate, swaps `current`, restarts, health-checks, and rolls back to the previous release on failure. It writes `requirements.lock` (`pip freeze`) into the release. **The lock lives only on the Pi** (gitignored) — it records what is actually running.
- **Code deploys (manual, from Steven's PC or this assistant):** `ops/deploy.sh` streams `git archive HEAD` over SSH into a temp dir on the Pi and runs `sudo /opt/garage/current/ops/release.py --from <tmp>` (falls back to the new tree's own `ops/release.py` on first install). Never automatic. Code deploys install with the running release's `requirements.lock` as pip constraints (`-c`), so a deploy changes code, not dependency versions (unless `requirements.txt` itself changed); dependency upgrades only happen in the weekly job.
- **Weekly dependency job:** `release.py --from /opt/garage/current --upgrade-deps` — same code, fresh venv with the newest versions inside the limits; if the resulting `pip freeze` equals the current release's lock, it discards the build silently.
- **Tests ship to the Pi** (`/opt/garage/tests`, `requirements-dev.txt`) so the gate runs against the real platform (Python 3.13, aarch64). The test suite already fakes GPIO and the camera.
- **Weekly job:** `garage-pydeps-update.timer` (Sunday 04:30, `Persistent=true`), `garage-pydeps-update.service` (root) runs `ops/update_python_deps.py`:
  1. `release.py --from /opt/garage/current --upgrade-deps` builds a new release with the newest versions within limits.
  2. If its `pip freeze` equals the current release's `requirements.lock` → delete it, exit silently.
  3. Run `pytest -q` in the new release (as `garagedoor`, temp DB). Fail → delete, Discord "⚠️ Python update skipped: tests failed (<summary>)", exit.
  4. Swap `current`, `systemctl restart garage-door`, poll `/healthz` up to 60 s, and require `systemctl is-active`.
  5. Unhealthy → point `current` back, restart, Discord "❌ Python update rolled back: app didn't come up". Healthy → Discord "🐍 Python packages updated: fastapi 0.136.1→0.168.0, … (tests passed)". Code deploys report "🚀 Deployed <git short sha>" the same way.
  6. Also report (once per new version, remembered in `/var/lib/garage/pydeps-notified.json`) any available **major** upgrades outside the limits: "ℹ️ Major update available: X 1.x → 2.0 (not installed)".
- Pip downloads over HTTPS from PyPI only; no `--pre`.

### 8. `/healthz` endpoint

Unauthenticated `GET /healthz` → `200 {"ok": true}` with `Cache-Control: no-store`. Reveals nothing (no door/camera state). Only used locally by the ops scripts, but harmless publicly.

### 9. Deferred review minors (fix with tests)

1. Malformed passkey body (`response` not a dict) → 401 PasskeyError, counted as failure, not 500.
2. Non-ASCII CSRF token → 403 (compare as bytes), alert still fires.
3. Camera idle-stop: shield process stop from cancellation so the kill fallback always runs.
4. `CameraHub.snapshot()` uses `contextlib.aclosing`.
5. Logout becomes `POST /logout` with CSRF; `GET /logout` shows the control page's sign-out form or redirects to `/` (no state change on GET).
6. HTML responses send `Cache-Control: private, no-store`.
7. Discord: `allowed_mentions: {"parse": []}` on every webhook post; attacker-supplied strings (username tried) stripped of backticks/newlines and truncated to 64 chars.

### 10. Repo layout additions

`ops/` (notify.py, update_python_deps.py, install.sh, nftables.conf, systemd units, apt confs, sshd drop-in, garage-manage wrapper), all placeholder-free (no real hostname; LAN subnet `10.0.0.0/24` is configurable at the top of `install.sh`). `install.sh` is idempotent and is how the Pi gets configured; it is run by hand over SSH, never automatically.

## Rollout (supervised, once)

1. Deploy code + `ops/` to `/opt/garage`; run `install.sh` (user, dirs, env migration, DB copy, units, sshd, services off, apt config). App restarts under `garagedoor`; verify login, passkey sign-in, door status, camera through the tunnel.
2. Firewall with timed auto-revert; confirm SSH and tunnel still work; enable.
3. `apt full-upgrade` of the 462 packages, then a supervised reboot; verify boot notification, app health, door state unchanged.
4. Trigger the Python update job once by hand; verify it updates, tests pass, Discord message arrives.

## Left to the builder

- Exact parsing of unattended-upgrades logs; message wording within the shapes above.
- Per-package version caps for 0.x packages.
- Which systemd sandboxing options GPIO/camera tolerate (record any dropped ones).
- Script language for install.sh (bash) vs. Python for ops tools (stdlib only).
