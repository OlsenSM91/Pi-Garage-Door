#!/usr/bin/env bash
# Configure the garage Pi (idempotent; run as root from an unpacked source tree):
#   sudo bash ops/install.sh
# Creates the garagedoor user and /opt/garage, /var/lib/garage, /etc/garage; migrates the
# old ~garage/garage .env and database; installs systemd units, apt auto-update config,
# the sshd hardening drop-in and the (not yet active) firewall file; turns off unused
# network services. It does NOT apply the firewall (see garage-firewall-try) and does NOT
# install OS upgrades. The new app unit takes effect when release.py activates a release.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
FILES="$HERE/files"
OLD_APP=/home/garage/garage
APP_USER=garagedoor
export DEBIAN_FRONTEND=noninteractive

log() { echo "==> $*"; }

[ "$(id -u)" -eq 0 ] || { echo "install.sh must run as root" >&2; exit 1; }

log "service user"
getent group "$APP_USER" >/dev/null || groupadd --system "$APP_USER"
id "$APP_USER" >/dev/null 2>&1 || useradd --system --gid "$APP_USER" --home-dir /var/lib/garage \
        --no-create-home --shell /usr/sbin/nologin "$APP_USER"
usermod -a -G gpio,video "$APP_USER"

log "directories"
install -d -o root -g "$APP_USER" -m 0750 /opt/garage /opt/garage/releases /etc/garage
install -d -o "$APP_USER" -g "$APP_USER" -m 0700 /var/lib/garage

log "environment file"
if [ ! -e /etc/garage/garage.env ]; then
        [ -f "$OLD_APP/.env" ] || { echo "missing $OLD_APP/.env and /etc/garage/garage.env" >&2; exit 1; }
        { grep -v '^DB_PATH=' "$OLD_APP/.env"; echo; echo "DB_PATH=/var/lib/garage/garage.db"; } \
                > /etc/garage/garage.env.new
        chown root:"$APP_USER" /etc/garage/garage.env.new
        chmod 0640 /etc/garage/garage.env.new
        mv /etc/garage/garage.env.new /etc/garage/garage.env
        log "  migrated $OLD_APP/.env"
else
        log "  /etc/garage/garage.env exists, left as is"
fi

log "database"
if [ ! -e /var/lib/garage/garage.db ] && [ -f "$OLD_APP/garage.db" ]; then
        # SQLite online backup: consistent even while the old service is still running.
        rm -f /var/lib/garage/garage.db.tmp
        /usr/bin/python3 - "$OLD_APP/garage.db" /var/lib/garage/garage.db.tmp <<'PY'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close()
src.close()
PY
        chown "$APP_USER":"$APP_USER" /var/lib/garage/garage.db.tmp
        chmod 0600 /var/lib/garage/garage.db.tmp
        mv /var/lib/garage/garage.db.tmp /var/lib/garage/garage.db  # only a complete copy gets the real name
        log "  copied $OLD_APP/garage.db"
else
        log "  /var/lib/garage/garage.db exists (or nothing to migrate), left as is"
fi

log "packages"
apt-get update -q
apt-get install -y -q unattended-upgrades nftables python3-venv

log "unattended-upgrades config"
install -o root -g root -m 0644 "$FILES/52garage-unattended" /etc/apt/apt.conf.d/52garage-unattended
install -o root -g root -m 0644 "$FILES/20auto-upgrades" /etc/apt/apt.conf.d/20auto-upgrades

log "systemd units"
install -o root -g root -m 0644 "$FILES/garage-door.service" /etc/systemd/system/garage-door.service
install -o root -g root -m 0644 "$FILES/garage-boot-notify.service" /etc/systemd/system/garage-boot-notify.service
install -o root -g root -m 0644 "$FILES/garage-pydeps-update.service" /etc/systemd/system/garage-pydeps-update.service
install -o root -g root -m 0644 "$FILES/garage-pydeps-update.timer" /etc/systemd/system/garage-pydeps-update.timer
install -d -m 0755 /etc/systemd/system/apt-daily-upgrade.timer.d /etc/systemd/system/apt-daily-upgrade.service.d
install -o root -g root -m 0644 "$FILES/apt-daily-upgrade.timer.d/10-garage.conf" \
        /etc/systemd/system/apt-daily-upgrade.timer.d/10-garage.conf
install -o root -g root -m 0644 "$FILES/apt-daily-upgrade.service.d/10-garage-notify.conf" \
        /etc/systemd/system/apt-daily-upgrade.service.d/10-garage-notify.conf

log "firewall rules staged (not loaded at boot until confirmed via garage-firewall-try)"
install -o root -g root -m 0644 "$FILES/nftables.conf" /etc/garage/nftables.conf
install -o root -g root -m 0755 "$FILES/firewall-try.sh" /usr/local/sbin/garage-firewall-try

log "admin wrapper"
install -o root -g root -m 0755 "$FILES/garage-manage" /usr/local/bin/garage-manage

log "unused network services off"
for u in rpcbind.service rpcbind.socket nfs-blkmap.service; do
        systemctl disable --now "$u" >/dev/null 2>&1 || true
        systemctl mask "$u" >/dev/null
done
for u in avahi-daemon.socket avahi-daemon.service bluetooth.service; do
        systemctl disable --now "$u" >/dev/null 2>&1 || true
done

log "remote-desktop software"
RD_PKGS="realvnc-vnc-server wayvnc rpi-connect rpi-connect-lite"
installed=""
for p in $RD_PKGS; do
        if dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "install ok installed"; then
                installed="$installed $p"
        fi
done
if [ -n "$installed" ]; then
        # shellcheck disable=SC2086
        sim="$(apt-get -s purge $installed)"
        desktop="$(printf '%s\n' "$sim" | awk '/^Purg |^Remv /{print $2}' \
                | grep -E '^(raspberrypi-ui-mods|rpd-|task-)' || true)"
        if [ -n "$desktop" ]; then
                log "  purge would remove desktop packages ($(echo $desktop)); masking units instead"
                systemctl disable --now vncserver-x11-serviced.service vncserver-virtuald.service \
                        wayvnc.service >/dev/null 2>&1 || true
                systemctl mask vncserver-x11-serviced.service vncserver-virtuald.service wayvnc.service \
                        wayvnc-control.service >/dev/null
                systemctl --global mask rpi-connect.service rpi-connect-wayvnc.service \
                        rpi-connect-wayvnc-watcher.path wayvnc.service >/dev/null
        else
                # shellcheck disable=SC2086
                apt-get purge -y -q $installed
                log "  purged:$installed"
        fi
else
        log "  none installed"
fi

log "sshd hardening"
install -o root -g root -m 0644 "$FILES/10-garage-hardening.conf" /etc/ssh/sshd_config.d/10-garage-hardening.conf
if sshd -t; then
        systemctl reload ssh
        if sshd -T 2>/dev/null | grep -qx "permitrootlogin no"; then
                log "  PermitRootLogin no (active)"
        else
                log "  WARNING: sshd -T does not report 'permitrootlogin no'; check other sshd_config.d files"
        fi
else
        rm -f /etc/ssh/sshd_config.d/10-garage-hardening.conf
        echo "sshd config test failed; drop-in removed, ssh not reloaded" >&2
        exit 1
fi

log "enable units"
systemctl daemon-reload
systemctl enable garage-door.service garage-boot-notify.service >/dev/null
systemctl enable --now garage-pydeps-update.timer >/dev/null
systemctl enable --now apt-daily.timer apt-daily-upgrade.timer >/dev/null
systemctl restart apt-daily-upgrade.timer

log "done. Next: sudo /usr/bin/python3 <tree>/ops/release.py --from <tree>"
