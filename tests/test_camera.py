import asyncio
import os
import sys

import pytest
from fastapi.testclient import TestClient

from camera import CameraHub, MjpegSplitter, multipart_stream, pick_size
from conftest import ORIGIN, TUNNEL, login

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE = [sys.executable, os.path.join(HERE, "fake_ffmpeg.py")]
J1 = b"\xff\xd8abc\xff\xd9"
J2 = b"\xff\xd8defg\xff\xd9"


def fixture_text(name):
    with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return f.read()


def test_splitter_handles_split_and_garbage():
    s = MjpegSplitter()
    assert s.feed(b"xx" + J1[:5]) == []
    assert s.feed(J1[5:] + J2) == [J1, J2]


def test_splitter_partial_soi_across_chunks():
    s = MjpegSplitter()
    assert s.feed(b"\xff") == []
    assert s.feed(J1[1:]) == [J1]


def test_pick_size_prefers_mjpg_size():
    assert pick_size(fixture_text("c270_formats.txt"), "1280x720") == "1280x720"


def test_pick_size_falls_back_when_only_yuyv_has_it():
    text = "\t[0]: 'YUYV' (YUYV 4:2:2)\n\t\tSize: Discrete 1280x720\n\t[1]: 'MJPG' (Motion-JPEG, compressed)\n\t\tSize: Discrete 640x480\n"
    assert pick_size(text, "1280x720") == "640x480"


async def test_two_viewers_share_one_process():
    hub = CameraHub(FAKE, idle_timeout=0.2)
    spawned = []
    orig = hub._spawn

    async def counting_spawn():
        spawned.append(1)
        await orig()

    hub._spawn = counting_spawn

    async def take(n):
        got = []
        async for f in hub.frames():
            got.append(f)
            if len(got) == n:
                break
        return got

    a, b = await asyncio.wait_for(asyncio.gather(take(3), take(3)), 10)
    assert len(a) == 3 and len(b) == 3 and a[0].startswith(b"\xff\xd8")
    assert len(spawned) == 1
    await hub.close()


async def test_hub_stops_after_last_viewer_disconnects():
    hub = CameraHub(FAKE, idle_timeout=0.2)
    n = 0
    async for _ in hub.frames():
        n += 1
        if n == 2:
            break
    assert hub.running
    await asyncio.sleep(1.0)
    assert not hub.running


async def test_viewer_iterator_ends_when_process_dies():
    hub = CameraHub(FAKE + ["--die-after", "3"], idle_timeout=0.2)

    async def consume():
        return [f async for f in hub.frames()]

    frames = await asyncio.wait_for(consume(), 10)
    assert 1 <= len(frames) <= 3 and not hub.running
    await hub.close()


async def test_snapshot_returns_frame_then_idles_out():
    hub = CameraHub(FAKE, idle_timeout=0.2)
    frame = await hub.snapshot(timeout=5)
    assert frame and frame.startswith(b"\xff\xd8")
    await asyncio.sleep(1.0)
    assert not hub.running


async def test_snapshot_none_when_camera_fails():
    hub = CameraHub(FAKE + ["--fail"], idle_timeout=0.2)
    assert await hub.snapshot(timeout=3) is None
    await hub.close()


async def test_multipart_stream_format():
    hub = CameraHub(FAKE, idle_timeout=0.2)

    async def never_disconnected():
        return False

    gen = multipart_stream(hub, never_disconnected)
    part = await asyncio.wait_for(gen.__anext__(), 10)
    await gen.aclose()
    head, _, rest = part.partition(b"\r\n\r\n")
    assert head.startswith(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ")
    assert rest.startswith(b"\xff\xd8") and rest.endswith(b"\xff\xd9\r\n")
    await hub.close()


async def test_multipart_stream_stops_on_disconnect():
    hub = CameraHub(FAKE, idle_timeout=0.2)
    calls = {"n": 0}

    async def disconnected_after_two():
        calls["n"] += 1
        return calls["n"] > 2

    parts = [p async for p in multipart_stream(hub, disconnected_after_two)]
    assert len(parts) == 2
    await asyncio.sleep(1.0)
    assert not hub.running


# ---------- HTTP ----------

@pytest.fixture
def camera():
    return CameraHub(FAKE, idle_timeout=0.3)


def test_camera_requires_login(app):
    with TestClient(app, base_url=ORIGIN, client=("10.0.0.160", 50000), headers=TUNNEL) as c:
        for p in ("/camera/stream", "/camera/snapshot"):
            r = c.get(p)
            assert r.status_code == 401 and "no-store" in r.headers["cache-control"]


def test_snapshot_authed_returns_jpeg(app):
    with TestClient(app, base_url=ORIGIN, client=("10.0.0.160", 50000), headers=TUNNEL) as c:
        login(c)
        r = c.get("/camera/snapshot")
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        assert r.content[:2] == b"\xff\xd8" and "no-store" in r.headers["cache-control"]


def test_control_page_has_camera_panel(app):
    with TestClient(app, base_url=ORIGIN, client=("10.0.0.160", 50000), headers=TUNNEL) as c:
        login(c)
        assert 'id="camPanel"' in c.get("/").text


class TestFailingCamera:
    @pytest.fixture
    def camera(self):
        return CameraHub(FAKE + ["--fail"], idle_timeout=0.3)

    def test_snapshot_503_when_camera_fails(self, app):
        with TestClient(app, base_url=ORIGIN, client=("10.0.0.160", 50000), headers=TUNNEL) as c:
            login(c)
            r = c.get("/camera/snapshot")
            assert r.status_code == 503 and r.json()["detail"] == "Camera unavailable"
            assert c.get("/status").status_code == 200


class TestNoCamera:
    @pytest.fixture
    def camera(self):
        return None

    def test_snapshot_503_when_no_camera_configured(self, authed_client):
        assert authed_client.get("/camera/snapshot").status_code == 503
        assert authed_client.get("/camera/stream").status_code == 503


async def test_multipart_stream_ends_when_session_revoked():
    hub = CameraHub(FAKE, idle_timeout=0.2)
    checks = {"n": 0}

    async def never_disconnected():
        return False

    def authorized():
        checks["n"] += 1
        return checks["n"] < 3

    parts = []
    async def consume():
        async for p in multipart_stream(hub, never_disconnected, authorized=authorized, recheck_every=0):
            parts.append(p)

    await asyncio.wait_for(consume(), 10)
    assert 1 <= len(parts) <= 3
    await hub.close()


def test_status_reports_camera_running(app):
    with TestClient(app, base_url=ORIGIN, client=("10.0.0.160", 50000), headers=TUNNEL) as c:
        login(c)
        assert c.get("/status").json()["camera_running"] is False
        assert c.get("/camera/snapshot").status_code == 200
        assert c.get("/status").json()["camera_running"] is True


def test_for_device_reencodes_at_quality_by_default():
    cmd = CameraHub.for_device("/dev/nonexistent", "1280x720", 10).command
    assert cmd[cmd.index("-c:v") + 1] == "mjpeg" and cmd[cmd.index("-q:v") + 1] == "8"


def test_for_device_command_inserts_standard_huffman_tables():
    hub = CameraHub.for_device("/dev/nonexistent", "1280x720", 10, quality=0)
    cmd = hub.command
    assert cmd[cmd.index("-bsf:v") + 1] == "mjpeg2jpeg"
    assert cmd[cmd.index("-c:v") + 1] == "copy"
