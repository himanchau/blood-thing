// One authenticated RFCOMM stream for the Mac. The signed sibling helper
// only sees TLS records. The device's radio worker sends HELLO to the shell
// after authentication. The session process handles READY and heartbeats.
#import <Foundation/Foundation.h>
#include <errno.h>
#include <fcntl.h>
#include <mach-o/dyld.h>
#include <openssl/err.h>
#include <openssl/ssl.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define CIPHER "PSK-AES256-GCM-SHA384"
#define IDENTITY "blood-thing-v1"

static unsigned char secret[32];
static volatile sig_atomic_t stopping;
static void finish(int signo) {
    (void)signo;
    stopping = 1;
}

static BOOL exact(id value, NSString *pattern) {
    if (![value isKindOfClass:NSString.class]) return NO;
    return [(NSString *)value rangeOfString:pattern options:NSRegularExpressionSearch].location != NSNotFound;
}

static BOOL load_pairing(char address[18]) {
    @autoreleasepool {
        NSDictionary *env = NSProcessInfo.processInfo.environment;
        NSString *home = env[@"DASH_HOME"], *serial = env[@"DASH_SERIAL"];
        if (!home.absolutePath || !exact(serial, @"\\A[A-Za-z0-9][A-Za-z0-9._-]{0,95}\\z")) return NO;
        int dir = open(home.fileSystemRepresentation, O_DIRECTORY | O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
        if (dir < 0) return NO;
        struct stat st;
        int fd = -1;
        if (!fstat(dir, &st) && st.st_uid == getuid() && !(st.st_mode & 022))
            fd = openat(dir, "radio.json", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
        close(dir);
        if (fd < 0) return NO;

        unsigned char raw[4096];
        BOOL valid = !fstat(fd, &st) && S_ISREG(st.st_mode) && !(st.st_mode & 077) &&
            st.st_uid == getuid() && st.st_nlink == 1 && st.st_size > 0 &&
            st.st_size <= (off_t)sizeof(raw) && read(fd, raw, sizeof(raw)) == st.st_size;
        close(fd);
        NSData *bytes = valid ? [NSData dataWithBytesNoCopy:raw length:(NSUInteger)st.st_size freeWhenDone:NO] : nil;
        NSDictionary *config = bytes ? [NSJSONSerialization JSONObjectWithData:bytes options:0 error:nil] : nil;
        OPENSSL_cleanse(raw, sizeof(raw));
        if (![config isKindOfClass:NSDictionary.class] ||
            !exact(config[@"address"], @"\\A[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}\\z") ||
            !exact(config[@"unit"], @"\\A[0-9a-f]{64}\\z") ||
            !exact(config[@"key"], @"\\A[0-9a-f]{64}\\z")) return NO;
        NSString *addr = [config[@"address"] uppercaseString];
        if ([addr isEqualToString:@"00:00:00:00:00:00"] || [addr isEqualToString:@"FF:FF:FF:FF:FF:FF"]) return NO;
        unsigned char digest[32], expected[32];
        size_t count;
        unsigned int length;
        const char *unit = serial.UTF8String;
        if (!EVP_Digest(unit, strlen(unit), digest, &length, EVP_sha256(), NULL) || length != sizeof(digest) ||
            !OPENSSL_hexstr2buf_ex(expected, sizeof(expected), &count, [config[@"unit"] UTF8String], 0) ||
            count != sizeof(expected) || CRYPTO_memcmp(digest, expected, sizeof(digest))) return NO;
        memcpy(address, addr.UTF8String, 18);
        return OPENSSL_hexstr2buf_ex(secret, sizeof(secret), &count, [config[@"key"] UTF8String], 0)
            && count == sizeof(secret);
    }
}

// Child stdin and stdout share a connected local socket so OpenSSL can
// handle retries and partial TLS records on a single nonblocking descriptor.
static pid_t spawn_helper(int fd, const char *address) {
    char path[PATH_MAX], resolved[PATH_MAX], env_address[64];
    uint32_t size = sizeof(path);
    if (_NSGetExecutablePath(path, &size) || !realpath(path, resolved)) return -1;
    char *name = strrchr(resolved, '/');
    if (!name || (size_t)(name - resolved) + sizeof("/dash-rfcomm") > sizeof(resolved)) return -1;
    strcpy(name + 1, "dash-rfcomm");
    snprintf(env_address, sizeof(env_address), "BLOOD_THING_RADIO_ADDRESS=%s", address);
    char *envp[] = {env_address, "PATH=/usr/bin:/bin", NULL};
    char *argv[] = {resolved, NULL};
    posix_spawn_file_actions_t io;
    posix_spawnattr_t attr;
    if (posix_spawn_file_actions_init(&io)) return -1;
    pid_t child = -1;
    if (!posix_spawnattr_init(&attr)) {
        if (!posix_spawnattr_setflags(&attr, POSIX_SPAWN_CLOEXEC_DEFAULT) &&
            !posix_spawn_file_actions_adddup2(&io, fd, STDIN_FILENO) &&
            !posix_spawn_file_actions_adddup2(&io, fd, STDOUT_FILENO) &&
            !posix_spawn_file_actions_addopen(&io, STDERR_FILENO, "/dev/null", O_WRONLY, 0)) {
            if (posix_spawn(&child, resolved, &io, &attr, argv, envp)) child = -1;
        }
        posix_spawnattr_destroy(&attr);
    }
    posix_spawn_file_actions_destroy(&io);
    return child;
}

static unsigned provide_psk(SSL *ssl, const char *hint, char *name, unsigned max_name,
                            unsigned char *key, unsigned max_key) {
    (void)ssl;
    (void)hint;
    if (max_name < sizeof(IDENTITY) || max_key < sizeof(secret)) return 0;
    memcpy(name, IDENTITY, sizeof(IDENTITY));
    memcpy(key, secret, sizeof(secret));
    return sizeof(secret);
}

static int64_t now_ms(void) {
    return (int64_t)(clock_gettime_nsec_np(CLOCK_MONOTONIC) / 1000000);
}

static BOOL wait_for(int fd, short events, int64_t deadline) {
    struct pollfd p = {fd, events, 0};
    int64_t left = deadline - now_ms();
    return !stopping && left > 0 && poll(&p, 1, (int)left) > 0 && (p.revents & events);
}

static BOOL retry(SSL *ssl, int fd, int rc, int64_t deadline) {
    int error = SSL_get_error(ssl, rc);
    if (error != SSL_ERROR_WANT_READ && error != SSL_ERROR_WANT_WRITE) return NO;
    return wait_for(fd, error == SSL_ERROR_WANT_READ ? POLLIN : POLLOUT, deadline);
}

static BOOL nonblocking(int fd) {
    int flags = fcntl(fd, F_GETFL);
    return flags >= 0 && !fcntl(fd, F_SETFL, flags | O_NONBLOCK);
}

static BOOL send_bytes(SSL *ssl, int fd, unsigned char *bytes, int length) {
    int64_t deadline = now_ms() + 4000;
    while (!stopping && length > 0) {
        ERR_clear_error();
        int n = ssl ? SSL_write(ssl, bytes, length) : (int)write(fd, bytes, (size_t)length);
        if (n > 0) {
            bytes += n;
            length -= n;
        } else if (ssl) {
            if (!retry(ssl, fd, n, deadline)) return NO;
        } else if (n == 0 || errno != EAGAIN || !wait_for(fd, POLLOUT, deadline)) return NO;
    }
    return !length;
}

static int exchange(SSL *ssl, int fd) {
    int64_t deadline = now_ms() + 12000;
    int rc;
    do {
        ERR_clear_error();
        rc = SSL_connect(ssl);
    } while (rc != 1 && retry(ssl, fd, rc, deadline));
    OPENSSL_cleanse(secret, sizeof(secret));
    if (rc != 1 || SSL_version(ssl) != TLS1_2_VERSION || strcmp(SSL_get_cipher_name(ssl), CIPHER)) return 1;
    unsigned char block[16384];
    struct pollfd fds[] = {{fd, POLLIN, 0}, {STDIN_FILENO, POLLIN, 0}};
    while (!stopping) {
        int pending = SSL_pending(ssl);
        int count = poll(fds, 2, pending ? 0 : 16000);
        if (count < 0 || (!count && !pending)) return 1;
        if (pending || fds[0].revents) {
            ERR_clear_error();
            int n = SSL_read(ssl, block, sizeof(block));
            if (n > 0) {
                if (!send_bytes(NULL, STDOUT_FILENO, block, n)) return 1;
            } else {
                int error = SSL_get_error(ssl, n);
                if (error == SSL_ERROR_ZERO_RETURN) return 0;
                if (error != SSL_ERROR_WANT_READ || (fds[0].revents & POLLHUP)) return 1;
            }
        }
        if (fds[1].revents) {
            int n = (int)read(STDIN_FILENO, block, sizeof(block));
            if (!n) {
                SSL_shutdown(ssl);
                return 0;
            }
            if (n < 0 || !send_bytes(ssl, fd, block, n)) return 1;
        }
    }
    return 0;
}

static int bridge(SSL_CTX *ctx, const char *address) {
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, pair)) return 1;
    int result = 1;
    pid_t child = spawn_helper(pair[1], address);
    close(pair[1]);
    if (child > 0) {
        SSL *ssl = SSL_new(ctx);
        if (ssl && nonblocking(pair[0]) && nonblocking(STDOUT_FILENO) && SSL_set_fd(ssl, pair[0]))
            result = exchange(ssl, pair[0]);
        SSL_free(ssl);
    }
    close(pair[0]);
    if (child > 0) {
        kill(child, SIGTERM);
        while (waitpid(child, NULL, 0) < 0 && errno == EINTR) {}
    }
    return result;
}

int main(void) {
    struct rlimit no_core = {0, 0};
    setrlimit(RLIMIT_CORE, &no_core);
    signal(SIGPIPE, SIG_IGN);
    signal(SIGTERM, finish);
    signal(SIGINT, finish);
    if (!OPENSSL_init_ssl(OPENSSL_INIT_NO_LOAD_CONFIG, NULL)) return 1;
    char address[18];
    int result = 2;
    if (load_pairing(address)) {
        SSL_CTX *ctx = SSL_CTX_new(TLS_client_method());
        if (ctx && SSL_CTX_set_min_proto_version(ctx, TLS1_2_VERSION) &&
            SSL_CTX_set_max_proto_version(ctx, TLS1_2_VERSION) &&
            SSL_CTX_set_cipher_list(ctx, CIPHER) == 1) {
            SSL_CTX_set_session_cache_mode(ctx, SSL_SESS_CACHE_OFF);
            SSL_CTX_set_options(ctx, SSL_OP_NO_TICKET | SSL_OP_NO_RENEGOTIATION);
            SSL_CTX_set_psk_client_callback(ctx, provide_psk);
            result = bridge(ctx, address);
        }
        SSL_CTX_free(ctx);
    }
    OPENSSL_cleanse(secret, sizeof(secret));
    return result;
}
