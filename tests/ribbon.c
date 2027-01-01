// Compare the worker with the same Blood kernel at exact refresh boundaries.
#undef NDEBUG
#include <assert.h>
#include "../native/ribbon.h"

static void frame(double t, unsigned index, unsigned strands, bool predicted) {
  static uint16_t out[RIBBON_VALUES], expected[RIBBON_VALUES];
  unsigned count;
  const uint16_t *data = ribbon_prepare(t, index, strands, out, RIBBON_VALUES, &count);
  assert((data != out) == predicted);
  assert(count == 484 * strands - 2);
  assert(wave_strip(t, index, strands, expected, RIBBON_VALUES) == count);
  assert(!memcmp(data, expected, count * 3 * sizeof(*data)));
  ribbon_queue_next(t, index, strands);
}

int main(void) {
  const double tick = 1.0 / 60.0;
  frame(0, 0, 64, false);
  assert(!ribbon_job.started);
  for (int cycle = 0; cycle < 3; ++cycle) {
    frame(0, 0, 128, false);
    frame(tick, 0, 128, true);
    frame(2 * tick, 1, 128, false);
    frame(3 * tick, 1, 96, false);
    frame(4 * tick, 1, 96, true);
    frame(4 * tick, 1, 96, false);
    frame(2, 1, 96, false);
    frame(2 + tick, 1, 96, true);
    ribbon_close();
    ribbon_close();
  }
}
