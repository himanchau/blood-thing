#!/bin/sh
# Run from a trusted directory containing this script and the panel binary.
set -eu
umask 077
ulimit -c 0
export DASH_DISPLAY=kms XDG_RUNTIME_DIR=/run/wayland WAYLAND_DISPLAY=wayland-0 XDG_CONFIG_HOME=/var
unset LD_LIBRARY_PATH LD_PRELOAD
[ "$#" -ge 2 ] && [ "$#" -le 3 ] || exit 2
case "$1" in
    check|probe) [ "$#" -eq 2 ] && exec ./panel "$1" "$2"; exit 2 ;;
    live) ;;
    *) exit 2 ;;
esac
duration=${3:-30}
case "$duration" in ''|0*|*[!0-9]*|??????*) exit 2 ;; esac
[ "$duration" -le 14400 ] || exit 2
test ! -e /run/dash-wayland
timeout 6 supervisorctl status blood-thing | grep -q RUNNING
level=$(cat /sys/class/backlight/aml-bl/brightness)
manual=0
if test -e /run/blood-thing-manual; then
    manual=1
    test "$level" -ge 12 && test "$level" -le 230 || exit 2
fi
# Validate XWD first. The DRM master is needed even to open the offscreen GBM display.
./panel check "$2"
lock=/run/dash-panel-test.lock
mkdir "$lock"
child=
restore(){
    status=$?
    trap - EXIT
    trap '' HUP INT TERM
    set +e
    if [ -n "$child" ]; then
        kill -TERM "$child" 2>/dev/null
        wait "$child" 2>/dev/null
    fi
    echo stop >stop
    # A backlight helper failure must never skip the desktop restart.
    if [ "$manual" = 1 ]; then
        if ! test -e /run/blood-thing-manual; then
            if timeout 7 supervisorctl stop backlight >/dev/null; then touch /run/blood-thing-manual; fi
        fi
        if test -e /run/blood-thing-manual; then echo "$level" >/sys/class/backlight/aml-bl/brightness; fi
    fi
    timeout 12 supervisorctl start blood-thing || :
    if ! timeout 7 supervisorctl status blood-thing | grep -q RUNNING; then
        timeout 12 supervisorctl start blood-thing || :
        if ! timeout 7 supervisorctl status blood-thing | grep -q RUNNING; then
            echo 'Dash restart needs attention' >&2
            status=10
        fi
    fi
    rmdir "$lock"
    exit "$status"
}
trap restore EXIT
trap 'exit 130' HUP INT TERM
timeout 14 supervisorctl stop blood-thing
if [ "$manual" = 1 ] && ! test -e /run/blood-thing-manual; then
    timeout 6 supervisorctl stop backlight
    touch /run/blood-thing-manual
    echo "$level" >/sys/class/backlight/aml-bl/brightness
fi
test ! -e /run/dash-wayland
./panel probe "$2"
./panel live "$2" "$duration" &
child=$!
status=0
wait "$child" || status=$?
child=
exit "$status"
