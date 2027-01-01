#!/bin/sh
# Host and ARM executables only. The separate runtime builder downloads Debian packages.
set -eu
cd "$(dirname "$0")"
for component in display receiver tunnel audio handoff; do
    sh "$component/build.sh"
done
