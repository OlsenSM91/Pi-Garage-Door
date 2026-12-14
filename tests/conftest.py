import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

from config import Settings  # noqa: E402

RP_ID = "garage.example.com"
ORIGIN = "https://garage.example.com"


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        rp_id=RP_ID,
        rp_origin=ORIGIN,
        trusted_proxy_ips=frozenset({"10.0.0.160"}),
        bootstrap_username="wife",
        bootstrap_password="wifepass",
        db_path=str(tmp_path / "garage.db"),
    )


@pytest.fixture
def conn(settings):
    import db

    c = db.connect(settings.db_path)
    yield c
    c.close()


TUNNEL = {"X-Forwarded-Proto": "https", "CF-Connecting-IP": "203.0.113.5"}


class RecordingAlerter:
    def __init__(self):
        self.messages: list[str] = []
        self.calls: list[tuple[str, object, float]] = []  # (message, camera, delay)
        self.closed = False

    async def aclose(self, timeout: float = 5.0) -> None:
        self.closed = True

    async def send(self, message: str, photo: bytes | None = None) -> None:
        self.messages.append(message)
        self.calls.append((message, None, 0.0))

    async def send_with_photo(self, message: str, camera, delay: float = 0.0) -> None:
        self.messages.append(message)
        self.calls.append((message, camera, delay))

    def fire(self, message: str, camera=None, delay: float = 0.0) -> None:
        self.messages.append(message)
        self.calls.append((message, camera, delay))

    def call(self, fragment: str):
        return next(c for c in self.calls if fragment in c[0])


@pytest.fixture
def alerter():
    return RecordingAlerter()


@pytest.fixture
def door():
    from door import FakeDoor

    return FakeDoor()


@pytest.fixture
def camera():
    return None


@pytest.fixture
def app(settings, door, camera, alerter):
    from app import create_app

    return create_app(settings, door, camera, alerter)


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient

    return TestClient(app, base_url=ORIGIN, client=("10.0.0.160", 50000), headers=TUNNEL)


@pytest.fixture
def lan_client(app):
    from fastapi.testclient import TestClient

    return TestClient(app, base_url="http://10.0.0.110:3070", client=("10.0.0.55", 50000))


def login(c, username="wife", password="wifepass", headers=None):
    return c.post("/login", data={"username": username, "password": password},
                  headers=headers or {}, follow_redirects=False)


def csrf_of(c) -> str:
    import re

    html = c.get("/").text
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


@pytest.fixture
def authed_client(client):
    assert login(client).status_code == 303
    return client


@pytest.fixture
def csrf(authed_client):
    return csrf_of(authed_client)


@pytest.fixture
def app_conn(app):
    return app.state.conn
