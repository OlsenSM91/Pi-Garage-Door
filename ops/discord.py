"""Minimal stdlib Discord webhook client for ops scripts (no app dependencies)."""
import json
import time
import urllib.error
import urllib.request

USER_AGENT = "garage-ops/1.0"


def read_webhook(env_path="/etc/garage/garage.env"):
    """Return DISCORD_WEBHOOK_URL from a KEY=value env file, or None."""
    try:
        with open(env_path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip().removeprefix("export ").strip() != "DISCORD_WEBHOOK_URL":
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        return value or None
    return None


def post(url, content, retries=1, delay=5.0, opener=urllib.request.urlopen):
    """POST a message; retry on network errors and 5xx. Returns True on success."""
    body = json.dumps({"content": content[:2000], "allowed_mentions": {"parse": []}}).encode()
    for attempt in range(max(1, retries)):
        if attempt:
            time.sleep(delay)
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        try:
            with opener(req, timeout=10) as resp:
                status = getattr(resp, "status", 200)
            if 200 <= status < 300:
                return True
            if status < 500:
                return False
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return False
        except (urllib.error.URLError, OSError):
            pass
    return False
