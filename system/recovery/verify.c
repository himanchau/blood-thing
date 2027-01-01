#include "verify_impl.h"
#include "slot_io.h"

int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "--misc")) {
        struct stat info;
        int fd = regular(AT_FDCWD, argv[2], &info);
        require(info.st_size == MISC_SIZE, "Unexpected misc image size.");
        int slot = inspect_record(fd);
        require(slot && lseek(fd, MISC_SIZE, SEEK_SET) == MISC_SIZE,
                "Unknown slot state or damaged image.");
        finish(fd, &info);
        if (slot == CONFIRMED) puts("Slot A confirmed. Slot B intact.");
        else printf("Slot A pending, %d attempt(s) remaining. Slot B intact.\n", slot);
        return 0;
    }
    if (argc != 3 || strcmp(argv[1], "--backup")) {
        fprintf(stderr, "Usage: dash-verify --backup BACKUP_DIRECTORY | --misc SAVED_MISC_DUMP\n");
        return 2;
    }
    int root = directory(argv[2]);
    int parts = openat(root, "partitions", DIR_FLAGS);
    require(parts >= 0, "Missing or unsafe partitions directory.");
    puts(verify(root, parts) == 19 ? "Verified 16 partitions (legacy backup without device binding)."
                                  : "Verified 16 partitions and backup metadata.");
    close(parts);
    close(root);
    return 0;
}
