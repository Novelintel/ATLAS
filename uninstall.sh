#!/bin/sh
set -eu

id="io.github.atlas.Atlas"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
here="$(cd "$(dirname "$0")" && pwd -P)"
(cd "$here" && python3 -B -c "from atlas import shortcut; shortcut.drop()") >/dev/null 2>&1 || true
rm -f "$HOME/.local/bin/atlas" "$data/applications/$id.desktop" "$data/icons/hicolor/scalable/apps/$id.svg" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/$id.desktop"
if command -v update-desktop-database >/dev/null 2>&1; then update-desktop-database "$data/applications" || true; fi
echo "ATLAS was removed from the app menu."

if [ -d "$data/ATLAS" ] && [ -t 0 ]; then
  echo "Your bots, Second Brains, chats and models are still in $data/ATLAS ($(du -sh "$data/ATLAS" | cut -f1))."
  printf 'Delete them for good? Type DELETE to confirm: '
  read -r answer || answer=""
  if [ "$answer" = "DELETE" ]; then
    rm -rf "$data/ATLAS"
    echo "Deleted."
  fi
fi
