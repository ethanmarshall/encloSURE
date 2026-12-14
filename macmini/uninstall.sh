#!/bin/bash
# Stop the background service and remove it. Add --all to delete ~/EncloSURE too.
LABEL="com.ethanmarshall.enclosure"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootout "gui/$(id -u)/$LABEL.update" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist" "$HOME/Library/LaunchAgents/$LABEL.update.plist"
rm -f "$HOME/.local/bin/prusa-slicer"
[ "${1:-}" = "--all" ] && rm -rf "$HOME/EncloSURE" "$HOME/Library/Logs/EncloSURE"
echo "EncloSURE is no longer running in the background."
