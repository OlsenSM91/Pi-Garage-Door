import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from ops import release
from ops.release import Layout, activate, major_updates, prune

RUNTIME_FREEZE = "fastapi==0.136.1\nstarlette==1.0.0\nwebauthn==3.0.1\n"


class FakeRunner:
    def __init__(self, freeze=RUNTIME_FREEZE, pip_rc=0, pytest_rc=0, health=(True,), outdated=()):
        self.cmds = []
        self.freeze = freeze
        self.pip_rc = pip_rc
        self.pytest_rc = pytest_rc
        self.health = list(health)
        self.outdated = list(outdated)
        self.restarts = 0
        self.posts = []

    def run(self, cmd, cwd=None, user=None, env=None):
        self.cmds.append((list(cmd), user))
        out, rc = "", 0
        if cmd[1:3] == ["-m", "venv"]:
            py = Path(cmd[3]) / "bin" / "python"
            py.parent.mkdir(parents=True)
            py.write_text("")
        elif cmd[1:4] == ["-m", "pip", "install"]:
            rc = self.pip_rc
            out = "ERROR: Could not find a version (network unreachable)" if rc else ""
        elif cmd[1:4] == ["-m", "pip", "freeze"]:
            out = self.freeze
        elif cmd[1:4] == ["-m", "pip", "list"]:
            out = json.dumps(self.outdated)
        elif cmd[1:3] == ["-m", "pytest"]:
            rc = self.pytest_rc
            out = "....\n1 failed, 130 passed in 9.1s\n" if rc else "....\n131 passed in 9.0s\n"
        return subprocess.CompletedProcess(cmd, rc, out, "")

    def healthy(self, timeout):
        return self.health.pop(0) if self.health else True

    def restart(self):
        self.restarts += 1

    def post(self, msg):
        self.posts.append(msg)

    def pip_installs(self):
        return [c for c, _ in self.cmds if c[1:4] == ["-m", "pip", "install"]]


@pytest.fixture
def layout(tmp_path):
    return Layout(root=tmp_path / "opt", state=tmp_path / "state")


@pytest.fixture
def src(tmp_path):
    s = tmp_path / "src"
    (s / "tests").mkdir(parents=True)
    (s / "app.py").write_text("print('app')\n")
    (s / "requirements.txt").write_text("fastapi>=0.136,<1\nstarlette>=1.0,<2\nwebauthn>=3.0.1,<4\n")
    (s / "requirements-dev.txt").write_text("-r requirements.txt\npytest>=8,<10\n")
    (s / ".git-sha").write_text("abc1234\n")
    (s / ".venv").mkdir()
    (s / ".venv" / "junk").write_text("x")
    return s


def make_release(layout, name, lock=RUNTIME_FREEZE):
    d = layout.releases / name
    (d / "venv" / "bin").mkdir(parents=True)
    (d / "venv" / "bin" / "python").write_text("")
    (d / "requirements.txt").write_text("fastapi>=0.136,<1\nstarlette>=1.0,<2\nwebauthn>=3.0.1,<4\n")
    (d / "requirements-dev.txt").write_text("-r requirements.txt\npytest>=8,<10\n")
    (d / "app.py").write_text("")
    (d / "requirements.lock").write_text(lock)
    return d


def point_current(layout, target):
    layout.state.mkdir(parents=True, exist_ok=True)
    os.symlink(target, layout.current)


def current_target(layout):
    return Path(os.path.realpath(layout.current))


def test_deploy_creates_release_and_swaps(layout, src):
    r = FakeRunner()
    assert release.main(["--from", str(src)], runner=r, layout=layout) == 0
    rels = list(layout.releases.iterdir())
    assert len(rels) == 1 and current_target(layout) == rels[0].resolve()
    assert (rels[0] / "app.py").exists() and not (rels[0] / ".venv").exists()
    assert (rels[0] / "requirements.lock").read_text() == RUNTIME_FREEZE
    assert r.restarts == 1 and r.posts == ["🚀 Deployed abc1234 (tests passed)"]
    pytest_runs = [(c, u) for c, u in r.cmds if c[1:3] == ["-m", "pytest"]]
    assert pytest_runs and pytest_runs[0][1] == "garagedoor"


def test_deploy_uses_lock_as_constraints(layout, src):
    old = make_release(layout, "20261201-000000")
    point_current(layout, old)
    r = FakeRunner()
    assert release.main(["--from", str(src)], runner=r, layout=layout) == 0
    first = r.pip_installs()[0]
    assert "-c" in first and os.path.samefile(first[first.index("-c") + 1], old / "requirements.lock")


def test_upgrade_with_identical_freeze_is_silent(layout):
    old = make_release(layout, "20261201-000000")
    point_current(layout, old)
    r = FakeRunner()
    assert release.main(["--from", str(layout.current), "--upgrade-deps"], runner=r, layout=layout) == 0
    assert [p.name for p in layout.releases.iterdir()] == ["20261201-000000"]
    assert r.restarts == 0 and r.posts == []
    assert all("-c" not in c for c in r.pip_installs()[:1]) and "-U" in r.pip_installs()[0]


def test_upgrade_reports_changed_versions(layout):
    old = make_release(layout, "20261201-000000")
    point_current(layout, old)
    r = FakeRunner(freeze="fastapi==0.168.0\nstarlette==1.0.0\nwebauthn==3.0.1\n")
    assert release.main(["--from", str(layout.current), "--upgrade-deps"], runner=r, layout=layout) == 0
    assert current_target(layout) != old.resolve()
    assert r.posts == ["🐍 Python packages updated: fastapi 0.136.1→0.168.0 (tests passed)"]


def test_tests_fail_skips_swap(layout):
    old = make_release(layout, "20261201-000000")
    point_current(layout, old)
    r = FakeRunner(freeze="fastapi==0.168.0\n", pytest_rc=1)
    assert release.main(["--from", str(layout.current), "--upgrade-deps"], runner=r, layout=layout) == 1
    assert current_target(layout) == old.resolve() and len(list(layout.releases.iterdir())) == 1
    assert r.restarts == 0
    assert r.posts == ["⚠️ Python update skipped: tests failed (1 failed, 130 passed in 9.1s)"]


def test_build_failure_leaves_current_untouched(layout, src):
    old = make_release(layout, "20261201-000000")
    point_current(layout, old)
    r = FakeRunner(pip_rc=1)
    assert release.main(["--from", str(src)], runner=r, layout=layout) == 1
    assert current_target(layout) == old.resolve() and [p.name for p in layout.releases.iterdir()] == [old.name]
    assert r.restarts == 0 and len(r.posts) == 1 and "failed at install" in r.posts[0]


def test_unhealthy_rolls_back(layout, src):
    old = make_release(layout, "20261201-000000")
    point_current(layout, old)
    r = FakeRunner(health=[False, True])
    assert release.main(["--from", str(src)], runner=r, layout=layout) == 1
    assert current_target(layout) == old.resolve() and r.restarts == 2
    assert [p.name for p in layout.releases.iterdir()] == [old.name]
    assert len(r.posts) == 1 and "rolled back" in r.posts[0]


def test_unhealthy_first_release_reports_without_rollback_target(layout, src):
    r = FakeRunner(health=[False])
    assert release.main(["--from", str(src)], runner=r, layout=layout) != 0
    assert len(r.posts) == 1 and "no previous release" in r.posts[0]


def test_no_tests_flag_skips_pytest_but_health_checks(layout, src):
    r = FakeRunner()
    assert release.main(["--from", str(src), "--no-tests"], runner=r, layout=layout) == 0
    assert not any(c[1:3] == ["-m", "pytest"] for c, _ in r.cmds)
    assert r.posts == ["🚀 Deployed abc1234 (tests skipped)"]


def test_activate_failure_without_restart_success(layout):
    a = make_release(layout, "20261201-000000")
    b = make_release(layout, "20261202-000000")
    point_current(layout, a)
    assert activate(layout, b, FakeRunner(health=[False, True])) == "rolled_back"
    assert current_target(layout) == a.resolve()


def test_prune_keeps_three_and_active(layout):
    names = [f"2026120{i}-000000" for i in range(1, 6)]
    for n in names:
        make_release(layout, n)
    point_current(layout, layout.releases / names[0])
    prune(layout, keep=3)
    assert sorted(p.name for p in layout.releases.iterdir()) == [names[0]] + names[2:]


def test_major_updates_reported_once(layout):
    rel = make_release(layout, "20261201-000000")
    outdated = [{"name": "fastapi", "version": "0.168.0", "latest_version": "1.0.0"},
                {"name": "starlette", "version": "1.0.0", "latest_version": "1.2.0"}]
    r = FakeRunner(outdated=outdated)
    assert major_updates(layout, rel, r) == [("fastapi", "0.168.0", "1.0.0")]
    assert major_updates(layout, rel, r) == []
    assert "fastapi" in json.loads(layout.notified.read_text())


def test_upgrade_posts_major_update_notice(layout):
    old = make_release(layout, "20261201-000000")
    point_current(layout, old)
    r = FakeRunner(outdated=[{"name": "fastapi", "version": "0.136.1", "latest_version": "1.0.0"}])
    release.main(["--from", str(layout.current), "--upgrade-deps"], runner=r, layout=layout)
    assert r.posts == ["ℹ️ Major update available: fastapi 0.136.1 → 1.0.0 (not installed)"]


@pytest.mark.skipif(sys.platform == "win32", reason="fcntl is POSIX-only; runs on the Pi")
def test_release_lock_prevents_concurrent_runs(layout, src):
    import fcntl

    layout.root.mkdir(parents=True)
    with open(layout.lockfile, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r = FakeRunner()
        assert release.main(["--from", str(src), "--upgrade-deps"], runner=r, layout=layout) == 0
    assert r.cmds == [] and not layout.releases.exists()


def test_notified_state_is_root_owned_location(layout):
    # /var/lib/garage is writable by the internet-facing app user; root must not write there
    assert layout.notified.parent == layout.root


def test_deploy_with_changed_requirements_skips_lock_constraints(layout, src):
    old = make_release(layout, "20261201-000000")
    (old / "requirements.txt").write_text("fastapi>=0.120,<1\n")
    point_current(layout, old)
    r = FakeRunner()
    assert release.main(["--from", str(src)], runner=r, layout=layout) == 0
    assert "-c" not in r.pip_installs()[0]


def test_failed_rollback_reports_app_down(layout, src):
    old = make_release(layout, "20261201-000000")
    point_current(layout, old)
    r = FakeRunner(health=[False, False])
    assert release.main(["--from", str(src)], runner=r, layout=layout) != 0
    assert len(r.posts) == 1 and "DOWN" in r.posts[0]


@pytest.mark.skipif(sys.platform == "win32", reason="fcntl is POSIX-only; runs on the Pi")
def test_deploy_blocked_by_lock_fails(layout, src):
    import fcntl

    layout.root.mkdir(parents=True)
    with open(layout.lockfile, "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert release.main(["--from", str(src)], runner=FakeRunner(), layout=layout) == 1
        assert release.main(["--from", str(src), "--upgrade-deps"], runner=FakeRunner(), layout=layout) == 0
