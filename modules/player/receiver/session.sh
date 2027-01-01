#!/bin/sh
# One private staging directory per session. No system services are installed.
set -eu
umask 077
ulimit -c 0
seconds=$1
case "$seconds" in ''|0*|*[!0-9]*|??????*) exit 2;; esac
test "$seconds" -ge 45 && test "$seconds" -le 14400 || exit 2
case "$2" in
    x) services=x-tunnel ;;
    youtube) services="dash-tunnel dash-audio" ;;
    *) exit 2 ;;
esac
water=/proc/sys/vm/watermark_scale_factor
old=$(cat "$water")
test "$old" = 10
test ! -e /run/dash-panel-test.lock
mkdir /run/dash-player.lock
finish(){
    result=$?
    trap - EXIT
    trap '' INT TERM HUP
    set +e
    echo stop >stop
    if test -n "${monitor:-}"; then wait "$monitor"; fi
    if test -n "${viewer:-}"; then wait "$viewer"; fi
    if test -n "${web:-}"; then kill "$web" 2>/dev/null; wait "$web"; fi
    if test "$(cat "$water")" = 230; then echo "$old" >"$water"; fi
    test "$(cat "$water")" = "$old" || result=11
    sh cleanup.sh
    rm -f commands page.html
    rmdir /run/dash-player.lock || result=12
    exit "$result"
}
trap finish EXIT
trap 'exit 130' INT TERM HUP
: >stop
mkfifo -m 600 commands
./site 2>state.log &
web=$!
# Reclaim file cache earlier while Firefox runs. Leave earlyoom enabled.
echo 230 >"$water"
timeout -k 2 "$((seconds+3))" ./viewer "$seconds" >view.log 2>&1 &
viewer=$!
i=0
while ! test -s root/home/dash/Xvfb_screen0; do
    kill -0 "$viewer" && kill -0 "$web" || exit 3
    i=$((i+1))
    test "$i" -lt 15 || exit 3
    sleep 1
done
(
    elapsed=0
    while test ! -s stop; do
        kill -0 "$viewer" && kill -0 "$web" || break
        if grep -qE ' (ended|error|failure|codec)$' state.log; then break; fi
        for name in $services; do
            found=no
            for pid in $(pidof "$name" || true); do
                if test "$(readlink "/proc/$pid/exe")" = "$PWD/$name"; then found=yes; fi
            done
            test "$found" = yes || break 2
        done
        if test "$elapsed" -gt 90 && ! grep -q ' playing$' state.log; then break; fi
        elapsed=$((elapsed+1))
        sleep 1
    done
    echo stop >stop
) &
monitor=$!
sh guard.sh live "$PWD/root/home/dash/Xvfb_screen0" "$seconds"
if grep -qE ' (error|failure|codec)$' state.log || ! grep -q ' playing$' state.log; then
    echo 'No confirmed playback or a player error occurred.' >&2
    exit 5
fi
echo 'Dash player finished.'
touch complete
