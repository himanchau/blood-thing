// Blood supplies IVF indexing, keyframe seek, playback state, WebM demux
// and presentation times. The host binds the codec, clock and optional KMS.
#define _POSIX_C_SOURCE 200809L
#include "player.h"
#include "vpx.h"
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#ifdef DASH_PANEL
int panel_open(unsigned w, unsigned h, int probe);
int panel_upload(const uint8_t *rgb, unsigned w, unsigned h);
int panel_swap(void);
void panel_close(void);
#endif

enum { MAX_BYTES = 8 * 1024 * 1024, MAX_PACKETS = 8192 };
static Decoder decoder;
static uint64_t first, last, worst, epoch;
static unsigned frames;
static int screen, probe;

static uint64_t now(void) {
  struct timespec t;
  if (clock_gettime(CLOCK_MONOTONIC, &t)) _exit(9);
  return t.tv_sec * 1000000000ull + t.tv_nsec;
}

static int present(const uint8_t *packet, unsigned length, uint64_t deadline) {
  if (!length || length > 65535 || !decode(&decoder, packet, length)) return 0;
#ifdef DASH_PANEL
  if (screen && !panel_upload(decoder.pixels, decoder.w, decoder.h)) return 0;
#endif
  struct timespec at = {deadline / 1000000000, deadline % 1000000000};
  int rc;
  do {
    rc = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &at, NULL);
  } while (rc == EINTR);
  if (rc) return 0;
#ifdef DASH_PANEL
  if (screen && !panel_swap()) return 0;
#endif
  last = now();
  if (!frames++) first = last;
  if (last > deadline && last - deadline > worst) worst = last - deadline;
  alarm(20); // Progress watchdog, independent of total playback time.
  return 1;
}

static int ivf(FILE *file) {
  static uint32_t index[MAX_PACKETS * 3];
  uint64_t s[9] = {0};
  uint8_t *data = malloc(MAX_BYTES + 1);
  if (!data) return 0;
  size_t len = fread(data, 1, MAX_BYTES + 1, file);
  unsigned count = ferror(file) || len > MAX_BYTES ? 0 :
    dash_player_index(data, len, index, MAX_PACKETS * 3);
  int ok = 0;
  epoch = now() + 80000000;
  for (unsigned i = 0; i < count; ++i) {
    if (dash_player_step(i ? 0 : 4, 0, epoch, index, count * 3, s, 9) != 3 ||
        s[8] != i || s[5] + s[6] > len || !present(data + s[5], s[6], s[7])) goto out;
    if (probe) { ok = 1; goto out; }
  }
  ok = count && dash_player_step(0, 0, last, index, count * 3, s, 9) == 4;
out:
  free(data);
  return ok;
}

static int webm(FILE *file) {
  static uint8_t q[65536];
  uint64_t s[13] = {0};
  size_t start = 0, end = 0;
  for (;;) {
    unsigned action = dash_player_feed(q + start, end - start, s, 13);
    if (action == 1) {
      size_t left = end - start;
      if (left == sizeof q) return 0;
      if (start) memmove(q, q + start, left);
      start = 0;
      end = left;
      size_t room = sizeof q - left;
      size_t got = fread(q + left, 1, room < 4096 ? room : 4096, file);
      if (!got) return !ferror(file) && !left && s[4] == 2 && !s[5] && frames;
      end += got;
      continue;
    }
    if (!action || !s[0] || s[0] > end - start) return 0;
    if (action == 3) {
      if (!frames) epoch = now() + 80000000;
      if (s[1] + s[2] > s[0] || epoch + s[3] > now() + 5000000000ull ||
          !present(q + start + s[1], s[2], epoch + s[3])) return 0;
      if (probe) return 1;
    }
    start += s[0];
  }
}

int main(int argc, char **argv) {
  if (argc != 2) return 2;
  screen = !strcmp(argv[1], "screen");
  probe = !strcmp(argv[1], "probe");
  if (!screen && !probe && strcmp(argv[1], "offscreen")) return 2;
#ifndef DASH_PANEL
  if (screen || probe) {
    fputs("Build with --panel to enable KMS.\n", stderr);
    return 2;
  }
#endif
  alarm(20);
  FILE *file = fopen("clip", "rb");
  if (!file) return 3;
  uint8_t sig[4];
  int ok = fread(sig, 1, 4, file) == 4;
  rewind(file);
  int is_webm = ok && !memcmp(sig, "\x1a\x45\xdf\xa3", 4);
  ok = ok && (is_webm || !memcmp(sig, "DKIF", 4)) && decoder_open(&decoder, is_webm);
#ifdef DASH_PANEL
  int opened = 0;
  if (ok && (screen || probe)) {
    opened = panel_open(decoder.w, decoder.h, probe);
    ok = opened;
    screen = 1;
  }
#endif
  if (ok) ok = is_webm ? webm(file) : ivf(file);
#ifdef DASH_PANEL
  if (opened) panel_close();
#endif
  decoder_close(&decoder);
  fclose(file);
  if (!ok) {
    fprintf(stderr, "Decoder, display or clip rejected after %u frames.\n", frames);
    return 4;
  }
  printf("%s %u frames, %.2f fps, max lateness %.2f ms\n",
         probe ? "Probed" : "Played", frames,
         last > first ? (frames - 1) * 1e9 / (last - first) : 0, worst / 1e6);
  return 0;
}
