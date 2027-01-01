#pragma once

// Included by native/games.c after the shared arcade drawing helpers.
static void draw_bloom(const int32_t *s) {
  static uint8_t pixels[800 * 480];
  if (bloom_frame(s, WORDS, pixels, sizeof pixels) == sizeof pixels)
    gfx_bloom(pixels);
  const unsigned red = 0xff0000;
  const unsigned dim = 0x610000;
  char score[48];
  snprintf(score, sizeof score, "%02d / 12    %04d PTS", s[11], s[1]);
  gfx_text(25, 454, 20, 2, red, 240, score);
  if (s[0] == RUNNING) {
    int w = 764 * (s[4] - s[3]) / s[4];
    gfx_rect(18, 418, 764, 3, dim);
    if (w > 0) gfx_rect(18, 418, w, 3, w < 180 ? red : 0xb80000);
    if (s[6] < 0) gfx_rect(18, 50, 764, 4, red);
  }
  const char *prompt = s[0] == 1 ? "Press to start" : s[0] == 3 ? "Press to resume"
                     : s[0] >= 4 ? "Press to retry" : s[8] == s[9] ? "FIRE" : "";
  if (*prompt) {
    int width = s[0] == RUNNING ? 104 : 244;
    int left = 400 - width / 2;
    gfx_rect(left, 428, width, 39, 0);
    gfx_rect(left, 428, 3, 39, dim);
    gfx_rect(left + width - 3, 428, 3, 39, dim);
    gfx_aligned(left + 8, 455, 21, 1, red, width - 16, prompt, 1);
  }
  for (int i=0; i<3; i++) gfx_slash(677 + 32*i, 438, 20, 15, 7, i < s[7] ? red : dim);
}

static void bloom_hint(Deck *d, unsigned muted) {
  if (hint_strength(d))
    gfx_text(190, 36, 16, 0, hint_color(d, muted) & 0xff0000, 212, "Turn to aim · Press to fire");
}
