#!/bin/sh
# Read-only USB viewer. Reuse the paired ADB installation, with no TCP port.
set -eu
cd "$(dirname "$0")/.."
umask 077
[ -s .local/paired-device ] || { echo 'Pair the Car Thing with ./install first.' >&2; exit 1; }
bin=.local/dash-viewer
if [ ! -x "$bin" ] || [ scripts/view.m -nt "$bin" ]; then
  tmp=$(mktemp .local/view-build.XXXXXX)
  trap 'rm -f "$tmp"' EXIT
  /usr/bin/clang -O2 -fobjc-arc -framework AppKit scripts/view.m -o "$tmp"
  mv -f "$tmp" "$bin"
fi
adb=${ADB:-.local/platform-tools/adb}
[ -x "$adb" ] || adb=$(command -v adb)
exec "$bin" "$adb" "$(cat .local/paired-device)"
