#!/bin/sh
set -eu
bin=$1
mkdir -p "$bin"
root=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/dash-usb.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
sh "$root/macos/make-probe.sh" > "$work/verify.sh"
# Compile only this exact read-only script into the helper. The CLI must
# match it byte for byte, even if the bundle resource was later changed.
xxd -i < "$work/verify.sh" > "$work/bytes"
sed '$s/$/,/' "$work/bytes" > "$work/probe.h"
export MACOSX_DEPLOYMENT_TARGET=${MACOSX_DEPLOYMENT_TARGET:-15.0}
clang -arch arm64 -fobjc-arc -O2 -Wall -Wextra -Werror -I"$work" \
    -framework IOKit -framework Foundation "$root/bridge/usb/usb.m" \
    "$root/bridge/usb/channel.c" -o "$bin/dash-usb"
