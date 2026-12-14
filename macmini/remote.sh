#!/bin/bash
# Reach the EncloSURE running on this Mac from anywhere, at a fixed https address, with Tailscale Funnel:
# free, no domain to buy, nothing to install on the computer or phone you open it from, and every
# build still runs here. Run after install.sh:  bash ~/EncloSURE/macmini/remote.sh
set -euo pipefail
PORT="${ENCLOSURE_PORT:-8000}"
say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
eval "$(/opt/homebrew/bin/brew shellenv 2>/dev/null || /usr/local/bin/brew shellenv)"

# Use the Tailscale app if it's already on this Mac, else the open-source one from Homebrew, which runs as
# a background service from boot (so it keeps working with nobody logged in) and can run Funnel.
TS=""
for c in "$(command -v tailscale || true)" /Applications/Tailscale.app/Contents/MacOS/Tailscale; do
  [ -n "$c" ] && [ -x "$c" ] && TS="$c" && break
done
if [ -z "$TS" ]; then
  say "Installing Tailscale (asks for your Mac password once, to run it as a service)"
  brew install tailscale
  sudo brew services start tailscale
  TS="$(command -v tailscale)"
  NEED_SUDO=sudo
  FRESH=1
else
  NEED_SUDO=""
  [[ "$TS" == /opt/homebrew/* || "$TS" == /usr/local/Cellar/* || "$TS" == /usr/local/bin/tailscale ]] && \
    ! [ -d /Applications/Tailscale.app ] && NEED_SUDO=sudo
fi
export TAILSCALE_BE_CLI=1

say "Starting Tailscale and signing this Mac in (a browser page opens or a link prints: sign in with Google, GitHub or Apple)"
if [ -d /Applications/Tailscale.app ]; then open -g -a Tailscale; sleep 3; fi
# Keep the settings this Mac already has (Tailscale refuses an "up" that would drop them); a brand-new
# install gets the name "enclosure", for a tidier address.
if $NEED_SUDO "$TS" status >/dev/null 2>&1; then
  :
elif $NEED_SUDO "$TS" up --accept-routes 2>/dev/null; then
  :
else
  $NEED_SUDO "$TS" up
fi
[ -n "${FRESH:-}" ] && $NEED_SUDO "$TS" set --hostname=enclosure || true
for _ in $(seq 1 30); do $NEED_SUDO "$TS" status >/dev/null 2>&1 && break; sleep 2; done

say "Opening port $PORT to the internet with Funnel (the first time, it prints a link to approve Funnel: open it)"
$NEED_SUDO "$TS" funnel --bg "$PORT"

say "Your address"
$NEED_SUDO "$TS" funnel status
echo
echo "Open the https://....ts.net address above from any browser, anywhere."
echo "It stays on through restarts. To stop sharing:  $NEED_SUDO $TS funnel --https=443 off"
