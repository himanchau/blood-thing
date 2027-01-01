#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
mkdir -p .local
BLOOD_CPU=generic blood build dash_recovery --emit staticlib \
    --emit-header .local/api.h -o .local/rules.a
cc -std=c11 -Wall -Wextra -Werror -O2 -I.local make_records.c .local/rules.a -o .local/make-records
.local/make-records >.local/records.h.tmp
mv .local/records.h.tmp .local/records.h
cc -std=c11 -Wall -Wextra -Werror -O2 -I.local copy.c .local/rules.a -o .local/dash-copy
cc -std=c11 -Wall -Wextra -Werror -O2 -I.local verify.c .local/rules.a -o .local/dash-verify
