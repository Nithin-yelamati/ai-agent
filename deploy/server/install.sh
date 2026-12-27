#!/usr/bin/env bash
# Jarvis server mode on Ubuntu/Debian (Google Cloud e2-micro, Raspberry Pi OS, an old laptop...).
# Run from the project folder:  bash deploy/server/install.sh
# It installs Python packages and cloudflared, then starts Jarvis as a service that comes back
# after reboots. It never asks for or prints your keys: put them in .env yourself first.
set -euo pipefail

DIR="$(cd "$(dirname "$0")/../.." && pwd)"
USER_NAME="$(id -un)"
cd "$DIR"

if [ ! -f .env ]; then
  echo "No .env here. Copy it:  cp .env.example .env  and fill in your keys (see docs/SERVER_MODE.md)."
  exit 1
fi
grep -q '^TELEGRAM_BOT=off' .env && echo "Note: .env has TELEGRAM_BOT=off; the server should answer Telegram, so remove that line here (keep it on the laptop)."

echo "== 1/4 Python"
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-venv python3-pip curl ffmpeg >/dev/null
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements-server.txt

echo "== 2/4 cloudflared (the free tunnel Twilio calls come in through)"
if ! command -v cloudflared >/dev/null; then
  case "$(uname -m)" in
    x86_64) ARCH=amd64 ;; aarch64|arm64) ARCH=arm64 ;; armv7l) ARCH=arm ;; *) ARCH="" ;;
  esac
  if [ -n "$ARCH" ]; then
    curl -fsSL -o /tmp/cloudflared "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$ARCH"
    sudo install -m 755 /tmp/cloudflared /usr/local/bin/cloudflared
  else
    echo "Unknown CPU $(uname -m): install cloudflared yourself, or calls stay off."
  fi
fi

echo "== 3/4 a quick check"
JARVIS_ROLE=server .venv/bin/python - <<'PY'
from app.config import get_settings
from app.server.__main__ import check
for line in check(get_settings()):
    print("  ", line)
PY

echo "== 4/4 the service"
sed -e "s#__USER__#$USER_NAME#g" -e "s#__DIR__#$DIR#g" deploy/server/jarvis.service | sudo tee /etc/systemd/system/jarvis.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now jarvis
sleep 3
sudo systemctl --no-pager --lines=15 status jarvis || true
echo
echo "Done. Logs: journalctl -u jarvis -f    Restart: sudo systemctl restart jarvis"
echo "On the LAPTOP, add TELEGRAM_BOT=off to .env so only the server reads the bot."
echo "Then send /status to the bot from your phone: it should say it runs on the server."
