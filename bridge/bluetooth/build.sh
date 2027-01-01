#!/bin/sh
# OpenSSL is linked into dash-radio. The user needs no Homebrew installation.
set -eu
bin=$1
notices=$2
mkdir -p "$bin" "$notices"
root=$(cd "$(dirname "$0")/../.." && pwd)
ssl=${OPENSSL_PREFIX:-/opt/homebrew/opt/openssl@3}
test -f "$ssl/lib/libssl.a" && test -f "$ssl/lib/libcrypto.a" && test -f "$ssl/LICENSE.txt" || {
    echo "Building dash-radio requires OpenSSL 3 archives. Set OPENSSL_PREFIX or brew install openssl@3." >&2
    exit 1
}
export MACOSX_DEPLOYMENT_TARGET=${MACOSX_DEPLOYMENT_TARGET:-15.0}
clang -arch arm64 -fobjc-arc -O2 -Wall -Wextra -Werror -framework Foundation \
    -I"$ssl/include" "$root/bridge/bluetooth/radio.m" \
    "$ssl/lib/libssl.a" "$ssl/lib/libcrypto.a" -Wl,-dead_strip -o "$bin/dash-radio"
clang -arch arm64 -fobjc-arc -O2 -Wall -Werror -framework Foundation \
    -framework IOBluetooth -framework CoreBluetooth \
    "-Wl,-sectcreate,__TEXT,__info_plist,$root/bridge/rfcomm.plist" \
    "$root/bridge/rfcomm.m" -o "$bin/dash-rfcomm"
cp "$ssl/LICENSE.txt" "$notices/OpenSSL.txt"
