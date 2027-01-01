// This fixture directly exercises the rename logic with private directories.
// No production paths or service lock are opened in the test process.
#define DASH_LINK_TEST
#include "release_link.c"
#include <assert.h>
#define A "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
#define B "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

int main(void) {
    assert(!mkdir("stage", 0700) && !mkdir("base", 0700));
    assert(!mkdir("base/releases", 0700));
    assert(!mkdir("base/releases/" A, 0700));
    assert(!mkdir("base/releases/" B, 0700));
    int stage = open("stage", DIRECTORY);
    int base = open("base", DIRECTORY);
    assert(!symlinkat("releases/" A, stage, "link-current"));
    assert(switch_link(stage, base, "current", "-", A) == 0);
    assert(points_at(base, "current", A));
    assert(!symlinkat("releases/" A, stage, "link-previous"));
    assert(switch_link(stage, base, "previous", "-", A) == 0);

    assert(!symlinkat("releases/" B, stage, "link-current"));
    assert(switch_link(stage, base, "current", "-", B) == 1);
    assert(switch_link(stage, base, "current", B, B) == 1);
    assert(switch_link(stage, base, "current", A, A) == 1);
    assert(switch_link(stage, base, "current", A, "../bad") == 1);
    assert(switch_link(stage, base, "../current", A, B) == 1);
    assert(points_at(base, "current", A));
    assert(!chmod("base/releases/" B, 0755));
    assert(switch_link(stage, base, "current", A, B) == 1);
    assert(!chmod("base/releases/" B, 0700));
    assert(switch_link(stage, base, "current", A, B) == 0);
    assert(points_at(base, "current", B) && points_at(base, "previous", A));

    assert(!symlinkat("releases/" A "/..", stage, "link-current"));
    assert(switch_link(stage, base, "current", B, A) == 1);
    assert(!unlinkat(stage, "link-current", 0));
    assert(!symlinkat("releases/" A, stage, "link-current"));
    assert(switch_link(stage, base, "current", B, A) == 0);
    assert(!symlinkat("releases/" B, stage, "link-previous"));
    assert(switch_link(stage, base, "previous", A, B) == 0);
    assert(points_at(base, "current", A) && points_at(base, "previous", B));
    assert(!close(stage) && !close(base));
    puts("Atomic upgrade and rollback fixtures passed.");
}
