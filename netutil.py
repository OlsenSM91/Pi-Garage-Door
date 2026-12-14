"""Client IP and HTTPS detection.

Forwarding headers are only honored when the TCP peer is a trusted proxy
(the cloudflared host). Anyone else on the LAN could forge them.
"""
import ipaddress
import json

from starlette.requests import Request


def _simplify(ip: str) -> str:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if addr.version == 6:
        if addr.ipv4_mapped:
            return str(addr.ipv4_mapped)
        return addr.compressed
    return ip


def _is_ipv6(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).version == 6
    except ValueError:
        return False


def _is_pseudo_ipv4(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network("240.0.0.0/4")
    except ValueError:
        return False


def _best_from_list(value: str) -> str | None:
    ips = [ip.strip() for ip in value.split(",") if ip.strip()]
    for ip in ips:
        if not _is_ipv6(ip):
            return ip
    return _simplify(ips[0]) if ips else None


def _peer(request: Request) -> str:
    return _simplify(request.client.host) if request.client else "unknown"


def _trusted(request: Request, trusted: frozenset[str]) -> bool:
    return _peer(request) in trusted


def client_ip(request: Request, trusted: frozenset[str]) -> str:
    peer = _peer(request)
    if peer not in trusted:
        return peer
    h = request.headers
    cf_ip = (h.get("cf-connecting-ip") or "").strip()
    # Cloudflare's IPv6 header is only meaningful when CF-Connecting-IP carries a
    # pseudo-IPv4 (240.0.0.0/4). Otherwise it may be client-supplied: ignore it.
    if h.get("cf-connecting-ipv6") and (not cf_ip or _is_pseudo_ipv4(cf_ip)):
        return _simplify(h["cf-connecting-ipv6"].strip())
    for name in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip"):
        if h.get(name):
            best = _best_from_list(h[name])
            if best:
                return best
    return peer


def is_https(request: Request, trusted: frozenset[str]) -> bool:
    if not _trusted(request, trusted):
        return False
    h = request.headers
    if h.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https":
        return True
    visitor = h.get("cf-visitor")
    if visitor:
        try:
            return json.loads(visitor).get("scheme") == "https"
        except (ValueError, AttributeError):
            return False
    return False
