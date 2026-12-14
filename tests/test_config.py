import pytest

from config import load_settings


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
