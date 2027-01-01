#!/bin/sh
# Build once per checkout. Keep native executables out of release archives.
set -eu
cd "$(dirname "$0")/.."
[ "${BLOOD_THING_MAC:-}" = 1 ] || exit 1
# Prefer system Now Playing. Use a single backend per command so a
# delayed response can never cause a second toggle.
case "$1" in
  play|previous|next|now)
    control=${DASH_MEDIA_CONTROL:-media-control}
    if command -v "$control" >/dev/null; then
      case "$1" in
        now) exec "$control" get --no-artwork --now --micros --allow-missing-title ;;
        play) key=toggle-play-pause ;;
        previous|next) key=$1-track ;;
      esac
      "$control" "$key" >/dev/null
      echo sent
      exit 0
    fi
    if [ "$1" = now ]; then set -- access; fi ;;
esac
# The packaged app ships a signed helper and keeps Resources read-only.
if [ -n "${DASH_MAC_HELPER:-}" ]; then exec "$DASH_MAC_HELPER" "$@"; fi
umask 077
mkdir -p .local
bin=.local/dash-mac
if [ ! -x "$bin" ] || [ scripts/mac.m -nt "$bin" ]; then
  tmp=$(mktemp .local/mac-build.XXXXXX)
  trap 'rm -f "$tmp"' EXIT
  /usr/bin/clang -fobjc-arc -O2 -framework AppKit -framework CoreGraphics -framework CoreAudio scripts/mac.m -o "$tmp"
  mv -f "$tmp" "$bin"
fi
exec "$bin" "$@"
