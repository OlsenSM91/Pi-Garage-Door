# Alert Photos Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Door-event Discord alerts carry a webcam photo; other alerts unchanged.

**Architecture:** `Alerter.send` gains an optional JPEG it posts as a multipart attachment. A small app helper `send_door_alert` waits (optional), grabs `camera.snapshot()`, and sends; door-event call sites use it (trigger paths in the background).

**Tech Stack:** FastAPI, httpx, pytest/pytest-asyncio.

**Spec:** docs/superpowers/specs/2026-12-13-alert-photos-design.md

## Global Constraints
- An alert is never dropped or delayed beyond its intended delay because of the camera: snapshot timeout 3 s; any camera error → text-only.
- `allowed_mentions: {"parse": []}` on every Discord post.
- Setting `ALERT_PHOTO_DELAY` (float seconds, default 15).
- Security/account alerts send no photo.

## Review Focus
1. Camera raises or hangs → alert still sent, text-only (Task 2 `test_door_alert_camera_error_still_sends`, `test_door_alert_snapshot_none_still_sends`).
2. No camera configured (FakeDoor dev mode) → text-only (Task 2 `test_door_alert_without_camera`).
3. Button press must return immediately, not wait the 15 s (Task 2 `test_trigger_returns_before_delayed_alert`).
4. Background task garbage-collected mid-flight → tasks kept in a set (Task 2, same test).
5. Discord rejects multipart (wrong field names) → live check in Task 3.

---

### Task 1: Alerter photo attachment + setting

**Files:** Modify `alerts.py`, `config.py`; Test `tests/test_alert_photos.py`

**Interfaces:** Produces `Alerter.send(message: str, photo: bytes | None = None)`; `Settings.alert_photo_delay: float = 15.0` (env `ALERT_PHOTO_DELAY`).

- [ ] Step 1: failing tests: `test_alerter_attaches_photo_as_multipart` (fake httpx client captures `data`/`files`: `files["files[0]"] == ("garage.jpg", b"JPEG", "image/jpeg")`, `json.loads(data["payload_json"])["allowed_mentions"] == {"parse": []}`); `test_alerter_without_photo_posts_json`; `test_alert_photo_delay_setting` (default 15.0, env "5" → 5.0).
- [ ] Step 2: run → FAIL. Step 3: implement. Step 4: run → PASS. Step 5: commit `feat: Discord alerts can attach a camera photo`.

### Task 2: Door alerts with photos

**Files:** Modify `app.py`, `tests/conftest.py` (RecordingAlerter records photos); Test `tests/test_alert_photos.py`

**Interfaces:** Consumes Task 1. Produces `async def send_door_alert(alerter, camera, message: str, delay: float = 0.0) -> None` in `app.py`.

- [ ] Step 1: failing tests: `test_door_alert_attaches_snapshot`; `test_door_alert_without_camera`; `test_door_alert_camera_error_still_sends`; `test_door_alert_snapshot_none_still_sends`; `test_door_alert_waits_delay` (delay elapses before snapshot); `test_trigger_alert_has_photo` (settings delay 0, fake camera → "Activated" message recorded with photo); `test_trigger_returns_before_delayed_alert` (delay 5 → response returns, no Activated message yet); `test_login_alert_has_no_photo`.
- [ ] Step 2: FAIL. Step 3: implement helper; monitor uses `await send_door_alert(...)`; trigger success/failure use background tasks kept in `app.state` set. Step 4: PASS + full suite. Step 5: commit `feat: camera photos on door alerts`.

### Task 3: Deploy + live check
- [ ] `ops/deploy.sh` → "Deployed" in Discord; Steven presses the button → ~15 s later an "Activated" alert with photo arrives. Merge to main + push.
