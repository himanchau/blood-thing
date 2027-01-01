#include <arpa/inet.h>
#include <fcntl.h>
#include <grp.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
static char page[16384];
int main(void) {
  FILE *fp = fopen("page.html", "rb");
  if (!fp)
    return 1;
  int n = fread(page, 1, sizeof page, fp);
  fclose(fp);
  if (!n || n == sizeof page)
    return 1;
  int cmd = open("commands", O_RDWR | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
  struct stat st;
  if (cmd < 0 || fstat(cmd, &st) || !S_ISFIFO(st.st_mode))
    return 1;
  if (setgroups(0, NULL) || setgid(29987) || setuid(29987) ||
      prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
    return 2;
  int fd = socket(AF_INET, SOCK_STREAM, 0), one = 1;
  struct sockaddr_in s = {.sin_family = AF_INET,
                          .sin_port = htons(8097),
                          .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
  if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one)) ||
      bind(fd, (void *)&s, sizeof s) || listen(fd, 4))
    return 3;
  signal(SIGPIPE, SIG_IGN);
  alarm(14430);
  while (1) {
    int c = accept(fd, NULL, NULL);
    if (c < 0)
      return 4;
    char req[4096] = {0};
    struct pollfd f = {c, POLLIN, 0};
    if (poll(&f, 1, 800) > 0 && read(c, req, sizeof req - 1) > 0) {
      if (!strncmp(req, "GET / HTTP/1.1\r\n", 16) &&
          strstr(req, "\r\nHost: 127.0.0.1:8097\r\n")) {
        dprintf(c,
                "HTTP/1.1 200 OK\r\nContent-Type: text/html; "
                "charset=utf-8\r\nX-Frame-Options: DENY\r\nReferrer-Policy: "
                "strict-origin-when-cross-origin\r\nCache-Control: "
                "no-store\r\nContent-Length: %d\r\nConnection: close\r\n\r\n",
                n);
        write(c, page, n);
      } else if (strstr(req, "\r\nHost: 127.0.0.1:8097\r\n") &&
                 strstr(req, "\r\nX-Dash: panel\r\n")) {
        char action[32] = {0}, key = 0;
        if (sscanf(req, "GET /%31[a-z] HTTP/1.1", action) == 1) {
          if (!strcmp(action, "control")) {
            struct pollfd input = {cmd, POLLIN, 0};
            if (poll(&input, 1, 600) > 0 && read(cmd, &key, 1) != 1)
              key = 0;
          } else {
            const char *allowed[] = {"ready",     "playing", "paused",
                                     "buffering", "ended",   "error",
                                     "failure",   "codec",   NULL};
            for (int i = 0; allowed[i]; i++)
              if (!strcmp(action, allowed[i])) {
                struct timespec ts;
                clock_gettime(CLOCK_MONOTONIC, &ts);
                fprintf(stderr, "%ld.%03ld %s\n", ts.tv_sec,
                        ts.tv_nsec / 1000000, action);
              }
          }
        }
        dprintf(c,
                "HTTP/1.1 200 OK\r\nCache-Control: no-store\r\nConnection: "
                "close\r\nContent-Length: %d\r\n\r\n%s",
                key == 'k', key == 'k' ? "k" : "");
      } else
        dprintf(c, "HTTP/1.1 404 Not Found\r\nConnection: "
                   "close\r\nContent-Length: 0\r\n\r\n");
    }
    close(c);
  }
}
