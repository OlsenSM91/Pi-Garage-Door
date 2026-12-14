#!/usr/bin/env bash
# Deploy the committed HEAD to the Pi (never automatic):  ops/deploy.sh [ssh-host]
# Streams `git archive HEAD` to a temp dir on the Pi and runs release.py there, which
# builds a new release, runs the tests, swaps it in, health-checks and rolls back on failure.
set -euo pipefail

HOST="${1:-garagepi}"
cd "$(git rev-parse --show-toplevel)"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        echo "note: uncommitted changes are NOT deployed (deploying HEAD)" >&2
fi
SHA="$(git rev-parse --short HEAD)"

git archive --format=tar HEAD | ssh "$HOST" "set -e
d=\$(mktemp -d)
trap 'rm -rf \"\$d\"' EXIT
tar -x -C \"\$d\"
echo $SHA > \"\$d/.git-sha\"
sudo /usr/bin/python3 -B \"\$d/ops/release.py\" --from \"\$d\""
