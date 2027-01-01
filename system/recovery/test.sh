#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
blood test
blood check
blood lint
sh build.sh
cc -std=c11 -Wall -Wextra -Werror -O2 fixture.c -lz -o .local/fixture
bin="$PWD/.local"
tmp=$(mktemp -d "$bin/test.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
mkdir 'copy one'
cd 'copy one'
"$bin/fixture"
verify() { "$bin/dash-verify" --backup .; }
reject() {
    result=0
    "$@" >/dev/null 2>&1 || result=$?
    test "$result" -eq 1 || { echo "Expected verification refusal, got $result" >&2; exit 1; }
}
verify
ln -s . unsafe
reject "$bin/dash-verify" --backup unsafe/
cp SHA256SUMS valid
sed '1s|partitions/fip_a.dump|../replaced|' valid > SHA256SUMS
reject verify
sed '1d' valid > SHA256SUMS
reject verify
cat valid valid > SHA256SUMS
reject verify
cp valid SHA256SUMS
mv partitions/logo.dump saved
ln -s ../saved partitions/logo.dump
reject verify
rm partitions/logo.dump
mv saved partitions/logo.dump
printf x | dd of=partitions/fip_a.dump bs=1 seek=131072 conv=notrunc 2>/dev/null
reject verify
printf '\000' | dd of=partitions/fip_a.dump bs=1 seek=131072 conv=notrunc 2>/dev/null
sed -n '1,19p' valid > SHA256SUMS
sed -i '' '/^data /d; /^settings /d' readback.txt
reject verify
rm identity
verify
sed -i '' '1d' readback.txt
reject verify
echo 'Backup fixtures passed.'
cc -std=c11 -Wall -Wextra -Werror -O2 "$bin/../link_test.c" -o "$bin/link-test"
"$bin/link-test"
cc -std=c11 -Wall -Wextra -Werror -O2 -I"$bin" "$bin/../boot_test.c" -lz -o "$bin/boot-test"
"$bin/boot-test"
"$bin/dash-verify" --misc boot-fixture/test-misc | grep -q "4 attempt"
reject "$bin/dash-verify" --misc partitions/misc.dump

cd "$tmp"
mkdir source second
(cd source && "$bin/fixture")
(cd second && "$bin/fixture")
copy_set() { "$bin/dash-copy" --backup source --readback second/partitions --output result; }
reject "$bin/dash-copy" --backup source --readback source/partitions --output result
printf x | dd of=second/partitions/fip_a.dump bs=1 seek=131072 conv=notrunc 2>/dev/null
reject copy_set
test ! -e result
test -z "$(find . -name '.dash-partial-*' -print)"
printf '\000' | dd of=second/partitions/fip_a.dump bs=1 seek=131072 conv=notrunc 2>/dev/null
copy_set
cmp source/identity result/identity
cmp source/SHA256SUMS result/SHA256SUMS
reject copy_set
"$bin/dash-verify" --backup result
echo 'Independent readback fixtures passed.'
