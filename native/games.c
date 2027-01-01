#include "games.h"
#include "blood_wave.h"
#include "graphics.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

// A single device has one display and one local player. Each round stays
// resident across app switches and catalog refreshes, independent of the Mac.
enum { SNAKE = 1, ORBIT = 2, BLOOM = 3, RUNNING = 2, WORDS = 484 };
static int32_t rounds[BLOOM][WORDS];
static int previous;
static int64_t last_ms;

static int visible(Deck *d) {
  if (d->menu || d->settings || d->asleep >= 0 || !d->db) return 0;
  const char *id = d->db->apps[d->active].id;
  return !strcmp(id, "snake") ? SNAKE : !strcmp(id, "orbit") ? ORBIT
       : !strcmp(id, "bloom") ? BLOOM : 0;
}

static int32_t *round_for(int kind) {
  int32_t *s = rounds[kind - 1];
  if (!s[0]) game_step(kind, 0, 0, 0, s, WORDS);
  return s;
}

int game_tick(Deck *d) {
  int kind = visible(d);
  int64_t now = (int64_t)(d->now * 1000);
  if (kind != previous) {
    if (previous)
      game_step(previous, 4, 0, 0, round_for(previous), WORDS);
    previous = kind;
    last_ms = now;
  }
  if (!kind) return 0;
  int32_t *s = round_for(kind);
  int64_t elapsed = now - last_ms;
  last_ms = now;
  if (s[0] != RUNNING) return 0;
  d->changed = d->now;
  int head = s[16];
  int ms = elapsed > 250 ? 250 : elapsed > 0 ? (int)elapsed : 0;
  int playing = game_step(kind, 0, 0, ms, s, WORDS);
  if (!playing || head != s[16]) d->dirty = 1;
  // Snake has no motion between grid steps. Orbit and Bloom animate continuously.
  return kind != SNAKE && playing;
}

int game_event(Deck *d, struct input_action e) {
  int kind = visible(d);
  if (!kind) return 0;
  if (e.kind == INPUT_TAP) {
    if (e.y < 56) return 0; // Keep the shell header shortcuts.
    e.kind = INPUT_PRESS;
  }
  if (e.kind != INPUT_PRESS && e.kind != INPUT_HOLD && e.kind != INPUT_TURN)
    return 0; // Back, presets, Settings and the launcher remain system gestures.
  int32_t *s = round_for(kind);
  int delta = e.value > 24 ? -24 : e.value < -24 ? 24 : -e.value;
  game_step(kind, e.kind, delta, 0, s, WORDS);
  d->dirty = 1;
  return 1;
}

enum {
  BLACK = 0x0b0c0e, BOARD = 0x121419, EDGE = 0x393d47,
  GREY = 0x9da3af, WHITE = 0xf5f6fa
};

static unsigned shade(unsigned rgb, int percent) {
  unsigned r = ((rgb >> 16) & 255) * percent / 100;
  unsigned g = ((rgb >> 8) & 255) * percent / 100;
  unsigned b = (rgb & 255) * percent / 100;
  return (r << 16) | (g << 8) | b;
}

static void arena(void) {
  gfx_rect(22, 58, 524, 364, BOARD);
  for (int i = 0; i < 4; i++) {
    int right = i & 1, bottom = i & 2;
    gfx_rect(right ? 529 : 22, bottom ? 420 : 58, 17, 2, EDGE);
    gfx_rect(right ? 544 : 22, bottom ? 405 : 58, 2, 17, EDGE);
  }
}

static void score(const int32_t *s, unsigned accent, const char *action) {
  char text[32];
  gfx_text(574, 90, 17, 2, GREY, 200, "SCORE");
  snprintf(text, sizeof text, "%04d", s[1]);
  gfx_text(570, 153, 59, 2, s[6] > 0 ? accent : WHITE, 205, text);
  gfx_rect(574, 176, 198, 2, EDGE);
  gfx_text(574, 211, 17, 2, GREY, 200, "BEST");
  snprintf(text, sizeof text, "%04d", s[2]);
  gfx_text(573, 250, 33, 2, WHITE, 200, text);
  const char *prompt = s[0] == 1 ? "Start"
                       : s[0] == 3 ? "Resume"
                       : s[0] >= 4 ? "Retry"
                       : action;
  gfx_rect(572, 370, 202, 47, s[0] == RUNNING ? 0x23262c : accent);
  gfx_aligned(584, 401, 20, 1, WHITE, 178, prompt, 1);
}

static void game_hint(Deck *d, const char *text) {
  if (hint_strength(d))
    gfx_aligned(26, 459, 18, 2, hint_color(d, GREY), 748, text, 1);
}

#include "../apps/snake/draw.h"
#include "../apps/orbit/draw.h"
#include "../apps/bloom/draw.h"

int game_draw(Deck *d, double fps) {
  int kind = visible(d);
  if (!kind) return 0;
  const int32_t *s = round_for(kind);
  int mono = kind == BLOOM;
  unsigned accent = mono ? 0xff0000 : d->db->accent;
  unsigned white = mono ? accent : WHITE, muted = mono ? 0xd70000 : GREY;
  gfx_begin(mono ? 0 : BLACK);
  if (mono) draw_bloom(s);
  int32_t v[24] = {[4] = 5, [13] = (int32_t)accent,
                   [22] = d->eye_ms, [23] = d->eye_dx};
  int32_t eyes[16];
  if (d->dash && d->spinning) gfx_dash(d->pose, 48, 28, DASH_HEADER, accent);
  else if (shell_layout(v, 24, eyes, 16) == 2) {
    for (int i = 0; i < 16; i += 8)
      gfx_slash(eyes[i + 1], eyes[i + 2], eyes[i + 3], eyes[i + 4],
                eyes[i + 6], eyes[i + 5]);
  }
  gfx_text(79, 38, 24, 1, white, 220, kind == SNAKE ? "SNAKE" : kind == ORBIT ? "ORBIT" : "BLOOM");
  const char *status = s[0] == 1 ? "READY" : s[0] == 2 ? "PLAYING"
                       : s[0] == 3 ? "PAUSED" : kind == ORBIT ? "FINISHED"
                       : s[0] == 4 ? "GAME OVER" : "CLEARED";
  gfx_text(414, 37, 19, 2, s[0] == 4 ? accent : muted, 132, status);
  char label[28];
  if (d->hud) snprintf(label, sizeof label, "%.1f FPS", fps);
  else snprintf(label, sizeof label, "ARCADE  /  %02d", kind);
  gfx_aligned(574, 37, 18, 2, muted, 200, label, 2);
  if (mono) {
    bloom_hint(d, muted);
  } else {
    arena();
    if (kind == SNAKE) draw_snake(d, s, accent);
    else draw_orbit(d, s, accent);
  }
  gfx_end();
  return 1;
}
