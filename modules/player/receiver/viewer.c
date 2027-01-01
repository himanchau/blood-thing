#define _GNU_SOURCE
#include <fcntl.h>
#include <grp.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "process.c"
#define CHECK(x)                                                               \
  if ((x) < 0) {                                                               \
    perror(#x);                                                                \
    return 1;                                                                  \
  }
int main(int argc, char **argv) {
  if (argc != 2 || strspn(argv[1], "0123456789") != strlen(argv[1]) ||
      strlen(argv[1]) > 5 || atoi(argv[1]) < 45 || atoi(argv[1]) > 14400)
    return 2;
  CHECK(unshare(CLONE_NEWNS));
  CHECK(mount(NULL, "/", NULL, MS_PRIVATE | MS_REC, NULL));
  int stopfd = open("stop", O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
  CHECK(stopfd);
  CHECK(chdir("root"));
  CHECK(mount("/proc", "proc", NULL, MS_BIND, NULL));
  CHECK(
      mount(NULL, "proc", NULL,
            MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOSUID | MS_NODEV | MS_NOEXEC,
            NULL));
  const char *dev[] = {"dev/null", "dev/random", "dev/urandom", "dev/zero"};
  for (int i = 0; i < 4; i++) {
    char src[128];
    snprintf(src, sizeof src, "/%s", dev[i]);
    int fd = open(dev[i], O_CREAT | O_WRONLY | O_NOFOLLOW, 0600);
    CHECK(fd);
    close(fd);
    CHECK(mount(src, dev[i], NULL, MS_BIND, NULL));
  }
  CHECK(chmod("dev/shm", 01777));
  CHECK(chroot("."));
  CHECK(chdir("/"));
  CHECK(chown("/home/dash", 29988, 29988));
  CHECK(chown("/home/dash/profile", 29988, 29988));
  CHECK(chmod("/tmp", 01777));
  CHECK(chmod("/var/tmp", 01777));
  struct rlimit c = {0, 0};
  CHECK(setrlimit(RLIMIT_CORE, &c));
  CHECK(setgroups(0, NULL));
  CHECK(setgid(29988));
  CHECK(setuid(29988));
  CHECK(prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0));
  clearenv();
  setenv("HOME", "/home/dash", 1);
  setenv("PATH", "/usr/bin:/bin", 1);
  setenv("LANG", "C.UTF-8", 1);
  setenv("MOZ_CRASHREPORTER_DISABLE", "1", 1);
  CHECK(chdir("/home/dash"));
  return viewer("http://127.0.0.1:8097/", atoi(argv[1]), stopfd);
}
