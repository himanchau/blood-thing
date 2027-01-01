#define _GNU_SOURCE
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/file.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <sys/types.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <poll.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "wire.h"

enum { UID_DASH = 29988 };
#define CHECK(call)                                                                                \
    do {                                                                                           \
        if ((call) < 0) {                                                                          \
            perror(#call);                                                                         \
            return -1;                                                                             \
        }                                                                                          \
    } while (0)
static volatile sig_atomic_t stop;
static void finish(int sig) {
    (void)sig;
    stop = 1;
}
static int jail(void) {
    struct rlimit core = {0, 0};
    CHECK(setrlimit(RLIMIT_CORE, &core));
    CHECK(unshare(CLONE_NEWNS));
    CHECK(mount(NULL, "/", NULL, MS_PRIVATE | MS_REC, NULL));
    int root = open("root", O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    CHECK(root);
    CHECK(fchdir(root));
    close(root);
    CHECK(mount("/proc", "proc", NULL, MS_BIND, NULL));
    CHECK(mount(NULL, "proc", NULL,
                MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC, NULL));
    const char *dev[] = {"/dev/null", "/dev/zero", "/dev/urandom", "/dev/random"};
    for (int i = 0; i < 4; i++) {
        int f = open(dev[i] + 1, O_CREAT | O_RDONLY | O_NOFOLLOW | O_CLOEXEC, 0600);
        CHECK(f);
        close(f);
        CHECK(mount(dev[i], dev[i] + 1, NULL, MS_BIND, NULL));
    }
    CHECK(chroot("."));
    CHECK(chdir("/"));
    int home = open("/home/dash", O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    CHECK(home);
    CHECK(fchown(home, UID_DASH, UID_DASH));
    close(home);
    CHECK(setgroups(0, NULL));
    CHECK(setgid(UID_DASH));
    CHECK(setuid(UID_DASH));
    CHECK(prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0));
    clearenv();
    CHECK(setenv("HOME", "/home/dash", 1));
    CHECK(setenv("XDG_RUNTIME_DIR", "/home/dash/run", 1));
    CHECK(setenv("PULSE_RUNTIME_PATH", "/home/dash/run/pulse", 1));
    CHECK(setenv("PATH", "/usr/bin:/bin", 1));
    CHECK(setenv("LANG", "C", 1));
    CHECK(chdir("/home/dash"));
    umask(0077);
    const char *dirs[] = {"run", "run/pulse"};
    for (int i = 0; i < 2; i++) {
        if (mkdir(dirs[i], 0700) < 0 && errno != EEXIST)
            return -1;
        int f = open(dirs[i], O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        CHECK(f);
        CHECK(fchmod(f, 0700));
        close(f);
    }
    return 0;
}
static int lock_session(void) {
    int lock = open("run/pulse/dash.lock", O_CREAT | O_WRONLY | O_NOFOLLOW | O_CLOEXEC, 0600);
    CHECK(lock);
    CHECK(flock(lock, LOCK_EX | LOCK_NB));
    return 0;
}

static int start(void) {
    pid_t parent = getpid();
    pid_t pid = fork();
    if (pid)
        return pid;
    // No inherited USB terminal descriptors in the daemon.
    if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent)
        _exit(1);
    int sink = open("/dev/null", O_RDWR);
    if (sink < 0 || dup2(sink, 0) < 0 || dup2(2, 1) < 0)
        _exit(1);
    if (sink > 2)
        close(sink);
    execl("/usr/bin/pulseaudio", "pulseaudio", "-n", "--daemonize=no", "--exit-idle-time=-1",
          "--high-priority=no", "--realtime=no", "--disable-shm=yes", "--enable-memfd=no",
          "--disallow-module-loading=yes", "--log-target=stderr", "--log-level=error", "-F",
          "/etc/pulse/dash.pa", (char *)NULL);
    perror("pulseaudio");
    _exit(1);
}

static int send_all(const void *bytes, size_t n) {
    const uint8_t *p = bytes;
    while (n && !stop) {
        ssize_t sent = write(1, p, n);
        if (sent < 0 && errno == EINTR)
            continue;
        if (sent <= 0)
            return -1;
        p += sent;
        n -= sent;
    }
    return n ? -1 : 0;
}
static int pump(void) {
    struct stat st;
    int ready = 0;
    for (int i = 0; i < 250 && !stop; i++) {
        if (!lstat("run/pulse/native", &st) && S_ISSOCK(st.st_mode) &&
            !lstat("run/pulse/pcm", &st) && S_ISFIFO(st.st_mode)) {
            ready = 1;
            break;
        }
        usleep(20000);
    }
    if (stop || !ready)
        return -1;
    int fifo = open("run/pulse/pcm", O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    CHECK(fifo);
    CHECK(fstat(fifo, &st));
    if (!S_ISFIFO(st.st_mode))
        return -1;
    CHECK(send_all(GREETING, 8));
    Block b = {.magic = {'P', 'C', 'M', '1'}};
    size_t n = 0;
    struct pollfd fds[] = {{fifo, POLLIN, 0}, {1, 0, 0}};
    while (!stop) {
        int r = poll(fds, 2, 500);
        if (r < 0 && errno == EINTR)
            continue;
        if (r < 0 || fds[1].revents || (fds[0].revents & (POLLHUP | POLLERR | POLLNVAL)))
            break;
        if (!r)
            continue;
        ssize_t got = read(fifo, b.pcm + n, sizeof b.pcm - n);
        if (got < 0 && (errno == EAGAIN || errno == EINTR))
            continue;
        if (got <= 0)
            break;
        n += got;
        if (n == sizeof b.pcm) {
            if (send_all(&b, sizeof b))
                break;
            n = 0;
            b.sequence++;
        }
    }
    close(fifo);
    return 0;
}
int main(void) {
    if (jail())
        return 1;
    if (lock_session())
        return 1;
    struct sigaction sa = {.sa_handler = finish};
    int signals[] = {SIGHUP, SIGTERM, SIGINT, SIGPIPE, SIGCHLD};
    for (int i = 0; i < 5; i++)
        sigaction(signals[i], &sa, NULL);
    int pid = start();
    if (pid < 1)
        return 1;
    int status = pump();
    kill(pid, SIGTERM);
    for (int i = 0; i < 50; i++) {
        if (waitpid(pid, NULL, WNOHANG) == pid)
            return status != 0;
        usleep(10000);
    }
    kill(pid, SIGKILL);
    waitpid(pid, NULL, 0);
    return status != 0;
}
