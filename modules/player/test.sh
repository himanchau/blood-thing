#!/bin/sh
# No physical device or provider requests. Pass --built after sh build.sh.
set -eu
cd "$(dirname "$0")"
case "${1:-}" in ''|--built) ;; *) exit 2 ;; esac
for script in ./*.sh */*.sh; do sh -n "$script"; done
python3 -B -m unittest discover -s tests
node tests/playlists.mjs
node --test native/test.mjs
python3 -B display/test.py
if [ "${1:-}" = --built ]; then
    sh display/build.sh --test-keys
    for component in tunnel audio handoff; do
        python3 -B "$component/test.py"
    done
fi
