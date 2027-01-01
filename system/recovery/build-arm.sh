#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
mkdir -p .local
sh build.sh
"${ZIG:-../../.local/bin/zig}" cc -target arm-linux-gnueabihf.2.30 \
    -std=c11 -Wall -Wextra -Werror -Os -s release_link.c -o .local/dash-release-link
"${ZIG:-../../.local/bin/zig}" cc -target arm-linux-gnueabihf.2.30 \
    -std=c11 -Wall -Wextra -Werror -Os -s -I.local healthy.c -o .local/dash-healthy
