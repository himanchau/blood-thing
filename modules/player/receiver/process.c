#include <time.h>
static int alive(pid_t pid) {
  int st = 0;
  if (pid > 1 && waitpid(pid, &st, WNOHANG) == 0)
    return 1;
  fprintf(stderr, "Child %d exit %d signal %d\n", pid, WEXITSTATUS(st),
          WTERMSIG(st));
  return 0;
}
static void done(pid_t p) {
  if (p > 1)
    kill(-p, SIGTERM);
}
static pid_t child(char *const args[]) {
  pid_t p = fork();
  if (!p) {
    setpgid(0, 0);
    prctl(PR_SET_PDEATHSIG, SIGTERM);
    execv(args[0], args);
    perror(args[0]);
    _exit(2);
  }
  return p;
}
static int viewer(char *url, int seconds, int stopfd) {
  setenv("NO_AT_BRIDGE", "1", 1);
  setenv("DISPLAY", ":83", 1);
  setenv("GDK_BACKEND", "x11", 1);
  setenv("XDG_RUNTIME_DIR", "/home/dash/run", 1);
  mkdir("run", 0700);
  char *x[] = {"/usr/bin/Xvfb", ":83",        "-screen", "0",      "480x288x24",
               "-nocursor",     "-nolisten",  "tcp",     "-fbdir", "/home/dash",
               "-noreset",      "-extension", "GLX",     NULL};
  pid_t display = child(x);
  if (display < 2)
    return 2;
  usleep(500000);
  if (!alive(display))
    return 2;
  char *f[] = {"/usr/lib/firefox-esr/firefox-esr",
               "--no-remote",
               "--profile",
               "/home/dash/profile",
               "--kiosk",
               url,
               NULL};
  char offset[48];
  FILE *utc = fopen("/utc", "r");
  long mac = 0;
  if (!utc || fscanf(utc, "%ld", &mac) != 1 || mac < 1700000000 ||
      mac > 2147483647) {
    done(display);
    return 3;
  }
  fclose(utc);
  snprintf(offset, sizeof offset, "%+ld", mac - time(NULL));
  setenv("LD_PRELOAD", "/usr/lib/utc.so", 1);
  setenv("DASH_CLOCK_OFFSET", offset, 1);
  pid_t browser = child(f);
  if (browser < 2) {
    done(display);
    return 3;
  }
  for (int i = 0; i < seconds * 5 && alive(browser) && alive(display); i++) {
    struct stat stop;
    if (stopfd >= 0 && (fstat(stopfd, &stop) || stop.st_size))
      break;
    FILE *m = fopen("/proc/meminfo", "r");
    if (!m)
      break;
    char line[256];
    unsigned long avail = 0;
    while (fgets(line, sizeof line, m))
      if (sscanf(line, "MemAvailable: %lu", &avail) == 1)
        break;
    fclose(m);
    if (i % 10 == 0)
      fprintf(stderr, "Time %.1f MemAvailable %lu\n", i * .2, avail);
    if (avail < 57000)
      break;
    usleep(200000);
  }
  done(browser);
  usleep(350000);
  done(display);
  return 0;
}
