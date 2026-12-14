# Quiet Terminal Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restyle the three pages in the approved "Quiet Terminal" look and add Steven's 8 easter eggs.
**Architecture:** Server-rendered templates + plain CSS/JS (no build). Two small server changes (`/status.open_minutes`, hacker-handle login message); everything else is front-end.
**Tech Stack:** FastAPI templates in `templates.py`, `static/app.css`, `static/app.js`, new `static/eggs.js`; Playwright for browser checks.
**Spec:** docs/superpowers/specs/2026-12-13-quiet-terminal-design.md

## Global Constraints
- Accent `#6ee7a0`, background `#07090a`, system monospace stack; no external fonts/requests.
- Keep every element ID app.js uses (pkSection, pkBtn, pwForm, pwReveal, username, password, pwBtn, iconShow, iconHide, enrollBanner, enrollBtn, enrollDismiss, sCard, sIcon, sBadge, sTitle, sHint, camPanel, camImg, camMsg, tForm, tBtn, toast, addPasskey).
- Eggs never call /trigger, never alter door state display except the "bad feeling" subtitle, never call Discord.
- `prefers-reduced-motion`: no rain/glitch animation (short fade text instead).

## Review Focus
1. Door button/status must work identically (Playwright: trigger → toast; status polls).
2. Egg keyboard listeners must not fire while typing in username/password fields (Task 3 Playwright: typing "neo" in username → no rain).
3. Long-press on the prompt must not also be a 7-tap rain trigger or select text (Playwright).
4. Login page on LAN (no passkeys) still shows the password form (existing tests + Playwright).
5. Camera tile fullscreen tap still works; rain canvas must not intercept taps (`pointer-events: none`).

---

### Task 1: Server bits — `open_minutes` and hacker handles
**Files:** `app.py`; Test `tests/test_quiet_terminal.py`
**Interfaces:** Produces `/status` JSON key `open_minutes: int | None` (None when closed or unknown); `app.state.open_since: datetime | None` maintained by `monitor_door`.
- [ ] Failing tests: `test_status_open_minutes_none_when_closed`; `test_status_open_minutes_from_monitor_open_since` (set `app.state.open_since` 20 min ago, door open → 20); `test_hacker_handle_login_message` ("ZeroCool" → 401 page contains "Nice try, zerocool." and "attempts remaining"); `test_hacker_handle_still_counts_and_alerts` (lockout count increments).
- [ ] Implement; full suite; commit `feat: open duration in /status and hacker-handle login quip`.

### Task 2: Quiet Terminal markup + CSS
**Files:** `templates.py`, `static/app.css`, `static/app.js` (state wording only); Test `tests/test_quiet_terminal.py`
- [ ] Failing tests: `test_pages_load_no_external_fonts` (no "fonts.googleapis" on /login, /, /settings); `test_control_has_prompt_and_footer` (id="prompt" with "garage@home", id="footerMsg" "system nominal", body data-name=display name); `test_pages_include_eggs_script`; `test_theme_color`.
- [ ] Implement look per mockup; app.js status words CLOSED/OPEN + button label `[ OPEN ]`/`[ CLOSE ]`, open subtitle uses `open_minutes` (≥15 → "I have a bad feeling about this…").
- [ ] Full suite; commit `feat: Quiet Terminal look`.

### Task 3: Easter eggs (`static/eggs.js`)
**Files:** create `static/eggs.js`.
- [ ] Implement eggs 1, 2, 5, 10, 11, 13 per spec (9 lives in app.js, 6 server-side).
- [ ] Playwright run against local dev server (FakeDoor, CAMERA_FAKE) at 390×844 and 1280×800: screenshots of each page; type "neo" → canvas visible then gone; typing "neo" in username → no canvas; "hacktheplanet" → overlay; 7 taps on prompt → rain; long-press → HTP; force rabbit (`?rabbit=1` dev hook only when localhost) → tap → "Wake up, …"; set date override → May 4 class; trigger button → toast; no console errors except the banner.
- [ ] Commit `feat: nerd easter eggs`.

### Task 4: Review, deploy, verify, merge
- [ ] Final review (fresh reviewer); fix pass; `ops/deploy.sh`; tunnel check; merge + push.
