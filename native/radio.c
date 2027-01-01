// One authenticated RFCOMM client at a time. No pairing, discovery, SDP,
// persistent settings, ADB forwarding or shell command execution.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#define KEY_PATH "/var/blood-thing/bridge.key"
#define SHELL_PATH "/tmp/blood-thing.sock"
#define PSK_NAME "blood-thing-v1"
#define CIPHER "PSK-AES256-GCM-SHA384"
enum { KEY_BYTES = 32, CHANNEL = 23, HANDSHAKE_MS = 5000, WRITE_MS = 4000 };
#ifdef RADIO_FIXTURE
enum { IDLE_MS = 800 };
#else
enum { IDLE_MS = 15000 };
#endif

// Thing Labs supplies the OpenSSL 1.1 runtime without development headers.
typedef struct ssl_ctx_st SSL_CTX;
typedef struct ssl_st SSL;
typedef struct ssl_method_st SSL_METHOD;
typedef unsigned (*psk_cb)(SSL *, const char *, unsigned char *, unsigned);
#define TLS_API(X)                                                             \
  X(const SSL_METHOD *, TLS_server_method, (void))                             \
  X(SSL_CTX *, SSL_CTX_new, (const SSL_METHOD *))                              \
  X(void, SSL_CTX_free, (SSL_CTX *))                                           \
  X(long, SSL_CTX_ctrl, (SSL_CTX *, int, long, void *))                        \
  X(unsigned long, SSL_CTX_set_options, (SSL_CTX *, unsigned long))            \
  X(int, SSL_CTX_set_cipher_list, (SSL_CTX *, const char *))                   \
  X(void, SSL_CTX_set_psk_server_callback, (SSL_CTX *, psk_cb))                \
  X(SSL *, SSL_new, (SSL_CTX *))                                               \
  X(void, SSL_free, (SSL *))                                                   \
  X(int, SSL_set_fd, (SSL *, int))                                             \
  X(int, SSL_accept, (SSL *))                                                  \
  X(int, SSL_read, (SSL *, void *, int))                                       \
  X(int, SSL_write, (SSL *, const void *, int))                                \
  X(int, SSL_pending, (const SSL *))                                           \
  X(int, SSL_get_error, (const SSL *, int))                                    \
  X(int, SSL_shutdown, (SSL *))                                                \
  X(void, ERR_clear_error, (void))
#define DECL(ret, name, args) static ret(*name) args;
TLS_API(DECL)
enum {
  SET_SESS_CACHE_MODE = 44,
  SET_MIN_PROTO_VERSION = 123,
  SET_MAX_PROTO_VERSION = 124,
  TLS_1_2 = 0x0303,
  NO_TICKET = 1 << 14,
  NO_RENEGOTIATION = 1 << 30,
  WANT_READ = 2,
  WANT_WRITE = 3
};
static unsigned char key[KEY_BYTES];
static volatile sig_atomic_t stopped;

static int read_key(const char *path) {
  int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
  if (fd < 0)
    return 0;
  struct stat st;
  int ok = fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && !(st.st_mode & 077) &&
           st.st_uid == geteuid() && st.st_nlink == 1 &&
           st.st_size == KEY_BYTES && read(fd, key, KEY_BYTES) == KEY_BYTES;
  close(fd);
  return ok;
}

static unsigned provide_key(SSL *ssl, const char *identity, unsigned char *psk,
                            unsigned max) {
  (void)ssl;
  if (!identity || strcmp(identity, PSK_NAME) || max < KEY_BYTES)
    return 0;
  memcpy(psk, key, KEY_BYTES);
  return KEY_BYTES;
}

static SSL_CTX *context(void) {
#ifdef RADIO_FIXTURE
#ifdef __APPLE__
  void *lib = dlopen("/opt/homebrew/opt/openssl/lib/libssl.3.dylib", RTLD_NOW);
  if (!lib)
    lib = dlopen("/usr/local/opt/openssl/lib/libssl.3.dylib", RTLD_NOW);
#else
  void *lib = dlopen("libssl.so.3", RTLD_NOW);
  if (!lib)
    lib = dlopen("libssl.so.1.1", RTLD_NOW);
#endif
#else
  void *lib = dlopen("libssl.so.1.1", RTLD_NOW);
#endif
  if (!lib)
    return NULL;
#define LOAD(ret, name, args)                                                  \
  if (!(name = dlsym(lib, #name)))                                             \
    return NULL;
  TLS_API(LOAD)
  SSL_CTX *ctx = SSL_CTX_new(TLS_server_method());
  if (!ctx)
    return NULL;
  if (SSL_CTX_ctrl(ctx, SET_MIN_PROTO_VERSION, TLS_1_2, NULL) != 1 ||
      SSL_CTX_ctrl(ctx, SET_MAX_PROTO_VERSION, TLS_1_2, NULL) != 1 ||
      SSL_CTX_set_cipher_list(ctx, CIPHER) != 1) {
    SSL_CTX_free(ctx);
    return NULL;
  }
  SSL_CTX_ctrl(ctx, SET_SESS_CACHE_MODE, 0, NULL);
  SSL_CTX_set_options(ctx, NO_TICKET | NO_RENEGOTIATION);
  SSL_CTX_set_psk_server_callback(ctx, provide_key);
  return ctx;
}

static int64_t now_ms(void) {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static int wait_for(int fd, int event, int64_t deadline) {
  int64_t remaining = deadline - now_ms();
  struct pollfd p = {fd, (short)event, 0};
  return !stopped && remaining > 0 && poll(&p, 1, (int)remaining) > 0 &&
         (p.revents & event);
}

static int retry(SSL *ssl, int fd, int rc, int64_t deadline) {
  int e = SSL_get_error(ssl, rc);
  if (e != WANT_READ && e != WANT_WRITE)
    return 0;
  return wait_for(fd, e == WANT_READ ? POLLIN : POLLOUT, deadline);
}

static int send_all(SSL *ssl, int fd, const char *buf, int len) {
  int64_t end = now_ms() + WRITE_MS;
  while (len > 0 && !stopped) {
    if (ssl)
      ERR_clear_error();
    int n = ssl ? SSL_write(ssl, buf, len) : (int)write(fd, buf, len);
    if (n > 0) {
      buf += n;
      len -= n;
    } else if (ssl) {
      if (!retry(ssl, fd, n, end))
        return 0;
    } else if (n == 0 || errno != EAGAIN || !wait_for(fd, POLLOUT, end))
      return 0;
  }
  return len == 0;
}

static int nonblock(int fd) {
  int flags = fcntl(fd, F_GETFL);
  return flags >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0;
}

static int local_shell(const char *path) {
  struct sockaddr_un addr = {.sun_family = AF_UNIX};
  if (strlen(path) >= sizeof addr.sun_path)
    return -1;
  strcpy(addr.sun_path, path);
  int fd = socket(AF_UNIX, SOCK_STREAM, 0);
  if (fd < 0)
    return -1;
  if (!nonblock(fd) || connect(fd, (struct sockaddr *)&addr, sizeof addr))
    goto fail;
#ifdef __linux__
  struct ucred peer;
  socklen_t size = sizeof peer;
  if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &size) ||
      peer.uid != geteuid())
    goto fail;
#endif
  if (!send_all(NULL, fd, "HELLO\tBT\n", 9))
    goto fail;
  return fd;
fail:
  close(fd);
  return -1;
}

// Bounded backpressure on both streams. Only authenticated incoming data can
// extend the heartbeat deadline. BUSY/CLOSED are forwarded before local EOF.
static void relay(SSL *ssl, int radio, int local) {
  char incoming[8192], outgoing[8192];
  struct pollfd fds[] = {{radio, POLLIN, 0}, {local, POLLIN, 0}};
  int64_t deadline = now_ms() + IDLE_MS;
  while (!stopped) {
    int64_t left = deadline - now_ms();
    int pending = SSL_pending(ssl);
    if (left <= 0 || poll(fds, 2, pending ? 0 : (int)left) < 0)
      return;
    if (fds[1].revents) {
      int n = (int)read(local, outgoing, sizeof outgoing);
      if (!n) {
        SSL_shutdown(ssl);
        return;
      }
      if (n < 0 || !send_all(ssl, radio, outgoing, n))
        return;
    }
    if (pending || fds[0].revents) {
      ERR_clear_error();
      int n = SSL_read(ssl, incoming, sizeof incoming);
      if (n <= 0) {
        if (SSL_get_error(ssl, n) == WANT_READ && !(fds[0].revents & POLLHUP))
          continue;
        return;
      }
      if (!send_all(NULL, local, incoming, n))
        return;
      deadline = now_ms() + IDLE_MS;
    }
  }
}

static void session(SSL_CTX *ctx, int radio, const char *path) {
  if (!nonblock(radio))
    return;
  SSL *ssl = SSL_new(ctx);
  if (!ssl)
    return;
  if (SSL_set_fd(ssl, radio)) {
    int64_t end = now_ms() + HANDSHAKE_MS;
    int rc;
    do {
      ERR_clear_error();
      rc = SSL_accept(ssl);
    } while (rc != 1 && retry(ssl, radio, rc, end));
    if (rc == 1) {
      int local = local_shell(path);
      if (local >= 0) {
        relay(ssl, radio, local);
        close(local);
      }
    }
  }
  SSL_free(ssl);
}

#ifndef RADIO_FIXTURE
static void stop(int signo) {
  (void)signo;
  stopped = 1;
}

static int serve(SSL_CTX *ctx) {
  if (!read_key(KEY_PATH)) {
    fputs("Radio requires a private 32-byte key\n", stderr);
    return 1;
  }
  // Linux sockaddr_rc, BDADDR_ANY. No service advertisement or adapter changes.
  struct {
    sa_family_t family;
    unsigned char address[6], channel;
  } addr = {AF_BLUETOOTH, {0}, CHANNEL};
  enum { BTPROTO_RFCOMM = 3 };
  int listener = socket(AF_BLUETOOTH, SOCK_STREAM, BTPROTO_RFCOMM);
  if (listener < 0 || bind(listener, (struct sockaddr *)&addr, sizeof addr) ||
      listen(listener, 1) || !nonblock(listener)) {
    perror("RFCOMM listener unavailable");
    if (listener >= 0)
      close(listener);
    return 1;
  }
  signal(SIGINT, stop);
  signal(SIGTERM, stop);
  puts("RADIO READY");
  fflush(stdout);
  while (!stopped) {
    struct pollfd p = {listener, POLLIN, 0};
    int rc = poll(&p, 1, 1000);
    if (!rc || (rc < 0 && errno == EINTR))
      continue;
    if (rc < 0 || !(p.revents & POLLIN))
      break;
    int fd = accept(listener, NULL, NULL);
    if (fd < 0) {
      if (errno == EAGAIN || errno == EINTR)
        continue;
      break;
    }
    if (!read_key(KEY_PATH)) {
      close(fd);
      break;
    }
    session(ctx, fd, SHELL_PATH);
    close(fd);
  }
  close(listener);
  return stopped ? 0 : 1;
}
#endif

int main(int argc, char **argv) {
  signal(SIGPIPE, SIG_IGN);
  SSL_CTX *ctx = context();
  if (!ctx) {
    fputs("OpenSSL TLS 1.2 PSK unavailable\n", stderr);
    return 1;
  }
  int result = 0;
  if (argc == 2 && !strcmp(argv[1], "--check"))
    puts("TLS PSK OK");
#ifdef RADIO_FIXTURE
  else if (argc == 3 && read_key(argv[1]))
    session(ctx, 3, argv[2]);
#else
  else if (argc == 1)
    result = serve(ctx);
#endif
  else
    result = 2;
  SSL_CTX_free(ctx);
  return result;
}
