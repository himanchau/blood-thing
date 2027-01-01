#pragma once
// All health checks use paths relative to /. Tests use a private fixture tree.
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <math.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static bool digits(const char *s) {
    return *s && strspn(s, "0123456789") == strlen(s);
}

// Reject an incomplete read instead of parsing a truncated prefix.
static ssize_t read_file(const char *name, char *out, size_t cap) {
    int fd = open(name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return -1;
    size_t used = 0;
    struct stat st;
    bool ok = !fstat(fd, &st) && S_ISREG(st.st_mode);
    while (ok && used < cap) {
        ssize_t n = read(fd, out + used, cap - used);
        if (n < 0) ok = false;
        if (n <= 0) break;
        used += n;
    }
    close(fd);
    if (!ok || used == cap) return -1;
    out[used] = 0;
    return (ssize_t)used;
}

static bool text(const char *name, char *out, size_t cap) {
    ssize_t size = read_file(name, out, cap);
    return size > 0 && strlen(out) == (size_t)size;
}

static bool running_a(void) {
    char buf[8192], *save;
    if (!text("etc/superbird/version", buf, sizeof buf) ||
        !strstr(buf, "SHORT_VERSION v8.9.2-release") ||
        !text("proc/cmdline", buf, sizeof buf)) return false;
    int root = 0, slot = 0;
    for (char *s = strtok_r(buf, " \t\n", &save); s; s = strtok_r(NULL, " \t\n", &save)) {
        if (!strncmp("root=", s, 5) && (++root > 1 || strcmp(s, "root=/dev/mmcblk0p14"))) return false;
        if (!strncmp("androidboot.slot_suffix=", s, 24) &&
            (++slot > 1 || strcmp(s, "androidboot.slot_suffix=_a"))) return false;
    }
    return root == 1 && slot == 1;
}

static bool three_inputs(const char *directory) {
    DIR *fds = opendir(directory);
    if (!fds) return false;
    int count = 0;
    char seen[3][64];
    for (;;) {
        errno = 0;
        struct dirent *de = readdir(fds);
        if (!de) {
            if (errno) count = -1;
            break;
        }
        if (!digits(de->d_name)) continue;
        char target[64];
        ssize_t n = readlinkat(dirfd(fds), de->d_name, target, sizeof target);
        if (n < 0 || n >= (ssize_t)sizeof target) continue;
        target[n] = 0;
        if (strncmp(target, "/dev/input/event", 16) || !digits(target + 16)) continue;
        bool repeated = false;
        for (int i = 0; i < count; ++i) if (!strcmp(target, seen[i])) repeated = true;
        if (repeated) continue;
        if (count == 3) { count = -1; break; }
        memcpy(seen[count++], target, (size_t)n + 1);
    }
    closedir(fds);
    return count == 3;
}

static bool grid(const char *path, unsigned long long start) {
    static char buf[65536];
    long hz = sysconf(_SC_CLK_TCK);
    if (hz <= 0 || !text(path, buf, sizeof buf)) return false;
    char *save;
    bool seen = false;
    for (char *s = strtok_r(buf, "\n", &save); s; s = strtok_r(NULL, "\n", &save)) {
        char stamp[48], tail;
        int consumed = 0;
        if (sscanf(s, "FIRST_SWAP %47[0-9.] grid%n%c", stamp, &consumed, &tail) != 1 || !consumed) continue;
        char *end;
        double at = strtod(stamp, &end);
        seen = !*end && isfinite(at) && at >= (double)start / hz;
    }
    return seen;
}

// 0 = unrelated process, 1 = managed display, -1 = managed but unhealthy.
static int display(const char *pid, const char *binary, const char *service) {
    if (!digits(pid) || strlen(pid) > 10) return 0;
    char path[64], buf[8192];
    snprintf(path, sizeof path, "proc/%s/exe", pid);
    ssize_t n = readlink(path, buf, sizeof buf);
    if (n < 0 || (size_t)n != strlen(binary) || memcmp(binary, buf, (size_t)n)) return 0;
    snprintf(path, sizeof path, "proc/%s/cmdline", pid);
    n = read_file(path, buf, sizeof buf);
    if (n <= 0) return 0;
    const char *arg = memchr(buf, 0, (size_t)n);
    if (!arg || buf + n - arg - 1 != sizeof "--standalone" ||
        memcmp(arg + 1, "--standalone", sizeof "--standalone")) return 0;
    snprintf(path, sizeof path, "proc/%s/stat", pid);
    if (!text(path, buf, sizeof buf)) return -1;
    char *fields[22], *save;
    for (int i = 0; i < 22; ++i) {
        fields[i] = strtok_r(i ? NULL : buf, " \t\n", &save);
        if (!fields[i]) return -1;
    }
    if (strcmp(fields[0], pid) || strcmp(fields[1], "(blood-thing)") ||
        (strcmp(fields[2], "R") && strcmp(fields[2], "S")) || !digits(fields[21])) return -1;
    const char *log = "run/blood-thing.log";
    if (strcmp(service, fields[3])) {
        struct stat managed;
        char early[96], owner[12], ticks[32], extra;
        if (lstat("run/shift-managed", &managed) || !S_ISREG(managed.st_mode) ||
            !text("run/shift-early.pid", early, sizeof early) ||
            sscanf(early, "%11s %31s %c", owner, ticks, &extra) != 2 ||
            strcmp(owner, pid) || strcmp(ticks, fields[21])) return -1;
        log = "run/shift-early.log";
    }
    snprintf(path, sizeof path, "proc/%s/fd", pid);
    unsigned long long ticks = strtoull(fields[21], NULL, 10);
    return ticks && three_inputs(path) && grid(log, ticks) ? 1 : -1;
}

static bool healthy(const char *status) {
    char service[24], supervisor[24], binary[PATH_MAX];
    if (!running_a() || !text("run/blood-thing-service.pid", service, sizeof service)) return false;
    service[strcspn(service, "\n")] = 0;
    int consumed = 0;
    if (!digits(service) || sscanf(status, "blood-thing RUNNING pid %23[0-9],%n", supervisor, &consumed) != 1 ||
        !consumed || strcmp(supervisor, service) ||
        !realpath("var/blood-thing/current/blood-thing", binary)) return false;
    DIR *processes = opendir("proc");
    if (!processes) return false;
    int matches = 0;
    for (;;) {
        errno = 0;
        struct dirent *de = readdir(processes);
        if (!de) {
            if (errno) matches = -1;
            break;
        }
        int result = display(de->d_name, binary, service);
        if (result < 0) { matches = -1; break; }
        matches += result;
    }
    closedir(processes);
    return matches == 1;
}
