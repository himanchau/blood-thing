#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.blood/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
exec /bin/sh scripts/menu.sh
