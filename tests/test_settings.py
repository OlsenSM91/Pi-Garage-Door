import pytest
from fastapi.testclient import TestClient

from accounts import create_user, get_user_by_username
from conftest import ORIGIN, TUNNEL, csrf_of, login
from passkeys import list_credentials
from softauthn import SoftAuthenticator
from test_passkeys import register


@pytest.fixture
def soft():
    return SoftAuthenticator("garage.example.com", ORIGIN)


@pytest.fixture
def wife_id(app_conn):
    return get_user_by_username(app_conn, "wife").id


def new_client(app, port):
    return TestClient(app, base_url=ORIGIN, client=("10.0.0.160", port), headers=TUNNEL)


def test_settings_requires_login(client):
    assert client.get("/settings", follow_redirects=False).headers["location"] == "/login"


def test_settings_lists_passkeys_and_this_device(authed_client, csrf, soft):
    register(authed_client, csrf, soft, label="Wife <iPhone>")
    html = authed_client.get("/settings").text
    assert "Wife &lt;iPhone&gt;" in html and "This device" in html


def test_rename_label_truncated_to_60(authed_client, csrf, soft, app_conn, wife_id):
    register(authed_client, csrf, soft)
    cid = list_credentials(app_conn, wife_id)[0]["id"]
    r = authed_client.post(f"/settings/passkeys/{cid}/rename", data={"csrf_token": csrf, "label": "x" * 80},
                           follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/settings"
    assert list_credentials(app_conn, wife_id)[0]["label"] == "x" * 60


def test_delete_passkey_alerts(authed_client, csrf, soft, app_conn, wife_id, alerter):
    register(authed_client, csrf, soft)
    cid = list_credentials(app_conn, wife_id)[0]["id"]
    r = authed_client.post(f"/settings/passkeys/{cid}/delete", data={"csrf_token": csrf}, follow_redirects=False)
    assert r.status_code == 303 and list_credentials(app_conn, wife_id) == []
    assert any("Passkey removed" in m and "wife" in m for m in alerter.messages)


def test_cannot_delete_other_users_passkey(app, authed_client, csrf, soft, app_conn, wife_id):
    register(authed_client, csrf, soft)
    cid = list_credentials(app_conn, wife_id)[0]["id"]
    create_user(app_conn, "steven", "Steven", "pw")
    steven = new_client(app, 50010)
    login(steven, "steven", "pw")
    r = steven.post(f"/settings/passkeys/{cid}/delete", data={"csrf_token": csrf_of(steven)})
    assert r.status_code == 404 and len(list_credentials(app_conn, wife_id)) == 1


def test_revoke_others_keeps_current_device(app, authed_client, csrf, alerter):
    other = new_client(app, 50011)
    login(other)
    r = authed_client.post("/settings/sessions/revoke-others", data={"csrf_token": csrf}, follow_redirects=False)
    assert r.status_code == 303
    assert other.get("/status").status_code == 401
    assert authed_client.get("/status").status_code == 200
    assert any("Signed out other devices (1)" in m for m in alerter.messages)


def test_settings_post_requires_csrf(authed_client):
    r = authed_client.post("/settings/sessions/revoke-others", data={"csrf_token": "bad"})
    assert r.status_code == 403


def test_add_passkey_hidden_on_lan(lan_client):
    login(lan_client)
    html = lan_client.get("/settings").text
    assert 'id="addPasskey"' not in html and "garage.example.com" in html


def test_timestamp_formatting_is_portable():
    import templates

    out = templates._fmt("2026-12-13T20:05:00+00:00")
    assert out.startswith("Dec ") and out.endswith(("AM", "PM")) and "T20" not in out
    assert templates._fmt(None) == "never"
