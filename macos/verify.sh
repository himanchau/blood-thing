# Appended to the read-only prefix of standalone-install.sh at build time.
[ "$installed" = 1 ] && [ "$running" = 1 ] && [ "$current" != - ] || exit 1
cd -P "$base/current"
test "$(readlink "/proc/$pid/cwd")" = "$PWD"
test -S /tmp/blood-thing.sock
test "$(sha SHA256SUMS)" = "$current"
sha256sum -cs SHA256SUMS
echo READY
