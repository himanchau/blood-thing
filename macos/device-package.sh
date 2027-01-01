#!/bin/sh
# Package only the signed app's first-install path. The control scripts are
# generated from the portable installer's checks and mount transaction.
set -eu
dest=$1/device
mkdir "$dest"
src=installer/bundle
manifest=$src/manifest.json
[ "$(plutil -extract target raw -o - "$manifest")" = thinglabs-8.9.2-armhf ]
[ "$(plutil -extract version raw -o - "$manifest")" = 1 ]
for item in blood-thing blood-radio libwave.so catalog.tsv; do
    test ! -L "$src/$item"
    cp "$src/$item" "$dest/"
    case "$item" in libwave.so) key="libwave\.so";; catalog.tsv) key="catalog\.tsv";; *) key=$item;; esac
    expected=$(plutil -extract "sha256.$key" raw -o - "$manifest")
    [ "$(shasum -a 256 "$dest/$item" | cut -d' ' -f1)" = "$expected" ]
done
cp installer/standalone.conf system/recovery/.local/dash-healthy system/recovery/.local/dash-release-link "$dest/"
for item in blood-thing blood-radio libwave.so dash-healthy dash-release-link; do
    file "$dest/$item" | grep -q 'ELF 32-bit LSB .*ARM'
done

# Keep the marker guard from the standard launcher. Never enable automatic
# boot confirmation as part of an app install.
awk '
/if \/usr\/bin\/python3 -IB - healthy/ {skip=1; print "        if ./dash-healthy healthy; then"; next}
skip && /^        then$/ {skip=0; replaced++; next}
!skip {print}
END {if (skip || replaced!=1) exit 1}
' installer/standalone-service.sh > "$dest/standalone-service.sh"

awk '
/^if .* = status .*then$/ {
    while ((getline guard < "macos/fresh.sh") > 0) print guard
    print
    next
}
/^    exit 0$/ {
    print "    if fresh; then echo FRESH \"$(readlink -f /dev/root)\"; fi"
    print
    exit
}
{print}
' installer/standalone-install.sh > "$dest/status.sh"
grep -q '^fresh() {' "$dest/status.sh"
echo fi >> "$dest/status.sh"
cat "$dest/status.sh" > "$dest/standalone-install.sh"
cat >> "$dest/standalone-install.sh" <<'FIRST'
[ "$action" = install ] && fresh || fail 'Not a fresh installation'
[ "$4" = "$(readlink -f /dev/root)" ] || fail 'Active system changed'
FIRST
awk '
/^# MUTATION$/ {mutation=1; next}
!mutation {next}
/^files=/ {sub("standalone-service.sh","standalone-service.sh dash-healthy")}
/^flock -n 9/ {print; print "fresh || fail \"Display state changed\""; next}
/\/usr\/bin\/python3/ {
    print "    [ \"$1\" = current ] || fail \"Expected a first installation\""
    print "    ./dash-release-link current - \"$2\""
    replaced++
    next
}
/chmod 700 package\/blood-thing/ {print $0 " package/dash-healthy"; next}
/^    rollback\)/ {skip=1; next}
/^    \*\)/ {skip=0}
!skip {print}
END {if (!mutation || replaced!=1 || skip) exit 1}
' installer/standalone-install.sh >> "$dest/standalone-install.sh"
(
    cd "$dest"
    for script in *.sh; do
        /bin/sh -n "$script"
        if grep -E 'python|SHIFT_CONFIRM|reboot' "$script"; then exit 1; fi
    done
    if grep -E '(^|[[:space:]])(mount|mktemp|chmod|mkdir|rm|mv|reboot|flock)[[:space:]]' status.sh; then exit 1; fi
    grep -q 'dash-healthy' standalone-install.sh
    grep -q 'dash-release-link' standalone-install.sh
    shasum -a 256 blood-thing libwave.so blood-radio catalog.tsv standalone-service.sh dash-healthy > SHA256SUMS
    shasum -a 256 standalone.conf standalone-install.sh dash-release-link status.sh SHA256SUMS > package.sha256
    chmod 644 ./*
)
