#!/bin/sh
set -eu
cd "$(dirname "$0")"
for bin in viewer site trim; do
    "${ZIG:-zig}" cc -target aarch64-linux-musl -static -Os -s -Wall -Wextra -Werror "$bin.c" -o "$bin"
done
