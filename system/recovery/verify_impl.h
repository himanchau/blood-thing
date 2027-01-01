// Offline macOS adapter for the Blood validation rules. The verifier has no
// USB code or writable descriptors to a backup. Never print user-supplied data.
#include "api.h"
#include <CommonCrypto/CommonDigest.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define DIR_FLAGS (O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_RDONLY)
enum { LIMIT = 65536 };
static uint8_t chunk[1024 * 1024], hashes[21 * CC_SHA256_DIGEST_LENGTH];
static uint8_t manifest[LIMIT], evidence[LIMIT], environment[LIMIT];

static void require(int ok, const char *why) {
    if (!ok) {
        fprintf(stderr, "Verification stopped. %s\n", why);
        exit(1);
    }
}

static int regular(int dir, const char *name, struct stat *info) {
    struct stat entry;
    require(!fstatat(dir, name, &entry, AT_SYMLINK_NOFOLLOW) && S_ISREG(entry.st_mode),
            "Missing or unsafe backup file.");
    int fd = openat(dir, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    require(fd >= 0 && !fstat(fd, info) && S_ISREG(info->st_mode) &&
            info->st_dev == entry.st_dev && info->st_ino == entry.st_ino &&
            info->st_size >= 0, "Backup file unavailable or replaced.");
    return fd;
}

static void read_all(int fd, uint8_t *dst, size_t n) {
    while (n) {
        ssize_t got = read(fd, dst, n);
        if (got < 0 && errno == EINTR) continue;
        require(got > 0, "Incomplete backup read.");
        dst += got;
        n -= (size_t)got;
    }
}

static void finish(int fd, const struct stat *before) {
    uint8_t tail;
    struct stat now;
    require(read(fd, &tail, 1) == 0 && !fstat(fd, &now) &&
            before->st_size == now.st_size &&
            before->st_ctimespec.tv_sec == now.st_ctimespec.tv_sec &&
            before->st_ctimespec.tv_nsec == now.st_ctimespec.tv_nsec && !close(fd),
            "Backup changed during verification.");
}

static size_t small(int dir, const char *name, uint8_t *dest) {
    struct stat entry;
    int fd = regular(dir, name, &entry);
    require(entry.st_size && entry.st_size <= LIMIT, "Invalid backup metadata length.");
    read_all(fd, dest, (size_t)entry.st_size);
    finish(fd, &entry);
    return (size_t)entry.st_size;
}

static void check_hash(unsigned index, CC_SHA256_CTX *ctx) {
    uint8_t actual[CC_SHA256_DIGEST_LENGTH];
    require(CC_SHA256_Final(actual, ctx) &&
            !memcmp(actual, hashes + index * sizeof actual, sizeof actual),
            "File checksum mismatch.");
}

static void metadata_hash(unsigned index, uint8_t *buf, size_t n) {
    CC_SHA256_CTX ctx;
    require(CC_SHA256_Init(&ctx) && CC_SHA256_Update(&ctx, buf, (CC_LONG)n),
            "Could not hash metadata.");
    check_hash(index, &ctx);
}

static size_t manifest_length;
static unsigned verify(int root, int parts) {
    size_t m = small(root, "SHA256SUMS", manifest);
    size_t e = small(root, "readback.txt", evidence);
    unsigned count = dash_manifest(manifest, m, evidence, e, hashes, sizeof hashes);
    require(count == 19 || count == 21, "Invalid manifest or second-read evidence.");
    if (count == 19) {
        struct stat ignored;
        require(fstatat(root, "identity", &ignored, AT_SYMLINK_NOFOLLOW) < 0 &&
                errno == ENOENT, "Unexpected identity on a legacy backup.");
    } else {
        metadata_hash(19, evidence, e);
    }
    size_t env_len = small(parts, "env.txt", environment);
    metadata_hash(16, environment, env_len);

    for (unsigned step = 0; step < count; step++) {
        // Validate metadata first. Inspect each header before streaming its remaining bytes.
        unsigned i = (step + 16) % count;
        if (i == 16 || i == 19) continue;
        uint8_t key[80];
        require(dash_path(i, key, sizeof key), "Internal path mapping error.");
        const char *name = (const char *)key;
        struct stat info;
        int fd = i < 16 ? regular(parts, name + strlen("partitions/"), &info)
                        : regular(root, name, &info);
        uint64_t left = (uint64_t)info.st_size;
        if (i < 16) {
            require(dash_size(i, left), "Incorrect partition size.");
        } else {
            require(left <= LIMIT, "Oversized metadata.");
        }
        CC_SHA256_CTX ctx;
        require(CC_SHA256_Init(&ctx), "Could not initialize file hash.");
        bool first = true;
        do {
            size_t n = left > sizeof chunk ? sizeof chunk : (size_t)left;
            read_all(fd, chunk, n);
            if (first && i < 16) {
                require(n >= LIMIT && dash_header(i, chunk, LIMIT, environment, env_len),
                        "Invalid image header or boot environment.");
            } else if (i == 17 || i == 20) {
                require(dash_metadata(i, chunk, n), "Invalid revision or physical label record.");
            }
            require(CC_SHA256_Update(&ctx, chunk, (CC_LONG)n), "Could not hash file.");
            left -= n;
            first = false;
        } while (left);
        finish(fd, &info);
        check_hash(i, &ctx);
    }
    manifest_length = m;
    return count;
}

static int directory(char *path) {
    size_t n = strlen(path);
    while (n > 1 && path[n - 1] == '/') path[--n] = 0;
    int root = open(path, DIR_FLAGS);
    require(root >= 0, "Missing or unsafe directory.");
    return root;
}
