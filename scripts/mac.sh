#!/bin/sh
# Build once per checkout. Keep native executables out of release archives.
set -eu
cd "$(dirname "$0")/.."
[ "${BLOOD_THING_MAC:-}" = 1 ] || exit 1
# Prefer system Now Playing. Use a single backend per command so a
# delayed response can never cause a second toggle.
case "$1" in
  play|previous|next|now)
    if command -v media-control >/dev/null; then
      case "$1" in
        now) exec media-control get --no-artwork --now --micros --allow-missing-title ;;
        play) key=toggle-play-pause ;;
        previous|next) key=$1-track ;;
      esac
      media-control "$key" >/dev/null
      echo sent
      exit 0
    fi
    if [ "$1" = now ]; then set -- access; fi ;;
esac
umask 077
mkdir -p .local
bin=.local/dash-mac
if [ ! -x "$bin" ] || [ scripts/mac.m -nt "$bin" ]; then
  tmp=$(mktemp .local/mac-build.XXXXXX)
  trap 'rm -f "$tmp"' EXIT
  /usr/bin/clang -fobjc-arc -O2 -framework AppKit -framework CoreGraphics scripts/mac.m -o "$tmp"
  mv -f "$tmp" "$bin"
fi
exec "$bin" "$@"
