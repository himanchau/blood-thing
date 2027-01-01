#!/bin/sh
# No device or system mounts. Exercise the actual Mac host against a local
# ADB process fixture, then isolate the packaged remount transaction.
set -eu
cd "$(dirname "$0")/.."
umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sh macos/device-package.sh "$tmp"
cat > "$tmp/main.swift" <<'SWIFT'
import Foundation
let home = URL(fileURLWithPath: CommandLine.arguments[1])
let fixture = try Runtime(directory: home)
guard fixture.adb == fixture.tool else { fatalError("A real adb must never be used") }
do {
    guard try fixture.standaloneAvailable("TEST") else { exit(10) }
    try fixture.installStandalone("TEST")
} catch {
    print(error.localizedDescription)
    exit(11)
}
SWIFT
swiftc -swift-version 5 -target arm64-apple-macosx15.0 -D DASH_INSTALL_FIXTURE \
    macos/Runtime.swift macos/Standalone.swift "$tmp/main.swift" -o "$tmp/exercise"

cat > "$tmp/dash-host" <<'HOST'
#!/bin/sh
[ "$1" = usb-list ] || exit 3
echo 'device TEST'
HOST

cat > "$tmp/fake-adb" <<'ADB'
#!/bin/sh
set -eu
test "$1" = -s && test "$2" = TEST || exit 1
shift 2
cd "$DASH_HOME"
mode=$(cat scenario)
printf '%s\n' "$1" >> log
case "$1" in
    exec-out)
        [ "$2" = 'dd if=/dev/system_a bs=4096 count=132107 2>/dev/null' ]
        if [ "$mode" = short ]; then printf short; else cat system; fi ;;
    push)
        test -f staged
        mkdir payload
        shift
        while [ $# -gt 1 ]; do cp "$1" payload/; shift; done
        test "$1" = /var/blood-stage-Ab1234/
        (cd payload && shasum -a 256 -c SHA256SUMS >/dev/null)
        test -f payload/dash-healthy && test -f payload/dash-release-link ;;
    shell)
        case "$2" in
            'set -- status '*)
                case "$2" in *'mount -o'*|*mktemp*|*'rm -'*) exit 2;; esac
                if [ -e installed ]; then
                    echo "STATUS 1 0 0 $(cat installed) -"
                elif [ "$mode" = present ]; then
                    echo "STATUS 1 1 0 - -"
                elif [ "$mode" = unsupported ]; then
                    echo "STATUS 0 0 0 - -"
                elif [ "$mode" = switched ] && [ -f hash-read ]; then
                    printf 'STATUS 0 0 0 - -\nFRESH /dev/system_b\n'
                else
                    printf 'STATUS 0 0 0 - -\nFRESH /dev/system_a\n'
                fi ;;
            'sha256sum /dev/system_a')
                touch hash-read
                if [ "$mode" = damaged ]; then echo 'bad /dev/system_a'
                else echo "$(shasum -a 256 system | cut -d' ' -f1)  /dev/system_a"; fi ;;
            *'mktemp -d /var/blood-stage-'*)
                sums=$(echo Backups/*/SHA256SUMS)
                test -f "$sums"
                (cd "$(dirname "$sums")" && shasum -a 256 -c SHA256SUMS >/dev/null)
                touch staged
                if [ "$mode" = unsafe ]; then echo '/var/blood-stage-123456;exit'
                else echo '/var/blood-stage-Ab1234'; fi ;;
            *'./blood-thing --check'*)
                if [ "$mode" = gpu ]; then echo CLOSED
                else printf 'CHECKED\nCLOSED\n'; fi ;;
            *'/bin/sh standalone-install.sh install '*)
                for name in standalone-install.sh standalone.conf dash-release-link SHA256SUMS; do
                    sha=$(shasum -a 256 "payload/$name" | cut -d' ' -f1)
                    case "$2" in *"$sha"*) ;; *) exit 4;; esac
                done
                case "$2" in *' /dev/system_a') ;; *) exit 5;; esac
                if [ "$mode" = failed ]; then exit 1; fi
                echo "$sha" > installed
                echo COMMITTED ;;
            'cd -P /var/blood-thing/current '*)
                test -f installed
                if [ "$mode" = badread ]; then echo failure; else echo VERIFIED; fi ;;
            *'rmdir /var/blood-stage-Ab1234') touch cleaned ;;
            *) exit 6 ;;
        esac ;;
    *) exit 7 ;;
esac
ADB
chmod 700 "$tmp/dash-host" "$tmp/fake-adb"
for mode in success present unsupported switched short damaged unsafe gpu failed badread corrupt; do
    dir="$tmp/$mode"
    mkdir -p "$dir/platform-tools"
    cp "$tmp/fake-adb" "$dir/platform-tools/adb"
    echo "$mode" > "$dir/scenario"
    dd if=/dev/zero of="$dir/system" bs=4096 count=1 2>/dev/null
    if [ "$mode" = corrupt ]; then echo changed >> "$tmp/device/blood-thing"; fi
    code=0
    "$tmp/exercise" "$dir" > "$dir/output" || code=$?
    case "$mode" in
        success) test "$code" = 0; test -e "$dir/installed"; test -e "$dir/cleaned" ;;
        present|unsupported) test "$code" = 10; test "$(cat "$dir/log")" = shell ;;
        corrupt) test "$code" = 11; test ! -e "$dir/log" ;;
        unsafe) test "$code" = 11; test ! -d "$dir/payload"; test ! -e "$dir/cleaned" ;;
        failed|gpu) test "$code" = 11; test ! -e "$dir/installed"; test -e "$dir/cleaned" ;;
        badread) test "$code" = 11; test -e "$dir/installed"; test -e "$dir/cleaned" ;;
        *) test "$code" = 11; test ! -e "$dir/staged" ;;
    esac
    echo "Standalone fixture passed · $mode"
done

# Simulate mount state in a private temp folder. No elevated operations.
cd "$tmp"
awk '/^restore_mount\(\)/{copy=1} /^case "\$action" in/{exit} copy{print}' device/standalone-install.sh |
    sed -e 's@/etc/supervisor.d/@./@g' -e 's@mount -o remount,@fake_mount @g' -e 's@/dev/root /@@g' > mount-fixture
if grep -E 'mount -o|/etc/|/dev/root' mount-fixture; then exit 1; fi
cat > mount-test <<'MOUNT'
set -eu
conf=./simulated.conf
conf_sha=correct
fail() { exit 1; }
absent() { test ! -e "$1"; }
sha() { echo correct; }
ro() { test "$(cat state)" = ro; }
fake_mount() { echo "$1" > state; }
sync() { :; }
. ./mount-fixture
system_change add
MOUNT
echo ro > state
if /bin/sh mount-test 2>/dev/null; then exit 1; fi
test "$(cat state)" = ro && test ! -e simulated.conf
cp device/standalone.conf .
/bin/sh mount-test
test "$(cat state)" = ro
cmp standalone.conf simulated.conf
echo "Read-only mount restored in both synthetic transactions"
