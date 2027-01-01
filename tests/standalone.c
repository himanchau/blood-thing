// Fake only the hardware boundary. The protocol, catalog parser, shell and
// Unix listener are from the production sources. No renderer binary required.
#define DECK_SOCKET "./fixture.sock"
#define MIC_STATUS "./mic-status"
#define BACKLIGHT_ACTUAL "./actual-brightness"
#define PREFS_PATH "./prefs"
#include "../native/runtime.c"

#include "../native/deck.c"

static volatile sig_atomic_t exit_key;
static void back(int sig) {
  (void)sig;
  exit_key = 1;
}

static int agent_standby(void) {
  Channel row = {.level = -1};
  Catalog apps = {.count = 2, .idle = 30, .apps = {
      {.id = "relay", .count = 1, .rows = &row},
      {.id = "companion", .count = 1, .rows = &row}}};
  Deck d = {.db = &apps, .standalone = 1, .live = 1, .asleep = -1, .peer = -1};
  gesture(&d, (struct input_action){.kind = INPUT_STANDBY});
  if (d.active != 1 || d.asleep != 0) return 0;
  gesture(&d, (struct input_action){.kind = INPUT_STANDBY});
  if (d.active || d.asleep >= 0) return 0;
  d.menu = 1;
  d.highlight = 1;
  gesture(&d, (struct input_action){.kind = INPUT_STANDBY});
  gesture(&d, (struct input_action){.kind = INPUT_TURN, .value = -1});
  if (!d.menu || d.highlight != 1 || d.active) return 0;
  d.menu = 0;
  d.live = 1;
  strcpy(d.remote.status, "Working   ·   Updating Dash");
  tick(&d, 1);
  tick(&d, 301);
  if (d.active != 0 || d.asleep != -1 || hint_strength(&d)) return 0;
  strcpy(d.remote.status, "Active");
  tick(&d, 500);
  if (d.active != 0 || !relay_working(&d)) return 0;
  strcpy(d.remote.status, "Complete");
  tick(&d, 501);
  tick(&d, 530.99);
  if (d.active != 0 || d.asleep != -1) return 0;
  tick(&d, 531);
  if (d.active != 1 || d.asleep != 0) return 0;
  open_app(&d, 0);
  d.live = 1;
  d.asleep = -1;
  strcpy(d.remote.status, "Working");
  tick(&d, 550);
  d.live = 0;
  tick(&d, 560);
  tick(&d, 590);
  return d.active == 1 && d.asleep == 0;
}

static int clock_display(void) {
  const struct { int minutes, uptime; const char *digits, *period; } cases[] = {
      {0, 0, "12:00", "AM"}, {558, 0, "9:18", "AM"}, {720, 0, "12:00", "PM"},
      {1301, 0, "9:41", "PM"}, {1439, 0, "11:59", "PM"}, {1503, 1, "25:03", ""}};
  for (size_t i = 0; i < sizeof cases / sizeof cases[0]; ++i) {
    Deck d = {.clockMinute = cases[i].minutes, .uptime = cases[i].uptime};
    char digits[24];
    const char *period = deck_clock(&d, digits, sizeof digits);
    if (strcmp(period, cases[i].period) || strcmp(digits, cases[i].digits)) return 0;
  }
  return 1;
}

int input_open(void) {
  if (!agent_standby() || !clock_display()) return 0;
  Deck standalone = {0};
  if (microphone_status() || backlight_percent()) return 0;
  FILE *f = fopen(MIC_STATUS, "w");
  if (!f) return 0;
  fputs("closed\n", f);
  fclose(f);
  if (microphone_status() != 1) return 0;
  f = fopen(MIC_STATUS, "w");
  if (!f) return 0;
  fputs("state: RUNNING\n", f);
  fclose(f);
  if (microphone_status() != 2) return 0;
  unlink(MIC_STATUS);
  f = fopen(BACKLIGHT_ACTUAL, "w");
  if (!f) return 0;
  fputs("128\n", f);
  fclose(f);
  if (backlight_percent() != 50) return 0;
  f = fopen(BACKLIGHT_ACTUAL, "w");
  if (!f) return 0;
  fputs("26\n", f);
  fclose(f);
  if (backlight_percent() != 90) return 0;
  f = fopen(BACKLIGHT_ACTUAL, "w");
  if (!f) return 0;
  fputs("230\n", f);
  fclose(f);
  if (backlight_percent() != 10) return 0;
  unlink(BACKLIGHT_ACTUAL);
  Deck saved = {.standalone = 1, .brightness = 7, .reverse = 1, .idle_choice = 2};
  save_preferences(&saved);
  load_preferences(&standalone);
  unlink(PREFS_PATH);
  if (standalone.brightness != 7 || !standalone.reverse || idle_seconds(&standalone) != 90)
    return 0;
  local_clock(&standalone, 0);
  if (!standalone.uptime || standalone.clockMinute < 0)
    return 0;
  local_clock(&standalone, 1735689600);
  if (standalone.uptime || (unsigned)standalone.clockMinute >= 1440)
    return 0;
  standalone.hostTime = 1;
  standalone.clockMinute = 42;
  local_clock(&standalone, 0);
  if (standalone.uptime || standalone.clockMinute != 42)
    return 0;
  signal(SIGUSR1, back);
  return 1;
}
int input_next(int timeout_ms, struct input_action *event) {
  (void)timeout_ms;
  usleep(3000);
  if (!exit_key)
    return 0;
  *event = (struct input_action){.kind = INPUT_EXIT};
  return 1;
}
void input_close(void) {}
void input_press_on_down(int enabled) { (void)enabled; }
void input_hold_ms(int ms) { (void)ms; }
uint32_t shell_dash(int32_t boot, int32_t blink, int32_t dir, int32_t dt, int32_t *p, size_t n) {
  (void)boot; (void)blink; (void)dir; (void)dt; (void)p; (void)n;
  return 0;
}
uint32_t shell_input(const int32_t *v, size_t n, int32_t *p, size_t cap) {
  (void)v;
  (void)n;
  (void)p;
  (void)cap;
  return 0;
}
int game_tick(Deck *d) { (void)d; return 0; }
int game_event(Deck *d, struct input_action e) { (void)d; (void)e; return 0; }
int game_draw(Deck *d, double fps) { (void)d; (void)fps; return 0; }
int gfx_preload(void) { return 1; }
int gfx_open(void) { return 1; }
int gfx_effects(void) { return 1; }
int gfx_read(unsigned char *pixels) {
  memset(pixels, 42, VIEW_SIZE);
  return 1;
}
int gfx_capture(const char *path) {
  (void)path;
  return 0;
}
void gfx_close(void) {}
int surface_open(int w, int h, int test) {
  (void)w;
  (void)h;
  (void)test;
  return 1;
}
int surface_swap(void) { return 1; }
void surface_close(void) {}
void frame(Deck *d, double fps) {
  (void)fps;
  if (!d->standalone)
    return;
  if (d->native_only) {
    static char previous[128];
    char view[sizeof previous];
    snprintf(view, sizeof view, "VIEW %s %s",
             d->settings ? "settings" : d->menu ? "grid" : "app",
             d->db->apps[d->active].id);
    if (strcmp(previous, view)) puts(view);
    strcpy(previous, view);
    return;
  }
  printf("STATE %s %d %d %d %d %d %d\n", d->db->apps[d->active].id,
         d->connected, d->live, d->card.count, d->remote.id[0] != 0,
         d->note[0] != 0, d->db == d->local);
}
