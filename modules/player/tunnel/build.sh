#!/bin/sh
set -eu
zig="${ZIG:-zig}"
case "$zig" in
    /*) ;;
    */*) zig="$PWD/$zig" ;;
esac
cd "$(dirname "$0")"

build() {
    "$zig" cc -target aarch64-linux-musl -static -Oz -s -Wall -Wextra -Werror \
        "-D$1" tunnel.c -o "$2"
}

case "${1:-all}" in
    youtube) build SERVICE_YOUTUBE dash-tunnel ;;
    x) build SERVICE_X x-tunnel ;;
    all) build SERVICE_YOUTUBE dash-tunnel; build SERVICE_X x-tunnel ;;
    *) echo "usage: build.sh [youtube|x|all]" >&2; exit 2 ;;
esac
