#pragma once

// Included by native/games.c after the shared arcade drawing helpers.
// Twelve samples per dial detent. Precompute unit coordinates once so
// concentric rings, moving wavefront and gate all share the same bearings.
enum { SAMPLES = 288, INNER = 97, OUTER = 145 };
static float ux[SAMPLES], uy[SAMPLES];
static void dot(int at, int radius, int size, unsigned color) {
  at = (at + SAMPLES) % SAMPLES;
  int x = (int)(284.5f + ux[at] * radius);
  int y = (int)(240.5f + uy[at] * radius);
  gfx_rect(x - size / 2, y - size / 2, size, size, color);
}

static void draw_orbit(Deck *d, const int32_t *s, unsigned accent) {
  if (!ux[SAMPLES / 4]) {
    for (int i = 0; i < SAMPLES; i++) {
      double a = i * (6.283185307179586 / SAMPLES);
      ux[i] = (float)sin(a);
      uy[i] = (float)-cos(a);
    }
  }
  int target = s[11] ? OUTER : INNER;
  int sector = 12 * s[10], player = 12 * s[8];
  int aligned = s[9] == s[11] &&
                ((s[8] - s[10] + 25) % 24 <= 2);
  int pulse = 175 - (175 - target) * s[3] / s[4];
  for (int i = 0; i < SAMPLES; i++) {
    int tick = i % 12 == 0;
    dot(i, OUTER, tick ? 6 : 2, tick ? 0x727883 : EDGE);
    dot(i, INNER, tick ? 6 : 2, tick ? 0x727883 : EDGE);
    if (i % 3 == 0) dot(i, pulse, 2, shade(accent, 58));
  }
  // The highlighted arc covers exactly three valid positions. Its markers
  // stay visible beneath the player when both are on the same lane.
  for (int i = -17; i <= 17; i++) {
    dot(sector + i, target - 5, 5, accent);
    dot(sector + i, target + 5, 5, accent);
    dot(sector + i, pulse, 4, aligned ? WHITE : accent);
  }
  for (int i = -12; i <= 12; i += 12)
    dot(sector + i, target, 6, WHITE);
  int radius = s[9] ? OUTER : INNER;
  dot(player, radius, 22, BLACK);
  dot(player, radius, 16, WHITE);
  dot(player, radius, 6, aligned ? accent : BLACK);
  char beat[12];
  int tenths = (s[4] - s[3] + 99) / 100;
  snprintf(beat, sizeof beat, "%d.%d", tenths / 10, tenths % 10);
  gfx_text(237, 247, 49, 2, s[6] < 0 ? accent : WHITE, 100, beat);
  gfx_text(244, 276, 16, 2, aligned ? WHITE : accent, 95,
           aligned ? "ON TARGET" : s[11] ? "OUTER ARC" : "INNER ARC");
  score(s, accent, "Shift");
  gfx_text(574, 295, 17, 2, GREY, 200, "LIVES");
  for (int i = 0; i < 3; i++)
    gfx_slash(578 + 28 * i, 310, 18, 24, 9, i < s[7] ? accent : EDGE);
  game_hint(d, "Turn into the arc   ·   Press to shift lanes   ·   Hold to pause");
}
