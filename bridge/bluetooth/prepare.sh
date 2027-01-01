#!/bin/sh
# Maintainers: build the exact static OpenSSL archives for the minimum OS.
# Usage: export OPENSSL_PREFIX=$(sh bridge/bluetooth/prepare.sh)
# Set OPENSSL_ARCHIVE to an existing tarball to build entirely offline.
set -eu
umask 077
version=3.5.10
expected=809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03
test "$(uname -sm)" = "Darwin arm64" || { echo "Requires an Apple silicon Mac." >&2; exit 1; }
root=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$root/.local"
work=$(mktemp -d "$root/.local/openssl-build.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
if [ -n "${OPENSSL_ARCHIVE:-}" ]; then
    cp "$OPENSSL_ARCHIVE" "$work/openssl.tar.gz"
else
    curl -fsSL --proto '=https' --proto-redir '=https' --max-time 180 --max-filesize 90000000 \
        "https://github.com/openssl/openssl/releases/download/openssl-$version/openssl-$version.tar.gz" \
        -o "$work/openssl.tar.gz"
fi
cd "$work"
echo "$expected  openssl.tar.gz" | shasum -a 256 -c - >&2
tar -xzf openssl.tar.gz
cd "openssl-$version"
export MACOSX_DEPLOYMENT_TARGET=15.0
./Configure darwin64-arm64-cc no-shared no-tests no-module no-dso no-engine no-legacy \
    no-apps no-docs no-quic no-autoload-config --prefix=/usr/local/dash-openssl >&2
make -s -j6 build_libs >&2
out=$(mktemp -d "$root/.local/openssl-$version-arm64.XXXXXXXX")
mkdir "$out/lib"
cp libssl.a libcrypto.a "$out/lib/"
cp -R include "$out/"
cp LICENSE.txt "$out/"
printf '%s\n' "$out"
