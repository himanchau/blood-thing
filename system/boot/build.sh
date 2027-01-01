#!/bin/sh
set -eu
cd "$(dirname "$0")"
blood -V | grep -q '^blood 0\.0\.28 ' || { echo "Requires Blood 0.0.28" >&2; exit 1; }
export ZIG="${ZIG:-$PWD/../../.local/bin/zig}"
mkdir -p out
if [ -f out/hardware.json ]; then unlink out/hardware.json; fi
work=$(mktemp -d "$PWD/out/ir.XXXXXX")
export CAPTURE="$work"
cp -R src "$work/app"
cp -R ../../apps/snake/renderer "$work/app/snake"
cp -R ../../renderer/arcade "$work/app/arcade"
(cd "$work/app" && blood test && blood check && blood lint)
export BLOOD_OBJ_CACHE=0 BLOOD_CPU=-mno-simd128 BLOOD_CC="$PWD/capture.sh" BLOOD_WASM_LD="$PWD/wasm-ld"
(cd "$work/app" && blood build dash_init --target wasm32-unknown-unknown --emit cdylib --emit-header "$work/api.h" -o "$work/check.wasm")
# Compiler builtins for 64-bit division in the Snake game only.
touch "$work/empty.zig"
"$ZIG" build-lib "$work/empty.zig" -target arm-linux-gnueabihf -O ReleaseSmall -fcompiler-rt -femit-bin=out/helpers.a
python3 arm.py
