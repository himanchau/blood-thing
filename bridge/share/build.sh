#!/bin/sh
set -eu
bin=$1
mkdir -p "$bin"
src=$(cd "$(dirname "$0")" && pwd)
ssl=${OPENSSL_PREFIX:-/opt/homebrew/opt/openssl@3}
export MACOSX_DEPLOYMENT_TARGET=${MACOSX_DEPLOYMENT_TARGET:-15.0}
clang -arch arm64 -fobjc-arc -O2 -Wall -Wextra -Werror -framework Foundation \
    -I"$ssl/include" "$src/share.m" "$ssl/lib/libssl.a" "$ssl/lib/libcrypto.a" \
    -Wl,-dead_strip -o "$bin/dash-share"
