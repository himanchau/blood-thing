#pragma once
#include "input.h"
#include <stddef.h>
#include <stdint.h>

typedef struct {
  char id[101], label[241], title[241], subtitle[241], description[241],
      status[241], metric[3][73];
  int level, step, on, flags;
} Channel;
typedef struct {
  char id[33], name[63];
  int visual, index, count, detail;
  Channel *rows;
} App;
typedef struct {
  int count, hold, idle, strands;
  unsigned accent;
  App apps[64];
} Catalog;
typedef struct {
  char id[65], source[33], prompt[101], choices[4][37];
  int total, count, cursor;
} Card;
enum { ART_BYTES = 144 * 144 * 2, GRID72_BYTES = 288 * 288 * 2, SLEEVE_COUNT = 12 };
typedef struct {
  Catalog *db, *local;
  int standalone, peer, broken, uptime, hostTime;
  int glance, eye_ms, eye_dx, agent_busy;
  double glance_at;
  int dash, intro, spinning, intro_delay;
  int32_t pose[9];
  int sleep_menu, sleep_focus;
  int native_only, blink, settings, row, reverse, idle_choice, bluetooth;
  int clockMinute, active, menu, highlight, connected, dirty, quit, hud, asleep,
      seq, live, remoteIndex, remoteCount;
  int mic, brightness, adjusting, candidate, light_pending, measured;
  double status_at, media_until;
  int elapsed, duration;
  // Share the pixel arena with Switcher. Keep nearby and recently played
  // art resident so reversing the dial or opening a track costs no transfer.
  unsigned char cover[SLEEVE_COUNT * ART_BYTES];
  struct Sleeve { char id[28]; unsigned used, revision; double requested; } sleeves[SLEEVE_COUNT];
  double title_since, title_next;
  char icon_key[73]; // Last complete Switcher page still resident in cover.
  unsigned cover_used, cover_revision;
  struct Cast *cast;
  int mirror, video_bytes, video_total, video_width, video_height;
  unsigned video_revision;
  const unsigned char *video_pixels;
  Channel remote;
  char previous[241], next[241], note[241];
  Card card;
  double now, changed, expiry, answerAt, hints_at;
} Deck;
unsigned art_bytes(const Deck *d);
int sleeve_slot(const Deck *d, const char *key);
void deck_send(Deck *d, const char *format, ...);
const char *deck_clock(const Deck *d, char *digits, size_t size);
void deck_offline(Deck *d);
int record(Deck *d, char *line);
void release_catalog(Catalog *db);
int position(Deck *d, const char *id);
void open_app(Deck *d, int index);
void gesture(Deck *d, struct input_action action);
void values(Deck *d, int32_t *v);
Channel *channel(Deck *d);
int idle_seconds(Deck *d);
void save_preferences(Deck *d);
void load_preferences(Deck *d);
int relay_working(Deck *d);
void tick(Deck *d, double now);
void show_hints(Deck *d);
int hint_strength(const Deck *d);
unsigned hint_color(const Deck *d, unsigned rgb);
void frame(Deck *d, double fps);
