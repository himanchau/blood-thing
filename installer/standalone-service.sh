#!/bin/sh
# Direct scanout is enabled only with the matching S51 startup guard.
DASH_KMS=1
set -eu
umask 077
ulimit -c 0
manual=/run/blood-thing-manual
# Only a local dial confirmation reaches this bounded helper. Returning to
# Auto hands the panel back to the ambient-light service.
if [ "${1:-}" = brightness ]; then
    panel=/sys/class/backlight/aml-bl
    case "${2:-}" in
        0)
            if [ -f "$manual" ]; then
                timeout 6 supervisorctl start backlight
                rm -f "$manual"
            fi
            exit 0 ;;
        [1-9]|10) ;;
        *) exit 2 ;;
    esac
    [ "$(cat "$panel/max_brightness")" = 255 ]
    # The Car Thing uses inverted PWM. Raw 255 blanks the panel. Keep
    # manual duty inside the working range, including at either end.
    level=$(( 255 - ($2 * 255 / 10) ))
    [ "$level" -ge 12 ] || level=12
    [ "$level" -le 230 ] || exit 1
    if [ ! -f "$manual" ]; then
        timeout 6 supervisorctl stop backlight
        touch "$manual"
    fi
    if echo "$level" > "$panel/brightness" && [ "$(cat "$panel/brightness")" = "$level" ]; then
        exit 0
    fi
    timeout 6 supervisorctl start backlight && rm -f "$manual"
    exit 1
fi
root=/var/blood-thing
cd -P "$root/current"
# Early startup only launches the display. Supervisor owns the normal
# service lock, radio, brightness, cleanup and fallback throughout.
early=0
if [ "${1:-}" = early ]; then
    early=1
    exec 8>/run/shift-early.lock
    flock -n 8 || exit 0
    [ ! -e /run/blood-thing-service.pid ] || exit 0
else
    exec 9>/run/blood-thing-service.lock
    flock -n 9 || exit 0
fi
[ "$(sha256sum SHA256SUMS | cut -d' ' -f1)" = "${PWD##*/}" ]
sha256sum -c -s SHA256SUMS

ui=
radio=
page_scan=0
restore_vendor=0
native=0
if [ -f /etc/supervisor.d/blood-thing-native.conf ]; then
    native=1
    export BLOOD_THING_NATIVE=1
    if [ -f "$root/startup.png" ]; then
        case "$(sha256sum "$root/startup.png" | cut -d' ' -f1)" in
            b8d58af037593908d31390bbb47dc2d93db9934444725f4113c4eaf1289a7f3b) export BLOOD_THING_SHIFT=1 ;;
            d55dc82c7374dd5e7dbfe145b670c849edbde9ecc5c7f0430d01243405adf03c) export BLOOD_THING_DASH=1 ;;
        esac
    fi
fi
direct=0
if [ "$native" = 1 ] && [ "$DASH_KMS" = 1 ] && [ ! -e /run/dash-wayland ] &&
   grep -q DASH_KMS_GUARD /etc/init.d/S51Weston && ! pidof weston >/dev/null; then
    direct=1
    export DASH_DISPLAY=kms
fi
export XDG_RUNTIME_DIR=/run/wayland WAYLAND_DISPLAY=wayland-0 LD_LIBRARY_PATH=.
if [ "$early" = 1 ]; then
    [ "$native" = 1 ] || exit 1
    export SHIFT_EARLY=1
    read -r uptime rest < /proc/uptime || uptime=unknown
    echo "UI_START $uptime"
    # Fork the real ARM executable. Its start ticks exclude this shell.
    # It holds fd 8 until exit, allowing Supervisor to wait without polling.
    ./blood-thing --standalone &
    child=$!
    echo "$child $(awk '{print $22}' /proc/$child/stat)" > /run/shift-early.pid
    exit 0
fi
adopted=
owns_early_ui() {
    [ -n "$adopted" ] &&
        [ "$(readlink /proc/$adopted/exe 2>/dev/null)" = "$PWD/blood-thing" ] &&
        [ "$(awk '{print $22}' /proc/$adopted/stat 2>/dev/null)" = "$birth" ] &&
        [ "$(readlink /proc/$adopted/fd/8 2>/dev/null)" = /run/shift-early.lock ]
}
# The stock controller is powered but often ignores incoming Classic links.
# Accept direct connections without making the device discoverable. The
# management client on this firmware can return 1 even when a query succeeds.
settings() {
    timeout 3 btmgmt -i 0 info 2>/dev/null | grep 'current settings:' || :
}
cleanup() {
    trap - EXIT HUP INT TERM
    if owns_early_ui; then
        kill -TERM "$adopted" 2>/dev/null || :
        flock -w 3 8 || :
    fi
    if [ -n "$adopted" ]; then rm -f /run/shift-managed; fi
    for child in "$ui" "$radio"; do
        if [ -n "$child" ]; then
            kill -TERM "$child" 2>/dev/null || :
            wait "$child" 2>/dev/null || :
        fi
    done
    if [ "$page_scan" = 1 ]; then
        case " $(settings) " in
            *" discoverable "*) ;;
            *" connectable "*) timeout 3 btmgmt -i 0 connectable off >/dev/null 2>&1 || : ;;
        esac
    fi
    if [ -f "$manual" ]; then
        timeout 6 supervisorctl start backlight && rm -f "$manual"
    fi
    if [ "$restore_vendor" = 1 ]; then
        timeout 6 supervisorctl start superbird || echo "Check superbird service"
    fi
    rm -f /run/blood-thing-service.pid
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
echo "$$" > /run/blood-thing-service.pid
if [ "$native" = 1 ] && [ -f /run/shift-early.pid ]; then
    read -r adopted birth < /run/shift-early.pid || adopted=
    case "$adopted" in *[!0-9]*|'') adopted=;; esac
    if owns_early_ui; then
        exec 8>/run/shift-early.lock
        if flock -n 8; then
            adopted=
        else
            : > /run/shift-managed
            echo "EARLY_UI managed"
        fi
    else
        adopted=
    fi
fi

# A direct launch has no Wayland socket. Compatibility mode also waits for Chromium.
interval=1
limit=25
if [ "$native" = 1 ]; then interval=0.05; limit=500; fi
n=0
while [ "$direct" = 0 ] && { [ ! -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ] || { [ "$native" = 0 ] && ! pidof chrome >/dev/null; }; }; do
    if [ "$n" -ge "$limit" ]; then
        [ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ] || exit 1
        break
    fi
    sleep "$interval"
    n=$((n + 1))
done
if [ "$native" = 0 ]; then sleep 5; fi
if [ -z "$adopted" ] && pidof blood-thing >/dev/null; then exit 0; fi

# Let the radio warm up in parallel.
launch_ui() {
    ./blood-thing --standalone &
    ui=$!
}
if [ "$native" = 1 ] && [ -z "$adopted" ]; then
    read -r uptime rest < /proc/uptime || uptime=unknown
    echo "UI_START $uptime"
    launch_ui
fi
# The bootloader consumes one attempt even on previously confirmed boots.
# Only run after an explicit opt-in backed by a verified host copy of misc.
marker=$root/confirm-boot
if [ "$native" = 1 ] && [ ! -L "$marker" ] && [ -f "$marker" ] &&
   [ "$(stat -c '%u:%a:%s:%h' "$marker")" = 0:600:8:1 ] &&
   [ "$(cat "$marker")" = shift-v1 ]; then
    (
        exec 8>&- 9>&-
        sleep 2
        [ -f "$marker" ] || exit 0
        if /usr/bin/python3 -IB - healthy <<'SHIFT_CONFIRM'
# EMBED_BOOT_RECORD
SHIFT_CONFIRM
        then
            echo "BOOT_CONFIRMED"
        else
            echo "Check boot record over USB"
        fi
    ) &
fi
key=$root/bridge.key
if [ ! -L "$key" ] && [ -f "$key" ] && [ "$(stat -c '%u:%a:%s:%h' "$key")" = 0:600:32:1 ]; then
    # The vendor phone client force-disconnects the Mac when its own
    # discovery fails. Only restore a service that this process stopped.
    if [ "$native" = 0 ] && timeout 6 supervisorctl status superbird | grep -q RUNNING &&
       timeout 6 supervisorctl stop superbird 2>/dev/null; then
        restore_vendor=1
    fi
    # During a cold native boot the controller can lag behind Weston.
    n=0
    while [ "$n" -lt 8 ]; do
        case " $(settings) " in
            *" powered "*) break ;;
            *"current settings:"*)
                if [ "$native" = 1 ] && [ "$n" -eq 2 ]; then
                    timeout 3 btmgmt -i 0 power on >/dev/null 2>&1 || :
                fi
                ;;
        esac
        sleep 1
        n=$((n + 1))
    done
    case " $(settings) " in
        *" connectable "*) ;;
        *" powered "*)
            timeout 3 btmgmt -i 0 connectable on >/dev/null 2>&1 || :
            case " $(settings) " in *" connectable "*) page_scan=1 ;; esac
            ;;
    esac
    ./blood-radio &
    radio=$!
fi
if [ "$native" = 0 ]; then launch_ui; fi
result=0
if [ -n "$adopted" ]; then
    flock 8 || result=$?
else
    wait "$ui" || result=$?
fi
ui=
# The early UI holds a lock instead of reporting an exit code. In native
# mode it has no normal exit gesture. An unexpected release also recovers.
if [ "$direct" = 1 ] && { [ "$result" != 0 ] || [ -n "$adopted" ]; }; then
    echo "Direct display exited. Restoring Wayland for this boot."
    : > /run/dash-wayland
    unset DASH_DISPLAY
    if ! pidof weston >/dev/null; then
        (unset WAYLAND_DISPLAY LD_LIBRARY_PATH; /etc/init.d/S51Weston start)
    fi
    n=0
    while ! pidof weston >/dev/null || [ ! -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ]; do
        [ "$n" -lt 100 ] || exit 1
        sleep 0.05
        n=$((n+1))
    done
    export SHIFT_EARLY=1
    launch_ui
    result=0
    wait "$ui" || result=$?
    ui=
fi
exit "$result"
