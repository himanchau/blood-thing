#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p out/results
for mode in normal retry missing badmount; do
  docker run --rm --network none --read-only --tmpfs /tmp:rw,size=32m \
    --cap-drop ALL --security-opt no-new-privileges \
    -v "$PWD/out:/work:ro" -v "$PWD/vm:/lab:ro" -v "$PWD/out/results:/results:rw" \
    dash-arm-lab:local sh /lab/boot.sh "$mode" >"out/results/$mode.log" 2>&1 || {
      tail -20 "out/results/$mode.log"
      exit 1
    }
done
python3 verify.py
