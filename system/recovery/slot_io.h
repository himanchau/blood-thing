#pragma once
#include <string.h>
#include <unistd.h>
#include "records.h"

enum { MISC_SIZE = 8388608, RECORD_OFFSET = 2048, RECORD_SIZE = 32, CONFIRMED = 7 };

// Refuse any byte outside the exact pinned layout. make_records.c checks
// the canonical all-zero surround against the release SHA-256 before build.
static int inspect_record(int fd) {
    static const unsigned char zero[65536];
    unsigned char buf[sizeof zero];
    int state = 0;
    for (off_t at = 0; at < MISC_SIZE; at += sizeof buf) {
        if (pread(fd, buf, sizeof buf, at) != (ssize_t)sizeof buf) return 0;
        if (!at) {
            for (int i = 0; i < CONFIRMED; i++)
                if (!memcmp(buf + RECORD_OFFSET, records[i], RECORD_SIZE)) state = i + 1;
            if (!state) return 0;
            memset(buf + RECORD_OFFSET, 0, RECORD_SIZE);
        }
        if (memcmp(buf, zero, sizeof buf)) return 0;
    }
    return state;
}

#ifdef DASH_CONFIRM
static int write_record(int fd, int state) {
    return pwrite(fd, records[state - 1], RECORD_SIZE, RECORD_OFFSET) == RECORD_SIZE &&
           !fsync(fd) && inspect_record(fd) == state;
}

enum { SUCCESS, REFUSED, ROLLED_BACK, NEEDS_RECOVERY };
static int confirm_record(int fd, int before) {
    if (before < 1 || before > CONFIRMED || inspect_record(fd) != before) return REFUSED;
    if (before == CONFIRMED || write_record(fd, CONFIRMED)) return SUCCESS;
    return write_record(fd, before) ? ROLLED_BACK : NEEDS_RECOVERY;
}
#endif
