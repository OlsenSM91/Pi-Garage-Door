"""HTML pages. Styling lives in static/app.css, behavior in static/app.js."""
from html import escape

EYE_SVG = """<svg id="iconShow" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>
<svg id="iconHide" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="display:none"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>"""



def _prompt(path: str = "~", command: str = "") -> str:
    """The `garage@home:~$` prompt. Also an easter-egg trigger (see static/eggs.js)."""
    cmd = f" {escape(command)}" if command else ""
    return (f'<div class="prompt" id="prompt"><span class="ps1">garage@home:{escape(path)}$</span>'
            f'{cmd}<span class="cursor" aria-hidden="true"></span></div>')


FOOTER = '<footer><span id="footerMsg">system nominal</span><span id="rabbitLane"></span></footer>'


def _page(title: str, body_class: str, body: str, data: dict[str, str] | None = None) -> str:
    attrs = "".join(f' data-{k}="{escape(v)}"' for k, v in (data or {}).items())
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="#07090a">
<title>{escape(title)}</title>
<link rel="stylesheet" href="/static/app.css">
</head>
<body class="{body_class}"{attrs}>
{body}
<script src="/static/app.js"></script>
<script src="/static/eggs.js"></script>
</body>
</html>"""


def login_page(rp_id: str, error: str | None = None, username: str = "") -> str:
    err = f'<div class="error" role="alert">{escape(error)}</div>' if error else ""
    body = f"""<div class="card">
  <div class="brand">
    {_prompt("~", "login")}
    <p class="greet">// welcome back</p>
  </div>
  {err}
  <div id="pkSection" hidden>
    <button type="button" class="btn btn-primary" id="pkBtn">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="15" r="4"/><path d="M10.85 12.15 19 4"/><path d="m18 5 2 2"/><path d="m15 8 2 2"/></svg>
      <span>Use passkey</span>
    </button>
    <div class="divider">or</div>
    <button type="button" class="btn btn-secondary" id="pwReveal">Use password</button>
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
    <button type="submit" class="btn btn-primary">Sign in</button>
  </form>
  <p class="notice">// rate limited: 5 failed attempts, then a 15-minute lockout</p>
</div>
{FOOTER}"""
    data = {"rp-id": rp_id}
    if error:
        data["show-password"] = "1"
    return _page("Garage Control", "page-login", body, data)


def _topbar(display_name: str, csrf_token: str, path: str = "~") -> str:
    return f"""<header class="topbar">
  {_prompt(path)}
  <div class="topbar-right">
    <span class="who">{escape(display_name)}</span>
    <a href="/settings" class="btn-chip" aria-label="Settings">settings</a>
    <form action="/logout" method="post" class="inline-form">
      <input type="hidden" name="csrf_token" value="{escape(csrf_token)}">
      <button type="submit" class="btn-chip danger">sign out</button>
    </form>
  </div>
</header>"""


SPIN_SVG = """<svg class="spin" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="#3f5247" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg>"""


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
      <span class="s-badge" id="sBadge">checking</span>
      <div class="s-title" id="sTitle">&hellip;</div>
      <div class="s-hint" id="sHint">reading sensor</div>
    </div>
    <form id="tForm" action="/trigger" method="post">
      <input type="hidden" name="csrf_token" value="{escape(csrf_token)}">
      <button type="submit" id="tBtn" class="btn-trigger" aria-label="Activate garage door"><span>[ activate ]</span></button>
    </form>
    <div class="camera" id="camPanel" role="img" aria-label="Live garage camera">
      <img id="camImg" alt="Live garage camera" hidden>
      <span class="cam-label">live</span>
      <div class="cam-msg" id="camMsg">connecting to camera&hellip;</div>
    </div>
  </div>
</main>
<div id="toast" class="toast" role="alert" aria-atomic="true" aria-live="polite"></div>
{FOOTER}"""
    return _page("Garage Control", "page-app page-control", body,
                 {"csrf": csrf_token, "rp-id": rp_id, "name": display_name})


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

    body = f"""{_topbar(display_name, csrf_token, "~/settings")}
<main>
  <div class="stack">
    <a href="/" class="btn-chip back">&larr; cd ..</a>
    <section class="panel">
      <h2>## passkeys</h2>
      <p class="sub">Sign in with Face ID, fingerprint, or your screen lock. Passkeys sync to your other devices through iCloud Keychain or Google Password Manager.</p>
      {pk_html}
      <div style="margin-top:12px">{add}</div>
    </section>
    <section class="panel">
      <h2>## signed-in devices</h2>
      <p class="sub">Devices stay trusted for 30 days after their last use (180 days at most).</p>
      {"".join(sess_items)}
      <div style="margin-top:12px">{revoke}</div>
    </section>
  </div>
</main>
<div id="toast" class="toast" role="alert" aria-atomic="true" aria-live="polite"></div>
{FOOTER}"""
    return _page("Settings · Garage Control", "page-app page-settings", body,
                 {"csrf": csrf_token, "rp-id": rp_id, "name": display_name})
