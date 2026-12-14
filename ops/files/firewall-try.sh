#!/bin/sh
# Apply /etc/nftables.conf with a 120 s dead-man switch: unless you confirm with
#   sudo touch /run/garage-fw-ok
# from a NEW ssh session within 120 s, the ruleset is flushed (back to no firewall).
# After confirming, make it permanent with: sudo systemctl enable --now nftables
set -eu
[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }
rm -f /run/garage-fw-ok
nft -c -f /etc/nftables.conf
systemctl stop garage-fw-revert.timer garage-fw-revert.service 2>/dev/null || true
systemctl reset-failed garage-fw-revert.timer garage-fw-revert.service 2>/dev/null || true
systemd-run --quiet --unit garage-fw-revert --on-active=120 \
        /bin/sh -c '[ -e /run/garage-fw-ok ] || { nft flush ruleset; logger -t garage-fw "not confirmed: firewall reverted"; }'
nft -f /etc/nftables.conf
echo "Firewall applied. Confirm within 120 s from a new ssh session: sudo touch /run/garage-fw-ok"
