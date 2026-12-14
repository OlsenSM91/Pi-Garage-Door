import io
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FILES = ROOT / "ops" / "files"


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def unit_keys(text):
    keys = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith(("#", ";")):
            k, v = line.split("=", 1)
            keys.setdefault(k.strip(), []).append(v.strip())
    return keys


def test_app_unit_has_every_hardening_key():
    k = unit_keys(read("ops/files/garage-door.service"))
    expected = {
        "User": "garagedoor", "Group": "garagedoor", "SupplementaryGroups": "gpio video",
        "EnvironmentFile": "/etc/garage/garage.env", "WorkingDirectory": "/var/lib/garage",
        "ExecStart": "/opt/garage/current/venv/bin/python /opt/garage/current/main.py",
        "Restart": "always", "NoNewPrivileges": "yes", "ProtectSystem": "strict",
        "ReadWritePaths": "/var/lib/garage", "ProtectHome": "yes", "PrivateTmp": "yes",
        "ProtectKernelTunables": "yes", "ProtectKernelModules": "yes", "ProtectKernelLogs": "yes",
        "ProtectControlGroups": "yes", "RestrictNamespaces": "yes", "LockPersonality": "yes",
        "RestrictRealtime": "yes", "RestrictSUIDSGID": "yes", "CapabilityBoundingSet": "",
        "SystemCallFilter": "@system-service", "Environment": "PYTHONUNBUFFERED=1",
    }
    for key, value in expected.items():
        assert k.get(key) == [value], key
    assert "PrivateDevices" not in k and "DeviceAllow" not in k


def test_helper_units_run_ops_scripts():
    boot = unit_keys(read("ops/files/garage-boot-notify.service"))
    assert boot["Type"] == ["oneshot"]
    assert boot["ExecStart"] == ["/usr/bin/python3 /opt/garage/current/ops/notify.py boot"]
    assert "garage-door.service" in boot["After"][0] and boot["WantedBy"] == ["multi-user.target"]
    svc = unit_keys(read("ops/files/garage-pydeps-update.service"))
    assert svc["ExecStart"] == [
        "/usr/bin/python3 /opt/garage/current/ops/release.py --from /opt/garage/current --upgrade-deps"]
    assert svc["TimeoutStartSec"] == ["45min"]
    timer = unit_keys(read("ops/files/garage-pydeps-update.timer"))
    assert timer["OnCalendar"] == ["Sun *-*-* 04:30"] and timer["Persistent"] == ["true"]
    apt_t = unit_keys(read("ops/files/apt-daily-upgrade.timer.d/10-garage.conf"))
    assert apt_t["OnCalendar"] == ["", "*-*-* 02:30"]
    apt_s = unit_keys(read("ops/files/apt-daily-upgrade.service.d/10-garage-notify.conf"))
    assert apt_s["ExecStartPost"] == ["-/usr/bin/python3 /opt/garage/current/ops/notify.py os-updates"]


def test_unattended_upgrades_config():
    text = read("ops/files/52garage-unattended")
    for origin in ("origin=Debian,codename=${distro_codename}\"",
                   "origin=Debian,codename=${distro_codename}-security\"",
                   "origin=Debian,codename=${distro_codename}-updates\"",
                   "origin=Raspberry Pi Foundation,codename=${distro_codename}\""):
        assert origin in text
    for setting in ('Automatic-Reboot "true"', 'Automatic-Reboot-WithUsers "true"',
                    'Automatic-Reboot-Time "03:30"', 'Remove-Unused-Kernel-Packages "true"',
                    'Remove-Unused-Dependencies "true"', '"--force-confdef"', '"--force-confold"'):
        assert setting in text
    auto = read("ops/files/20auto-upgrades")
    assert 'Update-Package-Lists "1"' in auto and 'Unattended-Upgrade "1"' in auto


def test_firewall_lan_only_ports_22_and_3070():
    text = read("ops/files/nftables.conf")
    assert "policy drop" in text and "define LAN = 10.0.0.0/24" in text
    ports = set()
    for m in re.finditer(r"tcp dport \{?([0-9, ]+)\}?", text):
        ports |= {int(p) for p in m.group(1).replace(",", " ").split()}
    assert ports == {22, 3070}
    for line in text.splitlines():
        if "tcp dport" in line:
            assert "ip saddr $LAN" in line and "ip6" not in line


def test_firewall_try_reverts_unless_confirmed():
    text = read("ops/files/firewall-try.sh")
    assert "/run/garage-fw-ok" in text and "nft flush ruleset" in text and "120" in text


def test_sshd_drop_in():
    assert re.search(r"^PermitRootLogin no$", read("ops/files/10-garage-hardening.conf"), re.M)


def test_manage_wrapper():
    text = read("ops/files/garage-manage")
    assert ("exec sudo -u garagedoor /opt/garage/current/venv/bin/python /opt/garage/current/manage.py "
            "--db /var/lib/garage/garage.db \"$@\"") in text


def test_install_script_never_touches_firewall_or_upgrades():
    text = read("ops/install.sh")
    assert "set -euo pipefail" in text
    assert "nft -f" not in text and "full-upgrade" not in text and "dist-upgrade" not in text
    assert "apt-get -s purge" in text and "sshd -t" in text


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
@pytest.mark.parametrize("script", ["ops/install.sh", "ops/deploy.sh", "ops/files/firewall-try.sh",
                                    "ops/files/garage-manage"])
def test_scripts_parse(script):
    assert subprocess.run([shutil.which("bash"), "-n", str(ROOT / script)]).returncode == 0


def test_manage_reads_system_env_file(tmp_path, monkeypatch):
    import manage

    env = tmp_path / "garage.env"
    env.write_text(f"DB_PATH={tmp_path / 'sys.db'}\n")
    monkeypatch.setattr(manage, "SYSTEM_ENV", str(env))
    monkeypatch.setattr(os, "environ", {k: v for k, v in os.environ.items() if k != "DB_PATH"})
    assert manage.main(["list"], out=io.StringIO()) == 0
    assert (tmp_path / "sys.db").exists()


def test_os_updates_ignores_stale_log(tmp_path):
    from ops import notify

    log = tmp_path / "uu.log"
    log.write_text((ROOT / "tests" / "data" / "uu-upgraded.log").read_text())
    old = time.time() - 6 * 3600
    os.utime(log, (old, old))
    env = tmp_path / "e"
    env.write_text("DISCORD_WEBHOOK_URL=https://discord.invalid/x\n")
    calls = []
    notify.main(["os-updates", "--log", str(log), "--reboot-file", str(tmp_path / "rr"), "--env", str(env)],
                post=lambda url, msg, **kw: calls.append(msg))
    assert calls == []


def test_firewall_is_staged_not_boot_loaded():
    install = read("ops/install.sh")
    assert "/etc/nftables.conf" not in install and "/etc/garage/nftables.conf" in install
    fw = read("ops/files/firewall-try.sh")
    assert "nft -f /etc/garage/nftables.conf" in fw
    assert "confirm" in fw and "systemctl enable --now nftables" in fw


def test_install_db_copy_is_atomic_and_venv_installed():
    install = read("ops/install.sh")
    assert "garage.db.tmp" in install and "python3-venv" in install
