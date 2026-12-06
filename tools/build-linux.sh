#!/bin/sh
# Builds the Linux test build: dist-linux/HarmoniousDryDock-Linux.tar.gz, holding the folder "Harmonious DryDock" with
# the program (x86-64, which covers desktops and the Steam Deck), install.sh (adds a menu entry), the icon and
# READ ME FIRST.txt. Run `node build.js` first. Usage: tools/build-linux.sh [version]
set -e
cd "$(dirname "$0")/.."
VERSION="${1:-dev-linux}"
OUT=dist-linux
DIR="$OUT/Harmonious DryDock"
rm -rf "$OUT"
mkdir -p "$DIR"
(cd desktop && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags "-s -w -X main.appVersion=$VERSION" -o "../$DIR/harmonious-drydock" .)
cp desktop/linux/install.sh desktop/linux/drydock.png "$DIR/"
sed "s/@VERSION@/$VERSION/g" "desktop/linux/READ ME FIRST.txt" > "$DIR/READ ME FIRST.txt"
chmod 755 "$DIR/harmonious-drydock" "$DIR/install.sh"
(cd "$OUT" && tar -czf HarmoniousDryDock-Linux.tar.gz "Harmonious DryDock")
echo "built $OUT/HarmoniousDryDock-Linux.tar.gz ($VERSION, $(wc -c < "$OUT/HarmoniousDryDock-Linux.tar.gz" | tr -d ' ') bytes)"
