from starlette.requests import Request

from netutil import client_ip, is_https

T = frozenset({"10.0.0.160"})


def req(peer: str, headers: dict[str, str]) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (peer, 50000),
    }
    return Request(scope)


def test_trusted_peer_uses_cf_ip():
    assert client_ip(req("10.0.0.160", {"CF-Connecting-IP": "203.0.113.9"}), T) == "203.0.113.9"


def test_trusted_peer_prefers_cf_ipv6():
    r = req("10.0.0.160", {"CF-Connecting-IPv6": "2001:db8::1", "CF-Connecting-IP": "240.0.0.1"})
    assert client_ip(r, T) == "2001:db8::1"


def test_trusted_peer_xff_prefers_ipv4():
    r = req("10.0.0.160", {"X-Forwarded-For": "2001:db8::5, 198.51.100.7"})
    assert client_ip(r, T) == "198.51.100.7"


def test_trusted_peer_without_headers_uses_peer():
    assert client_ip(req("10.0.0.160", {}), T) == "10.0.0.160"


def test_ipv4_mapped_peer_simplified():
    assert client_ip(req("::ffff:10.0.0.55", {}), T) == "10.0.0.55"


def test_untrusted_peer_headers_ignored():
    r = req("10.0.0.55", {"CF-Connecting-IP": "1.2.3.4", "X-Forwarded-Proto": "https"})
    assert client_ip(r, T) == "10.0.0.55" and is_https(r, T) is False


def test_https_via_tunnel():
    assert is_https(req("10.0.0.160", {"X-Forwarded-Proto": "https"}), T)


def test_https_via_cf_visitor():
    assert is_https(req("10.0.0.160", {"CF-Visitor": '{"scheme":"https"}'}), T)


def test_tunnel_http_not_https():
    assert is_https(req("10.0.0.160", {"X-Forwarded-Proto": "http"}), T) is False


def test_direct_lan_http():
    assert is_https(req("10.0.0.55", {}), T) is False


def test_forged_cf_ipv6_ignored_when_cf_ip_is_real_ipv4():
    r = req("10.0.0.160", {"CF-Connecting-IP": "203.0.113.9", "CF-Connecting-IPv6": "2001:db8::bad"})
    assert client_ip(r, T) == "203.0.113.9"


def test_cf_ipv6_used_only_with_pseudo_ipv4():
    r = req("10.0.0.160", {"CF-Connecting-IP": "250.1.2.3", "CF-Connecting-IPv6": "2001:db8::7"})
    assert client_ip(r, T) == "2001:db8::7"
