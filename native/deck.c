// Decode the trusted USB stream into a bounded staging catalog. Publish only
// complete snapshots, so the wheel stays usable throughout a rebuild.
#include "deck.h"
#include "games.h"
#include "blood_wave.h"
#include <stdarg.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <limits.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>

// Keep bridge minutes and elapsed uptime unchanged. Only wall time uses AM/PM.
const char *deck_clock(const Deck *d, char *digits, size_t size) {
  int hour = d->clockMinute / 60, minute = d->clockMinute % 60;
  if (d->uptime) {
    snprintf(digits, size, "%02d:%02d", hour, minute);
    return "";
  }
  snprintf(digits, size, "%d:%02d", (hour + 11) % 12 + 1, minute);
  return hour < 12 ? "AM" : "PM";
}

static Catalog *pending;
static int loading, rows, total;
// Never let a stalled companion block hardware input. Records are small,
// and a short socket write invalidates this session rather than its framing.
void deck_send(Deck *d, const char *format, ...) {
  if (d->standalone && (d->peer < 0 || d->broken))
    return;
  va_list args;
  va_start(args, format);
  if (!d->standalone)
    vprintf(format, args);
  else {
    char buf[1024];
    int n = vsnprintf(buf, sizeof buf, format, args);
    if (n < 0 || (size_t)n >= sizeof buf ||
        send(d->peer, buf, n, MSG_DONTWAIT) != n)
      d->broken = 1;
  }
  va_end(args);
}
static char *part(char **rest) {
  char *s = strsep(rest, "\t");
  return s ? s : "";
}
static int number(char **rest) {
  char *str = part(rest), *end;
  long n = strtol(str, &end, 10);
  return !*str || *end || n < -1 || n > 10000000 ? -2 : (int)n;
}
#define READ(dest)                                                             \
  do {                                                                         \
    const char *s = part(&p);                                                  \
    if (strlen(s) >= sizeof(dest))                                             \
      return 0;                                                                \
    strcpy(dest, s);                                                           \
  } while (0)
static int parse_row(Channel *r, char *p) {
  READ(r->id);
  READ(r->label);
  READ(r->title);
  READ(r->subtitle);
  READ(r->description);
  READ(r->status);
  r->level = number(&p);
  r->step = number(&p);
  r->on = number(&p);
  r->flags = number(&p);
  for (int i = 0; i < 3; i++)
    READ(r->metric[i]);
  return r->id[0] && r->level >= -1 && r->level <= 100 && r->step > 0 &&
         r->step <= 100 && (unsigned)r->on < 2 && (r->flags & ~115) == 0 && !p;
}
void release_catalog(Catalog *db) {
  if (db)
    for (int i = 0; i < 64; i++)
      free(db->apps[i].rows);
  free(db);
}
int position(Deck *d, const char *id) {
  if (d->db)
    for (int i = 0; i < d->db->count; i++)
      if (!strcmp(d->db->apps[i].id, id))
        return i;
  return -1;
}
static void notify(Deck *d, const char *s) {
  snprintf(d->note, sizeof d->note, "%s", s);
  d->expiry = d->now + 2.2;
  d->dirty = 1;
}
// Only local physical controls can change these preferences. No catalog or
// bridge text is accepted as a filename, action or saved value.
#ifndef PREFS_PATH
#define PREFS_PATH "/var/blood-thing/preferences"
#endif
int idle_seconds(Deck *d) {
  static const int delays[] = {0, 30, 90, 300, 0};
  return d->idle_choice ? delays[d->idle_choice] : d->db->idle;
}
void load_preferences(Deck *d) {
  int fd = open(PREFS_PATH, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
  if (fd < 0) return;
  unsigned char b[6];
  ssize_t n = read(fd, b, sizeof b);
  close(fd);
  if (!((n == 4 && b[0] == 1) || (n == 5 && b[0] == 2 && b[4] <= 10)) ||
      b[1] > 4 || b[2] > 1 || b[3] > 1) return;
  if (n == 5) d->brightness = b[4];
  d->idle_choice = b[1];
  d->reverse = b[2];
  d->hud = b[3];
}
void save_preferences(Deck *d) {
  if (!d->standalone) return;
  char path[] = PREFS_PATH ".XXXXXX";
  unsigned char b[] = {2, d->idle_choice, d->reverse, d->hud, d->brightness};
  int fd = mkstemp(path);
  if (fd >= 0) {
    int ok = write(fd, b, sizeof b) == sizeof b && fsync(fd) == 0;
    if (!close(fd) && ok && !rename(path, PREFS_PATH)) return;
    unlink(path);
  }
  notify(d, "Could not save preferences");
}
// Separate from the sleep clock: game simulation and live data are not input.
void show_hints(Deck *d) {
  d->hints_at = d->now;
  d->dirty = 1;
}
int hint_strength(const Deck *d) {
  double age = d->now - d->hints_at;
  if (age <= 3.0) return 255;
  if (age >= 3.2) return 0;
  return (int)((3.2 - age) * 1275);
}
unsigned hint_color(const Deck *d, unsigned rgb) {
  unsigned strength = hint_strength(d), color = 0;
  for (int shift = 0; shift <= 16; shift += 8) {
    unsigned fg = (rgb >> shift) & 255, bg = (0x0b0c0e >> shift) & 255;
    color |= ((fg * strength + bg * (255 - strength)) / 255) << shift;
  }
  return color;
}
#include "../apps/video/player.h"

static void stop_video(Deck *d) {
  cast_free(d);
  d->mirror = d->video_bytes = d->video_total = 0;
  d->video_pixels = NULL;
}
static void show_settings(Deck *d) {
  stop_video(d);
  deck_send(d, "COVER\n");
  d->settings = 1;
  d->row = d->menu = d->adjusting = 0;
  d->status_at = 0;
  d->note[0] = 0;
}
static void select_app(Deck *d, int index, int covered) {
  if (!d->db || index < 0 || index >= d->db->count)
    return;
  stop_video(d);
  d->title_since = d->now;
  d->active = d->highlight = index;
  d->menu = d->live = d->seq = 0;
  d->cover_used = d->media_until = 0;
  d->dirty = 1;
  d->note[0] = 0;
  d->changed = d->now;
  if (covered) deck_send(d, "COVER\n");
  else deck_send(d, "OPEN\t%s\n", d->db->apps[index].id);
}
void open_app(Deck *d, int index) {
  show_hints(d);
  select_app(d, index, 0);
}
static void clear_remote(Deck *d) {
  stop_video(d);
  d->icon_key[0] = 0;
  memset(d->sleeves, 0, sizeof d->sleeves);
  d->connected = d->live = 0;
  d->remote = (Channel){0};
  d->cover_used = d->media_until = 0;
  d->remoteCount = d->remoteIndex = 0;
  d->card = (Card){0};
  d->answerAt = d->expiry = 0;
  memset(d->previous, 0, sizeof d->previous);
  memset(d->next, 0, sizeof d->next);
  memset(d->note, 0, sizeof d->note);
  d->dirty = 1;
}
// A bridge may attach while the user is already turning the dial. Match
// the selected tile by ID even if the new catalog changes its position.
static int tile_index(Deck *d, Catalog *old) {
  if (d->standalone && d->highlight == old->count) return d->db->count;
  if (d->highlight >= 0 && d->highlight < old->count) {
    int i = position(d, old->apps[d->highlight].id);
    if (i >= 0) return i;
  }
  return 0;
}

// Restore resident rows after an attached client replaces the catalog.
// Never keep host-provided labels, outstanding answers or partial transfers.
void deck_offline(Deck *d) {
  release_catalog(pending);
  pending = NULL;
  loading = rows = total = 0;
  d->seq = d->broken = d->hostTime = 0;
  clear_remote(d);
  if (d->local && d->db != d->local) {
    Catalog *old = d->db;
    d->db = d->local;
    int index = position(d, old->apps[d->active].id);
    d->active = index >= 0 ? index : 0;
    d->highlight = d->menu ? tile_index(d, old) : d->active;
    d->asleep = -1;
    input_hold_ms(d->db->hold);
    release_catalog(old);
  }
  d->dirty = 1;
}
static int complete(void) {
  return !loading || rows == pending->apps[loading - 1].count;
}
// MEDIA1 uses exactly 24 complete base64 blocks, no padding. Stale or
// interrupted transfers never become visible and never block input.
static int digit64(unsigned char c) {
  if (c >= 'A' && c <= 'Z') return c - 'A';
  if (c >= 'a' && c <= 'z') return c - 'a' + 26;
  if (c >= '0' && c <= '9') return c - '0' + 52;
  return c == '+' ? 62 : c == '/' ? 63 : -1;
}
static unsigned icon_bytes(const char *key) {
  return !strncmp(key, "icons-g-h-", 10) ? GRID72_BYTES : ART_BYTES;
}
unsigned art_bytes(const Deck *d) {
  return !strcmp(d->db->apps[d->active].id, "mac") ? icon_bytes(d->remote.metric[2]) : ART_BYTES;
}
int sleeve_slot(const Deck *d, const char *key) {
  if (!*key) return -1;
  for (int i = 0; i < SLEEVE_COUNT; i++)
    if (!strcmp(d->sleeves[i].id, key)) return i;
  return -1;
}
// SHELF2 uses the otherwise unused neighbor captions for two prefetch IDs.
// Player mode also carries its album ID in the first metric.
static int visible_sleeve(const Deck *d, const Channel *row, const char *key) {
  if (row->flags & 2) return !strcmp(row->metric[0],key);
  return !strcmp(d->previous,key) || !strcmp(d->next,key) ||
         !strcmp(row->metric[0],key) || !strcmp(row->metric[1],key) || !strcmp(row->metric[2],key);
}
static void request_sleeves(Deck *d, const Channel *row) {
  const char *keys[] = { row->metric[0], row->metric[1], row->metric[2], d->previous, d->next };
  for (int i = 0; i < ((row->flags & 2) ? 1 : 5); i++) {
    const char *key = keys[i];
    if (strncmp(key,"lp-",3) || strlen(key) != 27 ||
        strspn(key+3,"0123456789abcdef") != 24) continue;
    int slot = sleeve_slot(d,key);
    if (slot >= 0) {
      if (d->sleeves[slot].used == ART_BYTES) {
        d->sleeves[slot].requested = d->now;
        continue;
      }
      if (d->now - d->sleeves[slot].requested < 3) continue;
    } else {
      for (int j = 0; j < SLEEVE_COUNT; j++) {
        if (!d->sleeves[j].id[0]) { slot = j; break; }
        if (!visible_sleeve(d,row,d->sleeves[j].id) &&
            (slot < 0 || d->sleeves[j].requested < d->sleeves[slot].requested)) slot = j;
      }
    }
    if (slot < 0) continue;
    struct Sleeve *s = &d->sleeves[slot];
    memcpy(s->id, key, 28);
    s->used = 0;
    s->requested = d->now;
    deck_send(d, "SLEEVE\t%s\n", key);
  }
  // A canceled download should be requested again on immediate reversal.
  for (int i = 0; i < SLEEVE_COUNT; i++)
    if (d->sleeves[i].used != ART_BYTES && !visible_sleeve(d,row,d->sleeves[i].id))
      d->sleeves[i].id[0] = 0;
}
static void artwork(Deck *d, char *p) {
  const char *id = part(&p);
  int offset = number(&p);
  if (!d->live || !d->connected || d->menu || d->settings || !p ||
      strlen(p) != 2304 || offset < 0 || (unsigned)offset > art_bytes(d) - 1728) return;
  int spotify = !strcmp(d->db->apps[d->active].id,"spotify");
  int mac = !strcmp(d->db->apps[d->active].id,"mac");
  int slot = spotify && visible_sleeve(d,&d->remote,id)
             ? sleeve_slot(d,id) : -1;
  if (slot < 0 && !(spotify && !strcmp(d->remote.id,id)) &&
      !(mac && !strncmp(id,"icons-",6) && !strcmp(d->remote.metric[2],id))) return;
  if (mac && !strcmp(id,d->icon_key)) return;
  unsigned *used = slot < 0 ? &d->cover_used : &d->sleeves[slot].used;
  if (offset && (unsigned)offset != *used) return;
  d->icon_key[0] = 0;
  if (slot < 0 && !offset) memset(d->sleeves, 0, sizeof d->sleeves);
  *used = offset;
  unsigned char *dst = d->cover + offset + (slot < 0 ? 0 : slot * ART_BYTES);
  for (int i = 0; i < 2304; i += 4) {
    int a=digit64(p[i]), b=digit64(p[i+1]), c=digit64(p[i+2]), e=digit64(p[i+3]);
    if ((a|b|c|e)<0) { *used=0; return; }
    *dst++ = (a<<2)|(b>>4);
    *dst++ = (b<<4)|(c>>2);
    *dst++ = (c<<6)|e;
  }
  *used += 1728;
  if (*used == art_bytes(d)) {
    if (slot >= 0) d->sleeves[slot].revision = d->cover_revision + 1;
    if (!strcmp(d->db->apps[d->active].id, "mac"))
      snprintf(d->icon_key, sizeof d->icon_key, "%s", id);
    d->cover_revision++;
    d->dirty = 1;
  }
}
// Only accept an opaque VP8 still from the paired bridge after a physical
// request. Limit both payload and decoded dimensions before allocating pixels.
static int video_packet(Deck *d, char *p) {
  static unsigned char compressed[65538], rgb[512*288*3];
  static void *lib;
  static int (*info)(const unsigned char *, size_t, int *, int *);
  static unsigned char *(*decode)(const unsigned char *, size_t, unsigned char *, size_t, int);
  int offset = number(&p), size = number(&p);
  if (!p || offset < 0 || size < (d->cast ? 4 : 32) || size > 87384 || (size & 3) ||
      offset >= size || (offset % 3072)) return 0;
  int chunk = (int)strlen(p);
  if (chunk != (size-offset > 3072 ? 3072 : size-offset)) return 0;
  if (!offset) {
    d->video_total = size;
    d->video_bytes = 0;
  }
  if (d->video_total != size || d->video_bytes != offset/4*3) return 0;
  for (int i=0; i<chunk; i+=4) {
    int last = offset+i+4 == size;
    int pad1 = last && p[i+2] == '=', pad2 = last && p[i+3] == '=';
    int a=digit64(p[i]), b=digit64(p[i+1]);
    int c=pad1 ? 0 : digit64(p[i+2]), e=pad2 ? 0 : digit64(p[i+3]);
    if ((a|b|c|e)<0 || (pad1 && !pad2)) return 0;
    compressed[d->video_bytes++] = (a<<2)|(b>>4);
    if (!pad1) compressed[d->video_bytes++] = (b<<4)|(c>>2);
    if (!pad2) compressed[d->video_bytes++] = (c<<6)|e;
  }
  if (offset+chunk != size) return 1;
  d->video_total=0;
  if (d->cast) return cast_append(d,compressed,d->video_bytes);
  if (memcmp(compressed,"RIFF",4) || memcmp(compressed+8,"WEBPVP8 ",8)) return 0;
  if (!lib) {
    lib = dlopen("libwebp.so.7", RTLD_LAZY | RTLD_LOCAL);
    if (!lib) return 0;
    info = dlsym(lib,"WebPGetInfo");
    decode = dlsym(lib,"WebPDecodeRGBInto");
  }
  int w, h;
  if (!info || !decode || !info(compressed,d->video_bytes,&w,&h) ||
      !((w == 512 && h == 288) || (w == 256 && h == 144)) ||
      !decode(compressed,d->video_bytes,rgb,sizeof rgb,w*3)) return 0;
  d->video_width=w;
  d->video_height=h;
  d->video_pixels=rgb;
  d->video_revision++;
  if (d->mirror == 1) d->note[0] = 0;
  d->mirror = 2;
  d->dirty = 1;
  deck_send(d,"MIRROR\tACK\n");
  return 1;
}

int record(Deck *d, char *p) {
  char *tag = part(&p);
  if (!strcmp(tag, "PING") && !p) {
    deck_send(d, "PONG\n");
    return 1;
  }
  if (!strcmp(tag, "Q")) {
    if (d->standalone)
      return 0; // Detach, never exit the standalone shell.
    d->quit = 1;
    return 1;
  }
  if (!strcmp(tag, "T")) {
    int minute = number(&p);
    if ((unsigned)minute >= 1440)
      return 0;
    if (!d->db)
      return 0;
    if ((minute != d->clockMinute || d->uptime) && !d->menu &&
        d->db->apps[d->active].visual == 4)
      d->dirty = 1;
    d->hostTime = 1;
    d->uptime = 0;
    d->clockMinute = minute;
    return 1;
  }
  if (!strcmp(tag, "B")) {
    release_catalog(pending);
    pending = calloc(1, sizeof *pending);
    if (!pending || number(&p) != 1)
      return 0;
    loading = rows = total = 0;
    pending->accent = strtoul(part(&p), NULL, 16) & 0xffffff;
    pending->hold = number(&p);
    pending->idle = number(&p);
    pending->strands = number(&p);
    pending->count = number(&p);
    return pending->count >= 4 && pending->count <= 64 &&
           pending->hold >= 200 && pending->hold <= 2000 &&
           (unsigned)pending->idle <= 86400 &&
           (unsigned)pending->strands <= 128;
  }
  if (pending) {
    if (!strcmp(tag, "A")) {
      if (!complete() || loading >= pending->count)
        return 0;
      App *a = &pending->apps[loading++];
      READ(a->id);
      READ(a->name);
      a->visual = number(&p);
      a->index = number(&p);
      a->count = number(&p);
      total += a->count;
      if (!a->id[0] || (unsigned)a->visual > 6 || a->count < 1 ||
          total > 4096 || a->count > 1024 ||
          (unsigned)a->index >= (unsigned)a->count)
        return 0;
      rows = 0;
      a->rows = calloc(a->count, sizeof(Channel));
      return a->rows != NULL;
    }
    if (!strcmp(tag, "R") && loading && !complete()) {
      App *a = &pending->apps[loading - 1];
      if (!parse_row(&a->rows[rows], p))
        return 0;
      rows++;
      return 1;
    }
    if (strcmp(tag, "END") || loading != pending->count || !complete())
      return 0;
    Catalog *old = d->db;
    d->db = pending;
    pending = NULL;
    int index = 0;
    if (old) {
      App *prev = &old->apps[d->active];
      index = position(d, prev->id);
      if (index < 0)
        index = 0;
      for (int i = 0; i < old->count; i++) {
        App *a = &old->apps[i];
        int b = position(d, a->id);
        if (b < 0)
          continue;
        App *next = &d->db->apps[b];
        for (int j = 0; j < next->count; j++)
          if (!strcmp(next->rows[j].id, a->rows[a->index].id))
            next->index = j;
      }
    }
    input_hold_ms(d->db->hold);
    d->asleep = -1;
    int menu = old && d->menu;
    int focus = menu ? tile_index(d, old) : index;
    select_app(d, index, menu || d->settings);
    d->menu = menu;
    d->highlight = focus;
    if (old)
      notify(d, "Apps updated");
    if (old != d->local)
      release_catalog(old);
    deck_send(d, "CATALOG\n");
    return 1;
  }
  if (!d->db)
    return 0;
  if (!strcmp(tag, "N")) {
    notify(d, part(&p));
    return 1;
  }
  if (!strcmp(tag, "S")) {
    int online = number(&p);
    if ((unsigned)online > 1 || p)
      return 0;
    d->connected = online;
    if (online) deck_send(d, "CAP\tMEDIA1\nCAP\tHINTS1\nCAP\tGRID14\nCAP\tSTREAM2\nCAP\tGRID72\nCAP\tSHELF1\nCAP\tSHELF2\n");
    d->dirty = 1;
    if (!d->connected)
      clear_remote(d);
    return 1;
  }
  if (!strcmp(tag,"VSTART") || !strcmp(tag,"VEOF") || !strcmp(tag, "V") || !strcmp(tag, "VEND")) {
    if (!d->mirror || !d->connected || !d->live || d->menu || d->settings ||
        strcmp(d->db->apps[d->active].id, "video")) return 1;
    if (!strcmp(tag,"VSTART")) {
      int fps=number(&p);
      int mode = !p ? CAST_LEGACY : !strcmp(p,"LIVE") ? CAST_LIVE :
                 !strcmp(p,"CLIP") ? CAST_CLIP : -1;
      if (mode < 0 || d->mirror != 1 || !cast_start(d, fps, mode)) {
        stop_video(d);
        deck_send(d,"MIRROR\tSTOP\n");
        notify(d,"Video decoder unavailable");
      }
    } else if (!strcmp(tag,"VEOF")) {
      if (d->cast && d->cast->mode != CAST_LIVE && d->cast->count) {
        d->cast->eof = 1;
        if (d->cast->next == d->cast->count) cast_ended(d);
      } else {
        stop_video(d);
        notify(d,"Video ended");
      }
    } else if (tag[1]) {
      stop_video(d);
      notify(d, part(&p));
    } else if (!video_packet(d,p)) {
      stop_video(d);
      deck_send(d,"MIRROR\tSTOP\n");
      notify(d,"Video frame unavailable");
    }
    return 1;
  }
  if (!strcmp(tag, "ART")) { artwork(d, p); return 1; }
  if (!strcmp(tag, "C")) {
    if (d->standalone && !d->connected)
      return 0;
    Card card = {0};
    card.total = number(&p);
    READ(card.id);
    READ(card.source);
    READ(card.prompt);
    for (int i = 0; i < 4; i++) {
      READ(card.choices[i]);
      if (card.choices[i][0]) {
        if (card.count != i)
          return 0;
        card.count++;
      }
    }
    if (p || card.total < 0 || card.total > 12 ||
        (!!card.total != !!card.count) || (!!card.count != !!card.id[0]))
      return 0;
    if (!strcmp(d->card.id, card.id) && d->card.cursor < card.count)
      card.cursor = d->card.cursor;
    else {
      d->answerAt = d->now + 0.35;
      if (card.count && !d->menu && !d->settings &&
          d->db->apps[d->active].visual == 6) show_hints(d);
    }
    d->card = card;
    d->dirty = 1;
    return 1;
  }
  if (!strcmp(tag, "D") || !strcmp(tag, "L")) {
    if (position(d, part(&p)) != d->active)
      return 1;
    if (tag[0] == 'L') {
      stop_video(d);
      d->cover_used = d->media_until = 0;
      d->live = 0;
      d->dirty = 1;
      return 1;
    }
    if (d->standalone && !d->connected)
      return 0;
    int seq = number(&p), cursor = number(&p), count = number(&p);
    if (seq ? seq != d->seq : d->now < d->media_until)
      return 1;
    if (count < 1 || count > 1024 || cursor < 0 || cursor >= count)
      return 0;
    READ(d->previous);
    READ(d->next);
    char *info = part(&p);
    Channel remote = {0};
    if (!parse_row(&remote, p))
      return 0;
    d->media_until = 0;
    if (!strcmp(d->db->apps[d->active].id, "mac")) {
      if (strcmp(d->remote.metric[2], remote.metric[2])) d->cover_used = 0;
      if (d->icon_key[0] && !strcmp(d->icon_key, remote.metric[2]))
        d->cover_used = icon_bytes(d->icon_key);
      d->db->apps[d->active].detail = !!(remote.flags & 32);
    } else if (strcmp(d->remote.id, remote.id)) d->cover_used = 0;
    d->duration = d->elapsed = 0;
    if (!strcmp(d->db->apps[d->active].id, "spotify")) {
      if (!d->live || strcmp(remote.id, d->remote.id) || strcmp(remote.title, d->remote.title) ||
          ((remote.flags ^ d->remote.flags) & 2)) {
        d->title_since = d->now;
        d->cover_used = 0;
      }
      request_sleeves(d,&remote);
      d->db->apps[d->active].detail = !!(remote.flags & 32);
      int m, s, end_m, end_s;
      if ((remote.flags & 2) &&
          sscanf(remote.metric[2], "%5d:%2d / %5d:%2d", &m, &s, &end_m, &end_s) == 4 &&
          m >= 0 && end_m >= 0 && (unsigned)s < 60 && (unsigned)end_s < 60) {
        d->duration = end_m * 60 + end_s;
        d->elapsed = m * 60 + s;
        if (d->elapsed > d->duration) d->elapsed = d->duration;
      }
    }
    if ((remote.flags & 64) && (!d->live || !(d->remote.flags & 64) ||
        strcmp(remote.status, d->remote.status))) show_hints(d);
    d->remote = remote;
    d->remoteIndex = cursor;
    d->remoteCount = count;
    d->live = 1;
    d->dirty = 1;
    if (*info)
      notify(d, info);
    return 1;
  }
  return 0;
}

Channel *channel(Deck *d) {
  App *a = &d->db->apps[d->active];
  return d->live ? &d->remote : &a->rows[a->index];
}
void values(Deck *d, int32_t *v) {
  App *a = &d->db->apps[d->active];
  Channel *c = channel(d);
  int inbox = a->visual == 6;
  v[4] = d->menu ? 1 : inbox ? 2 : 0;
  v[5] = inbox ? d->card.cursor : d->live ? d->remoteIndex : a->index;
  v[6] = inbox ? d->card.count : d->live ? d->remoteCount : a->count;
  v[7] = a->detail;
  v[8] = c->level;
  v[9] = c->step;
  v[10] = c->on;
  v[11] = c->flags | (d->live ? 4 : 0) | (v[0] == INPUT_TURN ? 8 : 0);
  v[12] = a->visual;
  if (!strcmp(a->id, "mac")) {
    v[12] = d->live && !a->detail ? 7 : 1;
    if (d->live) v[11] |= 64;
    if (!strncmp(c->metric[2], "icons-g-", 8)) v[11] |= 128;
  }
  if (!strcmp(a->id, "video")) {
    v[12] = 8;
    if (d->cast && d->mirror == 2) v[11] |= 256;
  }
  v[13] = d->db->accent;
  v[14] = d->card.total;
  v[15] = d->connected;
  v[16] = d->highlight;
  v[17] = d->db->count + d->standalone;
  v[18] = !!d->note[0];
  v[19] = c->level >= 0
              ? 2
              : !!c->metric[0][0] + !!c->metric[1][0] + !!c->metric[2][0];
  v[20] = d->active;
  if ((c->flags & 2) && c->metric[2][0]) v[19] = 3;
  if (d->settings) {
    v[4] = 3;
    v[5] = d->row;
    v[6] = 7;
    v[7] = d->adjusting;
    v[8] = d->candidate;
    v[14] = 0;
    v[15] = d->peer >= 0;
  }
}
void gesture(Deck *d, struct input_action e) {
  // The entrance is the only rotation. Once docked, glance with the encoder.
  if (d->intro) {
    d->intro = d->spinning = 0;
    memset(d->pose, 0, sizeof d->pose);
  }
  d->glance = e.kind == INPUT_TURN ? (e.value < 0) - (e.value > 0) : 0;
  if (e.kind != INPUT_TURN) show_hints(d);
  d->changed = d->now;
  d->dirty = 1;
  if (e.kind == INPUT_TURN && d->reverse)
    e.value = e.value == INT_MIN ? INT_MAX : -e.value;
  d->glance_at = d->now;
  d->eye_dx = 5 * d->glance;
  if (e.kind == INPUT_EXIT && d->native_only) {
    if (d->asleep >= 0) {
      open_app(d, d->asleep);
      d->asleep = -1;
    }
    show_settings(d);
    return;
  }
  if (e.kind == INPUT_EXIT) {
    d->quit = 1;
    return;
  }
  if (e.kind == INPUT_STANDBY && d->asleep < 0) {
    int index = position(d, "companion");
    if (index < 0) e.kind = INPUT_MENU;
    else {
      d->sleep_menu = d->menu || d->settings || index == d->active;
      d->sleep_focus = d->settings ? d->db->count : d->highlight;
      d->settings = d->adjusting = 0;
      d->asleep = d->active;
      open_app(d, index);
      return;
    }
  }
  if (d->asleep >= 0) {
    int index = d->asleep;
    d->asleep = -1;
    if (e.kind != INPUT_PRESET) {
      if (d->sleep_menu) {
        select_app(d, index, 1);
        d->menu = 1;
        d->highlight = d->sleep_focus;
      } else open_app(d, index);
      return;
    }
  }
  if (d->menu && e.kind == INPUT_HOLD) {
    d->hud = !d->hud;
    save_preferences(d);
    return;
  }
  if (!d->settings && !d->menu && game_event(d, e)) return;
  if (e.kind == INPUT_TURN) show_hints(d);
  int32_t v[21] = {e.kind, e.value, e.x, e.y}, r[6] = {0};
  values(d, v);
  if (shell_input(v, 21, r, 6) != 6) {
    d->quit = 1;
    return;
  }
  int code = r[0], arg = r[1];
  if (d->settings) {
    if (d->adjusting) {
      d->candidate = r[4];
      d->adjusting = r[3];
      if (code == 14 && d->candidate != d->brightness)
        d->light_pending = d->candidate + 1;
    }
    if (code == 4 || code == 5) {
      d->settings = 0;
      d->note[0] = 0;
      if (code == 5) open_app(d, arg - 1);
      else { d->menu = 1; d->highlight = d->db->count; }
      return;
    }
    d->row = r[2];
    d->note[0] = 0;
    if (code == 13) {
      if (arg == 0) notify(d, "Bluetooth preferred · USB fallback");
      else if (arg == 1) {
        if (d->light_pending) notify(d, "Applying brightness…");
        else {
          d->adjusting = 1;
          d->candidate = d->brightness;
        }
      }
      else if (arg == 2) notify(d, "Status only · No audio recorded here");
      else if (arg == 6) notify(d, "./install restore · Backup required");
      else {
        if (arg == 3) d->idle_choice = (d->idle_choice + 1) % 5;
        if (arg == 4) d->reverse = !d->reverse;
        if (arg == 5) d->hud = !d->hud;
        save_preferences(d);
      }
    }
    return;
  }
  if (code == 5) {
    open_app(d, arg - 1);
    return;
  }
  if (code == 6 && d->mirror && e.kind == INPUT_BACK) {
    stop_video(d);
    deck_send(d,"MIRROR\tSTOP\n");
    d->note[0] = 0;
    return;
  }
  if (code == 6) {
    stop_video(d);
    deck_send(d, "COVER\n");
    d->menu = 1;
    d->highlight = d->active;
    return;
  }
  if (code == 7) {
    if (d->standalone && arg == d->db->count) show_settings(d);
    else open_app(d, arg);
    return;
  }
  if (code == 12) {
    open_app(d, position(d, "inbox"));
    return;
  }
  if (code == 8) {
    d->quit = 1;
    return;
  }
  if (d->menu) {
    if (code == 4)
      open_app(d, d->active);
    else
      d->highlight = r[2];
    return;
  }
  App *app = &d->db->apps[d->active];
  if (app->visual == 6) {
    if (code == 4) {
      d->menu = 1;
      d->highlight = d->active;
      return;
    }
    if (code == 11 && e.kind == INPUT_PRESS && d->connected &&
        d->now >= d->answerAt && arg >= 0 && arg < d->card.count) {
      deck_send(d, "ANSWER\t%s\t%d\n", d->card.id, arg);
      d->answerAt = d->now + 1.5;
      notify(d, "Sending…");
    }
    d->card.cursor = r[2];
    return;
  }
  if (!code)
    return;
  Channel *c = channel(d);
  if (!d->live && !strcmp(c->id, "offline") && (code == 2 || code == 3)) {
    notify(d, "Connect the Mac bridge");
    return;
  }
  if (d->live && d->connected) {
    if (!strcmp(app->id, "video") && !strcmp(c->id,"media")) {
      if (d->cast && (code == 1 || code == 2 || code == 3)) {
        if (code != 1 || arg) cast_control(d, code == 1 ? arg : 0);
        return;
      }
      if (e.kind == INPUT_PRESS && d->mirror != 2 && ((c->flags & 1) || d->mirror)) {
        if (!d->mirror) {
          d->mirror = 1;
          deck_send(d,"CAST\tSTART\n");
          notify(d,"Connecting to video…");
        } else if (!d->note[0]) notify(d,"Waiting for video…");
        return;
      }
      if (e.kind == INPUT_HOLD) code = 2;
    }
    deck_send(d, "EVENT\t%s\t%d\t%d\t%d\t%s\n", app->id, ++d->seq, code, arg,
              c->id);
    // Move the playhead or volume on the input frame. Only a matching
    // acknowledgement may replace it while the turn is in flight.
    if (c->flags & 2) {
      if ((c->flags & 16) && code == 1 && !strcmp(app->id,"spotify")) {
        c->level = r[4];
        snprintf(c->metric[1], sizeof c->metric[1], "%d%% vol", c->level);
        d->media_until = d->now + 2;
      }
      else if (code == 1 && !(c->flags & 48) && d->duration > 1 &&
               !strcmp(app->id, "spotify")) {
        int next = d->elapsed + arg * 5;
        d->elapsed = next < 0 ? 0 : next >= d->duration ? d->duration - 1 : next;
        d->media_until = d->now + 2;
      }
      if (!strcmp(app->id, "spotify") && (code == 3 || code == 4)) c->flags = (c->flags & ~16) | 32;
      return;
    }
    // Wait for the acknowledged page and title together. Never put an
    // optimistic title on the wrong application icon.
    if (!strcmp(app->id, "mac") && (code == 3 || r[2] != v[5])) return;
    if (!strcmp(app->id, "spotify") && code == 1) return;
    if (r[2] != v[5]) {
      // Optimistic neighboring label, never use it for authorizing a new
      // action.
      d->remoteIndex = r[2];
      if (!strcmp(app->id, "relay"))
        snprintf(c->label, sizeof c->label, "%s",
                 arg > 0 ? d->next : d->previous);
      else
        snprintf(c->title, sizeof c->title, "%s",
                 arg > 0 ? d->next : d->previous);
    }
  } else {
    app->index = r[2];
    if (code == 2 && c->flags & 1)
      notify(d, "Connect the Mac bridge");
  }
  app->detail = r[3];
  c->level = r[4];
  c->on = r[5];
}
int relay_working(Deck *d) {
  if (!d->live || strcmp(d->db->apps[d->active].id, "relay")) return 0;
  const char *s = channel(d)->status;
  return
         ((!strncmp(s, "Working", 7) && (!s[7] || s[7] == ' ')) ||
          (!strncmp(s, "Active", 6) && (!s[6] || s[6] == ' ')));
}

// At rest the menu and idle sessions keep their last buffer. Only schedule
// a redraw while the pose is changing, including the return to neutral.
static void eyes(Deck *d) {
  int t = (int)((int64_t)(d->now * 1000) % 13700);
  int blink = 180;
  const int beats[] = {4010, 8270, 8590, 12820};
  if (d->blink) blink = (int)(d->now * 1000) - 220;
  for (int i = 0; i < 4; i++) {
    int dt = t - beats[i];
    if (dt >= -100 && dt <= 165) blink = dt;
  }
  int dx = 0;
  if (d->glance && d->now >= d->glance_at && d->now - d->glance_at < 0.38) {
    int ms = (int)((d->now - d->glance_at) * 1000);
    dx = d->glance * (ms < 180 ? 5 : (380 - ms) / 40);
  }
  if (blink != d->eye_ms || dx != d->eye_dx) d->dirty = 1;
  d->eye_ms = blink;
  d->eye_dx = dx;
}

void tick(Deck *d, double now) {
  double before = d->now;
  int previous = hint_strength(d);
  int clock_face = !d->menu && !d->settings && d->db &&
                   d->db->apps[d->active].visual == 4;
  // Keep the rain moving in small steps without running standby at 60 Hz.
  if (clock_face && (int64_t)(now * 20) != (int64_t)(d->now * 20)) d->dirty = 1;
  d->now = now;
  if (!cast_tick(d)) {
    stop_video(d);
    deck_send(d,"MIRROR\tSTOP\n");
    notify(d,"Cannot decode video");
  }
  if (!clock_face || d->dash) eyes(d);
  if (d->dash) {
    if (!d->menu || d->settings || now >= 1.05 + d->intro_delay * .001) d->intro = 0;
    int boot = d->intro ? (int)(now * 1000) - d->intro_delay : -1;
    if (d->intro && boot < 0) boot = 0;
    int elapsed = (int)((int64_t)(now * 1000) - (int64_t)(before * 1000));
    int moving = shell_dash(boot, d->eye_ms,
                            0, elapsed, d->pose, 9);
    if (d->spinning || moving) d->dirty = 1;
    d->spinning = moving;
  }
  if (previous != hint_strength(d)) d->dirty = 1;
  if (d->note[0] && d->mirror != 1 && now >= d->expiry) {
    d->note[0] = 0;
    d->dirty = 1;
  }
  // Give the user a full idle interval to read a result. A poll of an
  // already idle session never counts as activity or revives faded hints.
  int busy = !d->menu && !d->settings && relay_working(d);
  if (busy || d->agent_busy || d->mirror) d->changed = now;
  d->agent_busy = busy;
  int idle = idle_seconds(d);
  if (idle && d->asleep < 0 && !d->menu && !d->settings &&
      now - d->changed >= idle) {
    int clock = position(d, "companion");
    if (clock >= 0 && clock != d->active &&
        d->db->apps[d->active].visual != 6) {
      d->sleep_menu = 0;
      d->asleep = d->active;
      open_app(d, clock);
    }
  }
}
