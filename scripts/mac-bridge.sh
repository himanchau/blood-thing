#!/bin/sh
# Foreground companion, using the same paired runtime as the menu bar app.
set -eu
cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
export BLOOD_THING_MAC=1 BLOOD_THING_AGENTS=1 BLOOD_THING_GHOSTTY=1 BLOOD_THING_SPOTIFY=1
export BLOOD_THING_BUNDLE=1
DASH_PYTHON=$(./install --print-python)
export DASH_PYTHON
if [ ! -x ./blood_thing ]; then blood build; fi
exec "$DASH_PYTHON" -I -B -u scripts/native.py "$@"
