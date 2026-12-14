#!/bin/bash
# Pull the latest EncloSURE and restart it: bash ~/EncloSURE/macmini/update.sh
set -euo pipefail
APP="$HOME/EncloSURE"; LABEL="com.ethanmarshall.enclosure"
eval "$(/opt/homebrew/bin/brew shellenv 2>/dev/null || /usr/local/bin/brew shellenv)"
git -C "$APP" pull --ff-only
uv pip install --python "$APP/.venv/bin/python" -e "$APP[web]" >/dev/null
launchctl kickstart -k "gui/$(id -u)/$LABEL"
echo "Updated and restarted."
