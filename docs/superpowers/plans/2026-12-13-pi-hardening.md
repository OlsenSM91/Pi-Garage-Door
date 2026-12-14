# Pi Hardening and Self-Updating Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the garage Pi self-maintaining (OS + Python updates with Discord reporting and rollback), run the app as an unprivileged sandboxed user, cut attack surface, and fix the deferred review minors.

**Architecture:** App code gains `/healthz` and small security fixes. A stdlib-only `ops/` package holds `notify.py` (Discord reports for OS updates and boots) and `release.py` (build-test-swap-healthcheck-rollback for both deploys and weekly dependency upgrades). `ops/install.sh` idempotently configures the Pi (user, dirs, units, apt, sshd, services, firewall files). Rollout is supervised over SSH.

**Tech Stack:** Python 3.13 (Pi) / 3.11 (local tests), stdlib only for `ops/`, bash, systemd, nftables, unattended-upgrades.

**Spec:** `docs/superpowers/specs/2026-12-13-pi-hardening-updates-design.md`

## Global Constraints

- Repo is public: no real hostname (use `garage.example.com`), no secrets. LAN subnet `10.0.0.0/24` and cloudflared host `10.0.0.160` are OK.
- Paths: code `/opt/garage/releases/<YYYYMMDD-HHMMSS>/`, symlink `/opt/garage/current`; state `/var/lib/garage` (`garagedoor`, 700); env `/etc/garage/garage.env` (`root:garagedoor`, 640). Keep newest 3 releases.
- Service user `garagedoor`: system user, `/usr/sbin/nologin`, no password, groups `gpio video`, never in sudoers.
- `ops/*.py` use only the Python stdlib (they run as root with `/usr/bin/python3`, outside the app venv).
- Every Discord post includes `"allowed_mentions": {"parse": []}`. Silent when nothing happened.
- Reboot time `03:30`; `apt-daily-upgrade.timer` moved to `02:30` (RandomizedDelaySec 10m). Weekly Python job Sunday `04:30`, `Persistent=true`.
- Health = `systemctl is-active garage-door` AND `GET http://127.0.0.1:3070/healthz` → 200 within 60 s.
- Firewall first applied with a 120 s auto-revert; `nftables.service` enabled only after confirmation.
- Never run `install.sh`, firewall, upgrades or reboots automatically from CI or timers — rollout only, by hand.

## Review Focus

1. **Weekly job runs while a deploy is in progress (or twice)** → second run waits/exits; never two releases swapping at once. (Task 5 `test_release_lock_prevents_concurrent_runs`)
2. **PyPI unreachable / pip fails mid-build** → partial release deleted, current untouched, one Discord warning, no restart. (Task 5 `test_build_failure_leaves_current_untouched`)
3. **Rollback target missing** (only one release exists and the new one is unhealthy) → keep trying to restart the new one is wrong; must restore the previous `current` target recorded before swap; if none, report loudly. (Task 5 `test_unhealthy_first_release_reports_without_rollback_target`)
4. **unattended-upgrades log rotated or empty / run had no upgrades** → no Discord message, no crash. (Task 4 `test_no_message_when_nothing_upgraded`, `test_missing_log_is_silent`)
5. **Boot with Wi-Fi slow to connect** → boot notifier retries the webhook for up to 5 min instead of failing silently. (Task 4 `test_boot_notify_retries_webhook`)

---

## File Structure

| File | Responsibility |
|---|---|
| `app.py` | + `/healthz`, POST `/logout`, HTML no-store, csrf byte compare |
| `passkeys.py` | malformed `response` → PasskeyError |
| `camera.py` | shielded stop, `aclosing` snapshot |
| `alerts.py` | `allowed_mentions`, `sanitize()` for untrusted strings |
| `templates.py`, `static/app.js` | sign-out as POST form |
| `requirements.txt`, `requirements-dev.txt` | capped version ranges |
| `ops/discord.py` | stdlib webhook client (`post(url, content, retries, delay)`) |
| `ops/notify.py` | CLI: `os-updates`, `boot` |
| `ops/release.py` | CLI: `--from DIR [--upgrade-deps]`; build/test/swap/health/rollback/prune/report |
| `ops/deploy.sh` | from PC: `git archive HEAD` → Pi temp dir → `sudo python3 <tree>/ops/release.py --from <tmp>` |
| `ops/install.sh` | one-time/idempotent Pi configuration |
| `ops/files/...` | systemd units, apt confs, sshd drop-in, nftables.conf, garage-manage wrapper |
| `tests/test_ops_*.py` | ops tests (run locally and on Pi) |

---

### Task 1: App security fixes and `/healthz`

**Files:** Modify `app.py`, `passkeys.py`, `templates.py`, `static/app.js`; Test `tests/test_hardening_app.py`

**Interfaces:**
- `GET /healthz` → 200 `{"ok": true}`, `Cache-Control: no-store`, no auth, never touches GPIO/camera.
- `POST /logout` (form `csrf_token`) revokes session → 303 `/login`. `GET /logout` → 303 `/` with no state change (old bookmarks harmless). Topbar "Sign Out" becomes `<form method="post" action="/logout">` with hidden `csrf_token`.
- `check_csrf(session, token)` compares UTF-8 bytes (`hmac.compare_digest(a.encode(), b.encode())`).
- All `HTMLResponse`s (login, control, settings) carry `Cache-Control: private, no-store`.
- `verify_authentication`: if `credential.get("response")` is not a dict → `PasskeyError("Malformed passkey response")`.

- [ ] **Step 1: Failing tests**

```python
def test_healthz_ok_without_auth(client): r = client.get("/healthz"); assert r.status_code == 200 and r.json() == {"ok": True} and "no-store" in r.headers["cache-control"]
def test_get_logout_does_not_revoke(authed_client): authed_client.get("/logout"); assert authed_client.get("/status").status_code == 200
def test_post_logout_requires_csrf(authed_client): assert authed_client.post("/logout", data={"csrf_token": "x"}).status_code == 403
def test_post_logout_revokes(authed_client, csrf): r = authed_client.post("/logout", data={"csrf_token": csrf}, follow_redirects=False); assert r.headers["location"] == "/login" and authed_client.get("/status").status_code == 401
def test_non_ascii_csrf_is_403(authed_client): assert authed_client.post("/trigger", data={"csrf_token": "é"}).status_code == 403
def test_html_pages_not_cacheable(authed_client, client): for p in ("/", "/settings"): assert "no-store" in authed_client.get(p).headers["cache-control"]
def test_malformed_passkey_response_is_401(anon...): post /webauthn/login/finish with {"rawId": "<registered id>", "response": "x"} after begin → 401, failure counted
```
Existing tests that call `GET /logout` (`test_logout_revokes_session`, settings/passkey helpers) switch to `POST /logout` with csrf.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** full suite → PASS. **Step 5:** commit `fix: healthz, POST logout, no-store pages, strict csrf/passkey input`

### Task 2: Camera robustness and safe Discord content

**Files:** Modify `camera.py`, `alerts.py`, `app.py` (wrap untrusted strings); Test `tests/test_hardening_misc.py`

**Interfaces:**
- `CameraHub._stop_process()` body runs via `await asyncio.shield(self._do_stop())` so cancellation of the idle task cannot skip `kill()`.
- `CameraHub.snapshot()` uses `contextlib.aclosing(self.frames())`.
- `alerts.sanitize(text: str, limit: int = 64) -> str` — removes backticks, CR/LF, `@` → `@​`, truncates with `…`.
- `Alerter.send` posts `{"content": ..., "allowed_mentions": {"parse": []}}`.
- `app.py`: "Username tried" uses `sanitize(username)`.

- [ ] **Step 1: Failing tests**

```python
def test_sanitize_strips_markup(): assert sanitize("a`b\nc@everyone" + "x"*100).startswith("abc@​everyone") and len(sanitize("x"*100)) <= 64
async def test_alerter_disables_mentions(monkeypatch): capture httpx post json → json["allowed_mentions"] == {"parse": []}
def test_failed_login_alert_sanitizes_username(client, alerter): 4 failed logins with username "@everyone`\nx" → alert contains "@​everyone" and no newline inside the username
async def test_snapshot_releases_viewer(): hub with FAKE; await hub.snapshot(); assert hub._viewers == 0
async def test_stop_survives_cancellation(): start hub, call idle stop task and cancel it mid-stop; assert process exited (returncode not None) within 5 s
```
- [ ] **Step 2–4:** FAIL → implement → full suite PASS. **Step 5:** commit `fix: camera stop/snapshot robustness; safe Discord content`

### Task 3: Capped dependency ranges

**Files:** Modify `requirements.txt`, `requirements-dev.txt`; Create `tests/test_requirements.py`

- [ ] **Step 1: Failing test** `test_every_requirement_has_upper_bound`: parse `requirements.txt`; each non-comment line has a `<` bound (except none). `test_dev_requirements_include_runtime`: dev file has `-r requirements.txt`.
- [ ] **Step 2:** FAIL. **Step 3:** write ranges per spec §7: `fastapi>=0.136,<1`, `uvicorn[standard]>=0.46,<1`, `starlette>=1.0,<2`, `python-dotenv>=1.2,<2`, `httpx>=0.28,<1`, `slowapi>=0.1.9,<0.2`, `rpi-lgpio>=0.6,<1; platform_machine=="aarch64"`, `python-multipart>=0.0.20,<0.1`, `webauthn>=3.0.1,<4`. Dev: `-r requirements.txt` + `pytest>=8,<10`, `pytest-asyncio>=0.23,<2`, `cryptography>=42`, `cbor2>=5,<7` (rpi-lgpio marker keeps Windows installs working).
- [ ] **Step 4:** fresh local venv `py -3 -m venv .venv-latest && .venv-latest/Scripts/pip install -r requirements-dev.txt && .venv-latest/Scripts/pytest -q` → PASS with newest in-range versions (proves upgrade path). Then PASS on `.venv` too.
- [ ] **Step 5:** commit `build: cap dependency ranges below next major`

### Task 4: `ops/discord.py` and `ops/notify.py`

**Files:** Create `ops/__init__.py`, `ops/discord.py`, `ops/notify.py`, `tests/test_ops_notify.py`, `tests/data/uu-*.log`

**Interfaces:**
- `discord.read_webhook(env_path="/etc/garage/garage.env") -> str | None` (parses `KEY=value`/quoted).
- `discord.post(url, content, retries=1, delay=5.0, opener=urllib.request.urlopen) -> bool` — JSON body with `allowed_mentions`; retries on URLError/5xx; returns success.
- `notify.parse_last_run(log_text: str) -> RunSummary(upgraded: list[str], errors: list[str], nothing: bool)` — last run starts at the last line containing `Starting unattended upgrades script`; upgraded from `Packages that will be upgraded: a b c`; errors from lines with ` ERROR `; `nothing` when "No packages found that can be upgraded".
- `notify.os_updates_message(summary, reboot_required: bool) -> str | None` — None if nothing upgraded and no errors. Package list shows first 12, then `(+N more)`. Reboot line: "🔁 Reboot scheduled for 03:30".
- `notify.boot_message(healthy: bool, kernel: str, now: datetime) -> str`.
- CLI: `notify.py os-updates [--log PATH] [--reboot-file PATH] [--env PATH]`; `notify.py boot [--health-url URL] [--wait 120] [--env PATH]` (boot posts with `retries=30, delay=10`).

- [ ] **Step 1: Failing tests** (fixtures: `uu-upgraded.log` with two runs (older one with different pkgs), `uu-nothing.log`, `uu-error.log`):

```python
def test_parses_only_last_run(): s = parse_last_run(read("uu-upgraded.log")); assert s.upgraded == ["libc6", "linux-image-rpi-2712", "openssl"] and not s.errors
def test_no_message_when_nothing_upgraded(): assert os_updates_message(parse_last_run(read("uu-nothing.log")), False) is None
def test_missing_log_is_silent(tmp_path): assert notify.main(["os-updates", "--log", str(tmp_path/"none.log"), ...], post=fake) == 0 and fake.calls == []
def test_reboot_line_added(): assert "Reboot scheduled for 03:30" in os_updates_message(summary, True)
def test_error_reported(): assert "OS update problem" in os_updates_message(parse_last_run(read("uu-error.log")), False)
def test_long_list_truncated(): 30 pkgs → "(+18 more)"
def test_post_sends_allowed_mentions(): fake opener captures body → json["allowed_mentions"] == {"parse": []}
def test_boot_notify_retries_webhook(): opener fails 3 times then succeeds → post(..., retries=5, delay=0) is True and 4 calls
def test_read_webhook_parses_quotes(tmp_path): 'DISCORD_WEBHOOK_URL="https://x"' → "https://x"
def test_boot_message_unhealthy(): "isn't responding" in boot_message(False, "6.18", now)
```
- [ ] **Step 2–4:** FAIL → implement → PASS. **Step 5:** commit `feat(ops): Discord notifications for OS updates and boots`

### Task 5: `ops/release.py`

**Files:** Create `ops/release.py`, `tests/test_ops_release.py`

**Interfaces (all paths injectable for tests via a `Layout(root, state_dir)` dataclass and a `Runner` protocol):**
- `Layout(root=Path("/opt/garage"), state=Path("/var/lib/garage"))` → `releases`, `current` (symlink), `lockfile = root/".release.lock"`, `notified = state/"pydeps-notified.json"`.
- `class Runner(Protocol)`: `run(cmd: list[str], cwd: Path | None = None, user: str | None = None) -> CompletedProcess`; `healthy(timeout: float) -> bool`; `restart() -> None`; `post(msg: str) -> None`. `SystemRunner` implements with subprocess/`systemctl`/urllib/`ops.discord`.
- `build_release(layout, src: Path, runner, upgrade: bool, constraints: Path | None) -> Path` — copies tree (excluding `.git`, `venv`, `.venv*`, `__pycache__`) into `releases/<ts>`, creates venv with `/usr/bin/python3 -m venv`, installs `-r requirements-dev.txt` (with `-U` if upgrade; with `-c constraints` if given and not upgrade), writes `requirements.lock` = `pip freeze --exclude-editable` filtered to runtime packages (exclude names only in dev reqs), `chown -R root:garagedoor`, `chmod -R g+rX,o-rwx`. On any failure: delete the partial dir, raise `ReleaseError(stage, detail)`.
- `run_tests(release, runner) -> tuple[bool, str]` — `pytest -q -p no:cacheprovider` as user `garagedoor` with `HOME` and `TMPDIR` set to a fresh temp dir; returns (ok, last summary line).
- `activate(layout, release, runner) -> bool` — atomically repoint `current` (`os.symlink` to tmp name + `os.replace`), `runner.restart()`, `runner.healthy(60)`; on failure repoint to previous target (if any), restart, return False.
- `prune(layout, keep=3)` — never deletes the active target.
- `major_updates(release_python, runner) -> list[tuple[name, current, latest]]` — `pip list --outdated --format=json` entries whose latest major > current major (for 0.x: latest minor > cap); filter against `notified` file so each is posted once.
- `main(argv, runner=SystemRunner(), layout=Layout()) -> int` with `--from DIR`, `--upgrade-deps`, `--no-tests` (first install only, still health-checked). Uses `fcntl.flock` on `lockfile` (non-blocking → exit 0 with "another release is running").
- Messages: deploy success "🚀 Deployed <sha or 'local'> (tests passed)"; upgrade success "🐍 Python packages updated: a 1→2, … (tests passed)"; skipped "⚠️ Python update skipped: tests failed (<summary>)"; build failure "⚠️ Python update/deploy failed at <stage>: <detail[:200]>"; rollback "❌ … rolled back: app didn't come up"; no-change upgrade → silent. SHA from `<src>/.git-sha` file if present (deploy.sh writes it).

- [ ] **Step 1: Failing tests** with `FakeRunner` (records commands; scripted outcomes for pip/pytest/health) and `tmp_path` layout; venv creation stubbed by FakeRunner writing a fake `bin/python`:

```python
def test_deploy_creates_release_and_swaps(tmp_path): main(["--from", src]) == 0; current → releases/<ts>; restart called; post "Deployed"
def test_upgrade_with_identical_freeze_is_silent(): freeze equals current lock → new release dir removed, no restart, no post
def test_tests_fail_skips_swap(): pytest rc=1 → current unchanged, release removed, post "skipped: tests failed"
def test_build_failure_leaves_current_untouched(): pip rc=1 → current unchanged, no partial dir, post contains "failed at install"
def test_unhealthy_rolls_back(): healthy() False first, True after rollback → current → previous, post "rolled back"
def test_unhealthy_first_release_reports_without_rollback_target(): no previous current → post contains "no previous release", rc != 0
def test_prune_keeps_three_and_active(): 5 releases, active is oldest → active kept + newest 3 kept? (rule: keep newest 3 plus active)
def test_release_lock_prevents_concurrent_runs(): hold flock, main() returns 0 without building
def test_major_updates_reported_once(): outdated fastapi 0.168→1.0 → posted once; second run → not posted
def test_deploy_uses_lock_as_constraints(): pip install cmd contains "-c", <current>/requirements.lock
```
(`fcntl` is POSIX-only: tests that need it are skipped on Windows and run on the Pi in Task 7; lock logic isolated in `_acquire_lock()` with a Windows no-op stub for local runs.)
- [ ] **Step 2–4:** FAIL → implement → PASS. **Step 5:** commit `feat(ops): release builder with test gate, health check and rollback`

### Task 6: Pi configuration files, `install.sh`, `deploy.sh`

**Files:** Create `ops/install.sh`, `ops/deploy.sh`, `ops/files/garage-door.service`, `ops/files/garage-boot-notify.service`, `ops/files/garage-pydeps-update.{service,timer}`, `ops/files/apt-daily-upgrade.timer.d/10-garage.conf`, `ops/files/apt-daily-upgrade.service.d/10-garage-notify.conf`, `ops/files/52garage-unattended`, `ops/files/20auto-upgrades`, `ops/files/10-garage-hardening.conf` (sshd), `ops/files/nftables.conf`, `ops/files/garage-manage`, `ops/files/firewall-try.sh`; Test `tests/test_ops_files.py`

**Contents (exact values):**
- `garage-door.service`: spec §2 list verbatim; `ExecStart=/opt/garage/current/venv/bin/python /opt/garage/current/main.py`; `Environment=PYTHONUNBUFFERED=1`.
- `garage-boot-notify.service`: `Type=oneshot`, `After=network-online.target garage-door.service`, `Wants=network-online.target`, `ExecStart=/usr/bin/python3 /opt/garage/current/ops/notify.py boot`, `WantedBy=multi-user.target`.
- `garage-pydeps-update.timer`: `OnCalendar=Sun *-*-* 04:30`, `Persistent=true`, `RandomizedDelaySec=15m`. Service: `Type=oneshot`, `ExecStart=/usr/bin/python3 /opt/garage/current/ops/release.py --from /opt/garage/current --upgrade-deps`, `TimeoutStartSec=45min`.
- apt timer drop-in: `[Timer]\nOnCalendar=\nOnCalendar=*-*-* 02:30\nRandomizedDelaySec=10m`. apt service drop-in: `[Service]\nExecStartPost=-/usr/bin/python3 /opt/garage/current/ops/notify.py os-updates`.
- `52garage-unattended`: Origins-Pattern for the four origins (`origin=Debian,codename=${distro_codename}`, `…-security`, `…-updates`, `origin=Raspberry Pi Foundation,codename=${distro_codename}`), `Automatic-Reboot "true"`, `Automatic-Reboot-WithUsers "true"`, `Automatic-Reboot-Time "03:30"`, `Remove-Unused-Kernel-Packages "true"`, `Remove-Unused-Dependencies "true"`, `Dpkg::Options {"--force-confdef";"--force-confold";}`.
- sshd: `PermitRootLogin no`.
- `nftables.conf`: spec §4; variables `define LAN = 10.0.0.0/24`.
- `firewall-try.sh`: `nft -f /etc/nftables.conf && (sleep 120; [ -e /run/garage-fw-ok ] || nft flush ruleset) &` ; confirm with `touch /run/garage-fw-ok`.
- `garage-manage`: `exec sudo -u garagedoor /opt/garage/current/venv/bin/python /opt/garage/current/manage.py --db /var/lib/garage/garage.db "$@"` (manage.py must also load `/etc/garage/garage.env` if readable).
- `install.sh` (root, idempotent, `set -euo pipefail`, steps logged): create user/group; dirs + perms; migrate `~garage/garage/.env` → `/etc/garage/garage.env` (adds `DB_PATH=/var/lib/garage/garage.db`) if absent; copy `garage.db*` to `/var/lib/garage` if absent (after stopping old service); install unit/conf files; `apt-get install -y unattended-upgrades nftables`; services off (`systemctl disable --now` + mask rpcbind.{service,socket}, nfs-blkmap; disable --now avahi-daemon.{service,socket}, bluetooth); remote-desktop purge with `apt-get -s purge` guard (abort purge if any `raspberrypi-ui-mods|rpd-*|task-*` would be removed → mask instead); `sshd -t && systemctl reload ssh`; install `/usr/local/bin/garage-manage`; `systemctl daemon-reload`; enable `garage-boot-notify`, `garage-pydeps-update.timer`. Does NOT touch the firewall (separate supervised step) and does NOT run upgrades.
- `deploy.sh [host]` (default `garagepi`): writes `.git-sha`, `git archive HEAD | ssh host 'd=$(mktemp -d); tar x -C $d; echo <sha> > $d/.git-sha; sudo /usr/bin/python3 $d/ops/release.py --from $d; rc=$?; rm -rf $d; exit $rc'`.

- [ ] **Step 1: Failing tests** (`tests/test_ops_files.py`): unit file has every §2 hardening key; `ExecStart` path; apt conf contains all four origins and `03:30`; nftables has `policy drop`, `10.0.0.0/24`, ports 22 and 3070 only; sshd has `PermitRootLogin no`; `bash -n` passes for both scripts (skip if no bash); install.sh never contains `nft -f` or `full-upgrade`.
- [ ] **Step 2–4:** FAIL → write files → PASS. **Step 5:** commit `feat(ops): Pi install script, units, apt/sshd/firewall configs, deploy script`

### Task 7: Supervised rollout (live Pi)

- [ ] **Step 1: Tests on the Pi:** copy repo tree to a temp dir; `python3 -m venv` there; `pip install -r requirements-dev.txt`; `pytest -q` → all PASS on aarch64/3.13 (including POSIX-only lock test).
- [ ] **Step 2: Backup:** `sudo tar czf /root/garage-pre-hardening-<date>.tgz /home/garage/garage /etc/systemd/system/garage-door.service`.
- [ ] **Step 3: First release + install:** stream tree to Pi; `sudo bash <tmp>/ops/install.sh` → then `sudo python3 <tmp>/ops/release.py --from <tmp>` (tests gate) → `systemctl is-active garage-door` active; `ps -o user= -C python3` shows `garagedoor`; `garage-manage list` shows both users + Steven's passkey.
- [ ] **Step 4: Verify app through tunnel:** `/healthz` 200; unauth `/camera/snapshot` 401; LAN `/login` 200; Steven confirms passkey sign-in + camera on his phone. Check `journalctl -u garage-door` for sandbox denials (GPIO/camera). If a hardening key breaks GPIO/camera: remove only that key, ledger it, redeploy.
- [ ] **Step 5: Firewall:** copy `nftables.conf` → `/etc/nftables.conf`; run `firewall-try.sh`; from PC (new SSH connection) `touch /run/garage-fw-ok`; check tunnel `/healthz` (via Cloudflare) 200 and `nmap`-free check: `nc -zv 10.0.0.110 111` refused. Then `systemctl enable nftables`.
- [ ] **Step 6: OS catch-up:** `sudo apt-get update && sudo apt-get -y full-upgrade` (log to file; report counts), then `sudo systemctl start apt-daily-upgrade` is NOT needed; manually run `python3 /opt/garage/current/ops/notify.py os-updates` → Discord shows package summary (+ reboot line). Reboot: `sudo systemctl reboot`; wait; Discord boot message arrives; door state unchanged (sensor + snapshot); `uname -r` new kernel.
- [ ] **Step 7: Python update job:** `sudo systemctl start garage-pydeps-update.service`; `journalctl -u garage-pydeps-update` → tests passed, swapped, healthy; Discord "🐍 Python packages updated …". Run again → silent.
- [ ] **Step 8: Timers:** `systemctl list-timers` shows apt-daily-upgrade ~02:30 and pydeps Sunday 04:30. `unattended-upgrade --dry-run -d` lists all four origins as allowed.
- [ ] **Step 9: Cleanup note:** leave `~/garage` (stopped, disabled — the old unit is replaced) and `~/garage.bak-20261213` for one week; tell Steven how to remove them. Docs: README "Operations" section (deploy, garage-manage, update schedule, emergency desktop, firewall, rollback). Commit `docs: operations`.
