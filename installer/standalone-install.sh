#!/bin/sh
# Called only by standalone.py. The host submits the read-only prefix for status.
set -eu
umask 077
action=$1
conf_sha=$2
release=$3
base=/var/blood-thing
conf=/etc/supervisor.d/blood-thing.conf
fail() { echo "standalone: $*" >&2; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
absent() { [ ! -e "$1" ] && [ ! -L "$1" ]; }
private() { [ ! -L "$1" ] && [ -d "$1" ] && [ "$(stat -c '%u:%a' "$1")" = 0:700 ]; }
ro() { grep -q '^/dev/root / ext4 ro,' /proc/mounts; }
target() {
    if absent "$1"; then echo -; return; fi
    [ -L "$1" ] || fail 'Unexpected release path'
    path=$(readlink "$1")
    [ "${#path}" -eq 73 ] || fail 'Invalid release link'
    echo "$path" | grep -Eq '^releases/[0-9a-f]{64}$' || fail 'Invalid release link'
    private "$base/$path" || fail 'Unsafe release directory'
    echo "${path#releases/}"
}
[ "$(id -u)" = 0 ] && grep -q 'SHORT_VERSION v8\.9\.2-release ' /etc/superbird/version || fail 'Expected Thing Labs 8.9.2'
ro && grep -q '^/dev/data /var ext4 rw,' /proc/mounts || fail 'Expected read-only system and persistent /var'
[ "$(readlink -f /dev/root)" = /dev/system_a ] || [ "$(readlink -f /dev/root)" = /dev/system_b ] || fail 'Unsupported active slot'
[ -d /etc/supervisor.d ] && [ ! -L /etc/supervisor.d ] && grep -Fqx 'files = /etc/supervisor.d/*.conf' /etc/supervisord.conf || fail 'Missing Supervisor include'
for file in /etc/supervisord.conf /etc/supervisor.d/*.conf; do
    if [ -f "$file" ] && [ "$file" != "$conf" ]; then
        if grep -Fq '[program:blood-thing]' "$file"; then fail 'Duplicate Supervisor definition'; fi
    fi
done
installed=0
if ! absent "$conf"; then
    [ ! -L "$conf" ] && [ -f "$conf" ] && [ "$(sha "$conf")" = "$conf_sha" ] || fail 'Unrecognized Supervisor file'
    installed=1
fi
for dir in "$base" "$base/releases"; do
    absent "$dir" || private "$dir" || fail 'Unsafe app directory'
done
current=$(target "$base/current")
previous=$(target "$base/previous")
running=0
if [ -f /run/blood-thing-service.pid ]; then
    pid=$(cat /run/blood-thing-service.pid)
    case "$pid" in *[!0-9]*|'') fail 'Invalid service PID';; esac
    case "$(readlink "/proc/$pid/cwd" || :)" in "$base"/releases/*) running=1;; esac
fi
bluetooth=0
key=$base/bridge.key
if [ ! -L "$key" ] && [ -f "$key" ] && [ "$(stat -c '%u:%a:%s:%h' "$key")" = 0:600:32:1 ]; then bluetooth=1; fi
if [ "$action" = status ]; then
    echo "STATUS $installed $running $bluetooth $current $previous"
    exit 0
fi
# MUTATION
# Working directory is a fresh, private directory on /var, outside app data.
case "$PWD" in /var/blood-stage-??????) ;; *) fail 'Unexpected stage';; esac
private "$PWD" || fail 'Unsafe stage'
[ "$running" = 0 ] || fail 'Hold Back to exit the standalone app first'
exec 9>/run/blood-thing-service.lock
flock -n 9 || fail 'Standalone service is busy'
files='blood-thing libwave.so blood-radio catalog.tsv standalone-service.sh'
verify() (
    cd -P "$1"
    [ -f SHA256SUMS ] && [ ! -L SHA256SUMS ] && [ "$(sha SHA256SUMS)" = "$2" ] || fail 'Manifest mismatch'
    for name in $files; do
        [ -f "$name" ] && [ ! -L "$name" ] || fail 'Missing or unsafe package file'
    done
    sha256sum -c -s SHA256SUMS || fail 'Package checksum mismatch'
)
link_release() {
    ln -s "releases/$2" "link-$1"
    # POSIX rename replaces the symlink itself, never a child of its target.
    /usr/bin/python3 -I -S -B -c 'import os, sys; os.replace(sys.argv[1], sys.argv[2])' "link-$1" "$base/$1"
}
# Only the single verified drop-in changes on the system volume. Never reload
# Supervisor here: the current browser and USB session stay undisturbed.
restore_mount() {
    code=$?
    trap - EXIT
    trap '' HUP INT TERM
    if [ -n "$pending" ]; then rm -f "$pending" || code=1; fi
    sync
    if ! ro; then
        mount -o remount,ro /dev/root / || mount -o remount,ro /dev/root / || :
    fi
    ro || fail 'CRITICAL: could not return / to read-only'
    exit "$code"
}
system_change() (
    pending=
    trap restore_mount EXIT
    trap 'exit 1' HUP INT TERM
    ro || fail 'System mount changed'
    mount -o remount,rw /dev/root /
    if [ "$1" = add ]; then
        absent "$conf" || fail 'Supervisor file changed'
        pending=$(mktemp /etc/supervisor.d/.blood-thing-XXXXXX)
        cp standalone.conf "$pending"
        chmod 644 "$pending"
        [ "$(sha "$pending")" = "$conf_sha" ] || fail 'Staged config mismatch'
        sync
        ln "$pending" "$conf"
    else
        [ ! -L "$conf" ] && [ "$(sha "$conf")" = "$conf_sha" ] || fail 'Supervisor file changed'
        rm "$conf"
    fi
)
case "$action" in
    install)
        echo "$release" | grep -Eq '^[0-9a-f]{64}$' || fail 'Invalid release'
        [ "$(sha standalone.conf)" = "$conf_sha" ] || fail 'Unexpected config'
        verify . "$release"
        for dir in "$base" "$base/releases"; do
            if absent "$dir"; then mkdir -m 700 "$dir"; fi
        done
        dest=$base/releases/$release
        if absent "$dest"; then
            mkdir -m 700 package
            mv $files SHA256SUMS package/
            chmod 600 package/*
            chmod 700 package/blood-thing package/blood-radio
            mv -T package "$dest"
        fi
        private "$dest" || fail 'Unsafe release'
        verify "$dest" "$release"
        if [ "$current" != "$release" ]; then
            if [ "$current" != - ]; then link_release previous "$current"; fi
            link_release current "$release"
        fi
        sync
        if [ "$installed" = 0 ]; then system_change add; fi
        ;;
    rollback)
        [ "$installed" = 1 ] && [ "$previous" != - ] || fail 'No previous version'
        verify "$base/releases/$previous" "$previous"
        link_release current "$previous"
        if [ "$current" != - ]; then link_release previous "$current"; fi
        sync
        ;;
    uninstall)
        rm -f "$base/confirm-boot" "$base/grid.gles" "$base/dash.gles"
        if [ "$installed" = 1 ]; then system_change remove; fi
        for name in current previous; do
            if [ -L "$base/$name" ]; then rm "$base/$name"; fi
        done
        for dir in "$base"/releases/*; do
            private "$dir" || continue
            id=${dir##*/}
            echo "$id" | grep -Eq '^[0-9a-f]{64}$' || continue
            verify "$dir" "$id"
            (cd "$dir" && rm $files SHA256SUMS)
            rmdir "$dir" || :
        done
        rmdir "$base/releases" "$base" 2>/dev/null || :
        sync
        ;;
    *) fail 'Unknown action';;
esac
ro || fail 'System is not read-only'
echo COMMITTED
