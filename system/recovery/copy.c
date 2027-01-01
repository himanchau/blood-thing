// Capture a second local copy using a trusted backup and independent image
// readback. No raw USB access. Never manufacture readback or identity records.
#include "verify_impl.h"
#include <sys/stdio.h>

static int parent = -1, stage = -1, images = -1;
static char staging[64];
static int published;

static void discard(void) {
    if (published || stage < 0) return;
    // Only remove files we could have created in our new private stage.
    for (unsigned i = 0; i < 21; i++) {
        uint8_t key[80];
        if (!dash_path(i, key, sizeof key)) continue;
        if (i <= 16) {
            if (images >= 0) unlinkat(images, (const char *)key + strlen("partitions/"), 0);
        } else {
            unlinkat(stage, (const char *)key, 0);
        }
    }
    unlinkat(stage, "SHA256SUMS", 0);
    unlinkat(stage, "partitions", AT_REMOVEDIR);
    unlinkat(parent, staging, AT_REMOVEDIR);
}

static int create_file(int dir, const char *name) {
    int fd = openat(dir, name, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    require(fd >= 0, "Could not create private copy.");
    return fd;
}

static void append(int fd, const uint8_t *src, size_t n) {
    while (n) {
        ssize_t done = write(fd, src, n);
        if (done < 0 && errno == EINTR) continue;
        require(done > 0, "Incomplete backup write.");
        src += done;
        n -= (size_t)done;
    }
}

static void commit_file(int fd) {
    require(!fsync(fd) && !close(fd), "Could not sync private copy.");
}

static void copy_entry(int original, int second, int dest, const char *name, unsigned i) {
    static uint8_t comparison[sizeof chunk];
    static const uint8_t zero[sizeof chunk];
    struct stat a, b;
    int src = regular(original, name, &a), check = -1;
    if (i < 16) {
        require(dash_size(i, (uint64_t)a.st_size), "Unexpected image size.");
        check = regular(second, name, &b);
        require(a.st_size == b.st_size && (a.st_dev != b.st_dev || a.st_ino != b.st_ino),
                "A distinct, same-size second image is required.");
    } else {
        require(a.st_size <= LIMIT, "Oversized metadata.");
    }
    int out = create_file(dest, name);
    uint64_t remaining = (uint64_t)a.st_size;
    while (remaining) {
        size_t n = remaining > sizeof chunk ? sizeof chunk : (size_t)remaining;
        read_all(src, chunk, n);
        if (check >= 0) {
            read_all(check, comparison, n);
            require(!memcmp(comparison, chunk, n), "Image disagrees with second read.");
        }
        if (!memcmp(zero, chunk, n)) {
            require(lseek(out, (off_t)n, SEEK_CUR) >= 0, "Could not seek in copy.");
        } else {
            append(out, chunk, n);
        }
        remaining -= n;
    }
    finish(src, &a);
    if (check >= 0) finish(check, &b);
    require(!ftruncate(out, a.st_size), "Could not finish copy.");
    commit_file(out);
}

static bool different(int a, int b) {
    struct stat sa, sb;
    return !fstat(a, &sa) && !fstat(b, &sb) &&
           (sa.st_dev != sb.st_dev || sa.st_ino != sb.st_ino);
}

int main(int argc, char **argv) {
    if (argc != 7 || strcmp(argv[1], "--backup") || strcmp(argv[3], "--readback") ||
        strcmp(argv[5], "--output")) {
        fprintf(stderr, "Usage: dash-copy --backup ORIGINAL --readback PARTITION_DIR --output NEW_DIRECTORY\n");
        return 2;
    }
    umask(077);
    int root = directory(argv[2]), original = openat(root, "partitions", DIR_FLAGS);
    int second = directory(argv[4]);
    require(original >= 0 && different(original, second), "Provide a separate readback directory.");
    char *name = strrchr(argv[6], '/');
    if (name) {
        *name++ = 0;
        parent = directory(*argv[6] ? argv[6] : "/");
    } else {
        name = argv[6];
        parent = directory(".");
    }
    struct stat info;
    require(*name && strcmp(name, ".") && strcmp(name, "..") &&
            !fstat(parent, &info) && info.st_uid == geteuid() && !(info.st_mode & 0022) &&
            different(root, parent) && different(original, parent) && different(second, parent),
            "Use a private output parent outside the input directories.");
    require(fstatat(parent, name, &info, AT_SYMLINK_NOFOLLOW) < 0 && errno == ENOENT,
            "Choose a new output directory.");
    require(verify(root, original) == 21, "A bound backup is required.");
    uint8_t expected[sizeof hashes];
    memcpy(expected, hashes, sizeof expected);
    snprintf(staging, sizeof staging, ".dash-partial-%08x%08x", arc4random(), arc4random());
    require(!atexit(discard) && !mkdirat(parent, staging, 0700), "Could not reserve a private directory.");
    stage = openat(parent, staging, DIR_FLAGS);
    require(stage >= 0 && !mkdirat(stage, "partitions", 0700), "Could not prepare private copy.");
    images = openat(stage, "partitions", DIR_FLAGS);
    require(images >= 0, "Could not prepare image directory.");
    for (unsigned i = 0; i < 21; ++i) {
        uint8_t key[80];
        require(dash_path(i, key, sizeof key), "Internal path mapping error.");
        const char *file = (const char *)key;
        if (i <= 16) copy_entry(original, second, images, file + strlen("partitions/"), i);
        else copy_entry(root, -1, stage, file, i);
    }
    int marker = create_file(stage, "SHA256SUMS");
    append(marker, manifest, manifest_length);
    commit_file(marker);
    require(!fsync(images) && !fsync(stage) && verify(stage, images) == 21,
            "Staged copy failed verification.");
    require(!memcmp(expected, hashes, sizeof expected), "Original and copy hashes differ.");
    require(!renameatx_np(parent, staging, parent, name, RENAME_EXCL), "Could not publish private copy.");
    published = 1;
    require(!fsync(parent), "Copy complete but parent sync failed. Verify again.");
    puts("All 16 images matched independent files. Verified the new bound backup.");
    return 0;
}
