#!/bin/sh
# Only launched on a physical request from an attached display.
set -eu
cd "$(dirname "$0")/../.."
umask 077
mkdir -p .local
bin=.local/dash-mirror
if [ ! -x "$bin" ] || [ apps/video/mirror.m -nt "$bin" ]; then
  prefix=/opt/homebrew/opt/webp
  [ -d "$prefix" ] || prefix=/usr/local/opt/webp
  [ -r "$prefix/include/webp/encode.h" ] || exit 42
  tmp=$(mktemp .local/mirror-build.XXXXXX)
  trap 'rm -f "$tmp"' EXIT
  /usr/bin/clang -fobjc-arc -O2 -mmacosx-version-min=14.0 -framework AppKit \
    -framework ScreenCaptureKit -framework CoreMedia -framework CoreVideo \
    -I"$prefix/include" -L"$prefix/lib" -lwebp apps/video/mirror.m -o "$tmp"
  mv -f "$tmp" "$bin"
fi
exec "$bin" "$@"
