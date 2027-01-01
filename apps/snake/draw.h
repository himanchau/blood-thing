#pragma once

// Included by native/games.c after the shared arcade drawing helpers.
static void draw_snake(Deck *d, const int32_t *s, unsigned accent) {
  for (int y = 70; y < 420; y += 20)
    for (int x = 34; x < 544; x += 20)
      gfx_rect(x - 1, y - 1, 2, 2, 0x30343c);
  for (int i = s[7] - 1; i >= 0; i--) {
    int cell = s[16 + i], x = 24 + 20 * (cell % 26), y = 60 + 20 * (cell / 26);
    if (i) {
      unsigned color = shade(accent, 100 - 65 * i / s[7]);
      gfx_rect(x + 1, y + 1, 18, 18, color);
    } else {
      gfx_rect(x, y, 20, 20, WHITE);
      int dx = s[8] == 0 ? 1 : s[8] == 2 ? -1 : 0;
      int dy = s[8] == 1 ? 1 : s[8] == 3 ? -1 : 0;
      for (int side = -1; side <= 1; side += 2)
        gfx_rect(x + 8 + dx * 4 + dy * 5 * side,
                 y + 8 + dy * 4 + dx * 5 * side, 4, 4, BLACK);
    }
  }
  if (s[11] >= 0) {
    int x = 34 + 20 * (s[11] % 26), y = 70 + 20 * (s[11] / 26);
    gfx_rect(x - 9, y - 9, 18, 18, shade(accent, 35));
    gfx_rect(x - 6, y - 6, 12, 12, accent);
    gfx_rect(x - 4, y - 4, 4, 4, WHITE);
  }
  score(s, accent, "Pause");
  char length[12];
  gfx_text(574, 295, 17, 2, GREY, 200, "LENGTH");
  snprintf(length, sizeof length, "%d", s[7]);
  gfx_text(573, 334, 33, 2, WHITE, 200, length);
  game_hint(d, "Turn left or right   ·   Eat the red squares   ·   Back for apps");
}
