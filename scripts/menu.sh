#!/bin/sh
# Build a user-local accessory app. Save only executable paths in the bundle.
set -eu
cd "$(dirname "$0")/.."
[ "$(uname -s)" = Darwin ] || { echo "Dash Bridge requires macOS." >&2; exit 1; }
umask 077
root=$(pwd -P)
export PATH="$root/.local/node:/opt/homebrew/bin:/usr/local/bin:$PATH"
node=$(command -v node || true)
[ -n "$node" ] && "$node" -e 'process.exit(+ (+process.versions.node.split(".")[0] < 22))' || {
  echo "Run ./install to set up Node 22 or later." >&2; exit 1;
}
node=$("$node" -p 'process.execPath')
adb=${ADB:-"$root/.local/platform-tools/adb"}
if [ ! -x "$adb" ]; then adb=$(command -v adb || true); fi
[ -n "$adb" ] || { echo "Run ./install to set up Android Platform Tools." >&2; exit 1; }
adb=$("$node" -p 'require("node:path").resolve(process.argv[1])' "$adb")
dir="$HOME/Applications"
app="$dir/Dash Bridge.app"
identifier=org.blood-thing.DashBridge
mkdir -p "$dir"
old="$app/Contents/Info.plist"
if [ -L "$app" ] || { [ -e "$app" ] && {
  [ "$(/usr/bin/plutil -extract CFBundleIdentifier raw "$old" 2>/dev/null || true)" != "$identifier" ] ||
  [ "$(/usr/bin/plutil -extract DashRoot raw "$old" 2>/dev/null || true)" != "$root" ];
}; }; then
  echo "Another app or checkout owns $app. Move it aside before installing this copy." >&2
  exit 1
fi
bin="$app/Contents/MacOS/DashBridge"
if [ -x "$bin" ] && [ "$bin" -nt scripts/menu.m ] && [ "$bin" -nt scripts/menu.sh ] &&
   [ "$(/usr/bin/plutil -extract DashNode raw "$old" 2>/dev/null || true)" = "$node" ] &&
   [ "$(/usr/bin/plutil -extract DashADB raw "$old" 2>/dev/null || true)" = "$adb" ] &&
   /usr/bin/codesign --verify --strict "$app" 2>/dev/null; then
  if [ "${1:-}" != --build-only ]; then /usr/bin/open -g "$app"; fi
  exit 0
fi
work=$(mktemp -d "$dir/.dash-build.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
bundle="$work/Dash Bridge.app"
info="$bundle/Contents/Info.plist"
mkdir -p "$bundle/Contents/MacOS"
/usr/bin/clang -fobjc-arc -O2 -Wall -Werror -mmacosx-version-min=14.0 \
  -framework AppKit scripts/menu.m -o "$bundle/Contents/MacOS/DashBridge"
/usr/bin/plutil -create xml1 "$info"
put() { /usr/bin/plutil -insert "$1" -string "$2" "$info"; }
put CFBundleExecutable DashBridge
put CFBundleName "Dash Bridge"
put CFBundleIdentifier "$identifier"
put CFBundlePackageType APPL
put CFBundleVersion 1
put CFBundleShortVersionString 0.1.0
put LSMinimumSystemVersion 14.0
put NSBluetoothAlwaysUsageDescription "Connect to your paired Car Thing for controls, app updates and agent questions."
put NSAppleEventsUsageDescription "Control Spotify and switch terminal sessions when you use the Car Thing."
put DashRoot "$root"
put DashNode "$node"
put DashADB "$adb"
/usr/bin/plutil -insert LSUIElement -bool YES "$info"
/usr/bin/codesign --force --sign - "$bundle"
/usr/bin/codesign --verify --strict "$bundle"
if [ -e "$app" ]; then mv "$app" "$work/previous"; fi
if ! mv "$bundle" "$app"; then
  if [ -d "$work/previous" ]; then mv "$work/previous" "$app"; fi
  exit 1
fi
echo "Dash Bridge installed in $dir"
if [ "${1:-}" != --build-only ]; then /usr/bin/open -g "$app"; fi
