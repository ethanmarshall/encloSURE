#!/bin/bash
# EncloSURE on a Mac, running in the background.
#   curl -fsSL https://raw.githubusercontent.com/ethanmarshall/enclosure/main/macmini/install.sh | bash
# or, from a checkout:  bash macmini/install.sh
#
# What it does (nothing needs sudo except Homebrew's own first install):
#   1. Homebrew, then uv (Python), git, and the PrusaSlicer app if they aren't there yet.
#   2. The EncloSURE code in ~/EncloSURE, with its own Python in ~/EncloSURE/.venv.
#   3. PrintQuote (the /quote/ page) built with Node, if you say yes; draftwright (drawings) too, if you say yes.
#   4. A login item (launchd) that runs the site at http://localhost:8000 and restarts it if it stops.
# Run it again any time to update; macmini/uninstall.sh takes it all off.
set -euo pipefail

main() {
APP="$HOME/EncloSURE"
PORT="${ENCLOSURE_PORT:-8000}"
LABEL="com.ethanmarshall.enclosure"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOGS="$HOME/Library/Logs/EncloSURE"
say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ask() { local a; read -r -p "$1 [y/N] " a </dev/tty || true; [[ "$a" =~ ^[Yy] ]]; }

say "Homebrew"
if ! command -v brew >/dev/null; then
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
fi
eval "$(/opt/homebrew/bin/brew shellenv 2>/dev/null || /usr/local/bin/brew shellenv)"
brew install uv git >/dev/null

say "PrusaSlicer (for print times and grams)"
if [ ! -d /Applications/PrusaSlicer.app ] && [ ! -d "$HOME/Applications/PrusaSlicer.app" ]; then
  brew install --cask prusaslicer || echo "PrusaSlicer didn't install; the site works without it, minus slicing."
fi
mkdir -p "$HOME/.local/bin"
for p in /Applications/PrusaSlicer.app "$HOME/Applications/PrusaSlicer.app"; do
  [ -x "$p/Contents/MacOS/PrusaSlicer" ] && ln -sf "$p/Contents/MacOS/PrusaSlicer" "$HOME/.local/bin/prusa-slicer"
done

say "EncloSURE code in $APP"
if [ -d "$APP/.git" ]; then
  git -C "$APP" pull --ff-only
else
  git clone https://github.com/ethanmarshall/enclosure "$APP"
fi
cd "$APP"
[ -x .venv/bin/python ] || uv venv --python 3.12 .venv >/dev/null
uv pip install --python .venv/bin/python -e ".[web]"

EXTRA_ENV=""
if [ ! -d "$APP/.printquote/dist" ] && ask "Build PrintQuote (the /quote/ page)? Needs Node, about 400 MB while building"; then
  brew install node >/dev/null
  rm -rf "$APP/.printquote" && git clone --filter=blob:none https://github.com/ethanmarshall/printquote "$APP/.printquote"
  (cd "$APP/.printquote" && npm ci --no-audit --no-fund && VITE_SLICE_API=/api/slice VITE_HOME_URL=/ VITE_HOME_LABEL=EncloSURE npm run build && rm -rf node_modules)
fi
[ -d "$APP/.printquote/dist" ] && EXTRA_ENV+="<key>PRINTQUOTE_DIST</key><string>$APP/.printquote/dist</string>"
if [ ! -x "$APP/.draftwright/target/release/draftwright" ] && ask "Build draftwright (drawings from STEP files)? Needs Rust, about 1.5 GB while building"; then
  brew install rust >/dev/null
  rm -rf "$APP/.draftwright" && git clone --filter=blob:none https://github.com/ethanmarshall/draftwright-rust "$APP/.draftwright"
  (cd "$APP/.draftwright" && cargo build --release --bin draftwright && find target/release -mindepth 1 -maxdepth 1 ! -name draftwright -exec rm -rf {} +)
fi
[ -x "$APP/.draftwright/target/release/draftwright" ] && EXTRA_ENV+="<key>DRAFTWRIGHT</key><string>$APP/.draftwright/target/release/draftwright</string>"

say "Background service (starts at login, restarts if it stops)"
mkdir -p "$LOGS" "$HOME/Library/LaunchAgents"
WORKERS=$(( $(sysctl -n hw.perflevel0.physicalcpu 2>/dev/null || echo 4) / 2 )); [ "$WORKERS" -lt 2 ] && WORKERS=2
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>WorkingDirectory</key><string>$APP</string>
  <key>ProgramArguments</key><array>
    <string>$APP/.venv/bin/uvicorn</string><string>enclosure.web:app</string>
    <string>--host</string><string>0.0.0.0</string><string>--port</string><string>$PORT</string>
    <string>--workers</string><string>$WORKERS</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    <key>PYTHONUTF8</key><string>1</string><key>LANG</key><string>en_US.UTF-8</string>
    $EXTRA_ENV
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$LOGS/server.log</string>
  <key>StandardErrorPath</key><string>$LOGS/server.log</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"

# And an updater: every 10 minutes it pulls whatever's new on GitHub and restarts the site, so changes
# made there reach this Mac on their own.
UPLIST="$HOME/Library/LaunchAgents/$LABEL.update.plist"
cat > "$UPLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL.update</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$APP/macmini/update.sh</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
  <key>StartInterval</key><integer>600</integer>
  <key>StandardOutPath</key><string>$LOGS/update.log</string>
  <key>StandardErrorPath</key><string>$LOGS/update.log</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)/$LABEL.update" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$UPLIST"

say "Waiting for it to start"
for _ in $(seq 1 60); do curl -fs "http://localhost:$PORT/" >/dev/null && break; sleep 2; done
if curl -fs "http://localhost:$PORT/" >/dev/null; then
  HOST=$(scutil --get LocalHostName 2>/dev/null || hostname -s)
  echo "Running."
  echo "  On this Mac:            http://localhost:$PORT"
  echo "  Other devices at home:  http://$HOST.local:$PORT"
  echo "  Logs:                   $LOGS/server.log"
  echo "To reach it from anywhere:  bash $APP/macmini/remote.sh"
else
  echo "It didn't answer yet: see $LOGS/server.log"
fi
}

# The whole script is read before any of it runs, so nothing it starts can swallow the rest of it from a pipe.
main "$@" </dev/null
