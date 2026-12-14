import asyncio
import json
import os
import sys

import pytest

from alerts import Alerter, sanitize
from camera import CameraHub
from conftest import TUNNEL, login

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE = [sys.executable, os.path.join(HERE, "fake_ffmpeg.py")]


def test_sanitize_strips_markup():
    out = sanitize("a`b\nc\r@everyone")
    assert out == "abc@​everyone"


def test_sanitize_truncates():
    out = sanitize("x" * 100)
    assert len(out) <= 64 and out.endswith("…")


async def test_alerter_disables_mentions(monkeypatch):
    sent = {}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, **kw):
            sent.update(json)

    monkeypatch.setattr("alerts.httpx.AsyncClient", FakeClient)
    await Alerter("https://discord.invalid/webhook").send("hi")
    assert sent["allowed_mentions"] == {"parse": []}


def test_failed_login_alert_sanitizes_username(client, alerter):
    h = {**TUNNEL, "CF-Connecting-IP": "198.51.100.9"}
    for _ in range(4):
        login(client, username="@everyone`\nx", password="bad", headers=h)
    msg = next(m for m in alerter.messages if "Failed Login" in m)
    assert "@​everyone" in msg and "`\nx" not in msg and "@everyone" not in msg


async def test_snapshot_releases_viewer():
    hub = CameraHub(FAKE, idle_timeout=5)
    assert await hub.snapshot(timeout=5)
    assert hub._viewers == 0  # released deterministically, not by GC
    await hub.close()


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM semantics are POSIX-only")
async def test_stop_survives_cancellation():
    hub = CameraHub(FAKE + ["--ignore-term"], idle_timeout=0.05)
    assert await hub.snapshot(timeout=5)
    proc = hub._proc
    await asyncio.sleep(0.5)  # idle stop has begun and is waiting for the ignored SIGTERM
    assert hub._idle is not None
    hub._idle.cancel()  # e.g. a new viewer arrives mid-stop
    for _ in range(120):
        if proc.returncode is not None:
            break
        await asyncio.sleep(0.05)
    assert proc.returncode is not None
    await hub.close()
