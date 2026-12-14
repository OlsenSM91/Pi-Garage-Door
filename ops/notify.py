"""Discord reports for unattended OS upgrades and boots.

Usage:
  notify.py os-updates [--log PATH] [--reboot-file PATH] [--env PATH]
  notify.py boot [--health-url URL] [--wait SECONDS] [--env PATH]
"""
import argparse
import os
import platform
import socket
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime

try:
    from ops import discord
except ImportError:  # run as a script: ops/ itself is on sys.path
    import discord

UU_LOG = "/var/log/unattended-upgrades/unattended-upgrades.log"
REBOOT_FILE = "/var/run/reboot-required"
ENV_FILE = "/etc/garage/garage.env"
HEALTH_URL = "http://127.0.0.1:3070/healthz"
MAX_PKGS = 12


@dataclass
class RunSummary:
    upgraded: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    nothing: bool = False


def parse_last_run(log_text):
    lines = log_text.splitlines()
    start = 0
    for i, line in enumerate(lines):
        if "Starting unattended upgrades script" in line:
            start = i
    summary = RunSummary()
    for line in lines[start:]:
        if "Packages that will be upgraded:" in line:
            summary.upgraded.extend(line.split("Packages that will be upgraded:", 1)[1].split())
        elif " ERROR " in line:
            summary.errors.append(line.split(" ERROR ", 1)[1].strip())
        elif "No packages found that can be upgraded" in line:
            summary.nothing = True
    return summary


def os_updates_message(summary, reboot_required):
    if not summary.upgraded and not summary.errors:
        return None
    host = socket.gethostname()
    parts = []
    if summary.upgraded:
        n = len(summary.upgraded)
        shown = ", ".join(summary.upgraded[:MAX_PKGS])
        more = f" (+{n - MAX_PKGS} more)" if n > MAX_PKGS else ""
        parts.append(f"📦 {host}: installed OS updates for {n} package{'s' if n != 1 else ''}: {shown}{more}")
    if summary.errors:
        parts.append("⚠️ OS update problem: " + "; ".join(summary.errors[:3]))
    if reboot_required:
        parts.append("🔁 Reboot scheduled for 03:30")
    return "\n".join(parts)


def boot_message(healthy, kernel, now):
    stamp = now.strftime("%Y-%m-%d %H:%M")
    host = socket.gethostname()
    if healthy:
        return f"✅ {host} booted at {stamp} (kernel {kernel}); garage app is up."
    return f"⚠️ {host} booted at {stamp} (kernel {kernel}), but the garage app isn't responding."


def _wait_healthy(url, wait):
    deadline = time.monotonic() + wait
    while True:
        try:
            with urllib.request.urlopen(url, timeout=5) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(3)


def main(argv=None, post=discord.post):
    ap = argparse.ArgumentParser(prog="notify.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("os-updates")
    o.add_argument("--log", default=UU_LOG)
    o.add_argument("--reboot-file", default=REBOOT_FILE)
    o.add_argument("--env", default=ENV_FILE)
    o.add_argument("--max-age", type=float, default=3.0, help="hours; older logs are from a previous run")
    b = sub.add_parser("boot")
    b.add_argument("--health-url", default=HEALTH_URL)
    b.add_argument("--wait", type=float, default=120)
    b.add_argument("--env", default=ENV_FILE)
    args = ap.parse_args(argv)

    url = discord.read_webhook(args.env)
    if args.cmd == "os-updates":
        try:
            if time.time() - os.path.getmtime(args.log) > args.max_age * 3600:
                return 0  # unattended-upgrades didn't run this time; don't repeat yesterday's report
            with open(args.log, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return 0
        msg = os_updates_message(parse_last_run(text), os.path.exists(args.reboot_file))
        if msg and url:
            post(url, msg)
        return 0

    healthy = _wait_healthy(args.health_url, args.wait)
    msg = boot_message(healthy, platform.release(), datetime.now())
    if url:
        post(url, msg, retries=30, delay=10)
    else:
        print(msg.encode("ascii", "backslashreplace").decode())  # no webhook: log to journal
    return 0


if __name__ == "__main__":
    sys.exit(main())
