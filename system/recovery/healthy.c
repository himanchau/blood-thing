// Candidate replacement for the healthy-only startup hook. This process can
// never select a slot, confirm a failed boot or opt a device into future writes.
#define _GNU_SOURCE
#define DASH_CONFIRM
#include "health.h"
#include "slot_io.h"
#include <signal.h>
#include <sys/file.h>
#include <sys/sysmacros.h>

static bool opted_in(void) {
    struct stat info;
    char marker[10];
    const char *path = "var/blood-thing/confirm-boot";
    return !lstat(path, &info) && S_ISREG(info.st_mode) && info.st_uid == 0 &&
           (info.st_mode & 07777) == 0600 && info.st_nlink == 1 && info.st_size == 8 &&
           read_file(path, marker, sizeof marker) == 8 && !memcmp(marker, "shift-v1", 8);
}

static bool check_display(void) {
    char status[512];
    FILE *command = popen("timeout 8 /usr/bin/supervisorctl status blood-thing", "r");
    if (!command) return false;
    bool ok = fgets(status, sizeof status, command) && strchr(status, '\n') &&
              fgetc(command) == EOF && feof(command);
    return !pclose(command) && ok && healthy(status);
}

int main(int argc, char **argv) {
    if (argc != 2 || strcmp(argv[1], "healthy") || geteuid() || chdir("/") ||
        clearenv() || setenv("PATH", "/usr/bin:/bin:/usr/sbin:/sbin", 1) ||
        !opted_in() || !running_a()) return REFUSED;
    int lock = open("run/blood-thing-desktop.lock", O_NOFOLLOW | O_CLOEXEC |
                    O_NONBLOCK | O_RDWR | O_CREAT, 0600);
    struct stat info;
    if (lock < 0 || fstat(lock, &info) || !S_ISREG(info.st_mode) || info.st_uid ||
        info.st_nlink != 1 || flock(lock, LOCK_EX | LOCK_NB)) return REFUSED;
    int fd = open("dev/misc", O_NOFOLLOW | O_CLOEXEC | O_RDWR);
    char size[32];
    if (fd < 0 || fstat(fd, &info) || !S_ISBLK(info.st_mode) ||
        info.st_rdev != makedev(179, 16) || !text("sys/dev/block/179:16/size", size, sizeof size) ||
        strcmp(size, "16384\n") || lseek(fd, 0, SEEK_END) != MISC_SIZE) return REFUSED;
    int before = inspect_record(fd);
    if (!before || !check_display() || !opted_in() ||
        signal(SIGHUP, SIG_IGN) == SIG_ERR || signal(SIGINT, SIG_IGN) == SIG_ERR ||
        signal(SIGTERM, SIG_IGN) == SIG_ERR) return REFUSED;
    int result = confirm_record(fd, before);
    if (close(fd)) result = NEEDS_RECOVERY;
    if (result == NEEDS_RECOVERY)
        fputs("Boot record verification failed. Keep power connected for recovery.\n", stderr);
    close(lock);
    return result;
}
