import json
import os
import urllib.error
from datetime import datetime

import pytest

from ops import discord as webhook
from ops import notify
from ops.notify import boot_message, os_updates_message, parse_last_run

HERE = os.path.dirname(os.path.abspath(__file__))


def read(name):
    with open(os.path.join(HERE, "data", name), encoding="utf-8") as f:
        return f.read()


class FakePost:
    def __init__(self):
        self.calls = []

    def __call__(self, url, content, **kw):
        self.calls.append(content)
        return True


def test_parses_only_last_run():
    s = parse_last_run(read("uu-upgraded.log"))
    assert s.upgraded == ["libc6", "linux-image-rpi-2712", "openssl"] and not s.errors


def test_no_message_when_nothing_upgraded():
    s = parse_last_run(read("uu-nothing.log"))
    assert s.nothing and os_updates_message(s, False) is None


def test_missing_log_is_silent(tmp_path):
    fake = FakePost()
    env = tmp_path / "garage.env"
    env.write_text('DISCORD_WEBHOOK_URL="https://discord.invalid/x"\n')
    rc = notify.main(["os-updates", "--log", str(tmp_path / "none.log"), "--reboot-file", str(tmp_path / "rr"),
                      "--env", str(env)], post=fake)
    assert rc == 0 and fake.calls == []


def test_os_updates_posts_summary(tmp_path):
    fake = FakePost()
    log = tmp_path / "uu.log"
    log.write_text(read("uu-upgraded.log"))
    reboot = tmp_path / "reboot-required"
    reboot.write_text("")
    env = tmp_path / "garage.env"
    env.write_text("DISCORD_WEBHOOK_URL=https://discord.invalid/x\n")
    assert notify.main(["os-updates", "--log", str(log), "--reboot-file", str(reboot), "--env", str(env)],
                       post=fake) == 0
    assert len(fake.calls) == 1 and "3 packages" in fake.calls[0] and "03:30" in fake.calls[0]


def test_reboot_line_added():
    s = parse_last_run(read("uu-upgraded.log"))
    assert "Reboot scheduled for 03:30" in os_updates_message(s, True)
    assert "Reboot" not in os_updates_message(s, False)


def test_error_reported():
    assert "OS update problem" in os_updates_message(parse_last_run(read("uu-error.log")), False)


def test_long_list_truncated():
    s = notify.RunSummary(upgraded=[f"pkg{i}" for i in range(30)], errors=[], nothing=False)
    msg = os_updates_message(s, False)
    assert "(+18 more)" in msg and "pkg11" in msg and "pkg12" not in msg


def test_post_sends_allowed_mentions():
    bodies = []

    def opener(req, timeout):
        bodies.append(json.loads(req.data))

        class R:
            status = 204

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return R()

    assert webhook.post("https://discord.invalid/x", "hi", opener=opener)
    assert bodies[0] == {"content": "hi", "allowed_mentions": {"parse": []}}


def test_boot_notify_retries_webhook():
    calls = []

    def opener(req, timeout):
        calls.append(1)
        if len(calls) < 4:
            raise urllib.error.URLError("network unreachable")

        class R:
            status = 204

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return R()

    assert webhook.post("https://discord.invalid/x", "up", retries=5, delay=0, opener=opener) is True
    assert len(calls) == 4


def test_post_gives_up_after_retries():
    def opener(req, timeout):
        raise urllib.error.URLError("down")

    assert webhook.post("https://discord.invalid/x", "x", retries=2, delay=0, opener=opener) is False


def test_read_webhook_parses_quotes(tmp_path):
    env = tmp_path / "e"
    env.write_text('# c\nOTHER=1\nDISCORD_WEBHOOK_URL="https://x/y"\n')
    assert webhook.read_webhook(str(env)) == "https://x/y"
    assert webhook.read_webhook(str(tmp_path / "missing")) is None


def test_boot_message_healthy_and_unhealthy():
    now = datetime(2026, 12, 14, 3, 31)
    assert "garage app is up" in boot_message(True, "6.18.29", now) and "03:31" in boot_message(True, "6.18.29", now)
    assert "isn't responding" in boot_message(False, "6.18.29", now)
