#!/bin/bash
# Set up printing from the page (the Printer tab): asks for the printer's details, keeps them in
# ~/EncloSURE/.env (never in git), installs ffmpeg for the camera picture, and restarts the site.
#   bash ~/EncloSURE/macmini/printer-setup.sh
#
# Before you run it, on the printer's screen: turn on LAN Only mode, then Developer Mode under it.
# That turns off Bambu's cloud and the Bambu Handy app for this printer: the page takes their place.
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
SERIAL="$(ask BAMBU_SERIAL "Serial number (Settings > Device):")"
CODE="$(ask BAMBU_ACCESS_CODE "LAN access code (Settings > Network, 8 characters):" secret)"
MODEL="$(ask BAMBU_MODEL "Model: h3c, h2, x1, a1 or p2s:")"; MODEL="${MODEL:-h3c}"
PIN="$(ask BAMBU_PRINT_PIN "A PIN the page asks for before it starts or stops a print (6+ digits):" secret)"
if [ -z "$HOST" ] || [ -z "$SERIAL" ] || [ -z "$CODE" ] || [ ${#PIN} -lt 6 ]; then
  echo "Need the address, serial, access code and a PIN of 6 or more characters. Nothing changed."; exit 1
fi
if [ -z "$(current ENCLOSURE_PASSWORD)" ]; then
  echo "The site has no password yet. The Funnel address is public, so set one now (any user name works at the prompt)."
  SITEPW="$(ask ENCLOSURE_PASSWORD "Site password:" secret)"
fi

touch "$ENV"; chmod 600 "$ENV"
keep="$(grep -v -E '^(BAMBU_HOST|BAMBU_SERIAL|BAMBU_ACCESS_CODE|BAMBU_MODEL|BAMBU_PRINT_PIN)=' "$ENV" || true)"
{
  if [ -n "$keep" ]; then printf '%s\n' "$keep"; fi
  printf 'BAMBU_HOST=%s\nBAMBU_SERIAL=%s\nBAMBU_ACCESS_CODE=%s\nBAMBU_MODEL=%s\nBAMBU_PRINT_PIN=%s\n' "$HOST" "$SERIAL" "$CODE" "$MODEL" "$PIN"
  if [ -n "${SITEPW:-}" ]; then printf 'ENCLOSURE_PASSWORD=%s\n' "$SITEPW"; fi
} > "$ENV.new"
mv "$ENV.new" "$ENV"; chmod 600 "$ENV"

command -v ffmpeg >/dev/null || brew install ffmpeg >/dev/null || echo "ffmpeg didn't install: the camera picture won't work until it does."
[ -d /Applications/BambuStudio.app ] || [ -d "$HOME/Applications/BambuStudio.app" ] || echo "Bambu Studio isn't in Applications: the page can't slice without it."

uv pip install -q --python "$APP/.venv/bin/python" -e "$APP[web]"
launchctl kickstart -k "gui/$(id -u)/$LABEL"
echo "Saved to $ENV and restarted. Open the site's Printer tab."
