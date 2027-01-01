// Ephemeral device endpoint. The USB transport only carries framed messages.
// R ready, O open :443, D data, W delivered byte count, X close.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#if defined(SERVICE_X) == defined(SERVICE_YOUTUBE)
#error "Select exactly one playback service"
#endif
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
#ifdef __linux__
#include <grp.h>
#include <sys/prctl.h>
#endif

enum { N = 32, CHUNK = 16384, WINDOW = 65536, HDR = 7 };
typedef struct {
    int fd;
    enum { CONNECTING, STREAMING, DRAINING } state;
    uint32_t id;
    size_t n, reply;
    time_t last;
    unsigned char buf[WINDOW + 64];
} Client;
static Client clients[N];
static unsigned char usb[1024 * 1024];
static size_t queued;
static uint32_t serial;
static int busy(void) { return queued > sizeof usb - 2 * CHUNK; }
static int emit(int op, uint32_t id, const void *p, unsigned n) {
    if (n > CHUNK || HDR + n > sizeof usb - queued)
        return -1;
    unsigned char *h = usb + queued;
    uint32_t tag = htonl(id);
    h[0] = op;
    memcpy(h + 1, &tag, 4);
    h[5] = n >> 8;
    h[6] = n;
    if (n)
        memcpy(h + HDR, p, n);
    queued += HDR + n;
    return 0;
}
static int allowed(char *host) {
    size_t n = strlen(host), label = 0;
    if (!n || n > 253)
        return 0;
    for (size_t i = 0; i < n; ++i) {
        int c = (unsigned char)host[i];
        if (c == '.') {
            if (!label || host[i - 1] == '-')
                return 0;
            label = 0;
        } else {
            if (!isalnum(c) && !(c == '-' && label))
                return 0;
            if (++label > 63)
                return 0;
            host[i] = tolower(c);
        }
    }
    if (!label || host[n - 1] == '-')
        return 0;
#ifdef SERVICE_X
    return !strcmp(host, "video.twimg.com");
#else
    static const char *suffix[] = {
        "youtube.com", "youtube-nocookie.com", "ytimg.com", "googlevideo.com",
        "ggpht.com",   "gstatic.com",          NULL};
    for (int i = 0; suffix[i]; ++i) {
        size_t k = strlen(suffix[i]);
        if (n >= k && (n == k || host[n - k - 1] == '.') && !strcmp(host + n - k, suffix[i]))
            return 1;
    }
    return 0;
#endif
}
static int request(Client *c) {
    char *s = (char *)c->buf;
    s[c->n] = 0;
    char *end = strstr(s, "\r\n\r\n");
    if (!end)
        return c->n >= CHUNK ? -1 : 0;
    if (strncmp(s, "CONNECT ", 8))
        return -1;
    char *host = s + 8, *colon = strchr(host, ':');
    if (!colon ||
        (strncmp(colon, ":443 HTTP/1.1\r\n", 15) && strncmp(colon, ":443 HTTP/1.0\r\n", 15)))
        return -1;
    *colon = 0;
    // Browsers preconnect sockets. Assign IDs when requests arrive so opens
    // are monotone even if a later accepted client sends CONNECT first.
    if (!allowed(host) || serial == UINT32_MAX)
        return -1;
    c->id = ++serial;
    if (emit('O', c->id, host, strlen(host)))
        return -1;
    c->state = STREAMING;
    size_t extra = c->n - (end + 4 - s);
    if (extra && emit('D', c->id, end + 4, extra))
        return -1;
    static const char ok[] = "HTTP/1.1 200 Connection established\r\n\r\n";
    memcpy(c->buf, ok, sizeof ok - 1);
    c->n = sizeof ok - 1;
    // Flush the CONNECT response before charging received bytes to the window.
    c->reply = c->n;
    return 0;
}
static void drop(Client *c, int notify) {
    if (notify && c->state)
        emit('X', c->id, NULL, 0);
    if (c->state == CONNECTING) {
        static const char no[] =
            "HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n";
        (void)write(c->fd, no, sizeof no - 1);
    }
    close(c->fd);
    c->fd = -1;
}
static int receive_usb(void) {
    static unsigned char buf[HDR + CHUNK];
    static size_t have;
    size_t want = have < HDR ? HDR : HDR + ((size_t)buf[5] << 8) + buf[6];
    if (want > sizeof buf)
        return -1;
    ssize_t n = read(0, buf + have, want - have);
    if (n < 0 && (errno == EINTR || errno == EAGAIN))
        return 0;
    if (n <= 0)
        return -1;
    have += n;
    if (have < HDR)
        return 0;
    unsigned len = buf[5] * 256u + buf[6];
    if (len > CHUNK)
        return -1;
    if (have < HDR + len)
        return 0;
    have = 0;
    uint32_t tag;
    memcpy(&tag, buf + 1, 4);
    tag = ntohl(tag);
    if (!((buf[0] == 'D' && len) || (buf[0] == 'X' && !len)))
        return -1;
    for (int i = 0; i < N; ++i) {
        Client *c = clients + i;
        if (c->fd < 0 || c->id != tag)
            continue;
        if (c->state == CONNECTING || c->state == DRAINING || len > sizeof(c->buf) - c->n)
            return -1;
        if (buf[0] == 'X') {
            if (c->n)
                c->state = DRAINING;
            else
                drop(c, 0);
        } else {
            memcpy(c->buf + c->n, buf + HDR, len);
            c->n += len;
        }
        break;
    }
    return 0;
}
static int nonblock(int fd) { return fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK); }
static time_t now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec;
}
#ifndef OFFLINE
int main(void) {
    struct rlimit core = {0, 0};
    if (setrlimit(RLIMIT_CORE, &core))
        return 2;
#ifdef __linux__
    if (geteuid() == 0 && (setgroups(0, NULL) || setgid(29989) || setuid(29989)))
        return 2;
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0))
        return 2;
#endif
    signal(SIGPIPE, SIG_IGN);
    int server = socket(AF_INET, SOCK_STREAM, 0), one = 1;
    struct sockaddr_in local = {
        .sin_family = AF_INET, .sin_port = htons(3129), .sin_addr = {htonl(INADDR_LOOPBACK)}};
    if (server < 0 || setsockopt(server, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one) ||
        bind(server, (void *)&local, sizeof local) || listen(server, N) || nonblock(server) ||
        nonblock(0) || nonblock(1))
        return 2;
    for (int i = 0; i < N; ++i)
        clients[i].fd = -1;
#ifdef SERVICE_X
    emit('R', 1, NULL, 0);
#else
    emit('R', 0, NULL, 0);
#endif
    for (;;) {
        struct pollfd p[N + 3] = {
            {0, POLLIN, 0}, {1, queued ? POLLOUT : 0, 0}, {server, POLLIN, 0}};
        for (int i = 0; i < N; ++i) {
            Client *c = clients + i;
            p[i + 3].fd = c->fd;
            p[i + 3].events =
                busy() ? 0
                       : ((c->state == DRAINING ? 0 : POLLIN) | (c->state && c->n ? POLLOUT : 0));
        }
        if (poll(p, N + 3, 1000) < 0) {
            if (errno == EINTR)
                continue;
            return 2;
        }
        if ((p[0].revents & (POLLERR | POLLHUP | POLLNVAL)) ||
            (p[1].revents & (POLLERR | POLLHUP | POLLNVAL)))
            return 0;
        if (p[0].revents && receive_usb())
            return 0;
        if (p[1].revents && queued) {
            ssize_t w = write(1, usb, queued);
            if (w > 0) {
                queued -= w;
                memmove(usb, usb + w, queued);
            } else if (!w || (errno != EAGAIN && errno != EINTR))
                return 0;
        }
        time_t t = now();
        for (int i = 0; i < N && !busy(); ++i) {
            Client *c = clients + i;
            int ev = p[i + 3].revents;
            if (c->fd < 0)
                continue;
            if (ev & (POLLHUP | POLLERR | POLLNVAL) || t - c->last > (c->state ? 120 : 10)) {
                drop(c, 1);
                continue;
            }
            if ((ev & POLLOUT) && c->state && c->n) {
                ssize_t w = write(c->fd, c->buf, c->n);
                if (w > 0) {
                    c->last = t;
                    size_t local = c->reply < (size_t)w ? c->reply : (size_t)w;
                    c->reply -= local;
                    if (c->state == STREAMING && (size_t)w > local) {
                        uint32_t count = htonl(w - local);
                        emit('W', c->id, &count, 4);
                    }
                    c->n -= w;
                    memmove(c->buf, c->buf + w, c->n);
                    if (!c->n && c->state == DRAINING) {
                        drop(c, 0);
                        continue;
                    }
                } else if (!w || (errno != EAGAIN && errno != EINTR)) {
                    drop(c, 1);
                    continue;
                }
            }
            if ((ev & POLLIN) && c->state != DRAINING) {
                unsigned char buf[CHUNK];
                ssize_t r =
                    read(c->fd, c->state ? buf : c->buf + c->n, c->state ? CHUNK : CHUNK - c->n);
                if (r > 0) {
                    c->last = t;
                    if (c->state)
                        emit('D', c->id, buf, r);
                    else {
                        c->n += r;
                        if (request(c) < 0)
                            drop(c, 1);
                    }
                } else if (!r || (errno != EAGAIN && errno != EINTR))
                    drop(c, 1);
            }
        }
        if (p[2].revents & POLLIN) {
            int fd = accept(server, NULL, NULL);
            if (fd >= 0) {
                int i = 0;
                while (i < N && clients[i].fd >= 0)
                    ++i;
                if (i == N || nonblock(fd))
                    close(fd);
                else {
                    clients[i] = (Client){.fd = fd, .last = t};
                }
            }
        }
    }
}
#endif
