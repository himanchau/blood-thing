// Single-channel Dash transport using ADB's original 4 KiB message format.
// Protocol: android.googlesource.com/platform/packages/modules/adb/+/main/docs/dev/protocol.md
// There is no command interpreter or generic service entry point here.
#include "channel.h"
#include <ctype.h>
#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#define ATTACH_CMD "cd /var/blood-thing/current && test -S /tmp/blood-thing.sock && stty raw -echo && " \
                   "export LD_LIBRARY_PATH=. && exec ./blood-thing --attach"
static const char verify[] = {
#include "probe.h"
    0
};
static const char *const commands[] = {
    [VERIFY] = verify, [ATTACH] = ATTACH_CMD, [FORCE_USB] = ATTACH_CMD " --force-usb",
    [VIEW] = "stty raw -echo && cd /var/blood-thing/current && LD_LIBRARY_PATH=. exec ./blood-thing --view"
};

Operation operation(const char *command) {
    for (int i = VERIFY; i <= VIEW; ++i)
        if (!strcmp(command, commands[i])) return (Operation)i;
    return DENY;
}

bool valid_serial(const char *serial) {
    if (!serial || !isalnum((unsigned char)*serial) || strlen(serial) > 96) return false;
    for (const unsigned char *s = (const unsigned char *)serial; *s; ++s)
        if (!isalnum(*s) && !strchr("._-", *s)) return false;
    return true;
}

enum { MAX_DATA = 4096, VERSION = 0x01000000, LOCAL = 1 };
_Static_assert(sizeof(verify) > 200 && sizeof(verify) + 6 <= MAX_DATA, "unexpected verification size");
typedef struct {
    char command[4];
    uint32_t a, b, size, sum;
    unsigned char inverse[4];
} Header;
_Static_assert(sizeof(Header) == 24 && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__, "ADB wire format");
typedef struct { Header h; unsigned char data[MAX_DATA + 1]; } Message;

static uint32_t checksum(const void *data, uint32_t size) {
    const unsigned char *p = data;
    uint32_t sum = 0;
    for (uint32_t i = 0; i < size; i++) sum += p[i];
    return sum;
}

static bool send_message(Bulk bulk, const char *cmd, uint32_t a, uint32_t b,
                         const void *data, uint32_t size) {
    Header h = {.a = a, .b = b, .size = size, .sum = checksum(data, size)};
    memcpy(h.command, cmd, 4);
    for (int i = 0; i < 4; ++i) h.inverse[i] = (unsigned char)~cmd[i];
    return bulk.write(bulk.context, &h, sizeof(h)) && (!size || bulk.write(bulk.context, data, size));
}

static bool receive(Bulk bulk, Message *msg) {
    Header *h = &msg->h;
    if (!bulk.read(bulk.context, h, sizeof(*h)) || h->size > MAX_DATA) return false;
    for (int i = 0; i < 4; ++i)
        if (h->inverse[i] != (unsigned char)~h->command[i]) return false;
    if (h->size && !bulk.read(bulk.context, msg->data, h->size)) return false;
    msg->data[h->size] = 0;
    return h->sum == checksum(msg->data, h->size);
}

static bool start(Bulk bulk, Operation mode, uint32_t *remote) {
    static const char host[] = "host::";
    Message msg;
    // AUTH, STLS, bootloader and unexpected banners all end the session.
    if (!send_message(bulk, "CNXN", VERSION, MAX_DATA, host, sizeof(host)) ||
        !receive(bulk, &msg) || memcmp(msg.h.command, "CNXN", 4) ||
        (msg.h.a != VERSION && msg.h.a != VERSION + 1) || msg.h.b < MAX_DATA ||
        msg.h.size < 8 || memcmp(msg.data, "device::", 8)) return false;
    char *fields = (char *)msg.data + 8, *field;
    bool car = false;
    while ((field = strsep(&fields, ";"))) {
        if (!strcmp(field, "ro.product.model=Car Thing") ||
            !strcmp(field, "ro.product.model=Car_Thing") ||
            !strcmp(field, "ro.product.device=superbird") ||
            !strcmp(field, "ro.product.name=spotify-car-thing")) car = true;
    }
    if (!car) return false;
    // Send only bytes compiled into this executable. The CLI string, including
    // the verification script, is used solely for matching an operation.
    char service[MAX_DATA] = "shell:";
    size_t len = strlen(commands[mode]) + 1;
    if (len + 6 > sizeof(service)) return false;
    memcpy(service + 6, commands[mode], len);
    if (!send_message(bulk, "OPEN", LOCAL, 0, service, (uint32_t)len + 6) ||
        !receive(bulk, &msg) || memcmp(msg.h.command, "OKAY", 4) ||
        msg.h.b != LOCAL || !msg.h.a || msg.h.size) return false;
    *remote = msg.h.a;
    return true;
}

static bool write_all(int fd, const void *data, size_t size) {
    const char *p = data;
    while (size) {
        ssize_t n = write(fd, p, size);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return false;
        p += n;
        size -= (size_t)n;
    }
    return true;
}

// Blocking reads run on a single worker. All writes including ACKs are
// serialized by the main loop, so no two packets can interleave.
typedef struct {
    Bulk bulk;
    int pipe;
    atomic_bool stop;
} Reader;

static void *read_worker(void *arg) {
    Reader *r = arg;
    Message msg;
    while (!atomic_load(&r->stop) && receive(r->bulk, &msg)) {
        if (!write_all(r->pipe, &msg, sizeof(Header) + msg.h.size)) break;
        if (!memcmp(msg.h.command, "CLSE", 4)) break;
    }
    shutdown(r->pipe, SHUT_WR);
    return NULL;
}

static int relay(Bulk bulk, Operation mode, uint32_t remote, int rx, int input, int output) {
    bool waiting = false;
    unsigned char data[MAX_DATA];
    for (;;) {
        bool writable = !waiting && (mode == ATTACH || mode == FORCE_USB);
        struct pollfd fds[2] = {{rx, POLLIN, 0}, {writable ? input : -1, POLLIN, 0}};
        int ready = poll(fds, 2, 16000);
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0) return 1;
        if (fds[0].revents) {
            Header h;
            if (recv(rx, &h, sizeof(h), MSG_WAITALL) != sizeof(h) || h.size > MAX_DATA ||
                h.a != remote || h.b != LOCAL) return 1;
            if (!memcmp(h.command, "CLSE", 4)) return h.size ? 1 : 0;
            if (!memcmp(h.command, "OKAY", 4) && waiting && !h.size) {
                waiting = false;
            } else if (!memcmp(h.command, "WRTE", 4)) {
                if (h.size && recv(rx, data, h.size, MSG_WAITALL) != (ssize_t)h.size) return 1;
                // Legacy shell PTYs can add CR to verification lines. Leave
                // the live protocol and binary viewer entirely untouched.
                if (mode == VERIFY) {
                    uint32_t n = 0;
                    for (uint32_t i = 0; i < h.size; ++i)
                        if (data[i] != '\r') data[n++] = data[i];
                    h.size = n;
                }
                if (!write_all(output, data, h.size) ||
                    !send_message(bulk, "OKAY", LOCAL, remote, NULL, 0)) return 1;
            } else return 1;
        }
        if (fds[1].revents) {
            ssize_t n = read(input, data, sizeof(data));
            if (!n) return 0;
            if (n < 0 || !send_message(bulk, "WRTE", LOCAL, remote, data, (uint32_t)n)) return 1;
            waiting = true;
        }
    }
}

int tunnel(Bulk bulk, Operation mode, int input, int output) {
    uint32_t remote;
    int pair[2];
    if (mode < VERIFY || mode > VIEW || !start(bulk, mode, &remote) ||
        socketpair(AF_UNIX, SOCK_STREAM, 0, pair)) return 1;
    Reader reader = {.bulk = bulk, .pipe = pair[1], .stop = false};
    pthread_t thread;
    int rc = 1;
    if (pthread_create(&thread, NULL, read_worker, &reader) == 0) {
        rc = relay(bulk, mode, remote, pair[0], input, output);
        atomic_store(&reader.stop, true);
        shutdown(pair[0], SHUT_RDWR);
        send_message(bulk, "CLSE", LOCAL, remote, NULL, 0);
        bulk.cancel(bulk.context);
        pthread_join(thread, NULL);
    }
    close(pair[0]);
    close(pair[1]);
    return rc;
}
