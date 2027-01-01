#pragma once

// Screen coordinates and scoring share integer degrees, clockwise from noon.
static float orbit_x[360], orbit_y[360];
static void orbit_dot(int angle, int radius, int size, unsigned color) {
  int i = (angle + 360) % 360;
  int x = (int)(284.5f + orbit_x[i] * radius);
  int y = (int)(240.5f + orbit_y[i] * radius);
  gfx_rect(x - size / 2, y - size / 2, size, size, color);
}

static void draw_orbit(Deck *d, const int32_t *s, unsigned accent) {
  if (!orbit_x[90]) {
    for (int i = 0; i < 360; i++) {
      double a = i * (6.283185307179586 / 360);
      orbit_x[i] = (float)sin(a);
      orbit_y[i] = (float)-cos(a);
    }
  }
  const int ring = s[7], angle = s[8], target = s[10], span = s[15];
  const int r = 154 - ring * 34, done = s[0] >= 4, stopped = s[11] > 0;
  const int aligned = (angle - target + 360 + span) % 360 <= 2 * span;
  for (int j = 0; j < 3; j++) {
    int radius = 154 - 34 * j;
    for (int i = 0; i < 360; i += 2) {
      int tick = i % 10 == 0;
      orbit_dot(i, radius, tick ? 5 : 2, j == ring ? (tick ? GREY : 0x666c77) : EDGE);
    }
    if (j < ring) {
      for (int i = -6; i <= 6; i++)
        orbit_dot(s[16+j]+i, radius, 7, s[19+j] ? shade(accent, 70) : 0x60636b);
    }
  }
  // Leave a gap down the center of the white gate for the moving marker.
  for (int i = -span; i <= span; i++) {
    orbit_dot(target+i, r-12, 4, WHITE);
    orbit_dot(target+i, r+12, 4, WHITE);
  }
  for (int j = -12; j <= 12; j += 3) {
    orbit_dot(target-span, r+j, 4, WHITE);
    orbit_dot(target+span, r+j, 4, WHITE);
  }
  for (int i = 24; i > 6; i--)
    orbit_dot(angle-i, r, 6, shade(accent, 8 + (24-i)*3));
  for (int i = -6; i <= 6; i++) orbit_dot(angle+i, r, 12, accent);
  orbit_dot(angle, r, 5, WHITE);
  char text[32];
  if (stopped) {
    if (s[12]) snprintf(text, sizeof text, "+%d", s[12]);
    else snprintf(text, sizeof text, "MISS");
  } else snprintf(text, sizeof text, "%02d", ring+1);
  gfx_aligned(207, 247, stopped ? 39 : 56, 2, stopped && !s[12] ? GREY : WHITE, 154, text, 1);
  if (stopped && s[12]) snprintf(text, sizeof text, "%+d ms", s[13]);
  else snprintf(text, sizeof text, "%s", stopped ? "OFF TARGET" :
                aligned ? "PRESS" : ring == 0 ? "OUTER" : ring == 1 ? "MIDDLE" : "INNER");
  gfx_aligned(213, 273, 16, 2, aligned ? accent : GREY, 142, text, 1);
  score(s, accent, stopped ? "Locked" : "Stop");
  for (int i = 0; i < 3; i++) {
    const char *label = i == 0 ? "OUTER" : i == 1 ? "MIDDLE" : "INNER";
    int y = 287 + 29*i;
    gfx_text(574, y, 16, 2, i == ring && !done ? WHITE : GREY, 110, label);
    if (s[19+i] >= 0) snprintf(text, sizeof text, "%04d", s[19+i]);
    else snprintf(text, sizeof text, "%s", i == ring ? "LIVE" : "----");
    gfx_aligned(686, y, 17, 2, s[19+i] > 0 || i == ring ? accent : EDGE, 86, text, 2);
  }
  if (done)
    gfx_aligned(26, 459, 18, 2, WHITE, 748, "Press to play again", 1);
  else game_hint(d, "Press when the red arc enters the white target");
}
