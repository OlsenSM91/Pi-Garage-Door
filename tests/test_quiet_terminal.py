from datetime import datetime, timedelta

from conftest import login


def test_status_open_minutes_none_when_closed(authed_client, door):
    door.open = False
    assert authed_client.get("/status").json()["open_minutes"] is None


def test_status_open_minutes_from_monitor_open_since(authed_client, door, app):
    door.open = True
    app.state.open_since = datetime.now() - timedelta(minutes=20, seconds=5)
    assert authed_client.get("/status").json()["open_minutes"] == 20


def test_status_open_minutes_unknown_until_monitor_sees_it(authed_client, door, app):
    door.open = True
    app.state.open_since = None
    assert authed_client.get("/status").json()["open_minutes"] is None


def test_hacker_handle_login_message(client):
    r = login(client, "ZeroCool", "whatever")
    assert r.status_code == 401
    assert "Nice try, zerocool." in r.text and "attempts remaining" in r.text


def test_hacker_handle_still_counts_as_failure(client, alerter):
    for _ in range(5):
        login(client, "acidburn", "x")
    assert any("Failed Login" in m and "acidburn" in m for m in alerter.messages)
    assert login(client).status_code == 429  # locked out after 5 failures
