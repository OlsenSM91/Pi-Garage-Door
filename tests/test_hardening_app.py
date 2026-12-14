from conftest import csrf_of
from test_passkeys import register, soft, wife_id, anon  # noqa: F401  (fixtures)


def test_healthz_ok_without_auth(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert "no-store" in r.headers["cache-control"]


def test_get_logout_does_not_revoke(authed_client):
    r = authed_client.get("/logout", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert authed_client.get("/status").status_code == 200


def test_post_logout_requires_csrf(authed_client):
    assert authed_client.post("/logout", data={"csrf_token": "x"}).status_code == 403
    assert authed_client.get("/status").status_code == 200


def test_post_logout_revokes(authed_client, csrf):
    r = authed_client.post("/logout", data={"csrf_token": csrf}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert authed_client.get("/status").status_code == 401


def test_post_logout_without_session_goes_to_login(client):
    r = client.post("/logout", data={"csrf_token": "x"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_signout_is_a_post_form(authed_client):
    html = authed_client.get("/").text
    assert 'action="/logout" method="post"' in html and 'href="/logout"' not in html


def test_non_ascii_csrf_is_403(authed_client, door):
    assert authed_client.post("/trigger", data={"csrf_token": "é"}).status_code == 403
    assert door.pulses == 0


def test_html_pages_not_cacheable(authed_client):
    for p in ("/", "/settings"):
        assert "no-store" in authed_client.get(p).headers["cache-control"], p


def test_login_page_not_cacheable(client):
    assert "no-store" in client.get("/login").headers["cache-control"]


def test_malformed_passkey_response_is_401(authed_client, csrf, anon, soft, app):  # noqa: F811
    register(authed_client, csrf, soft)
    opts = anon.post("/webauthn/login/begin").json()
    body = soft.get(opts)
    body["response"] = "x"
    r = anon.post("/webauthn/login/finish", json=body)
    assert r.status_code == 401
    assert sum(len(v) for v in app.state.lockout.failures.values()) == 1
