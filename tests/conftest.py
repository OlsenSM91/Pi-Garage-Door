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
