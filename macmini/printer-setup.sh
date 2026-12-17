#!/bin/bash
# Set up printing from the page (the Printer tab): asks for the printer's details, keeps them in
# ~/EncloSURE/.env (never in git), installs ffmpeg for the camera picture, and restarts the site.
#   bash ~/EncloSURE/macmini/printer-setup.sh
#
# The printer can stay on Bambu's cloud: the page then copies sliced files to it and you start them from
# Bambu Handy. Answer yes to Developer Mode only if you've turned on LAN Only mode and Developer Mode on the
# printer's screen (that turns off the cloud and Handy); then the page starts and stops prints itself.
set -euo pipefail
APP="$HOME/EncloSURE"; ENV="$APP/.env"; LABEL="com.ethanmarshall.enclosure"
eval "$(/opt/homebrew/bin/brew shellenv 2>/dev/null || /usr/local/bin/brew shellenv)"

current() { [ -f "$ENV" ] && sed -n "s/^$1=//p" "$ENV" | tail -1 || true; }
ask() {  # ask NAME "question" [secret]
  local now; now="$(current "$1")"
  local shown="$now"; [ -n "${3:-}" ] && [ -n "$now" ] && shown="(kept)"
  local a
  if [ -n "${3:-}" ]; then read -r -s -p "$2 ${shown:+[$shown] }" a </dev/tty; echo >&2; else read -r -p "$2 ${shown:+[$shown] }" a </dev/tty; fi
  printf '%s' "${a:-$now}"
}

echo "Printer details (Enter keeps what's there)."
HOST="$(ask BAMBU_HOST "Printer's IP address (printer screen: Settings > Network):")"
CODE="$(ask BAMBU_ACCESS_CODE "LAN access code (Settings > Network, 8 characters):" secret)"
DEV="$(ask BAMBU_DEVELOPER_MODE "Is the printer in LAN Only mode with Developer Mode on? 1 for yes, 0 for no (keeps the cloud):")"; DEV="${DEV:-0}"
SERIAL=""; [ "$DEV" = "1" ] && SERIAL="$(ask BAMBU_SERIAL "Serial number (Settings > Device):")"
MODEL="$(ask BAMBU_MODEL "Model: h3c, h2, x1, a1 or p2s:")"; MODEL="${MODEL:-h3c}"
PIN="$(ask BAMBU_PRINT_PIN "A PIN the page asks for before it sends anything to the printer (6+ digits):" secret)"
if [ -z "$HOST" ] || [ -z "$CODE" ] || [ ${#PIN} -lt 6 ] || { [ "$DEV" = "1" ] && [ -z "$SERIAL" ]; }; then
  echo "Need the address, access code, a PIN of 6 or more characters (and the serial for Developer Mode). Nothing changed."; exit 1
fi
if [ -z "$(current ENCLOSURE_PASSWORD)" ]; then
  echo "The site has no password yet. The Funnel address is public, so set one now (any user name works at the prompt)."
  SITEPW="$(ask ENCLOSURE_PASSWORD "Site password:" secret)"
fi

touch "$ENV"; chmod 600 "$ENV"
keep="$(grep -v -E '^(BAMBU_HOST|BAMBU_SERIAL|BAMBU_ACCESS_CODE|BAMBU_MODEL|BAMBU_PRINT_PIN|BAMBU_DEVELOPER_MODE)=' "$ENV" || true)"
{
  if [ -n "$keep" ]; then printf '%s\n' "$keep"; fi
  printf 'BAMBU_HOST=%s\nBAMBU_ACCESS_CODE=%s\nBAMBU_MODEL=%s\nBAMBU_PRINT_PIN=%s\nBAMBU_DEVELOPER_MODE=%s\n' "$HOST" "$CODE" "$MODEL" "$PIN" "$DEV"
  if [ -n "$SERIAL" ]; then printf 'BAMBU_SERIAL=%s\n' "$SERIAL"; fi
  if [ -n "${SITEPW:-}" ]; then printf 'ENCLOSURE_PASSWORD=%s\n' "$SITEPW"; fi
} > "$ENV.new"
mv "$ENV.new" "$ENV"; chmod 600 "$ENV"

command -v ffmpeg >/dev/null || brew install ffmpeg >/dev/null || echo "ffmpeg didn't install: the camera picture won't work until it does."
[ -d /Applications/BambuStudio.app ] || [ -d "$HOME/Applications/BambuStudio.app" ] || echo "Bambu Studio isn't in Applications: the page can't slice without it."

uv pip install -q --python "$APP/.venv/bin/python" -e "$APP[web]"
launchctl kickstart -k "gui/$(id -u)/$LABEL"
echo "Saved to $ENV and restarted. Open the site's Printer tab."
