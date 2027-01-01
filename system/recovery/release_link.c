// POSIX rename replaces the symlink itself, unlike copying into its target.
// Caller holds the service lock and verifies the release manifest first.
#ifdef __APPLE__
#define _DARWIN_C_SOURCE
#else
#define _POSIX_C_SOURCE 200809L
#endif
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#define DIRECTORY (O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_RDONLY)

static bool valid_id(const char *id) {
    return strlen(id) == 64 && strspn(id, "0123456789abcdef") == 64;
}

static bool private_dir(int fd) {
    struct stat info;
    return fd >= 0 && !fstat(fd, &info) && S_ISDIR(info.st_mode) &&
           info.st_uid == geteuid() && (info.st_mode & 07777) == 0700;
}

static bool has_release(int root, const char *id) {
    int releases = openat(root, "releases", DIRECTORY);
    int pkg = private_dir(releases) ? openat(releases, id, DIRECTORY) : -1;
    bool ok = private_dir(pkg);
    if (pkg >= 0) close(pkg);
    if (releases >= 0) close(releases);
    return ok;
}

static bool points_at(int dir, const char *key, const char *id) {
    if (!strcmp(id, "-")) {
        struct stat info;
        return fstatat(dir, key, &info, AT_SYMLINK_NOFOLLOW) < 0 && errno == ENOENT;
    }
    char target[74]; // An oversized link fills the whole buffer and fails.
    return valid_id(id) && readlinkat(dir, key, target, sizeof target) == 73 &&
           !memcmp(target, "releases/", 9) && !memcmp(target + 9, id, 64);
}

// 1 means no change. 2 means rename succeeded but durability or readback is
// unknown. Recheck both links before considering another operation.
static int switch_link(int stage, int base, const char *key,
                       const char *expected, const char *next) {
    if (!private_dir(stage) || !private_dir(base) ||
        (strcmp(key, "current") && strcmp(key, "previous")) || !valid_id(next) ||
        !has_release(base, next)) return 1;
    const char *source = !strcmp(key, "current") ? "link-current" : "link-previous";
    if (!points_at(stage, source, next) || !points_at(base, key, expected)) return 1;
    if (renameat(stage, source, base, key)) return 1;
    if (fsync(base) || fsync(stage) || !points_at(base, key, next)) return 2;
    return 0;
}

#ifndef DASH_LINK_TEST
#include <sys/file.h>
int main(int argc, char **argv) {
    char cwd[128];
    struct stat lock, held;
    // Use only the same private stage and inherited lock as the installer.
    if (argc != 4 || geteuid() || !getcwd(cwd, sizeof cwd) ||
        strncmp(cwd, "/var/blood-stage-", 17) || strlen(cwd + 17) != 6 ||
        strspn(cwd + 17, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") != 6 ||
        lstat("/run/blood-thing-service.lock", &lock) || !S_ISREG(lock.st_mode) ||
        fstat(9, &held) || held.st_dev != lock.st_dev || held.st_ino != lock.st_ino ||
        flock(9, LOCK_EX | LOCK_NB)) return 1;
    int stage = open(".", DIRECTORY);
    int base = open("/var/blood-thing", DIRECTORY);
    int result = switch_link(stage, base, argv[1], argv[2], argv[3]);
    if (base >= 0) close(base);
    if (stage >= 0) close(stage);
    return result;
}
#endif
