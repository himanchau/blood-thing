#include "surface.h"
#include <dlfcn.h>
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

// Wayland v1 interfaces, loaded at runtime to avoid a target SDK dependency.
typedef void *Handle; // Opaque Wayland and EGL object pointers.
typedef void (*callback)(void);
static Handle wl, mali, display, registry, compositor, shell, surface, role,
    window;
static Handle egl_display, egl_surface, egl_context;
static Handle (*connect_display)(const char *);
static void (*disconnect_display)(Handle), (*destroy)(Handle),
    (*send_req)(Handle, unsigned, ...);
static int (*roundtrip)(Handle), (*dispatch)(Handle), (*pending)(Handle),
    (*get_fd)(Handle), (*flush)(Handle);
static int (*listen_proxy)(Handle, callback *, Handle);
static Handle (*construct)(Handle, unsigned, Handle, ...);
static Handle (*create_window)(Handle, int, int);
static void (*resize_window)(Handle, int, int, int, int),
    (*destroy_window)(Handle);
static unsigned (*swap)(Handle, Handle), (*terminate)(Handle);
static unsigned (*destroy_surface)(Handle, Handle),
    (*destroy_context)(Handle, Handle);
static unsigned (*current)(Handle, Handle, Handle, Handle), (*error_code)(void);
static Handle (*get_proc)(const char *);
static int width, height;

static void global(Handle data, Handle reg, unsigned name, const char *iface,
                   unsigned version) {
  (void)data;
  (void)version;
  Handle *dest = !strcmp(iface, "wl_compositor") ? &compositor
                 : !strcmp(iface, "wl_shell")    ? &shell
                                                 : NULL;
  if (dest && !*dest) {
    Handle type = dlsym(wl, dest == &shell ? "wl_shell_interface"
                                           : "wl_compositor_interface");
    if (type)
      *dest = construct(reg, 0, type, name, iface, 1u, NULL);
  }
}
static void removed(Handle d, Handle r, unsigned n) {
  (void)d;
  (void)r;
  (void)n;
}
static void ping(Handle d, Handle s, unsigned serial) {
  (void)d;
  send_req(s, 0, serial);
}
static void configure(Handle d, Handle s, unsigned edges, int w, int h) {
  (void)d;
  (void)s;
  (void)edges;
  if (w > 0 && h > 0 && (w != width || h != height)) {
    width = w;
    height = h;
    if (window)
      resize_window(window, w, h, 0, 0);
  }
}
static void done(Handle d, Handle s) {
  (void)d;
  (void)s;
}
static callback registry_events[] = {(callback)global, (callback)removed};
static callback shell_events[] = {(callback)ping, (callback)configure,
                                  (callback)done};

static void report_error(const char *call) {
  const char *detail = dlerror();
  fprintf(stderr, "surface: %s failed", call);
  if (detail)
    fprintf(stderr, " (%s)", detail);
  else if (error_code)
    fprintf(stderr, " (EGL %#x)", error_code());
  fputc('\n', stderr);
}
#define CHECK(x)                                                               \
  do {                                                                         \
    if (!(x)) {                                                                \
      report_error(#x);                                                        \
      goto fail;                                                               \
    }                                                                          \
  } while (0)
#define LOAD(lib, var, name)                                                   \
  do {                                                                         \
    var = dlsym(lib, #name);                                                   \
    CHECK(var);                                                                \
  } while (0)

// During early boot the catalog and shared libraries can load before Weston
// binds its socket. Retry only that connection, never a partial EGL session.
static Handle connect_window(void) {
  const char *early = getenv("SHIFT_EARLY");
  if (!early || strcmp(early, "1")) return connect_display(NULL);
  struct timespec start, now;
  clock_gettime(CLOCK_MONOTONIC, &start);
  for (;;) {
    Handle connection = connect_display(NULL);
    if (connection || (errno != ENOENT && errno != ECONNREFUSED))
      return connection;
    clock_gettime(CLOCK_MONOTONIC, &now);
    if (now.tv_sec - start.tv_sec > 2 ||
        (now.tv_sec - start.tv_sec == 2 && now.tv_nsec >= start.tv_nsec))
      return NULL;
    if (poll(NULL, 0, 2) < 0) return NULL;
  }
}

static void wayland_stamp(const char *stage) {
  const char *early = getenv("SHIFT_EARLY");
  if (!early || strcmp(early, "1")) return;
  struct timespec now;
  clock_gettime(CLOCK_MONOTONIC, &now);
  printf("%s\t%.3f\n", stage, now.tv_sec + now.tv_nsec / 1e9);
}

static int open_window(void) {
  Handle ri, si, ss;
  LOAD(wl, connect_display, wl_display_connect);
  LOAD(wl, disconnect_display, wl_display_disconnect);
  LOAD(wl, construct, wl_proxy_marshal_constructor);
  LOAD(wl, listen_proxy, wl_proxy_add_listener);
  LOAD(wl, send_req, wl_proxy_marshal);
  LOAD(wl, destroy, wl_proxy_destroy);
  LOAD(wl, roundtrip, wl_display_roundtrip);
  LOAD(wl, pending, wl_display_dispatch_pending);
  LOAD(wl, dispatch, wl_display_dispatch);
  LOAD(wl, get_fd, wl_display_get_fd);
  LOAD(wl, flush, wl_display_flush);
  LOAD(wl, ri, wl_registry_interface);
  LOAD(wl, si, wl_surface_interface);
  LOAD(wl, ss, wl_shell_surface_interface);
  LOAD(mali, create_window, wl_egl_window_create);
  LOAD(mali, resize_window, wl_egl_window_resize);
  LOAD(mali, destroy_window, wl_egl_window_destroy);
  wayland_stamp("WAYLAND_WAIT");
  display = connect_window();
  CHECK(display);
  wayland_stamp("WAYLAND_CONNECTED");
  registry = construct(display, 1, ri, NULL);
  CHECK(registry);
  CHECK(listen_proxy(registry, registry_events, NULL) == 0);
  CHECK(roundtrip(display) >= 0 && compositor && shell);
  surface = construct(compositor, 0, si, NULL);
  CHECK(surface);
  role = construct(shell, 0, ss, NULL, surface);
  CHECK(role);
  CHECK(listen_proxy(role, shell_events, NULL) == 0);
  send_req(role, 8, "blood-thing"); // set_title
  send_req(role, 5, 0u, 0u,
           NULL); // set_fullscreen(DEFAULT, automatic, any output)
  CHECK(roundtrip(display) >= 0);
  window = create_window(surface, width, height);
  CHECK(window);
  wayland_stamp("WINDOW_READY");
  return 1;
fail:
  return 0;
}

int surface_open(int w, int h, int offscreen) {
  Handle (*get_display)(Handle), (*pbuffer)(Handle, Handle, const int *);
  Handle (*context)(Handle, Handle, Handle, const int *);
  Handle (*onscreen)(Handle, Handle, Handle, const int *);
  unsigned (*initialize)(Handle, int *, int *),
      (*choose)(Handle, const int *, Handle *, int, int *);
  unsigned (*bind_api)(unsigned), (*interval)(Handle, int);
  Handle config;
  int count;
  // EGL 1.4 constants. Accept RGB565 and higher precision configurations.
  enum {
    SURFACE_TYPE = 0x3033,
    PBUFFER_BIT = 1,
    WINDOW_BIT = 4,
    RENDERABLE_TYPE = 0x3040,
    ES2_BIT = 4,
    ES_API = 0x30A0,
    RED_SIZE = 0x3024,
    GREEN_SIZE = 0x3023,
    BLUE_SIZE = 0x3022,
    WIDTH = 0x3057,
    HEIGHT = 0x3056,
    CLIENT_VERSION = 0x3098,
    END = 0x3038
  };
  const int attrs[] = {SURFACE_TYPE,
                       offscreen ? PBUFFER_BIT : WINDOW_BIT,
                       RENDERABLE_TYPE,
                       ES2_BIT,
                       RED_SIZE,
                       5,
                       GREEN_SIZE,
                       6,
                       BLUE_SIZE,
                       5,
                       END};
  const int size[] = {WIDTH, w, HEIGHT, h, END};
  const int version[] = {CLIENT_VERSION, 2, END};
  if (w <= 0 || h <= 0 || mali)
    return 0;
  width = w;
  height = h;
  if (!offscreen) {
    wl = dlopen("libwayland-client.so.0", RTLD_NOW | RTLD_GLOBAL);
    CHECK(wl);
  }
  mali = dlopen("libMali.so", RTLD_NOW | RTLD_GLOBAL);
  if (!mali)
    mali = dlopen("libwayland-egl.so", RTLD_NOW | RTLD_GLOBAL);
  CHECK(mali);
  if (!offscreen && !open_window())
    goto fail;
  LOAD(mali, error_code, eglGetError);
  LOAD(mali, get_proc, eglGetProcAddress);
  LOAD(mali, get_display, eglGetDisplay);
  LOAD(mali, initialize, eglInitialize);
  LOAD(mali, terminate, eglTerminate);
  LOAD(mali, choose, eglChooseConfig);
  LOAD(mali, bind_api, eglBindAPI);
  LOAD(mali, context, eglCreateContext);
  LOAD(mali, current, eglMakeCurrent);
  LOAD(mali, destroy_surface, eglDestroySurface);
  LOAD(mali, destroy_context, eglDestroyContext);
  LOAD(mali, swap, eglSwapBuffers);
  LOAD(mali, interval, eglSwapInterval);
  egl_display = get_display(display);
  CHECK(egl_display);
  CHECK(initialize(egl_display, NULL, NULL));
  CHECK(bind_api(ES_API));
  CHECK(choose(egl_display, attrs, &config, 1, &count) && count);
  egl_context = context(egl_display, config, NULL, version);
  CHECK(egl_context);
  if (offscreen) {
    LOAD(mali, pbuffer, eglCreatePbufferSurface);
    egl_surface = pbuffer(egl_display, config, size);
  } else {
    LOAD(mali, onscreen, eglCreateWindowSurface);
    egl_surface = onscreen(egl_display, config, window, NULL);
  }
  CHECK(egl_surface &&
        current(egl_display, egl_surface, egl_surface, egl_context));
  if (!offscreen)
    interval(egl_display, 1);
  return 1;
fail:
  surface_close();
  return 0;
}

void *surface_proc(const char *name) {
  if (!egl_display)
    return NULL;
  Handle proc = dlsym(mali, name);
  return proc ? proc : get_proc(name);
}

int surface_swap(void) {
  if (!egl_surface)
    return 0;
  if (!swap(egl_display, egl_surface)) {
    report_error("eglSwapBuffers");
    return 0;
  }
  if (display) {
    if (pending(display) < 0)
      return 0;
    flush(display);
    struct pollfd fd = {get_fd(display), POLLIN, 0};
    if (poll(&fd, 1, 0) > 0 && dispatch(display) < 0)
      return 0;
  }
  return 1;
}

void surface_close(void) {
  if (egl_display) {
    if (egl_context)
      current(egl_display, NULL, NULL, NULL);
    if (egl_surface)
      destroy_surface(egl_display, egl_surface);
    if (egl_context)
      destroy_context(egl_display, egl_context);
    terminate(egl_display);
  }
  if (window)
    destroy_window(window);
  if (role)
    destroy(role);
  if (surface) {
    send_req(surface, 0);
    destroy(surface);
  }
  if (shell)
    destroy(shell);
  if (compositor)
    destroy(compositor);
  if (registry)
    destroy(registry);
  if (display) {
    flush(display);
    disconnect_display(display);
  }
  display = registry = compositor = shell = surface = role = window = NULL;
  egl_display = egl_surface = egl_context = NULL;
  if (mali)
    dlclose(mali);
  if (wl)
    dlclose(wl);
  error_code = NULL;
  mali = wl = NULL;
}
