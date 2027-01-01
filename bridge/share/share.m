// One direction only. The listener sends projected agent metrics at 2s
// intervals. The receiving Mac can never submit events or select a provider.
#import "rows.h"
#import "network.h"
#include <openssl/ssl.h>
#include <openssl/err.h>
#include <sys/resource.h>
#include <poll.h>
#include <signal.h>
#include <time.h>

#define IDENTITY "dash-metrics-v1"
#define CIPHER "ECDHE-PSK-CHACHA20-POLY1305"
static unsigned char secret[32];
static volatile sig_atomic_t stopped;

static void stop(int signalNumber) {
    (void)signalNumber;
    stopped = 1;
}
static int64_t milliseconds(void) { return clock_gettime_nsec_np(CLOCK_MONOTONIC) / 1000000; }
static void state(const char *message) {
    puts(message);
    fflush(stdout);
}

static BOOL settings(BOOL serve, NSString **host, int *port) {
    NSDictionary *env = NSProcessInfo.processInfo.environment;
    NSString *home = env[@"DASH_HOME"];
    if (!home.absolutePath || ![env[@"HOME"] isAbsolutePath])
        return NO;
    directory = open(home.fileSystemRepresentation, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    struct stat st;
    if (directory < 0 || fstat(directory, &st) || st.st_uid != getuid() || (st.st_mode & 022))
        return NO;
    int fd =
        openat(directory, serve ? "share.json" : "peer.json", O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0)
        return NO;
    unsigned char raw[4096];
    BOOL valid = !fstat(fd, &st) && st.st_uid == getuid() && S_ISREG(st.st_mode) && st.st_nlink == 1 &&
                 !(st.st_mode & 077) && st.st_size > 0 && st.st_size <= (off_t)sizeof raw &&
                 read(fd, raw, sizeof raw) == st.st_size;
    close(fd);
    if (!valid)
        return NO;
    NSData *bytes = [NSData dataWithBytesNoCopy:raw length:st.st_size freeWhenDone:NO];
    NSDictionary *config = [NSJSONSerialization JSONObjectWithData:bytes options:0 error:nil];
    OPENSSL_cleanse(raw, sizeof raw);
    if (![config isKindOfClass:NSDictionary.class] || !match(config[@"key"], @"\\A[0-9a-f]{64}\\z") ||
        !match(config[@"host"], @"\\A[A-Za-z0-9.-]{1,80}\\z") ||
        ![config[@"port"] isKindOfClass:NSNumber.class])
        return NO;
    *host = config[@"host"];
    *port = [config[@"port"] intValue];
    if (*port < 1024 || *port > 65535 || *port != [config[@"port"] doubleValue])
        return NO;
    only = config[@"only"];
    if (only && !validID(only))
        return NO;
    size_t length = 0;
    return OPENSSL_hexstr2buf_ex(secret, sizeof secret, &length, [config[@"key"] UTF8String], 0) &&
           length == sizeof secret;
}

static unsigned serverKey(SSL *ssl, const char *identity, unsigned char *out, unsigned limit) {
    (void)ssl;
    if (!identity || strcmp(identity, IDENTITY) || limit < sizeof secret)
        return 0;
    memcpy(out, secret, sizeof secret);
    return sizeof secret;
}
static unsigned clientKey(SSL *ssl, const char *hint, char *identity, unsigned length, unsigned char *out,
                          unsigned limit) {
    (void)hint;
    if (length < sizeof(IDENTITY))
        return 0;
    memcpy(identity, IDENTITY, sizeof(IDENTITY));
    return serverKey(ssl, identity, out, limit);
}

// A control pipe owned by the menu app is our lifetime. Poll it even during
// handshakes, failed connections and backoff, so quit promptly revokes sharing.
static int waitFor(int fd, short events, int64_t deadline) {
    while (!stopped) {
        int64_t ms = deadline - milliseconds();
        if (ms <= 0)
            return 0;
        struct pollfd fds[] = {{STDIN_FILENO, POLLIN, 0}, {fd, events, 0}};
        int n = poll(fds, 2, (int)MIN(ms, 1000));
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0 || fds[0].revents) {
            stopped = 1;
            break;
        }
        if (fds[1].revents)
            return fds[1].revents & events ? 1 : -1;
    }
    return -1;
}

static BOOL again(SSL *ssl, int result, int64_t deadline) {
    int error = SSL_get_error(ssl, result);
    if (error != SSL_ERROR_WANT_READ && error != SSL_ERROR_WANT_WRITE)
        return NO;
    return waitFor(SSL_get_fd(ssl), error == SSL_ERROR_WANT_READ ? POLLIN : POLLOUT, deadline) > 0;
}
static BOOL transfer(SSL *ssl, BOOL send, void *buffer, int size) {
    int64_t deadline = milliseconds() + 6500;
    uint8_t *p = buffer;
    while (size > 0 && !stopped) {
        ERR_clear_error();
        int n = send ? SSL_write(ssl, p, size) : SSL_read(ssl, p, size);
        if (n > 0) {
            p += n;
            size -= n;
        } else if (!again(ssl, n, deadline))
            return NO;
    }
    return !size;
}
static BOOL update(SSL *ssl, BOOL serve) {
    if (serve) {
        NSData *bytes = readAgents();
        uint32_t size = htonl((uint32_t)bytes.length);
        if (!size || waitFor(STDIN_FILENO, POLLIN, milliseconds() + 1))
            return NO;
        return transfer(ssl, YES, &size, 4) && transfer(ssl, YES, (void *)bytes.bytes, (int)bytes.length);
    }
    uint32_t length = 0;
    if (!transfer(ssl, NO, &length, 4))
        return NO;
    length = ntohl(length);
    if (length > ROW_LIMIT || !length)
        return NO;
    NSMutableData *data = [NSMutableData dataWithLength:length];
    return transfer(ssl, NO, data.mutableBytes, (int)length) && publish(project(data, YES));
}
static void stream(SSL_CTX *context, int fd, BOOL serve) {
    SSL *ssl = SSL_new(context);
    if (!ssl)
        return;
    BOOL connected = NO;
    if (fcntl(fd, F_SETFL, O_NONBLOCK) == 0 && SSL_set_fd(ssl, fd)) {
        int64_t deadline = milliseconds() + 5000;
        int rc;
        do {
            ERR_clear_error();
            rc = serve ? SSL_accept(ssl) : SSL_connect(ssl);
        } while (rc != 1 && again(ssl, rc, deadline));
        if (rc == 1 && SSL_version(ssl) == TLS1_2_VERSION && !strcmp(SSL_get_cipher_name(ssl), CIPHER)) {
            while (!stopped)
                @autoreleasepool {
                    int64_t next = milliseconds() + 2000;
                    if (!update(ssl, serve))
                        break;
                    if (!connected) {
                        state("CONNECTED");
                        connected = YES;
                    }
                    // Any incoming application bytes at the sender abort the stream.
                    if (serve && (SSL_pending(ssl) || waitFor(fd, POLLIN, next) != 0))
                        break;
                }
            SSL_shutdown(ssl);
        }
    }
    SSL_free(ssl);
    if (!serve)
        unlinkat(directory, snapshot, 0);
    if (connected)
        state("DISCONNECTED");
}

static int listener(SSL_CTX *context, Endpoint target) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        return 1;
    int yes = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof yes);
    if (bind(fd, (struct sockaddr *)&target.address, sizeof target.address) || listen(fd, 4) ||
        fcntl(fd, F_SETFL, O_NONBLOCK)) {
        close(fd);
        return 1;
    }
    state("READY");
    while (!stopped) {
        int status = waitFor(fd, POLLIN, milliseconds() + 60000);
        if (status < 0)
            break;
        if (!status)
            continue;
        struct sockaddr_in peer;
        socklen_t length = sizeof peer;
        int client = accept(fd, (struct sockaddr *)&peer, &length);
        if (client < 0)
            continue;
        uint32_t address = peer.sin_addr.s_addr;
        if (allowed(address) && (address & target.mask) == target.network)
            stream(context, client, YES);
        close(client);
    }
    close(fd);
    return 0;
}
static void receive(SSL_CTX *context, NSString *host, int port) {
    unlinkat(directory, snapshot, 0);
    while (!stopped)
        @autoreleasepool {
            Endpoint target;
            if (endpoint(host, port, NO, &target)) {
                int fd = socket(AF_INET, SOCK_STREAM, 0);
                if (fd < 0)
                    return;
                int error = 0;
                socklen_t length = sizeof error;
                if (!fcntl(fd, F_SETFL, O_NONBLOCK) &&
                    (!connect(fd, (struct sockaddr *)&target.address, sizeof target.address) ||
                     (errno == EINPROGRESS && waitFor(fd, POLLOUT, milliseconds() + 4500) > 0)) &&
                    !getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &length) && !error)
                    stream(context, fd, NO);
                close(fd);
            }
            waitFor(-1, 0, milliseconds() + 2400);
        }
    unlinkat(directory, snapshot, 0);
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 2 || (strcmp(argv[1], "serve") && strcmp(argv[1], "receive")))
            return 2;
        BOOL serve = !strcmp(argv[1], "serve");
        signal(SIGINT, stop);
        signal(SIGTERM, stop);
        signal(SIGPIPE, SIG_IGN);
        struct rlimit limit = {0, 0};
        setrlimit(RLIMIT_CORE, &limit);
        umask(077);
        if (!OPENSSL_init_ssl(OPENSSL_INIT_NO_LOAD_CONFIG, NULL))
            return 1;
        NSString *host = nil;
        int port = 0;
        if (!settings(serve, &host, &port))
            return 2;
        SSL_CTX *ctx = SSL_CTX_new(serve ? TLS_server_method() : TLS_client_method());
        if (!ctx || !SSL_CTX_set_min_proto_version(ctx, TLS1_2_VERSION) ||
            !SSL_CTX_set_max_proto_version(ctx, TLS1_2_VERSION) || !SSL_CTX_set_cipher_list(ctx, CIPHER))
            return 3;
        SSL_CTX_set_session_cache_mode(ctx, SSL_SESS_CACHE_OFF);
        SSL_CTX_set_options(ctx, SSL_OP_NO_TICKET | SSL_OP_NO_RENEGOTIATION);
        int result = 0;
        if (serve) {
            SSL_CTX_set_psk_server_callback(ctx, serverKey);
            Endpoint target;
            result = endpoint(host, port, YES, &target) ? listener(ctx, target) : 4;
        } else {
            SSL_CTX_set_psk_client_callback(ctx, clientKey);
            receive(ctx, host, port);
        }
        SSL_CTX_free(ctx);
        OPENSSL_cleanse(secret, sizeof secret);
        close(directory);
        return result;
    }
}
