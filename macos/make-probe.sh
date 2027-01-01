#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
hash=$(shasum -a 256 installer/standalone.conf | cut -d' ' -f1)
printf 'set -- status %s -\n' "$hash"
awk '/^# MUTATION$/ {done=1;exit} /^    exit 0$/ {next} {print} END {if(!done)exit 1}' installer/standalone-install.sh
cat macos/verify.sh
