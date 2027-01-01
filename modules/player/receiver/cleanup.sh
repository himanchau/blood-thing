#!/bin/sh
# Never signal an unrelated browser or bridge.
for name in x-tunnel dash-tunnel dash-audio; do
    for pid in $(pidof "$name" || true); do
        if test "$(readlink "/proc/$pid/exe")" = "$PWD/$name"; then
            kill -TERM "$pid" || :
        fi
    done
done
