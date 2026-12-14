from conftest import TUNNEL, login
from sessions import revoke_all


def test_root_redirects_to_login(client):
    assert client.get("/", follow_redirects=False).headers["location"] == "/login"


def test_login_page_renders(client):
    r = client.get("/login")
    assert r.status_code == 200 and 'name="password"' in r.text


def test_password_login_via_tunnel_sets_secure_cookie(client):
    r = login(client)
    cookie = r.headers["set-cookie"]
    assert r.status_code == 303 and "gd_session=" in cookie and "Secure" in cookie and "HttpOnly" in cookie
    assert "samesite=lax" in cookie.lower()


def test_password_login_on_lan_sets_non_secure_cookie(lan_client):
    r = login(lan_client)
    assert r.status_code == 303 and "Secure" not in r.headers["set-cookie"]
    assert lan_client.get("/status").status_code == 200


def test_lan_peer_forging_https_header_gets_non_secure_cookie(lan_client):
    r = login(lan_client, headers={"X-Forwarded-Proto": "https"})
    assert "Secure" not in r.headers["set-cookie"]


def test_failed_login_rerenders_page_with_error(client):
    r = login(client, password="wrong")
    assert r.status_code == 401 and "Invalid" in r.text and "<form" in r.text


def test_password_login_alerts_with_display_name(client, alerter):
    login(client)
    assert any("Password login" in m and "wife" in m for m in alerter.messages)


def test_control_page_shows_user(authed_client):
    assert "wife" in authed_client.get("/").text


def test_trigger_requires_csrf(authed_client, door):
    assert authed_client.post("/trigger", data={"csrf_token": "bad"}).status_code == 403
    assert door.pulses == 0


def test_trigger_requires_login(client, door):
    assert client.post("/trigger", data={"csrf_token": "x"}).status_code == 401
    assert door.pulses == 0


def test_trigger_pulses_and_alerts_user(authed_client, door, alerter, csrf):
    assert authed_client.post("/trigger", data={"csrf_token": csrf}).status_code == 200
    assert door.pulses == 1
    assert any("wife" in m and "Activated" in m for m in alerter.messages)


def test_status_reports_door(authed_client, door):
    door.open = True
    assert authed_client.get("/status").json()["is_open"] is True


def test_status_401_when_session_revoked(authed_client, app_conn):
    revoke_all(app_conn, None)
    assert authed_client.get("/status").status_code == 401


def test_lockout_after_five_failures_same_ip(client):
    h = {**TUNNEL, "CF-Connecting-IP": "198.51.100.1"}
    for _ in range(5):
        login(client, password="x", headers=h)
    assert login(client, headers=h).status_code == 429


def test_lockout_is_per_real_client_ip(client):
    for _ in range(5):
        login(client, password="x", headers={**TUNNEL, "CF-Connecting-IP": "198.51.100.1"})
    ok = login(client, headers={**TUNNEL, "CF-Connecting-IP": "198.51.100.2"})
    assert ok.status_code == 303


def test_logout_revokes_session(authed_client, csrf):
    authed_client.post("/logout", data={"csrf_token": csrf})
    assert authed_client.get("/status").status_code == 401


def test_static_js_served(client):
    assert client.get("/static/app.js").status_code == 200


def test_uvicorn_shuts_down_promptly_with_open_streams():
    from app import UVICORN_OPTIONS

    assert UVICORN_OPTIONS["timeout_graceful_shutdown"] <= 5
    assert UVICORN_OPTIONS["proxy_headers"] is False and UVICORN_OPTIONS["port"] == 3070
