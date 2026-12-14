#!/bin/sh
# Try the staged firewall (/etc/garage/nftables.conf) with a 120 s dead-man switch:
#   sudo garage-firewall-try            apply now; auto-flush after 120 s unless confirmed
#   sudo garage-firewall-try confirm    (from a NEW ssh session) keep it and load it at boot
# Until confirmed, nothing is installed where nftables.service would load it at boot.
set -eu
RULES=/etc/garage/nftables.conf
[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }

if [ "${1:-}" = "confirm" ]; then
        touch /run/garage-fw-ok
        install -o root -g root -m 0644 "$RULES" /etc/nftables.conf
        systemctl enable --now nftables
        echo "Firewall confirmed and enabled at boot."
        exit 0
fi

rm -f /run/garage-fw-ok
nft -c -f "$RULES"
systemctl stop garage-fw-revert.timer garage-fw-revert.service 2>/dev/null || true
systemctl reset-failed garage-fw-revert.timer garage-fw-revert.service 2>/dev/null || true
systemd-run --quiet --unit garage-fw-revert --on-active=120 \
        /bin/sh -c '[ -e /run/garage-fw-ok ] || { nft flush ruleset; logger -t garage-fw "not confirmed: firewall reverted"; }'
nft -f /etc/garage/nftables.conf
echo "Firewall applied. Within 120 s, from a NEW ssh session run: sudo garage-firewall-try confirm"
