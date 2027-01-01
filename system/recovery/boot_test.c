// A private ordinary file replaces the device. Intercept all writes to assert
// their bounds and inject failures without ever referencing a hardware path.
#include "health.h"
#include <assert.h>
#include <zlib.h>

static int target, writes, fail_sync, short_write;
static ssize_t checked_write(int fd, const void *buf, size_t n, off_t offset) {
    assert(fd == target && n == 32 && offset == 2048);
    writes++;
    size_t limit = short_write ? 12 : n;
    short_write = 0;
    return pwrite(fd, buf, limit, offset);
}

static int checked_sync(int fd) {
    assert(fd == target);
    if (!fail_sync) return fsync(fd);
    fail_sync--;
    return -1;
}

#define pwrite checked_write
#define fsync checked_sync
#define DASH_CONFIRM
#include "slot_io.h"
#undef pwrite
#undef fsync

static void install_record(int state) {
    assert(pwrite(target, records[state - 1], 32, 2048) == 32);
    writes = 0;
}

static void record_tests(void) {
    target = open("test-misc", O_CREAT | O_EXCL | O_RDWR, 0600);
    assert(target >= 0 && ftruncate(target, MISC_SIZE) == 0);
    for (int state = 1; state <= 7; ++state) {
        install_record(state);
        assert(inspect_record(target) == state);
        assert(confirm_record(target, state) == SUCCESS);
        assert(inspect_record(target) == CONFIRMED);
        assert(writes == (state == CONFIRMED ? 0 : 1));
    }
    install_record(4);
    assert(confirm_record(target, 3) == REFUSED && writes == 0);
    assert(pwrite(target, "X", 1, MISC_SIZE - 1) == 1);
    assert(confirm_record(target, 4) == REFUSED && writes == 0);
    assert(pwrite(target, "\0", 1, MISC_SIZE - 1) == 1);
    unsigned char damaged[32];
    memcpy(damaged, records[3], 32);
    damaged[14] = 0; // Changing B must fail even if the CRC is valid.
    unsigned long crc = crc32(0, damaged, 28);
    for (int i = 0; i < 4; ++i) damaged[31-i] = crc >> (8*i);
    assert(pwrite(target, damaged, 32, 2048) == 32);
    assert(confirm_record(target, 4) == REFUSED && writes == 0);
    install_record(4);
    short_write = 1;
    assert(confirm_record(target, 4) == ROLLED_BACK && writes == 2);
    assert(inspect_record(target) == 4);
    install_record(4);
    fail_sync = 1;
    assert(confirm_record(target, 4) == ROLLED_BACK && writes == 2);
    assert(inspect_record(target) == 4);
    install_record(4);
    fail_sync = 2;
    assert(confirm_record(target, 4) == NEEDS_RECOVERY && writes == 2);
    assert(inspect_record(target) == 4);
    assert(!close(target));
}

static void put(const char *name, const char *value) {
    FILE *f = fopen(name, "w");
    assert(f && fputs(value, f) >= 0 && !fclose(f));
}

#define SLOT_A "root=/dev/mmcblk0p14 androidboot.slot_suffix=_a"
#define DIRECT "456 (blood-thing) S 123"
#define EARLY "456 (blood-thing) S 1"
#define TICKS " 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 420"
#define GOOD "blood-thing   RUNNING   pid 123, uptime 0:00:04"
#define GRID "FIRST_SWAP\t42.500\tgrid\n"

static void display_tests(void) {
    const char *dirs[] = {
        "proc", "etc", "etc/superbird", "run", "proc/456", "proc/456/fd",
        "var", "var/blood-thing", "var/blood-thing/current", NULL,
    };
    for (int i = 0; dirs[i]; ++i) assert(!mkdir(dirs[i], 0700));
    put("proc/cmdline", SLOT_A);
    put("etc/superbird/version", "SHORT_VERSION v8.9.2-release\n");
    put("run/blood-thing-service.pid", "123\n");
    put("var/blood-thing/current/blood-thing", "fixture");
    char binary[PATH_MAX];
    assert(realpath("var/blood-thing/current/blood-thing", binary));
    assert(!symlink(binary, "proc/456/exe"));
    static const char cmdline[] = "./blood-thing\0--standalone";
    FILE *f = fopen("proc/456/cmdline", "wx");
    assert(f && fwrite(cmdline, sizeof cmdline, 1, f) == 1 && !fclose(f));
    put("proc/456/stat", DIRECT TICKS);
    put("run/blood-thing.log", GRID);
    assert(!symlink("/dev/input/event0", "proc/456/fd/3"));
    assert(!symlink("/dev/input/event1", "proc/456/fd/4"));
    assert(!healthy(GOOD));
    assert(!symlink("/dev/input/event2", "proc/456/fd/5"));
    assert(healthy(GOOD));
    assert(!healthy("blood-thing  RUNNING  pid 1234, uptime 0:00:10"));
    put("proc/cmdline", SLOT_A " androidboot.slot_suffix=_b");
    assert(!healthy(GOOD));
    put("proc/cmdline", SLOT_A);
    put("run/blood-thing.log", "FIRST_SWAP\t0.001\tgrid\n");
    assert(!healthy(GOOD));
    put("run/blood-thing.log", "FIRST_SWAP\t42.500\tapp\n");
    assert(!healthy(GOOD));
    put("proc/456/stat", EARLY TICKS);
    put("run/shift-early.log", GRID);
    put("run/shift-managed", "");
    put("run/shift-early.pid", "456 421\n");
    assert(!healthy(GOOD));
    put("run/shift-early.pid", "456 420\n");
    assert(healthy(GOOD));
}

int main(void) {
    assert(!mkdir("boot-fixture", 0700) && !chdir("boot-fixture"));
    record_tests();
    display_tests();
    puts("Boot record, display health and rollback fixtures passed.");
}
