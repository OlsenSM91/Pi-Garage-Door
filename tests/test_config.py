import pytest

from config import load_settings


def test_camera_quality_setting():
    assert load_settings({"RP_ID": "x"}).camera_quality == 8
    assert load_settings({"RP_ID": "x", "CAMERA_QUALITY": "0"}).camera_quality == 0


def test_defaults():
    s = load_settings({"RP_ID": "garage.example.com", "RP_ORIGIN": "https://garage.example.com"})
    assert s.trusted_proxy_ips == frozenset({"10.0.0.160"})
    assert (s.camera_size, s.camera_fps, s.db_path) == ("1280x720", 10, "garage.db")


def test_trusted_proxies_parsed():
    s = load_settings({"RP_ID": "x", "RP_ORIGIN": "https://x", "TRUSTED_PROXY_IPS": "10.0.0.160, 127.0.0.1"})
    assert s.trusted_proxy_ips == frozenset({"10.0.0.160", "127.0.0.1"})


def test_missing_rp_id_raises():
    with pytest.raises(ValueError, match="RP_ID"):
        load_settings({})


def test_origin_defaults_from_rp_id():
    assert load_settings({"RP_ID": "garage.example.com"}).rp_origin == "https://garage.example.com"


def test_bootstrap_credentials_from_env():
    s = load_settings({"RP_ID": "x", "USERNAME": "wife", "PASSWORD": "pw"})
    assert (s.bootstrap_username, s.bootstrap_password) == ("wife", "pw")


def test_relative_db_path_resolved_against_base(tmp_path):
    from config import resolve_path

    assert resolve_path("garage.db", str(tmp_path)) == str(tmp_path / "garage.db")
    assert resolve_path(str(tmp_path / "x.db"), "/elsewhere") == str(tmp_path / "x.db")


def test_app_opens_relative_db_next_to_app(monkeypatch, tmp_path):
    import os

    import app as app_module
    from config import Settings
    from door import FakeDoor

    (tmp_path / "static").mkdir()
    monkeypatch.setattr(app_module, "HERE", str(tmp_path))
    monkeypatch.chdir(tmp_path.parent)
    s = Settings(rp_id="x", rp_origin="https://x", trusted_proxy_ips=frozenset(), db_path="rel.db")
    app_module.create_app(s, FakeDoor(), None, None).state.conn.close()
    assert os.path.exists(tmp_path / "rel.db")
