// Pure evdev traces. On Linux run cc tests/input.c -o /tmp/input && /tmp/input.
// Elsewhere use -idirafter <Zig lib_dir>/libc/include/any-linux-any.
#undef NDEBUG
#include "../native/input.c"
#include <assert.h>

static struct input_action out;

static int key(int code, int value, int64_t ms) {
  return decode(KEYS, EV_KEY, code, value, ms, &out);
}

static void contact(int id, int x, int y) {
  assert(!decode(TOUCH, EV_ABS, ABS_MT_TRACKING_ID, id, 0, &out));
  assert(!decode(TOUCH, EV_ABS, ABS_MT_POSITION_X, x, 0, &out));
  assert(!decode(TOUCH, EV_ABS, ABS_MT_POSITION_Y, y, 0, &out));
  assert(!decode(TOUCH, EV_SYN, SYN_REPORT, 0, 0, &out));
}

static int release(void) {
  return decode(TOUCH, EV_ABS, ABS_MT_TRACKING_ID, -1, 0, &out);
}

int main(void) {
  for (int i = 1; i <= 4; ++i) {
    int code = KEY_1 + i - 1;
    assert(key(code, 1, 0) && out.kind == INPUT_PRESET && out.value == i);
    assert(!key(code, 2, 0) && !key(code, 0, 0));
  }
  assert(key(KEY_M, 1, 0) && out.kind == INPUT_STANDBY);
  assert(!key(KEY_M, 0, 1));
  assert(!key(KEY_ENTER, 0, 2));
  assert(!key(KEY_ENTER, 1, 0) && !key(KEY_ENTER, 2, 500));
  assert(key(KEY_ENTER, 0, 519) && out.kind == INPUT_PRESS);
  assert(!key(KEY_ENTER, 1, 0) && key(KEY_ENTER, 0, 520) && out.kind == INPUT_HOLD);
  assert(!key(KEY_ENTER, 1, 100));
  assert(!fire_hold(619, &out) && fire_hold(620, &out) && out.kind == INPUT_HOLD);
  assert(!key(KEY_ENTER, 2, 650) && !key(KEY_ENTER, 1, 700));
  assert(!fire_hold(2000, &out) && !key(KEY_ENTER, 0, 2001));
  input_press_on_down(1);
  assert(key(KEY_ENTER, 1, 10) && out.kind == INPUT_PRESS);
  assert(!key(KEY_ENTER, 1, 10) && !fire_hold(780, &out));
  input_press_on_down(0);
  assert(!key(KEY_ENTER, 0, 800));
  input_hold_ms(700);
  assert(!key(KEY_ESC, 1, 10) && !key(KEY_ENTER, 1, 500));
  assert(next_hold() == 1200 && fire_hold(1200, &out) && out.kind == INPUT_HOLD);
  assert(!fire_hold(1509, &out) && fire_hold(1510, &out) && out.kind == INPUT_EXIT);
  assert(!key(KEY_ESC, 0, 2000) && !key(KEY_ENTER, 0, 2010) && !next_hold());
  assert(!key(KEY_ENTER, 1, 0) && key(KEY_ENTER, 0, 520) && out.kind == INPUT_PRESS);
  assert(!key(KEY_ESC, 1, 0) && key(KEY_ESC, 0, 1499) && out.kind == INPUT_BACK);
  assert(!key(KEY_ESC, 1, 0) && key(KEY_ESC, 0, 1500) && out.kind == INPUT_EXIT);
  assert(!decode(TOUCH, EV_KEY, KEY_ESC, 1, 0, &out));
  assert(!key(KEY_ESC, 0, 3000));
  for (int delta = -3; delta <= 3; delta += 2) {
    assert(decode(DIAL, EV_REL, REL_DIAL, delta, 0, &out));
    assert(out.kind == INPUT_TURN && out.value == delta);
  }
  // Thing Labs 8.9.2 rotary@0 specifies linux,axis = <6> (REL_HWHEEL).
  for (int delta = -3; delta <= 3; delta += 2) {
    assert(decode(DIAL, EV_REL, 0x06, delta, 0, &out));
    assert(out.kind == INPUT_TURN && out.value == -delta);
    assert(!decode(DIAL, EV_SYN, SYN_REPORT, 0, 0, &out));
  }
  assert(!decode(DIAL, EV_REL, REL_HWHEEL, 0, 0, &out));
  assert(!decode(KEYS, EV_REL, REL_HWHEEL, 1, 0, &out));
  assert(!decode(DIAL, EV_REL, REL_X, 1, 0, &out));
  contact(0, 479, 0);
  assert(release() && out.kind == INPUT_TAP && out.x == 0 && out.y == 0);
  contact(1, 0, 800);
  assert(release() && out.x == 799 && out.y == 479);
  contact(2, 79, 510);
  assert(release() && out.x == 510 && out.y == 400);
  contact(3, 120, 230);
  assert(!decode(TOUCH, EV_ABS, ABS_MT_POSITION_X, 80, 0, &out));
  assert(!decode(TOUCH, EV_SYN, SYN_REPORT, 0, 0, &out));
  assert(!release());
  contact(4, 120, 230);
  assert(!decode(TOUCH, EV_ABS, ABS_MT_SLOT, 1, 0, &out));
  contact(5, 300, 110);
  assert(!release());
  assert(!decode(TOUCH, EV_ABS, ABS_MT_SLOT, 0, 0, &out));
  assert(!release());
  assert(decode(KEYS, EV_SYN, SYN_DROPPED, 0, 0, &out) == -1);
  return 0;
}
