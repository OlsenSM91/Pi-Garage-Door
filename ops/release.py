#!/usr/bin/env python3
"""Build, test, activate and (if needed) roll back a garage app release.

Used for both code deploys and the weekly Python dependency update:

  release.py --from DIR                 deploy the tree in DIR (deps pinned to the running lock)
  release.py --from DIR --upgrade-deps  rebuild with the newest deps inside requirements limits
  release.py --from DIR --no-tests      first install only (still health-checked)

Layout: /opt/garage/releases/<YYYYMMDD-HHMMSS>/ (code + venv + requirements.lock),
/opt/garage/current -> active release. Stdlib only; runs as root.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

try:
    from ops import discord
except ImportError:  # run as a script: ops/ itself is on sys.path
    import discord

APP_USER = "garagedoor"
SYSTEM_PYTHON = "/usr/bin/python3"
SERVICE = "garage-door"
HEALTH_URL = "http://127.0.0.1:3070/healthz"
ENV_FILE = "/etc/garage/garage.env"
COPY_IGNORE = shutil.ignore_patterns(
    ".git", "venv", ".venv*", "__pycache__", ".pytest_cache", "requirements.lock", "*.db", "*.db-*", ".env"
)


class ReleaseError(Exception):
    def __init__(self, stage, detail=""):
        super().__init__(f"{stage}: {detail}")
        self.stage = stage
        self.detail = detail


@dataclass
class Layout:
    root: Path = Path("/opt/garage")
    state: Path = Path("/var/lib/garage")

    @property
    def releases(self):
        return self.root / "releases"

    @property
    def current(self):
        return self.root / "current"

    @property
    def lockfile(self):
        return self.root / ".release.lock"

    @property
    def notified(self):
        # root-only location: /var/lib/garage is writable by the internet-facing app user
        return self.root / "pydeps-notified.json"


class SystemRunner:
    """Real side effects: subprocesses, systemctl, /healthz, Discord."""

    def run(self, cmd, cwd=None, user=None, env=None):
        full = list(cmd)
        if env:
            full = ["env"] + [f"{k}={v}" for k, v in env.items()] + full
        if user:
            full = ["runuser", "-u", user, "--"] + full
        return subprocess.run(full, cwd=cwd, capture_output=True, text=True)

    def healthy(self, timeout):
        deadline = time.monotonic() + timeout
        time.sleep(2)
        while True:
            active = subprocess.run(["systemctl", "is-active", "--quiet", SERVICE]).returncode == 0
            if active:
                try:
                    with urllib.request.urlopen(HEALTH_URL, timeout=5) as r:
                        if r.status == 200:
                            return True
                except OSError:
                    pass
            if time.monotonic() >= deadline:
                return False
            time.sleep(2)

    def restart(self):
        subprocess.run(["systemctl", "restart", SERVICE])

    def post(self, msg):
        print(msg.encode("ascii", "backslashreplace").decode())
        url = discord.read_webhook(ENV_FILE)
        if url:
            discord.post(url, msg, retries=3, delay=10)


# ---------- helpers ----------

def _python(release):
    return str(Path(release) / "venv" / "bin" / "python")


def _tail(text, n=1):
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return " | ".join(lines[-n:])


def _check(proc, stage):
    if proc.returncode != 0:
        raise ReleaseError(stage, _tail((proc.stdout or "") + "\n" + (proc.stderr or ""), 2))
    return proc


def _parse_lock(text):
    pins = {}
    for line in (text or "").splitlines():
        if "==" in line and not line.startswith("#"):
            name, ver = line.split("==", 1)
            pins[name.strip().lower().replace("_", "-")] = ver.strip()
    return pins


def _read(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return None


def _current_target(layout):
    if os.path.islink(layout.current):
        return Path(os.readlink(layout.current))
    return None


def _new_release_dir(layout):
    layout.releases.mkdir(parents=True, exist_ok=True)
    base = datetime.now().strftime("%Y%m%d-%H%M%S")
    d, n = layout.releases / base, 1
    while d.exists():
        d, n = layout.releases / f"{base}-{n}", n + 1
    return d


def _version_tuple(v):
    parts = []
    for p in v.split("."):
        m = re.match(r"\d+", p)
        if not m:
            break
        parts.append(int(m.group()))
    return tuple(parts)


def _caps(release):
    """{package: upper-bound version} from '<X' specifiers in the requirement files."""
    caps = {}
    for fname in ("requirements.txt", "requirements-dev.txt"):
        for line in (_read(Path(release) / fname) or "").splitlines():
            line = line.split("#", 1)[0].split(";", 1)[0].strip()
            m = re.match(r"([A-Za-z0-9_.\-]+)(\[[^\]]*\])?\s*(.*)", line)
            if not m or line.startswith("-"):
                continue
            cap = re.search(r"<\s*([0-9][0-9.]*)", m.group(3).replace("<=", "≤"))
            if cap:
                caps[m.group(1).lower().replace("_", "-")] = cap.group(1)
    return caps


# ---------- steps ----------

def build_release(layout, src, runner, upgrade, constraints):
    """Copy src into a new release dir, create its venv, install deps, write the lock."""
    dest = _new_release_dir(layout)
    try:
        try:
            shutil.copytree(Path(src).resolve(), dest, ignore=COPY_IGNORE, symlinks=False)
        except OSError as e:
            raise ReleaseError("copy", str(e))
        _check(runner.run([SYSTEM_PYTHON, "-m", "venv", str(dest / "venv")]), "venv")
        py = _python(dest)
        # 1) runtime deps -> lock (exactly what the app runs with)
        cmd = [py, "-m", "pip", "install", "--disable-pip-version-check", "-q"]
        if upgrade:
            cmd.append("-U")
        elif constraints and Path(constraints).exists():
            cmd += ["-c", str(constraints)]
        cmd += ["-r", str(dest / "requirements.txt")]
        _check(runner.run(cmd, cwd=dest), "install")
        freeze = _check(runner.run([py, "-m", "pip", "freeze", "--exclude-editable"], cwd=dest), "freeze")
        lock = dest / "requirements.lock"
        lock.write_text(freeze.stdout, encoding="utf-8")
        # 2) test-only deps on top, runtime versions held to the lock
        dev = dest / "requirements-dev.txt"
        if dev.exists():
            _check(runner.run([py, "-m", "pip", "install", "--disable-pip-version-check", "-q",
                               "-c", str(lock), "-r", str(dev)], cwd=dest), "install")
        _check(runner.run(["chown", "-R", f"root:{APP_USER}", str(dest)]), "permissions")
        _check(runner.run(["chmod", "-R", "g+rX,g-w,o-rwx", str(dest)]), "permissions")
        return dest
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise


def run_tests(release, runner):
    """Run the suite as the app user with a throwaway HOME/TMPDIR. Returns (ok, summary line)."""
    tmp = tempfile.mkdtemp(prefix="garage-tests-")
    try:
        runner.run(["chown", APP_USER, tmp])
        env = {"HOME": tmp, "TMPDIR": tmp, "PYTHONDONTWRITEBYTECODE": "1"}
        proc = runner.run([_python(release), "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                          cwd=release, user=APP_USER, env=env)
        return proc.returncode == 0, _tail(proc.stdout) or _tail(proc.stderr) or f"exit {proc.returncode}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _point_current(layout, target):
    tmp = layout.root / f".current.tmp-{os.getpid()}"
    if os.path.lexists(tmp):
        os.unlink(tmp)
    os.symlink(str(target), str(tmp), target_is_directory=True)
    if os.name == "nt" and os.path.lexists(layout.current):  # dev only: Windows can't replace a dir symlink
        os.unlink(layout.current)
    os.replace(tmp, layout.current)  # atomic rename on POSIX


def activate(layout, release, runner):
    """Swap current -> release, restart, health-check; on failure restore the previous target.

    Returns "ok", "rolled_back" (previous release healthy again), "down" (rollback also
    unhealthy) or "no_previous" (nothing to roll back to)."""
    previous = _current_target(layout)
    _point_current(layout, release)
    runner.restart()
    if runner.healthy(60):
        return "ok"
    if previous is None:
        return "no_previous"
    _point_current(layout, previous)
    runner.restart()
    return "rolled_back" if runner.healthy(60) else "down"


def prune(layout, keep=3):
    """Keep the newest `keep` releases plus whatever current points at."""
    if not layout.releases.exists():
        return
    active = _current_target(layout)
    rels = sorted((p for p in layout.releases.iterdir() if p.is_dir()), key=lambda p: p.name)
    for p in rels[:-keep] if keep else rels:
        if active is not None and os.path.exists(active) and os.path.samefile(p, active):
            continue
        shutil.rmtree(p, ignore_errors=True)


def major_updates(layout, release, runner):
    """Outdated packages whose latest version is beyond our requirement caps, each reported once."""
    proc = runner.run([_python(release), "-m", "pip", "list", "--outdated", "--format=json",
                       "--disable-pip-version-check"])
    if proc.returncode != 0:
        return []
    try:
        outdated = json.loads(proc.stdout or "[]")
    except ValueError:
        return []
    caps = _caps(release)
    try:
        seen = json.loads(layout.notified.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = {}
    found = []
    for item in outdated:
        name = str(item.get("name", "")).lower().replace("_", "-")
        cur, latest = str(item.get("version", "")), str(item.get("latest_version", ""))
        cap = caps.get(name)
        if not cap or _version_tuple(latest) < _version_tuple(cap) or seen.get(name) == latest:
            continue
        found.append((name, cur, latest))
        seen[name] = latest
    if found:
        layout.notified.parent.mkdir(parents=True, exist_ok=True)
        layout.notified.write_text(json.dumps(seen, indent=1, sort_keys=True), encoding="utf-8")
    return found


def _acquire_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a")
    try:
        import fcntl
    except ImportError:  # Windows dev machine: no concurrent releases to guard against
        return fh
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def _changes(old_lock, new_lock):
    old, new = _parse_lock(old_lock), _parse_lock(new_lock)
    out = []
    for name in sorted(set(old) | set(new)):
        a, b = old.get(name), new.get(name)
        if a != b:
            out.append(f"{name} {a or 'new'}→{b or 'removed'}")
    return out


def main(argv=None, runner=None, layout=None):
    runner = runner or SystemRunner()
    layout = layout or Layout()
    ap = argparse.ArgumentParser(prog="release.py")
    ap.add_argument("--from", dest="src", required=True)
    ap.add_argument("--upgrade-deps", action="store_true")
    ap.add_argument("--no-tests", action="store_true")
    args = ap.parse_args(argv)
    src = Path(args.src)

    lock = _acquire_lock(layout.lockfile)
    if lock is None:
        print("another release is running; exiting")
        return 0 if args.upgrade_deps else 1  # a deploy that didn't happen must not look successful
    try:
        what = "Python update" if args.upgrade_deps else "Deploy"
        sha = (_read(src / ".git-sha") or "").strip() or "local"
        cur = _current_target(layout)
        cur_lock = (cur / "requirements.lock") if cur else None
        constraints = cur_lock
        if cur is not None and any(_read(cur / f) != _read(src / f)
                                   for f in ("requirements.txt", "requirements-dev.txt")):
            constraints = None  # requirement limits changed: the old pins may no longer satisfy them
        try:
            rel = build_release(layout, src, runner, upgrade=args.upgrade_deps, constraints=constraints)
        except ReleaseError as e:
            runner.post(f"⚠️ {what} failed at {e.stage}: {e.detail[:200]}")
            return 1

        if args.upgrade_deps:
            for name, a, b in major_updates(layout, rel, runner):
                runner.post(f"ℹ️ Major update available: {name} {a} → {b} (not installed)")
            new_lock = _read(rel / "requirements.lock")
            if cur_lock is not None and _read(cur_lock) == new_lock:
                shutil.rmtree(rel, ignore_errors=True)
                return 0

        tests = "skipped"
        if not args.no_tests:
            ok, summary = run_tests(rel, runner)
            if not ok:
                shutil.rmtree(rel, ignore_errors=True)
                label = "Python update" if args.upgrade_deps else f"Deploy {sha}"
                runner.post(f"⚠️ {label} skipped: tests failed ({summary})")
                return 1
            tests = "passed"

        outcome = activate(layout, rel, runner)
        label = "Python update" if args.upgrade_deps else f"Deploy {sha}"
        if outcome == "no_previous":
            runner.post(f"❌ {what} {sha}: app didn't come up and there is no previous release to roll back to")
            return 2
        if outcome == "down":
            shutil.rmtree(rel, ignore_errors=True)
            runner.post(f"🚨 {label} failed and the rollback ALSO failed: garage app is DOWN (check the Pi)")
            return 2
        if outcome == "rolled_back":
            shutil.rmtree(rel, ignore_errors=True)
            runner.post(f"❌ {label} rolled back: app didn't come up")
            return 1

        if args.upgrade_deps:
            changes = _changes(_read(cur_lock) if cur_lock else "", _read(rel / "requirements.lock"))
            runner.post(f"🐍 Python packages updated: {', '.join(changes) or 'rebuilt'} (tests {tests})")
        else:
            runner.post(f"🚀 Deployed {sha} (tests {tests})")
        prune(layout)
        return 0
    finally:
        lock.close()


if __name__ == "__main__":
    sys.exit(main())
