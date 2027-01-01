#define _GNU_SOURCE
#include "deck.h"
#include "games.h"
#include "graphics.h"
#include "surface.h"
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static volatile sig_atomic_t stop;
static void halt(int sig) {
  (void)sig;
  stop = 1;
}
static double seconds(void) {
  struct timespec now;
  clock_gettime(CLOCK_MONOTONIC, &now);
  return now.tv_sec + now.tv_nsec / 1e9;
}
#include "standalone.h"
#include "controls.h"

static int load(Deck *deck) {
  FILE *in = fopen("catalog.tsv", "r");
  if (!in)
    return 0;
  char line[4096];
  int ok = 1;
  while (fgets(line, sizeof line, in)) {
    line[strcspn(line, "\r\n")] = 0;
    if (!record(deck, line)) {
      ok = 0;
      break;
    }
  }
  fclose(in);
  return ok && deck->db;
}
static int intake(Deck *deck, Link *link, int fd) {
  char bytes[8192];
  // Drain a bounded batch so an icon page or video frame does not
  // incur a 28 ms idle delay between each 8 KiB socket read.
  int budget = deck->mirror ? 12 : 8;
  do {
    ssize_t n = read(fd, bytes, sizeof bytes);
    if (n < 0)
      return errno == EAGAIN || errno == EINTR;
    if (!n)
      return 0;
    for (ssize_t i = 0; i < n; i++) {
      char c = bytes[i];
      if (c == '\n') {
        link->line[link->used] = 0;
        link->used = 0;
        if (!record(deck, link->line))
          return 0;
      } else if (c != '\r') {
        if (!c || link->used >= sizeof(link->line) - 1)
          return 0;
        link->line[link->used++] = c;
      }
    }
  } while (--budget);
  return 1;
}
static int capture(Deck *deck, const char *name) {
  frame(deck, 60);
  return !deck->quit && gfx_capture(name);
}
// Render one provided display frame into an offscreen surface, without
// attaching to the live shell, taking input, or invoking app actions.
static int snapshot(Deck *deck, const char *app, int settled) {
  int index = position(deck, app);
  if (index < 0) return 1;
  open_app(deck, index);
  deck->connected = 1;
  char line[4096];
  int rows = 0;
  while (fgets(line, sizeof line, stdin)) {
    if (!strchr(line, '\n') || rows >= 1 + GRID72_BYTES / 1728) return 1;
    line[strcspn(line, "\r\n")] = 0;
    if (rows++ ? strncmp(line, "ART\t", 4) : strncmp(line, "D\t", 2)) return 1;
    if (!record(deck, line) || !deck->live) return 1;
  }
  if (rows > 1 && deck->cover_used != art_bytes(deck)) return 1;
  if (settled) tick(deck, deck->now + 3.25);
  game_tick(deck);
  return !capture(deck, "snapshot.ppm");
}
// Verification only. No hardware input, no bridge, no live adapters.
static int check(Deck *deck) {
  deck->now = 2.3;
  deck->clockMinute = 10 * 60 + 42;
  deck->connected = 1;
  char question[] = "C\t1\ttest\tCodex\tWhich environment should I use for the "
                    "next test run?\tSimulator\tCar Thing\tBoth\t";
  if (!record(deck, question))
    return 1;
  for (int i = 0; i < deck->db->count; i++) {
    App *a = &deck->db->apps[i];
    char path[64];
    snprintf(path, sizeof path, "app-%d.ppm", i);
    open_app(deck, i);
    game_tick(deck);
    if (!capture(deck, path))
      return 1;
    if (a->visual == 6 && deck->card.count) {
      gesture(deck, (struct input_action){.kind = INPUT_TURN, .value = 1});
      if (deck->card.cursor != 1)
        return 1;
    }
  }
  gesture(deck, (struct input_action){.kind = INPUT_PRESET, .value = 1});
  if (deck->active != 0)
    return 1;
  deck->standalone = deck->native_only = 1;
  gesture(deck, (struct input_action){.kind = INPUT_MENU});
  if (!deck->menu || !capture(deck, "menu.ppm"))
    return 1;
  gesture(deck, (struct input_action){.kind = INPUT_TURN, .value = 1});
  if (deck->highlight != deck->db->count) return 1;
  gesture(deck, (struct input_action){.kind = INPUT_TURN, .value = 1});
  if (deck->highlight != deck->db->count - 1)
    return 1;
  gesture(deck, (struct input_action){.kind = INPUT_PRESS});
  if (deck->active != deck->db->count - 1 || deck->menu)
    return 1;
  gesture(deck, (struct input_action){.kind = INPUT_EXIT});
  if (!deck->settings || deck->quit || !capture(deck, "settings.ppm")) return 1;
  gesture(deck, (struct input_action){.kind = INPUT_TURN, .value = -1});
  if (deck->row != 6) return 1;
  gesture(deck, (struct input_action){.kind = INPUT_BACK});
  if (!deck->menu || deck->highlight != deck->db->count) return 1;
  gesture(deck, (struct input_action){.kind = INPUT_PRESS});
  if (!deck->settings) return 1;
  gesture(deck, (struct input_action){.kind = INPUT_BACK});
  deck->highlight = deck->active = 0;
  deck->dash = deck->intro = 1;
  tick(deck, 0.12);
  if (!deck->menu || !capture(deck, "dash-boot.ppm")) return 1;
  gesture(deck, (struct input_action){.kind = INPUT_TURN, .value = -1});
  tick(deck, 0.245);
  if (deck->intro || deck->spinning || deck->eye_dx != 5 || deck->highlight != 1 ||
      !capture(deck, "dash-spin.ppm")) return 1;
  tick(deck, 0.65);
  if (deck->spinning || !capture(deck, "dash-grid.ppm")) return 1;
  puts("CHECKED");
  return 0;
}
static int run(Deck *deck, int early) {
  if (!input_open()) {
    fprintf(stderr, "Cannot claim Car Thing controls\n");
    return 1;
  }
  Link link = {.listener = -1, .candidate = -1, .viewer = -1};
  if (deck->standalone) {
    if (deck->brightness) deck->light_pending = deck->brightness + 1;
    deck->local = deck->db;
    link.listener = local_listen();
    if (link.listener < 0)
      fprintf(stderr,
              "Standalone bridge unavailable, using local controls only\n");
  } else if (!nonblocking(STDIN_FILENO)) {
    input_close();
    return 1;
  }
  double start = seconds(), stamp = 0, fps = 0;
  // On the early path the panel backlight typically follows Linux by
  // 2.18 s. Offset only the expression, never the grid, swaps or input.
  if (early && deck->dash && start < 2.18)
    deck->intro_delay = start < 1.83 ? 350 : (int)((2.18 - start) * 1000.);
  int frames = 0, painted = 0;
  int result = 0, exiting = 0;
  int managed = !early;
  int effects_pending = early;
  if (early) printf("RUNTIME_READY\t%.3f\n", start);
  puts("READY");
  while (!stop && !deck->quit) {
    // A stuck driver must never leave an exclusive input grab in place.
    alarm(8);
    tick(deck, seconds() - start);
    if (deck->standalone) {
      if (link.listener >= 0)
        handshake(deck, &link);
      if (deck->peer >= 0 && (deck->broken || !intake(deck, &link, deck->peer)))
        detach(deck, &link);
      local_clock(deck, time(NULL));
      pump_view(&link, deck, 0);
      if (!managed && deck->light_pending && access(SHIFT_MANAGED, F_OK) == 0)
        managed = 1;
      controls_tick(deck, managed);
    } else if (!intake(deck, &link, STDIN_FILENO))
      break;
    if (deck->quit)
      break;
    if (deck->blink && deck->now >= 0.56) {
      deck->blink = 0;
      deck->dirty = 1;
    }
    App *current = &deck->db->apps[deck->active];
    int v = current->visual;
    int signal = v == 0 && strcmp(current->id, "mac") && channel(deck)->level < 0 &&
                 (strcmp(current->id, "relay") || relay_working(deck));
    int moving = !deck->settings && !deck->menu && (signal ||
                                 v == 2 || (v == 3 && deck->title_next > 0 && deck->now >= deck->title_next));
    struct input_action e;
    moving |= deck->blink || deck->spinning;
    moving |= game_tick(deck);
    input_press_on_down(!deck->menu && !deck->settings && deck->asleep < 0 &&
                        !strcmp(current->id, "orbit"));
    int rc = input_next(moving || deck->dirty ? 0 : deck->mirror ? 4 : link.remaining ? 3 : 28, &e);
    for (int i = 0; rc > 0 && i < 64; i++) {
      if (e.kind == INPUT_EXIT && !deck->native_only)
        exiting = 1;
      deck->blink = 0;
      gesture(deck, e);
      if (deck->quit || i == 63)
        break;
      rc = input_next(0, &e);
    }
    if (rc < 0) {
      result = 1;
      break;
    }
    if (deck->quit)
      break;
    // Warm app shaders on the next iteration after presenting the grid. A
    // preset or attached host may instead request an app on the first frame.
    if (effects_pending && (painted || !deck->menu)) {
      if (!gfx_effects()) {
        result = 4;
        break;
      }
      effects_pending = 0;
      printf("EFFECTS_READY\t%.3f\n", seconds());
    }
    if (deck->now - stamp >= 1) {
      fps = frames / (deck->now - stamp);
      if (frames > 1 || deck->hud)
        deck_send(deck, "RATE\t%d\t%.3f\n", frames, deck->now - stamp);
      if (deck->hud)
        deck->dirty = 1;
      stamp = deck->now;
      frames = 0;
    }
    if (!deck->dirty && !moving)
      continue;
    frame(deck, fps);
    if (!link.remaining) pump_view(&link, deck, 1);
    if (!surface_swap()) {
      result = 1;
      break;
    }
    if (!painted) {
      painted = 1;
      double at = seconds();
      printf("PAINTED\t%.2f\n", (at - start) * 1e3);
      if (deck->native_only)
        printf("FIRST_SWAP\t%.3f\t%s\n", at, deck->menu ? "grid" : "app");
    }
    frames++;
    deck->dirty = 0;
  }
  if (deck->standalone) {
    close_view(&link);
    if (link.candidate >= 0)
      close(link.candidate);
    if (link.listener >= 0) {
      close(link.listener);
      unlink(DECK_SOCKET);
    }
    if (exiting)
      deck_send(deck, "EXITING\n");
    detach(deck, &link);
  }
  alarm(0);
  input_close();
  return result;
}
int main(int argc, char **argv) {
  int settled = argc == 4 && !strcmp(argv[3], "--settled");
  int shot = (argc == 3 || settled) && !strcmp(argv[1], "--snapshot");
  int test = shot || (argc == 2 && !strcmp(argv[1], "--check"));
  setvbuf(stdout, NULL, _IOLBF, 0);
  signal(SIGINT, halt);
  signal(SIGTERM, halt);
  signal(SIGHUP, halt);
  signal(SIGPIPE, SIG_IGN);
  if (argc == 2 && !strcmp(argv[1], "--view")) return view_only();
  if (argc >= 2 && !strcmp(argv[1], "--attach")) {
    if (argc == 2)
      return attach(0);
    if (argc == 3 && !strcmp(argv[2], "--force-usb"))
      return attach(1);
    return 2;
  }
  int standalone = argc == 2 && !strcmp(argv[1], "--standalone");
  if (argc != 1 && !standalone && !test)
    return 2;
  alarm(20);
  Deck d = {.eye_ms = 180, .asleep = -1, .standalone = standalone, .peer = -1};
  if (standalone) {
    d.native_only = getenv("BLOOD_THING_NATIVE") != NULL;
    d.blink = d.native_only && getenv("BLOOD_THING_SHIFT") != NULL;
    d.dash = d.intro = d.native_only && getenv("BLOOD_THING_DASH") != NULL;
    load_preferences(&d);
  }
  if (!load(&d)) {
    fprintf(stderr, "Invalid catalog\n");
    return 2;
  }
  if (d.native_only) d.menu = d.dirty = 1;
  // The init hook starts us alongside Weston. Keep interactive launches,
  // snapshots and USB sessions on their normal fail-fast path.
  if (!d.native_only) unsetenv("SHIFT_EARLY");
  const char *mode = getenv("SHIFT_EARLY");
  int early = mode && !strcmp(mode, "1");
  if (early) {
    printf("CATALOG_READY\t%.3f\n", seconds());
    alarm(4); // Also bound a stalled Wayland roundtrip or EGL initialization.
    if (!gfx_preload()) return 4;
    printf("FONTS_READY\t%.3f\n", seconds());
  }
  if (!surface_open(800, 480, test)) {
    if (early) gfx_close();
    return 3;
  }
  if (early) printf("EGL_READY\t%.3f\n", seconds());
  if (!gfx_open() || (!early && !gfx_effects())) {
    gfx_close();
    surface_close();
    return 4;
  }
  if (early) printf("UI_GL_READY\t%.3f\n", seconds());
  int result = shot ? snapshot(&d, argv[2], settled)
                    : test ? check(&d) : run(&d, early);
  gfx_close();
  surface_close();
  release_catalog(d.db);
  puts("CLOSED");
  return result;
}
