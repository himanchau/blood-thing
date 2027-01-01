#!/bin/sh
set -eu
zig="${ZIG:-zig}"
case "$zig" in
    /*) ;;
    */*) zig="$PWD/$zig" ;;
esac
cd "$(dirname "$0")"
"$zig" cc -target aarch64-linux-musl -static -Oz -s -Wall -Wextra -Werror endpoint.c -o dash-audio
clang -Wall -Wextra -Werror -O2 play.c -framework AudioToolbox -framework CoreFoundation -o play
