from datetime import datetime, timedelta

from conftest import login


def test_status_open_minutes_none_when_closed(authed_client, door):
    door.open = False
    assert authed_client.get("/status").json()["open_minutes"] is None


def test_status_open_minutes_from_monitor_open_since(authed_client, door, app):
    door.open = True
    app.state.open_since = datetime.now() - timedelta(minutes=20, seconds=5)
    assert authed_client.get("/status").json()["open_minutes"] == 20


def test_status_starts_open_clock_when_it_first_sees_open(authed_client, door, app):
    door.open = True
    app.state.open_since = None
    assert authed_client.get("/status").json()["open_minutes"] == 0
    assert app.state.open_since is not None


def test_status_clears_open_clock_when_closed(authed_client, door, app):
    door.open = False
    app.state.open_since = datetime.now() - timedelta(minutes=5)
    authed_client.get("/status")
    assert app.state.open_since is None


def test_control_button_has_spoken_label(authed_client):
    assert 'id="tBtn" class="btn-trigger" aria-label="Activate garage door"' in authed_client.get("/").text


def test_hacker_handle_login_message(client):
    r = login(client, "ZeroCool", "whatever")
    assert r.status_code == 401
    assert "Nice try, zerocool." in r.text and "attempts remaining" in r.text


def test_hacker_handle_still_counts_as_failure(client, alerter):
    for _ in range(5):
        login(client, "acidburn", "x")
    assert any("Failed Login" in m and "acidburn" in m for m in alerter.messages)
    assert login(client).status_code == 429  # locked out after 5 failures


def test_pages_load_no_external_fonts(client, authed_client):
    for path in ("/login", "/", "/settings"):
        c = client if path == "/login" else authed_client
        assert "fonts.googleapis" not in c.get(path).text, path


def test_control_has_prompt_footer_and_name(authed_client):
    html = authed_client.get("/").text
    assert 'id="prompt"' in html and "garage@home" in html
    assert 'id="footerMsg"' in html and "system nominal" in html
    assert 'data-name="Wife"' in html or 'data-name="wife"' in html


def test_pages_include_eggs_script_and_theme(client, authed_client):
    for c, path in ((client, "/login"), (authed_client, "/"), (authed_client, "/settings")):
        html = c.get(path).text
        assert '<script src="/static/eggs.js"></script>' in html
        assert '<meta name="theme-color" content="#07090a">' in html


def test_eggs_script_served(client):
    r = client.get("/static/eggs.js")
    assert r.status_code == 200 and "hacktheplanet" in r.text
