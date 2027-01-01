// Match every byte of every compressed packet against FFmpeg's demuxer.
#include "player.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

static uint8_t data[1024 * 1024];
static uint32_t entries[256 * 3];
static uint64_t state[13];

static void compare(FILE *expected, size_t at, size_t len, uint64_t deadline, unsigned n, unsigned fps) {
  assert(len && at + len <= sizeof data);
  for (size_t i = 0; i < len; i++) assert(data[at + i] == fgetc(expected));
  uint64_t ideal = n * 1000000000ull / fps;
  assert(deadline + 500001 >= ideal && deadline <= ideal + 500001);
}

int main(int argc, char **argv) {
  assert(argc == 4);
  FILE *input = fopen(argv[1], "rb"), *expected = fopen(argv[2], "rb");
  assert(input && expected);
  unsigned fps = atoi(argv[3]);
  size_t size = fread(data, 1, sizeof data, input);
  assert(size && feof(input));
  if (data[0] == 'D') {
    unsigned n = dash_player_index(data, size, entries, 256 * 3);
    assert(n == fps);
    for (unsigned i = 0; i < n; i++) {
      assert(dash_player_step(i ? 0 : 4, 0, 0, entries, n * 3, state, 13) == 3);
      compare(expected, state[5], state[6], state[7], i, fps);
    }
  } else {
    size_t at = 0, available = 0;
    unsigned n = 0;
    while (at < size) {
      unsigned op = dash_player_feed(data + at, available - at, state, 13);
      if (op == 1) {
        assert(available < size);
        available = available + 97 > size ? size : available + 97;
        continue;
      }
      assert((op == 2 || op == 3) && state[0] > 0 && state[0] <= available - at);
      if (op == 3) compare(expected, at + state[1], state[2], state[3], n++, fps);
      at += state[0];
    }
    assert(n == fps && state[4] == 2 && !state[5]);
  }
  assert(fgetc(expected) == EOF && !ferror(expected));
  fclose(input);
  fclose(expected);
  printf("Matched %u %s packets and deadlines\n", fps, data[0] == 'D' ? "VP8" : "VP9");
}
