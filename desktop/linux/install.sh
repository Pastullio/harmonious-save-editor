#!/bin/sh
# Puts Harmonious DryDock in your app menu: copies this folder to ~/.local/share/harmonious-drydock and adds a menu
# entry with its icon. Nothing needs root. Run it again after downloading a newer build to update.
# Remove it again with: ./install.sh --remove
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/harmonious-drydock"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ENTRY="$APPS/harmonious-drydock.desktop"
if [ "$1" = "--remove" ]; then
  rm -rf "$DEST" "$ENTRY"
  echo "Removed. Your saves, Dock Yard and exports are untouched."
  exit 0
fi
mkdir -p "$DEST" "$APPS"
if [ "$HERE" != "$DEST" ]; then cp -f "$HERE/harmonious-drydock" "$HERE/drydock.png" "$HERE/install.sh" "$HERE/READ ME FIRST.txt" "$DEST/"; fi
chmod 755 "$DEST/harmonious-drydock" "$DEST/install.sh"
cat > "$ENTRY" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Harmonious DryDock
Comment=No Man's Sky save editor, ship library and Blender toolkit
Exec="$DEST/harmonious-drydock"
Icon=$DEST/drydock.png
Terminal=false
Categories=Game;Utility;
StartupWMClass=Harmonious DryDock
DESKTOP
chmod 644 "$ENTRY"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" >/dev/null 2>&1 || true
echo "Installed. Find Harmonious DryDock in your app menu, or run: \"$DEST/harmonious-drydock\""
