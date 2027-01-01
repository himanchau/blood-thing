#!/bin/sh
set -eu
cd "$(dirname "$0")"
n=../../../native
"${ZIG:-zig}" cc -target arm-linux-gnueabihf.2.30 -O2 -Wall -Wextra -Werror -s panel.c "$n/surface.c" "$n/kms.c" -I"$n" -o panel -Wl,--no-as-needed -lpthread -ldl -lm
if [ "${1:-}" = --test-keys ]; then
    testdir=$(mktemp -d ./keys.XXXXXX)
    trap 'rm "$testdir/test" 2>/dev/null || :; rmdir "$testdir"' EXIT
    cc -O2 -Wall -Wextra -Werror "$n/surface.c" "$n/kms.c" -I"$n" -x c - -o "$testdir/test" <<'TEST'
#define PANEL_KEY_TEST 1
#define main panel_main
#ifndef __linux__
enum { EV_SYN=0, EV_KEY=1, SYN_REPORT=0, SYN_DROPPED=3, KEY_ESC=1, KEY_ENTER=28 };
#endif
#include "panel.c"
#undef main
#include <assert.h>
int main(void){
    signal(SIGPIPE,SIG_IGN);
    assert(!mkfifo("commands",0600));
    toggle(); // No reader present.
    int fifo=open("commands",O_RDONLY|O_NONBLOCK);
    assert(fifo>=0);
    key_event(EV_KEY,KEY_ENTER,1);
    key_event(EV_KEY,KEY_ENTER,1);
    key_event(EV_KEY,KEY_ENTER,2);
    key_event(EV_KEY,KEY_ENTER,0);
    key_event(EV_KEY,KEY_ENTER,1);
    key_event(EV_SYN,SYN_DROPPED,0);
    key_event(EV_KEY,KEY_ENTER,1);
    key_event(EV_SYN,SYN_REPORT,0);
    key_event(EV_KEY,KEY_ESC,0);
    assert(!done);
    key_event(EV_KEY,KEY_ESC,1);
    assert(done);
    char b[8];
    assert(read(fifo,b,sizeof b)==2&&b[0]=='k'&&b[1]=='k');
    assert(!rename("commands","pipe"));
    assert(!symlink("pipe","commands"));
    toggle();
    assert(read(fifo,b,sizeof b)<=0);
    assert(!unlink("commands"));
    assert(!unlink("pipe"));
    close(fifo);
    int other=open("commands",O_RDWR|O_CREAT|O_EXCL,0600);
    assert(other>=0);
    toggle();
    assert(read(other,b,sizeof b)==0);
    close(other);
    assert(!unlink("commands"));
    puts("Mac wheel-down dedup, repeat, sync loss, Back, disconnected FIFO, symlink and regular-file checks passed");
}
TEST
    (cd "$testdir" && ./test)
fi
