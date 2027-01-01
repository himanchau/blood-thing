// Local-only transport for the native shell. No network listener. The
// Bluetooth service authenticates its peer before opening this socket.
#pragma once
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>

#ifndef DECK_SOCKET
#define DECK_SOCKET "/tmp/blood-thing.sock"
#endif
static const struct sockaddr_un endpoint = {.sun_family = AF_UNIX,
                                            .sun_path = DECK_SOCKET};

static int same_user(int fd) {
#ifdef __linux__
  struct ucred creds;
  socklen_t len = sizeof creds;
  return getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &creds, &len) == 0 &&
         len == sizeof creds && creds.uid == geteuid();
#else
  uid_t user;
  gid_t group;
  return getpeereid(fd, &user, &group) == 0 && user == geteuid();
#endif
}
static int nonblocking(int fd) {
  int flags = fcntl(fd, F_GETFL);
  return flags >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0;
}
static int local_connect(void) {
  int fd = socket(AF_UNIX, SOCK_STREAM, 0);
  if (fd < 0)
    return -1;
  if (!connect(fd, (const struct sockaddr *)&endpoint, sizeof endpoint) &&
      same_user(fd))
    return fd;
  int error = errno;
  close(fd);
  errno = error;
  return -1;
}
static int local_listen(void) {
  struct stat st;
  if (!lstat(DECK_SOCKET, &st)) {
    // Only recover a stale socket of our own. Never remove a symlink, an
    // unrelated file or a listener belonging to another running instance.
    if (!S_ISSOCK(st.st_mode) || st.st_uid != geteuid())
      return -1;
    int active = local_connect();
    if (active >= 0) {
      close(active);
      return -1;
    }
    if (errno != ECONNREFUSED || unlink(DECK_SOCKET))
      return -1;
  }
  int fd = socket(AF_UNIX, SOCK_STREAM, 0);
  if (fd < 0)
    return -1;
  mode_t previous = umask(0177);
  int rc = bind(fd, (const struct sockaddr *)&endpoint, sizeof endpoint);
  umask(previous);
  if (rc || chmod(DECK_SOCKET, 0600) || !nonblocking(fd) || listen(fd, 4)) {
    if (!rc)
      unlink(DECK_SOCKET);
    close(fd);
    return -1;
  }
  return fd;
}

typedef struct {
  int listener, candidate, priority;
  int viewer;
  unsigned char *pixels;
  size_t remaining;
  double sample;
  double deadline;
  char line[4096];
  size_t used;
} Link;

static void detach(Deck *d, Link *link) {
  if (d->peer >= 0) {
    deck_send(d, "CLOSED\n");
    close(d->peer);
    d->peer = -1;
  }
  d->bluetooth = 0;
  link->priority = 0;
  link->used = 0;
  deck_offline(d);
}

// A short, bounded greeting identifies the trusted local transport. Once
// accepted, all input goes through the normal record decoder, never here.
static void handshake(Deck *d, Link *link) {
  if (link->candidate < 0) {
    int fd = accept(link->listener, NULL, NULL);
    if (fd < 0)
      return;
    if (!nonblocking(fd) || !same_user(fd)) {
      close(fd);
      return;
    }
    link->candidate = fd;
    link->deadline = d->now + 2;
  }
  int fd = link->candidate;
  char buf[32];
  ssize_t n = recv(fd, buf, sizeof buf, MSG_PEEK);
  char *end = n > 0 ? memchr(buf, '\n', n) : NULL;
  if (!end && d->now < link->deadline &&
      ((n < 0 && (errno == EAGAIN || errno == EINTR)) ||
       (n > 0 && n < (ssize_t)sizeof buf)))
    return;
  link->candidate = -1;
  if (!end) {
    close(fd);
    return;
  }
  ssize_t bytes = end - buf + 1;
  if (read(fd, buf, bytes) != bytes) {
    close(fd);
    return;
  }
  // A viewer has a separate, output-only socket. It cannot displace the
  // control bridge or submit events. No pixels are read without a viewer.
  if (bytes == 11 && !memcmp(buf, "HELLO\tVIEW\n", 11)) {
    if (link->viewer >= 0) close(link->viewer);
    link->viewer = fd;
    link->remaining = 0;
    link->sample = 0;
    return;
  }
  int priority = bytes == 10 && !memcmp(buf, "HELLO\tUSB\n", 10)         ? 1
                 : bytes == 9 && !memcmp(buf, "HELLO\tBT\n", 9)          ? 2
                 : bytes == 16 && !memcmp(buf, "HELLO\tFORCE-USB\n", 16) ? 3
                                                                         : 0;
  if (priority <= link->priority) {
    send(fd, "BUSY\n", 5, MSG_DONTWAIT);
    close(fd);
    return;
  }
  detach(d, link);
  d->bluetooth = priority == 2;
  link->priority = priority;
  d->peer = fd;
  if (d->menu || d->settings) deck_send(d, "READY\nCOVER\n");
  else deck_send(d, "READY\nOPEN\t%s\n", d->db->apps[d->active].id);
}

enum { VIEW_SIZE = 800 * 480 * 4 };
static void close_view(Link *link) {
  if (link->viewer >= 0) close(link->viewer);
  free(link->pixels);
  link->pixels = NULL;
  link->viewer = -1;
  link->remaining = 0;
}
static void pump_view(Link *link, Deck *d, int drawn) {
  if (link->viewer < 0) return;
  if (!link->remaining && d->now >= link->sample) {
    if (!drawn) {
      d->dirty = 1;
      return;
    }
    if (!link->pixels) link->pixels = malloc(VIEW_SIZE);
    if (!link->pixels || !gfx_read(link->pixels)) { close_view(link); return; }
    link->remaining = VIEW_SIZE;
    link->sample = d->now + 0.15;
  }
  if (link->remaining) {
    ssize_t n = send(link->viewer, link->pixels + VIEW_SIZE - link->remaining,
                     link->remaining, MSG_DONTWAIT);
    if (n > 0) link->remaining -= n;
    else if (!n || (errno != EAGAIN && errno != EINTR)) close_view(link);
  }
}

static void local_clock(Deck *d, time_t now) {
  if (d->hostTime)
    return;

  struct tm local;
  int uptime = now < 1577836800 || !localtime_r(&now, &local);
  int minute =
      uptime ? (int)(seconds() / 60) : local.tm_hour * 60 + local.tm_min;
  if (minute != d->clockMinute || d->uptime != uptime)
    d->dirty = 1;
  d->uptime = uptime;
  d->clockMinute = minute;
}

static int copy_bytes(int fd, const char *s, size_t left) {
  while (left && !stop) {
    ssize_t n = write(fd, s, left);
    if (n < 0 && errno == EINTR)
      continue;
    if (n <= 0)
      return 0;
    s += n;
    left -= n;
  }
  return !left;
}

static int view_only(void) {
  int fd = local_connect();
  if (fd < 0 || !copy_bytes(fd, "HELLO\tVIEW\n", 11)) return 1;
  while (!stop) {
    char data[32768];
    ssize_t n = read(fd, data, sizeof data);
    if (n <= 0 || !copy_bytes(STDOUT_FILENO, data, n)) break;
  }
  close(fd);
  return 0;
}

// The proxy owns neither the Wayland surface nor any input device. The
// standalone endpoint consumes Q as detach and sends CLOSED before EOF.
static int attach(int force) {
  alarm(6);
  int fd = local_connect();
  if (fd < 0) {
    perror("No standalone shell");
    return 69;
  }
  const char *hello = force ? "HELLO\tFORCE-USB\n" : "HELLO\tUSB\n";
  if (!copy_bytes(fd, hello, strlen(hello))) {
    close(fd);
    return 1;
  }
  char buf[8192];
  size_t pos = 0;
  while (pos < 15 && read(fd, buf + pos, 1) == 1 && buf[pos++] != '\n') {
  }
  buf[pos] = 0;
  if (strcmp(buf, "READY\n")) {
    close(fd);
    if (!strcmp(buf, "BUSY\n")) {
      puts("BUSY");
      return 75;
    }
    return 1;
  }
  puts("READY");
  alarm(0);
  struct pollfd fds[] = {{fd, POLLIN, 0}, {STDIN_FILENO, POLLIN, 0}};
  while (!stop) {
    if (poll(fds, 2, 500) < 0) {
      if (errno == EINTR)
        continue;
      break;
    }
    if (fds[0].revents) {
      ssize_t n = read(fd, buf, sizeof buf);
      if (n <= 0 || !copy_bytes(STDOUT_FILENO, buf, n))
        break;
    }
    if (fds[1].revents) {
      ssize_t n = read(STDIN_FILENO, buf, sizeof buf);
      if (n <= 0) {
        shutdown(fd, SHUT_WR);
        fds[1].fd = -1;
      } else if (!copy_bytes(fd, buf, n))
        break;
    }
  }
  close(fd);
  return 0;
}
