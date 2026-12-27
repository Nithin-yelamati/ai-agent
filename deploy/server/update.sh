#!/usr/bin/env bash
# Update the Jarvis server to the latest main and restart it (docs/SERVER_MODE.md).
#   bash deploy/server/update.sh
# Stops if you changed files on the server, so nothing of yours is overwritten.
set -euo pipefail
cd "$(dirname "$0")/../.."

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "You changed files here (git status shows them). Commit or undo them first; nothing was updated."
  exit 1
fi
before="$(git rev-parse --short HEAD)"
git pull --ff-only -q
after="$(git rev-parse --short HEAD)"
if [ "$before" = "$after" ]; then
  echo "Already up to date ($after)."
  exit 0
fi
echo "Updated $before -> $after:"
git log --oneline "$before..$after" | head -20
.venv/bin/pip install -q -r requirements-server.txt
sudo systemctl restart jarvis
sleep 3
if systemctl is-active --quiet jarvis; then
  echo "Jarvis restarted. Send /version to the bot to check: it should say $after."
else
  echo "Jarvis didn't come back up. Look at: journalctl -u jarvis -n 50"
  exit 1
fi
