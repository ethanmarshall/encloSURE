#!/bin/bash
# Pull the latest EncloSURE and restart it, if there's anything new. The background updater runs this
# every 10 minutes; run it by hand any time:  bash ~/EncloSURE/macmini/update.sh [--force]
set -euo pipefail
APP="$HOME/EncloSURE"; LABEL="com.ethanmarshall.enclosure"
eval "$(/opt/homebrew/bin/brew shellenv 2>/dev/null || /usr/local/bin/brew shellenv)"
git -C "$APP" fetch -q origin main
if [ "${1:-}" != "--force" ] && [ "$(git -C "$APP" rev-parse HEAD)" = "$(git -C "$APP" rev-parse origin/main)" ]; then
  exit 0
fi
git -C "$APP" merge -q --ff-only origin/main
uv pip install -q --python "$APP/.venv/bin/python" -e "$APP[web]"
launchctl kickstart -k "gui/$(id -u)/$LABEL"
MSG="$(git -C "$APP" log -1 --format='%s' | cut -c1-120)"
MSG="$(printf %s "$MSG" | tr -d '"\')"
VER="$(sed -n 's/^version = "\(.*\)"/\1/p' "$APP/pyproject.toml" | head -1)"
# Wait for it to answer, then say so in a Mac notification.
for _ in $(seq 1 60); do curl -fs "http://localhost:${ENCLOSURE_PORT:-8000}/api/version" >/dev/null && break; sleep 2; done
osascript -e "display notification \"$MSG\" with title \"EncloSURE updated to v$VER\" sound name \"Glass\"" 2>/dev/null || true
echo "$(date '+%F %T') updated to v$VER $(git -C "$APP" log -1 --format='%h %s')"
