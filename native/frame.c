#include "blood_wave.h"
#include "deck.h"
#include "games.h"
#include "graphics.h"
#include <ctype.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

static void upper(char *s, const char *input) {
  for (; *input; input++)
    *s++ = toupper((unsigned char)*input);
  *s = 0;
}
static const char *neighbor(App *a, int offset) {
  Channel *row = &a->rows[(a->index + a->count + offset) % a->count];
  return !strcmp(a->id, "relay") || !strcmp(a->id, "skydive") ? row->label
                                                              : row->title;
}
static void wrap(char *s, const char **slots) {
  const int ids[] = {3, 16, 4};
  for (int i = 0; i < 3; i++) {
    slots[ids[i]] = s;
    if (strlen(s) <= 36 || i == 2)
      break;
    int n = 36;
    int min = (int)strlen(s) - (2 - i) * 36;
    if (min < 12)
      min = 12;
    while (n > min && s[n] != ' ')
      n--;
    if (s[n] != ' ') {
      n = 36;
      while (n > 0 && ((unsigned char)s[n] & 192) == 128)
        n--;
    }
    if (s[n] == ' ') {
      s[n] = 0;
      s += n + 1;
    } else {
      memmove(s + n + 1, s + n, strlen(s + n) + 1);
      s[n] = 0;
      s += n + 1;
    }
  }
}
static void tokens(Deck *d, Channel *c, int x, int y, int accent) {
  int percent = -1;
  for (int i = 0; i < 3; i++) {
    int n, end = 0;
    if (sscanf(c->metric[i], "%3d%% context%n", &n, &end) == 1 &&
        end && !c->metric[i][end] && n >= 0 && n <= 100) {
      percent = n;
      break;
    }
  }
  int ms = relay_working(d) ? (int)((int64_t)(d->now * 1000) % 3000) : -1;
  int32_t colors[288];
  if (shell_tokens(percent, ms, accent, colors, 288) != 288) return;
  for (int i = 0; i < 288; i++)
    gfx_rect(x + 2 + i / 6 * 15, y + 4 + i % 6 * 15, 11, 11, colors[i]);
}

static void standby(Deck *d) {
  int32_t points[3208];
  int ms = (int)((int64_t)(d->now * 1000) % 60000);
  gfx_begin(0x08090b);
  unsigned n = shell_rain(ms, d->db->accent, points, 3208);
  if (n >= 8 && n <= 3208) {
    for (unsigned i = 8; i + 3 < n; i += 4)
      gfx_mono_glyph(points[i], points[i+1], points[i+2], points[i+3]);
    if (d->dash) gfx_dash(d->pose, 400, 132, DASH_CLOCK, d->db->accent);
    else for (int i = 0; i < 8; i += 4)
      gfx_slash(points[i], points[i+1], points[i+2], points[i+3], points[i+3]/2, d->db->accent);
  }
  char clock[24], status[40] = "";
  const char *period = deck_clock(d, clock, sizeof clock);
  int center = *period ? 372 : 400;
  int width = gfx_aligned(center - 270, 288, 128, 2, 0xf6f6f5, 540, clock, 1);
  if (*period)
    gfx_aligned(center + width / 2 + 10, 287, 32, 2, 0xb7bac2, 50, period, 0);
  if (d->card.total) snprintf(status,sizeof status,"%d NEW",d->card.total);
  else if (d->uptime) strcpy(status,"UPTIME");
  else if (d->asleep >= 0 && hint_strength(d)) strcpy(status,"Turn to wake");
  if (*status) gfx_aligned(210, 350, 19, 2,
      d->card.total ? d->db->accent : d->uptime ? 0x909198 : hint_color(d,0x909198),
      380, status, 1);
  gfx_end();
}

void frame(Deck *d, double fps) {
  d->title_next = 0;
  if (!d->menu && !d->settings && d->db->apps[d->active].visual == 4 &&
      !strcmp(channel(d)->id, "clock")) {
    standby(d);
    return;
  }
  if (game_draw(d, fps)) return;
  if (d->mirror == 2 && d->video_pixels && !d->menu && !d->settings) {
    gfx_begin(0);
    gfx_video(d->video_pixels, d->video_width, d->video_height, d->video_revision);
    if (*d->note) {
      gfx_rect(220, 403, 360, 44, 0x0b0c0e);
      gfx_aligned(226, 433, 20, 1, 0xffffff, 348, d->note, 1);
    }
    gfx_end();
    return;
  }
  int32_t v[26] = {0}, commands[512] = {0};
  values(d, v);
  int relay = !strcmp(d->db->apps[d->active].id, "relay");
  v[22] = d->eye_ms;
  v[23] = d->eye_dx;
  v[21] = d->live && d->duration > 0
              ? (int)((int64_t)d->elapsed * 1000 / d->duration) : -1;
  App *app = &d->db->apps[d->active];
  Channel *c = channel(d);
  char name[70], label[242], counter[40] = "", level[20], notice[30] = "",
                             prompt[112], clock[20];
  char elapsed[20], duration[20];
  const char *s[104];
  for (int i = 0; i < 104; i++)
    s[i] = "";
  upper(name, d->settings ? "Settings" : d->menu ? "Apps" : app->name);
  upper(label, c->label);
  int n = d->menu ? v[17] : v[6], at = d->menu ? d->highlight : v[5];
  if (n > 0)
    snprintf(counter, sizeof counter, "%02d / %02d", at + 1, n);
  if (d->card.total)
    snprintf(notice, sizeof notice, "%d NEW", d->card.total);
  s[0] = name;
  s[1] = counter;
  s[2] = label;
  s[3] = c->title;
  s[4] = app->detail && *c->description ? c->description : c->subtitle;
  s[5] = c->status;
  for (int i = 0; i < 3; i++)
    s[6 + i] = c->metric[i];
  if (c->level >= 0) {
    s[6] =
        c->flags & 2 ? (c->on ? "Playing" : "Paused") : (c->on ? "On" : "Off");
    snprintf(level, sizeof level, "%d%%", c->level);
    s[7] = level;
  }
  if (v[6] > 1) {
    s[9] = d->live ? d->previous : neighbor(app, -1);
    s[10] = d->live ? d->next : neighbor(app, 1);
  }
  s[11] = app->detail     ? "Back"
          : c->level >= 0 ? "Adjust"
          : c->flags & 1  ? "Focus"
                          : "Details";
  if (c->flags & 2) {
    s[9] = "Previous";
    s[10] = "Next";
    s[11] = c->on ? "Pause" : "Play";
    if (c->metric[2][0])
      for (int i = 0; i < 3; i++) s[6+i] = c->metric[i];
    if (!strcmp(app->id, "spotify")) {
      s[2] = c->on ? "PLAYING" : "PAUSED";
      snprintf(elapsed, sizeof elapsed, "%d:%02d", d->elapsed / 60, d->elapsed % 60);
      snprintf(duration, sizeof duration, "%d:%02d", d->duration / 60, d->duration % 60);
      s[17] = elapsed;
      s[18] = duration;
    }
    if (!strcmp(app->id, "video") && c->level < 0 && !strcmp(c->label, "Mac media keys"))
      s[11] = "Play / Pause";
  }
  if (d->live && !strcmp(app->id, "video")) {
    s[5] = d->mirror ? "Loading video  ·  Back to cancel" :
             c->flags & 1 ? "Click to watch  ·  Hold for Mac playback" :
             !strcmp(c->label,"Mac media keys") ? "Turn to skip  ·  Click to play or pause" :
             "Turn to seek  ·  Click to play or pause";
    if (!d->mirror && !(c->flags & 64)) s[5] = "";
  }
  if (app->visual == 2)
    s[11] = "Launch";
  if (app->visual == 4) {
    const char *period = deck_clock(d, clock, sizeof clock);
    size_t len = strlen(clock);
    if (*period) snprintf(clock + len, sizeof clock - len, " %s", period);
    s[15] = clock;
    if (d->uptime) {
      s[2] = "UPTIME";
      s[3] = "Time since boot";
      s[4] = "Connect a bridge to set local time";
    }
    s[11] = d->asleep >= 0 ? "Turn to wake" : "Quiet mode";
  }
  if (app->visual == 5) {
    s[4] = "Use the simulator for camera capture";
    s[11] = "Back for apps";
  }
  if (!d->live && (!strcmp(app->id, "video") || !strcmp(app->id, "spotify") ||
      !strcmp(app->id, "relay") || !strcmp(app->id, "mac")))
    s[11] = "Apps";
  if (!strcmp(app->id, "spotify") && (c->flags & 1) && d->live)
    s[11] = !strncmp(c->id, "section:", 8) ? "Open" :
            !strncmp(c->id, "pick:", 5) ? "Play" : "Start";
  if (app->visual == 3 && d->live && !(c->flags & 2)) {
    if (!strcmp(c->id,"starting")) s[11] = "Starting playback…";
    else if (!strcmp(c->metric[0],"back") || !strcmp(c->title,"Back to library")) s[11] = "Back";
    else if (!strcmp(c->label,"Now playing")) s[11] = "Player";
    else if (!strcmp(c->label,"Resume")) s[11] = "Resume";
    if (v[6] > 1) { s[9] = "Previous"; s[10] = "Next"; }
  }
  if (!strcmp(app->id, "mac") && d->live) {
    s[5] = c->level < 0 ? "Turn to switch  ·  Hold for volume"
           : app->detail ? "Turn for volume  ·  Hold to mute"
                         : "Press to adjust  ·  Hold to mute";
    s[11] = c->level < 0 ? "Switch" : app->detail ? "Done" : "Adjust";
    if (c->level >= 0) {
      s[4] = c->on ? level : "Muted";
      s[8] = "";
      v[19] = 2;
    }
  }
  if (!strcmp(app->id, "relay") && !strncmp(c->id, "agent:", 6))
    s[11] = app->detail ? "Close" : "Usage";
  s[12] = d->note;
  s[13] = d->menu            ? "NATIVE"
          : app->visual == 4 ? "LOCAL"
          : !d->connected    ? "OFFLINE"
          : d->live          ? "LIVE"
          : app->visual == 6 ? "MCP"
                             : "LOCAL";
  s[14] = notice;
  char delay[32], brightness[40];
  if (d->settings) {
    s[13] = "SYSTEM";
    s[14] = "";
    s[85] = "Bridge";
    s[86] = "Brightness";
    s[87] = "Microphone";
    s[88] = "Stand-by delay";
    s[89] = "Dial direction";
    s[90] = "Frame counter";
    s[91] = "Restore Spotify";
    s[92] = d->peer < 0 ? "Offline" : d->bluetooth ? "Bluetooth" : "USB";
    int light = d->adjusting ? d->candidate : d->brightness;
    if (light) snprintf(brightness, sizeof brightness, "%d%%", light * 10);
    else if (d->measured > 0)
      snprintf(brightness, sizeof brightness, "Auto · %d%%", d->measured);
    else strcpy(brightness, "Auto");
    s[93] = d->light_pending ? "Applying…" : brightness;
    s[94] = d->mic == 1 ? "Idle" : d->mic == 2 ? "In use" : "Unknown";
    int sec = idle_seconds(d);
    if (sec) snprintf(delay, sizeof delay, "%d sec%s", sec, d->idle_choice ? "" : " (auto)");
    else snprintf(delay, sizeof delay, "%s", d->idle_choice ? "Off" : "Off (auto)");
    s[95] = delay;
    s[96] = d->reverse ? "Reversed" : "Standard";
    s[97] = d->hud ? "On" : "Off";
    s[98] = "USB guide";
    s[11] = d->adjusting ? "Turn to adjust · Press to save"
          : d->row == 2 ? "Capture status only"
          : d->row == 6 ? "Press for restore instructions"
          : d->row == 0 ? "Press for connection details"
                        : "Press to change · Back to apps";
  } else if (d->menu) {
    if (d->standalone) s[20 + d->db->count] = "Settings";
    for (int i = 0; i < d->db->count; i++)
      s[20 + i] = d->db->apps[i].name;
    s[11] = "Press to open · Hold for FPS";
  } else if (app->visual == 6) {
    s[14] = "";
    s[4] = "";
    if (d->card.count) {
      upper(label, d->card.source);
      strcpy(prompt, d->card.prompt);
      wrap(prompt, s);
      for (int i = 0; i < d->card.count; i++)
        s[100 + i] = d->card.choices[i];
      s[11] = "Turn to select   ·   Press to send";
    } else {
      s[2] = "AGENT INBOX";
      s[3] = d->connected ? "All caught up." : "Waiting for bridge";
      s[4] = "Questions from your agents will appear here.";
      s[11] = "Apps";
    }
  }
  // Slot 11 is the touch action in an app, but instructions in the shell.
  // Keep actionable labels and live telemetry when the help fades away.
  int guide = d->menu || d->settings || app->visual == 6 ||
              (app->visual == 4 && d->asleep >= 0);
  int status_hint = v[11] & 64;
  v[24] = (int)strlen(s[13]);
  v[25] = !strcmp(app->id, "video") ? 190 : !strcmp(app->id, "spotify") ? 222 : 247;
  unsigned count = shell_layout(v, 26, commands, 512);
  if (!count || count > 64) {
    d->quit = 1;
    return;
  }
  // Only the entrance and dial movement need a rotating quad. At rest
  // use the original Blood header commands, including the staggered blink.
  int spinning = d->dash && d->spinning;
  gfx_begin(0x0b0c0e);
  for (unsigned i = 0; i < count; i++) {
    const int32_t *a = &commands[8 * i];
    int x = a[1], y = a[2], w = a[3], h = a[4], color = a[5];
    switch (a[0]) {
    case 1:
      gfx_rect(x, y, w, h, color);
      break;
    case 2:
      if ((a[7] == 11 && guide) || (a[7] == 5 && status_hint)) {
        if (!hint_strength(d)) break;
        color = hint_color(d, color);
      }
      if (a[7] == 3 && v[12] == 3 && !d->settings && !d->menu) {
        double delay = gfx_marquee(x,y,h,color,w,s[3],a[6] & 4,d->now - d->title_since);
        if (delay > 0) d->title_next = d->now + delay;
      } else if ((unsigned)a[7] < 104 && s[a[7]][0])
        gfx_aligned(x, y, h, a[6] & 3, color, w, s[a[7]], a[6] >> 2);
      break;
    case 3:
      if (relay) tokens(d, c, x, y, color);
      else gfx_wave(x, y, w, h, color, d->now, v[5], d->db->strands);
      break;
    case 4:
      gfx_orb(x, y, w, color, d->now, v[5]);
      break;
    case 5: {
      int which = a[7];
      if ((unsigned)which >= 3) break;
      const char *key = c->metric[which];
      int slot = sleeve_slot(d,key);
      if (!which && d->live && d->cover_used == ART_BYTES)
        gfx_cover(x,y,w,d->cover,d->cover_revision,0,0);
      else if (slot >= 0 && d->sleeves[slot].used == ART_BYTES)
        gfx_cover(x,y,w,d->cover + slot*ART_BYTES,d->sleeves[slot].revision,slot%4+1,which);
      else {
        gfx_sleeve(x,y,w,key,which);
      }
      break;
    }
    case 8:
      gfx_switch(x, y, w, color, a[6], a[7],
                 d->cover_used == art_bytes(d) ? d->cover : NULL, d->cover_revision,
                 a[7] == atoi(c->metric[1]) - 1, art_bytes(d) == GRID72_BYTES ? 2 : !!(v[11] & 128));
      break;
    case 7: {
      int index = a[7] - 20;
      if (index >= 0 && index < v[17] && index < 65) {
        const char *id = index == d->db->count ? "settings" : d->db->apps[index].id;
        gfx_tile(x, y, w, h, color, a[6], id, s[a[7]]);
      }
      break;
    }
    case 6:
      if (!spinning) gfx_slash(x, y, w, h, a[6], color);
      break;
    }
  }
  if (spinning) gfx_dash(d->pose, 57, 38, DASH_HEADER, d->db->accent);
  if (d->hud) {
    char stat[32];
    snprintf(stat, sizeof stat, "%.1f FPS", fps);
    gfx_rect(631, 0, 169, 23, 0x292b30);
    gfx_text(660, 17, 15, 2, 0xffffff, 135, stat);
  }
  gfx_end();
}
