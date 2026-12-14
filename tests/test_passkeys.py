import pytest

from accounts import get_user_by_username
from conftest import ORIGIN, RP_ID, TUNNEL, login
from passkeys import ChallengeStore, delete_credential, guess_device_label, list_credentials
from softauthn import SoftAuthenticator


@pytest.fixture
def soft():
    return SoftAuthenticator(RP_ID, ORIGIN)


@pytest.fixture
def wife_id(app_conn):
    return get_user_by_username(app_conn, "wife").id


@pytest.fixture
def anon(app):
    from fastapi.testclient import TestClient

    return TestClient(app, base_url=ORIGIN, client=("10.0.0.160", 50001), headers=TUNNEL)


def register(c, csrf, soft, label="Wife iPhone"):
    opts = c.post("/webauthn/register/begin", headers={"X-CSRF-Token": csrf}).json()
    r = c.post("/webauthn/register/finish", json={"credential": soft.create(opts), "label": label},
               headers={"X-CSRF-Token": csrf})
    return opts, r


def passkey_login(c, soft, **kw):
    opts = c.post("/webauthn/login/begin").json()
    return c.post("/webauthn/login/finish", json=soft.get(opts, **kw))


def test_register_then_sign_in_with_passkey(authed_client, csrf, anon, soft, app_conn, wife_id):
    opts, r = register(authed_client, csrf, soft)
    sel = opts["authenticatorSelection"]
    assert sel["residentKey"] == "required" and sel["userVerification"] == "required"
    assert opts["rp"]["id"] == RP_ID
    assert r.status_code == 200, r.text
    creds = list_credentials(app_conn, wife_id)
    assert len(creds) == 1 and creds[0]["label"] == "Wife iPhone"

    lo = anon.post("/webauthn/login/begin").json()
    assert lo.get("allowCredentials", []) == [] and lo["userVerification"] == "required"
    fin = anon.post("/webauthn/login/finish", json=soft.get(lo))
    assert fin.status_code == 200 and fin.json() == {"ok": True, "redirect": "/"}
    assert "Secure" in fin.headers["set-cookie"]
    assert anon.get("/status").status_code == 200


def test_register_excludes_existing_credentials(authed_client, csrf, soft):
    register(authed_client, csrf, soft)
    opts = authed_client.post("/webauthn/register/begin", headers={"X-CSRF-Token": csrf}).json()
    assert len(opts["excludeCredentials"]) == 1


def test_challenge_single_use(authed_client, csrf, anon, soft):
    register(authed_client, csrf, soft)
    lo = anon.post("/webauthn/login/begin").json()
    body = soft.get(lo)
    assert anon.post("/webauthn/login/finish", json=body).status_code == 200
    from conftest import csrf_of
    anon.post("/logout", data={"csrf_token": csrf_of(anon)})
    assert anon.post("/webauthn/login/finish", json=body).status_code == 401


def test_wrong_origin_rejected(authed_client, csrf, anon, soft, app):
    register(authed_client, csrf, soft)
    soft.origin = "https://evil.example"
    r = passkey_login(anon, soft)
    assert r.status_code == 401
    assert sum(len(v) for v in app.state.lockout.failures.values()) == 1


def test_login_with_deleted_credential_rejected(authed_client, csrf, anon, soft, app_conn, wife_id):
    register(authed_client, csrf, soft)
    cred = list_credentials(app_conn, wife_id)[0]
    assert delete_credential(app_conn, wife_id, cred["id"])
    r = passkey_login(anon, soft)
    assert r.status_code == 401 and "no longer registered" in r.json()["detail"]


def test_register_requires_csrf(authed_client):
    assert authed_client.post("/webauthn/register/begin").status_code == 403
    assert authed_client.post("/webauthn/register/begin", headers={"X-CSRF-Token": "nope"}).status_code == 403


def test_register_requires_login(client):
    assert client.post("/webauthn/register/begin", headers={"X-CSRF-Token": "x"}).status_code == 401


def test_passkey_endpoints_refuse_plain_http(lan_client):
    r = lan_client.post("/webauthn/login/begin")
    assert r.status_code == 400 and "https://garage.example.com" in r.json()["detail"]


def test_login_begin_never_locks_out(client):
    for _ in range(10):
        client.post("/webauthn/login/begin")
    assert login(client).status_code == 303


def test_password_login_without_passkey_prompts_enroll(client):
    assert login(client).headers["location"] == "/?enroll=1"


def test_password_login_with_passkey_skips_enroll(authed_client, csrf, soft, anon):
    register(authed_client, csrf, soft)
    assert login(anon).headers["location"] == "/"


def test_lan_password_login_never_prompts_enroll(lan_client):
    assert login(lan_client).headers["location"] == "/"


def test_enroll_banner_shown(authed_client):
    assert 'id="enrollBanner"' in authed_client.get("/?enroll=1").text
    assert 'id="enrollBanner"' not in authed_client.get("/").text


def test_passkey_added_alert(authed_client, csrf, soft, alerter):
    register(authed_client, csrf, soft)
    assert any("Passkey added" in m and "wife" in m and "Wife iPhone" in m for m in alerter.messages)


def test_passkey_login_alert_not_sent_for_password_bypass(authed_client, csrf, anon, soft, alerter):
    register(authed_client, csrf, soft)
    alerter.messages.clear()
    passkey_login(anon, soft)
    assert not any("Password login" in m for m in alerter.messages)


def test_label_defaults_from_user_agent(authed_client, csrf, soft, app_conn, wife_id):
    opts = authed_client.post("/webauthn/register/begin", headers={"X-CSRF-Token": csrf}).json()
    authed_client.post("/webauthn/register/finish", json={"credential": soft.create(opts), "label": ""},
                       headers={"X-CSRF-Token": csrf, "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)"})
    assert list_credentials(app_conn, wife_id)[0]["label"] == "iPhone"


def test_guess_device_label():
    assert guess_device_label("Mozilla/5.0 (Linux; Android 15; Pixel 9)") == "Android phone"
    assert guess_device_label("Mozilla/5.0 (Windows NT 10.0; Win64; x64)") == "Windows PC"
    assert guess_device_label("") == "Passkey"


def test_challenge_store_expires():
    from datetime import datetime, timedelta, timezone

    t = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    store = ChallengeStore(lambda: t[0], ttl=300)
    cid = store.put(b"c", None)
    t[0] += timedelta(seconds=301)
    assert store.pop(cid) is None


def test_app_pages_expose_rp_id_for_passkey_js(authed_client):
    # static/app.js compares location.hostname to data-rp-id before offering passkeys
    for path in ("/?enroll=1", "/settings"):
        assert 'data-rp-id="garage.example.com"' in authed_client.get(path).text, path
