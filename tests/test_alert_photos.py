import asyncio
import json
import time

import pytest

from alerts import Alerter
from config import load_settings


class FakeClient:
    sent: dict = {}

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json=None, data=None, files=None):
        FakeClient.sent = {"json": json, "data": data, "files": files}


async def test_alerter_attaches_photo_as_multipart(monkeypatch):
    monkeypatch.setattr("alerts.httpx.AsyncClient", FakeClient)
    await Alerter("https://discord.invalid/w").send("door", photo=b"JPEG")
    sent = FakeClient.sent
    assert sent["files"]["files[0]"] == ("garage.jpg", b"JPEG", "image/jpeg")
    payload = json.loads(sent["data"]["payload_json"])
    assert payload["allowed_mentions"] == {"parse": []} and "door" in payload["content"]


async def test_alerter_without_photo_posts_json(monkeypatch):
    monkeypatch.setattr("alerts.httpx.AsyncClient", FakeClient)
    await Alerter("https://discord.invalid/w").send("hi")
    assert FakeClient.sent["files"] is None and "hi" in FakeClient.sent["json"]["content"]


def test_alert_photo_delay_setting():
    base = {"RP_ID": "garage.example.com"}
    assert load_settings(base).alert_photo_delay == 15.0
    assert load_settings({**base, "ALERT_PHOTO_DELAY": "5"}).alert_photo_delay == 5.0


class FakeCamera:
    def __init__(self, frame=b"JPEG", error=None):
        self.frame, self.error, self.calls = frame, error, []

    async def snapshot(self, timeout=3.0):
        self.calls.append((time.monotonic(), timeout))
        if self.error:
            raise self.error
        return self.frame

    async def close(self):
        pass


class CapturingAlerter(Alerter):
    def __init__(self):
        super().__init__("https://discord.invalid/w")
        self.sent = []

    async def send(self, message, photo=None):
        self.sent.append((message, photo, time.monotonic()))


async def test_door_alert_attaches_snapshot():
    a, cam = CapturingAlerter(), FakeCamera()
    await a.send_with_photo("closed", cam)
    assert a.sent[0][:2] == ("closed", b"JPEG") and cam.calls[0][1] == 3.0


async def test_door_alert_without_camera():
    a = CapturingAlerter()
    await a.send_with_photo("closed", None)
    assert a.sent[0][:2] == ("closed", None)


async def test_door_alert_camera_error_still_sends():
    a = CapturingAlerter()
    await a.send_with_photo("closed", FakeCamera(error=RuntimeError("ffmpeg died")))
    assert a.sent[0][:2] == ("closed", None)


async def test_door_alert_snapshot_none_still_sends():
    a = CapturingAlerter()
    await a.send_with_photo("closed", FakeCamera(frame=None))
    assert a.sent[0][:2] == ("closed", None)


async def test_door_alert_waits_delay():
    a, cam = CapturingAlerter(), FakeCamera()
    t0 = time.monotonic()
    await a.send_with_photo("activated", cam, delay=0.2)
    assert cam.calls[0][0] - t0 >= 0.19


async def test_fire_with_camera_runs_in_background():
    a, cam = CapturingAlerter(), FakeCamera()
    a.fire("activated", camera=cam, delay=0.05)
    assert a.sent == []  # returned immediately
    await asyncio.sleep(0.2)
    assert a.sent[0][:2] == ("activated", b"JPEG")


@pytest.fixture
def camera():
    return FakeCamera()


@pytest.fixture
def settings(settings):
    import dataclasses

    return dataclasses.replace(settings, alert_photo_delay=7.5)


def test_trigger_alert_gets_delayed_photo(authed_client, alerter, csrf, camera):
    assert authed_client.post("/trigger", data={"csrf_token": csrf}).status_code == 200
    msg, cam, delay = alerter.call("Activated")
    assert cam is camera and delay == 7.5


def test_relay_failure_alert_gets_immediate_photo(authed_client, alerter, csrf, camera, door):
    async def broken(_):
        raise RuntimeError("relay")

    door.pulse = broken
    assert authed_client.post("/trigger", data={"csrf_token": csrf}).status_code == 500
    msg, cam, delay = alerter.call("Relay Trigger Failed")
    assert cam is camera and delay == 0.0


def test_login_alert_has_no_photo(authed_client, alerter):
    msg, cam, delay = alerter.call("Password login")
    assert cam is None


async def test_monitor_left_open_and_closed_alerts_get_photos(app, door, alerter, camera, monkeypatch):
    import datetime as dt

    import app as app_module

    door.open = True
    ticks = {"n": 0}

    async def fake_sleep(_):
        ticks["n"] += 1
        if ticks["n"] == 3:
            door.open = False
        if ticks["n"] > 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(app_module, "ALERT_THRESHOLD", dt.timedelta(0))
    monkeypatch.setattr(app_module.asyncio, "sleep", fake_sleep)
    with pytest.raises(asyncio.CancelledError):
        await app_module.monitor_door(app)
    assert alerter.call("Left Open")[1] is camera
    assert alerter.call("Door Closed")[1] is camera


async def test_shutdown_flushes_pending_delayed_alert_without_photo():
    a, cam = CapturingAlerter(), FakeCamera()
    a.fire("activated", camera=cam, delay=30)
    await asyncio.sleep(0)
    t0 = time.monotonic()
    await a.aclose(timeout=2)
    assert time.monotonic() - t0 < 1
    assert a.sent and a.sent[0][:2] == ("activated", None) and cam.calls == []


class RejectingClient(FakeClient):
    posts: list = []

    async def post(self, url, json=None, data=None, files=None):
        RejectingClient.posts.append("multipart" if files else "json")

        class R:
            status_code = 413 if files else 204

        return R()


async def test_rejected_photo_post_falls_back_to_text(monkeypatch):
    RejectingClient.posts = []
    monkeypatch.setattr("alerts.httpx.AsyncClient", RejectingClient)
    await Alerter("https://discord.invalid/w").send("door", photo=b"JPEG")
    assert RejectingClient.posts == ["multipart", "json"]


def test_activated_alert_states_press_time(authed_client, alerter, csrf):
    authed_client.post("/trigger", data={"csrf_token": csrf})
    assert "Pressed at:" in alerter.call("Activated")[0]


def test_lifespan_closes_alerter(app, alerter):
    from fastapi.testclient import TestClient

    with TestClient(app):
        pass
    assert alerter.closed
