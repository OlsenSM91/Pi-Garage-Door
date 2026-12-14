"""HTML pages. Styling lives in static/app.css, behavior in static/app.js."""
from html import escape

LOGO_SVG = """<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" aria-hidden="true">
<rect x="2" y="3" width="20" height="17" rx="1.5" stroke="#22C55E" stroke-width="1.75"/>
<line x1="2" y1="8.5" x2="22" y2="8.5" stroke="#22C55E" stroke-width="1.5"/>
<line x1="2" y1="13" x2="22" y2="13" stroke="#22C55E" stroke-width="1.5"/>
<circle cx="12" cy="18" r="1.25" fill="#22C55E"/></svg>"""

EYE_SVG = """<svg id="iconShow" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
<svg id="iconHide" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="display:none"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>"""

LOCK_SVG = """<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#475569" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="flex-shrink:0;margin-top:1px" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>"""


def _page(title: str, body_class: str, body: str, data: dict[str, str] | None = None) -> str:
    attrs = "".join(f' data-{k}="{escape(v)}"' for k, v in (data or {}).items())
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="#0F172A">
<title>{escape(title)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/static/app.css">
</head>
<body class="{body_class}"{attrs}>
{body}
<script src="/static/app.js"></script>
</body>
</html>"""


def login_page(rp_id: str, error: str | None = None, username: str = "") -> str:
    err = f'<div class="error" role="alert">{escape(error)}</div>' if error else ""
    body = f"""<div class="card">
  <div class="brand">
    <div class="logo">{LOGO_SVG.format(s=30)}</div>
    <h1>Garage Control</h1>
    <p>Sign in to continue</p>
  </div>
  {err}
  <div id="pkSection" hidden>
    <button type="button" class="btn btn-primary" id="pkBtn">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="15" r="4"/><path d="M10.85 12.15 19 4"/><path d="m18 5 2 2"/><path d="m15 8 2 2"/></svg>
      <span>Sign in with passkey</span>
    </button>
    <div class="divider">or</div>
    <button type="button" class="btn btn-secondary" id="pwReveal">Use password instead</button>
  </div>
  <form action="/login" method="post" id="pwForm">
    <div class="field">
      <label for="username">Username</label>
      <input type="text" id="username" name="username" required autocomplete="username webauthn"
             autocapitalize="none" placeholder="Your username" value="{escape(username)}">
    </div>
    <div class="field">
      <label for="password">Password</label>
      <div class="pw-wrap">
        <input type="password" id="password" name="password" required autocomplete="current-password" placeholder="Your password">
        <button type="button" class="pw-toggle" id="pwBtn" aria-label="Show password">{EYE_SVG}</button>
      </div>
    </div>
    <button type="submit" class="btn btn-primary">Sign In</button>
  </form>
  <div class="notice">{LOCK_SVG}<p>Rate limiting &amp; brute-force protection active. Max 5 failed attempts before 15-minute lockout.</p></div>
</div>"""
    data = {"rp-id": rp_id}
    if error:
        data["show-password"] = "1"
    return _page("Garage Control", "page-login", body, data)


def _topbar(display_name: str, csrf_token: str) -> str:
    return f"""<header class="topbar">
  <div class="topbar-left">
    <div class="logo-wrap">{LOGO_SVG.format(s=20)}</div>
    <div><h1>Garage Control</h1><div class="who">{escape(display_name)}</div></div>
  </div>
  <div class="topbar-right">
    <a href="/settings" class="btn-chip" aria-label="Settings">Settings</a>
    <form action="/logout" method="post" class="inline-form">
      <input type="hidden" name="csrf_token" value="{escape(csrf_token)}">
      <button type="submit" class="btn-chip danger">Sign Out</button>
    </form>
  </div>
</header>"""


SPIN_SVG = """<svg class="spin" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#475569" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg>"""


ENROLL_BANNER = """<div class="banner" id="enrollBanner">
  <h2>Trust this phone?</h2>
  <p>Add a passkey so you never type a password here again. Next time, just use Face ID or your fingerprint.</p>
  <div class="row">
    <button type="button" class="btn btn-primary" id="enrollBtn">Add passkey</button>
    <button type="button" class="btn btn-secondary" id="enrollDismiss">Not now</button>
  </div>
</div>"""


def control_page(csrf_token: str, display_name: str, show_enroll: bool = False, rp_id: str = "") -> str:
    banner = ENROLL_BANNER if show_enroll else ""
    body = f"""{_topbar(display_name, csrf_token)}
<main>
  <div class="stack">
    {banner}
    <div id="sCard" class="status-card state-loading" role="status" aria-live="polite" aria-atomic="true">
      <div class="s-icon" id="sIcon">{SPIN_SVG}</div>
      <div class="s-info">
        <span class="s-badge" id="sBadge">Checking</span>
        <div class="s-title" id="sTitle">Door Status</div>
        <div class="s-hint" id="sHint">Please wait&hellip;</div>
      </div>
    </div>
    <div class="camera" id="camPanel" role="img" aria-label="Live garage camera">
      <img id="camImg" alt="Live garage camera" hidden>
      <span class="cam-label">Live</span>
      <div class="cam-msg" id="camMsg">Connecting to camera&hellip;</div>
    </div>
    <form id="tForm" action="/trigger" method="post">
      <input type="hidden" name="csrf_token" value="{escape(csrf_token)}">
      <button type="submit" id="tBtn" class="btn btn-primary btn-trigger"><span>Activate Door</span></button>
    </form>
  </div>
</main>
<div id="toast" class="toast" role="alert" aria-atomic="true" aria-live="polite"></div>
<footer>Trusted on this device &nbsp;&middot;&nbsp; All actions monitored</footer>"""
    return _page("Garage Control", "page-app page-control", body, {"csrf": csrf_token, "rp-id": rp_id})


def _fmt(ts: str | None) -> str:
    if not ts:
        return "never"
    from datetime import datetime

    try:
        dt = datetime.fromisoformat(ts).astimezone()
    except ValueError:
        return ts
    hour = dt.hour % 12 or 12
    return f"{dt:%b} {dt.day}, {dt.year} {hour}:{dt:%M} {'AM' if dt.hour < 12 else 'PM'}"


def settings_page(
    csrf_token: str,
    display_name: str,
    credentials: list,
    sessions: list,
    current_session_id: int,
    passkeys_available: bool,
    rp_origin: str,
    device_label,
    rp_id: str = "",
) -> str:
    csrf = escape(csrf_token)
    pk_items = []
    for c in credentials:
        pk_items.append(f"""<div class="item">
  <div class="meta">
    <div class="name">{escape(c["label"])}</div>
    <div class="detail">Added {escape(_fmt(c["created_at"]))} &middot; Last used {escape(_fmt(c["last_used_at"]))}</div>
    <form method="post" action="/settings/passkeys/{c["id"]}/rename" class="rename" hidden>
      <input type="hidden" name="csrf_token" value="{csrf}">
      <input type="text" name="label" maxlength="60" value="{escape(c["label"])}" aria-label="Passkey name">
      <button class="btn-chip" type="submit">Save</button>
    </form>
  </div>
  <button type="button" class="btn-chip js-rename">Rename</button>
  <form method="post" action="/settings/passkeys/{c["id"]}/delete" class="js-confirm" data-confirm="Remove this passkey? That device will need your password next time.">
    <input type="hidden" name="csrf_token" value="{csrf}">
    <button class="btn-chip danger" type="submit">Remove</button>
  </form>
</div>""")
    pk_html = "".join(pk_items) or '<div class="empty">No passkeys yet.</div>'
    if passkeys_available:
        add = '<button type="button" class="btn btn-primary" id="addPasskey">Add a passkey on this device</button>'
    else:
        add = (f'<div class="empty">Passkeys only work at <a href="{escape(rp_origin)}">{escape(rp_origin)}</a>, '
               f"not on this local address.</div>")

    sess_items = []
    for s in sessions:
        this = s["id"] == current_session_id
        tag = '<span class="pill">This device</span>' if this else ""
        sess_items.append(f"""<div class="item"><div class="meta">
  <div class="name">{escape(device_label(s["user_agent"]))}{tag}</div>
  <div class="detail">Signed in with {escape(s["auth_method"])} &middot; Last active {escape(_fmt(s["last_seen_at"]))} &middot; {escape(s["ip"])}</div>
</div></div>""")
    others = len(sessions) > 1
    revoke = (f"""<form method="post" action="/settings/sessions/revoke-others" class="js-confirm" data-confirm="Sign out every other device?">
  <input type="hidden" name="csrf_token" value="{csrf}">
  <button class="btn btn-secondary" type="submit">Sign out other devices</button>
</form>""" if others else "")

    body = f"""{_topbar(display_name, csrf_token)}
<main>
  <div class="stack">
    <a href="/" class="btn-chip" style="align-self:flex-start">&larr; Back</a>
    <section class="panel">
      <h2>Passkeys</h2>
      <p class="sub">Sign in with Face ID, fingerprint, or your screen lock. Passkeys sync to your other devices through iCloud Keychain or Google Password Manager.</p>
      {pk_html}
      <div style="margin-top:12px">{add}</div>
    </section>
    <section class="panel">
      <h2>Signed-in devices</h2>
      <p class="sub">Devices stay trusted for 30 days after their last use (180 days at most).</p>
      {"".join(sess_items)}
      <div style="margin-top:12px">{revoke}</div>
    </section>
  </div>
</main>
<div id="toast" class="toast" role="alert" aria-atomic="true" aria-live="polite"></div>"""
    return _page("Settings · Garage Control", "page-app page-settings", body, {"csrf": csrf_token, "rp-id": rp_id})
