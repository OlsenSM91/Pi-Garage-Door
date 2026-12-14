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
