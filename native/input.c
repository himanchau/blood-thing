#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#include "input.h"
#include <linux/input-event-codes.h>
#include <stdint.h>
#include <limits.h>
#include <stdlib.h>

enum device { KEYS, DIAL, TOUCH, DEVICES };
static int hold_ms = 520;
static int immediate;
void input_press_on_down(int enabled) { immediate = enabled; }

void input_hold_ms(int ms) { hold_ms = ms > 0 ? ms : 520; }

struct controls {
  int64_t select_due, back_due;
  int slot, contacts;
  enum { IGNORE, STARTING, TAPPING } gesture;
  struct { int x, y, start_x, start_y; } point[16];
};
static struct controls state;

// Type B multitouch. Keep the per-slot coordinates between taps since Linux
// may omit unchanged axes. Never activate a control on a drag or second finger.
static int touch(int code, int value, struct input_action *out) {
  if (code == ABS_MT_SLOT) state.slot = value;
  int slot = state.slot;
  if (slot < 0 || slot >= 16) {
    state.gesture = IGNORE;
    return 0;
  }
  int bit = 1 << slot;
  if (code == ABS_MT_TRACKING_ID) {
    if (value >= 0) {
      state.gesture = state.contacts == 0 ? STARTING : IGNORE;
      state.contacts |= bit;
    } else if (state.contacts & bit) {
      state.contacts &= ~bit;
      if (state.gesture == TAPPING && !state.contacts) {
        // Inverse of Weston's transform=90 on the portrait 480 x 800 panel.
        *out = (struct input_action){INPUT_TAP, 0, state.point[slot].y,
                                    479 - state.point[slot].x};
        return 1;
      }
    }
  } else if (code == ABS_MT_POSITION_X)
    state.point[slot].x = value < 0 ? 0 : value > 479 ? 479 : value;
  else if (code == ABS_MT_POSITION_Y)
    state.point[slot].y = value < 0 ? 0 : value > 799 ? 799 : value;
  return 0;
}

static int decode(int device, int type, int code, int value, int64_t ms,
                  struct input_action *out) {
  if (type == EV_SYN && code == SYN_DROPPED) return -1;
  if (device == TOUCH) {
    if (type == EV_ABS) return touch(code, value, out);
    if (type == EV_SYN && code == SYN_REPORT && state.gesture && state.contacts) {
      int i = __builtin_ctz((unsigned)state.contacts);
      if (state.gesture == STARTING) {
        state.point[i].start_x = state.point[i].x;
        state.point[i].start_y = state.point[i].y;
        state.gesture = TAPPING;
      } else if (abs(state.point[i].x - state.point[i].start_x) > 25 ||
                 abs(state.point[i].y - state.point[i].start_y) > 25)
        state.gesture = IGNORE;
    }
  } else if (device == DIAL && type == EV_REL && value &&
             (code == REL_HWHEEL || code == REL_DIAL)) {
    // Normalize rotary@0 for list traversal. The Blood shell maps physical
    // turns to numeric controls separately from menu navigation.
    if (code == REL_HWHEEL) value = value == INT_MIN ? INT_MAX : -value;
    *out = (struct input_action){INPUT_TURN, value, 0, 0};
    return 1;
  } else if (device == KEYS && type == EV_KEY && (value == 0 || value == 1)) {
    if (code == KEY_ENTER || code == KEY_ESC) {
      int back = code == KEY_ESC;
      int64_t *due = back ? &state.back_due : &state.select_due;
      if (value) {
        // A timing game scores the down edge. Latch until release so a
        // long press or a transition back to Apps cannot trigger twice.
        if (immediate && !back && !*due) {
          *due = -1;
          *out = (struct input_action){.kind = INPUT_PRESS};
          return 1;
        }
        if (!*due) *due = ms + (back ? 1500 : hold_ms);
      } else {
        int64_t deadline = *due;
        *due = 0;
        if (deadline <= 0) return 0;
        int kind = back ? (ms >= deadline ? INPUT_EXIT : INPUT_BACK)
                        : (ms >= deadline ? INPUT_HOLD : INPUT_PRESS);
        *out = (struct input_action){.kind = kind};
        return 1;
      }
    } else if (value && code >= KEY_1 && code <= KEY_4) {
      *out = (struct input_action){INPUT_PRESET, code - KEY_1 + 1, 0, 0};
      return 1;
    } else if (value && code == KEY_M) {
      *out = (struct input_action){.kind = INPUT_STANDBY};
      return 1;
    }
  }
  return 0;
}

// Positive deadlines use the monotonic clock. A fired hold stays latched
// until release, even if a duplicate down or auto-repeat arrives.
static int64_t next_hold(void) {
  int64_t a = state.select_due, b = state.back_due;
  if (a <= 0) return b > 0 ? b : 0;
  return b > 0 && b < a ? b : a;
}

static int fire_hold(int64_t now, struct input_action *out) {
  int64_t due = next_hold();
  if (!due || due > now) return 0;
  int back = due == state.back_due;
  if (back) state.back_due = -1;
  else state.select_due = -1;
  *out = (struct input_action){.kind = back ? INPUT_EXIT : INPUT_HOLD};
  return 1;
}

#ifdef __linux__
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static int monotonic_keys;
static struct pollfd devices[DEVICES] = {{.fd = -1}, {.fd = -1}, {.fd = -1}};

void input_close(void) {
  for (int i = 0; i < DEVICES; i++) {
    int fd = devices[i].fd;
    if (fd < 0) continue;
    ioctl(fd, EVIOCGRAB, 0);
    close(fd);
    devices[i].fd = -1;
  }
  state = (struct controls){0};
}

int input_open(void) {
  static const char *names[] = {"gpio-keys", "rotary@0", "tlsc6x_dbg"};
  input_close();
  int count = 0;
  for (int n = 0; n < 32 && count < DEVICES; n++) {
    char path[32], name[80] = {0};
    struct input_id id;
    snprintf(path, sizeof path, "/dev/input/event%d", n);
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) continue;
    if (ioctl(fd, EVIOCGNAME(sizeof name - 1), name) >= 0 &&
        ioctl(fd, EVIOCGID, &id) >= 0) {
      for (int i = 0; i < DEVICES; i++) {
        if (strcmp(name, names[i]) || devices[i].fd >= 0 ||
            id.bustype != (i == TOUCH ? BUS_I2C : BUS_HOST))
          continue;
        if (ioctl(fd, EVIOCGRAB, 1) < 0) break;
        if (i == KEYS) {
          int clock = CLOCK_MONOTONIC;
          monotonic_keys = ioctl(fd, EVIOCSCLOCKID, &clock) == 0;
        }
        devices[i] = (struct pollfd){.fd = fd, .events = POLLIN};
        count++;
        fd = -1;
        break;
      }
    }
    if (fd >= 0) close(fd);
  }
  if (count == DEVICES) return 1;
  input_close();
  return 0;
}

static int64_t now_ms(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

int input_next(int timeout_ms, struct input_action *out) {
  if (devices[KEYS].fd < 0 || !out) return -1;
  int64_t end = now_ms() + timeout_ms;
  for (;;) {
    int wait = timeout_ms;
    int64_t due = next_hold();
    if (due) {
      int64_t remaining = due - now_ms();
      if (remaining < wait) wait = remaining > 0 ? (int)remaining : 0;
    }
    int rc = poll(devices, DEVICES, wait);
    if (rc < 0) {
      if (errno == EINTR) return 0;
      goto fail;
    }
    // Drain queued key releases first so a short tap remains a tap even
    // when the renderer completed its frame after the deadline.
    if (due && !devices[KEYS].revents && fire_hold(now_ms(), out)) return 1;
    if (!rc) return 0;
    for (int i = 0; i < DEVICES; i++) {
      if (!devices[i].revents) continue;
      if (devices[i].revents & (POLLERR | POLLHUP | POLLNVAL)) goto fail;
      struct input_event ev;
      ssize_t n = read(devices[i].fd, &ev, sizeof ev);
      if (n < 0 && (errno == EAGAIN || errno == EINTR)) continue;
      if (n != sizeof ev) goto fail;
      int64_t ms = (int64_t)ev.input_event_sec * 1000 + ev.input_event_usec / 1000;
      if (i == KEYS && !monotonic_keys) ms = now_ms();
      int result = decode(i, ev.type, ev.code, ev.value, ms, out);
      if (result < 0) goto fail;
      if (result) return result;
    }
    if (timeout_ms > 0) {
      int64_t left = end - now_ms();
      if (left <= 0) return 0;
      timeout_ms = (int)left;
    }
  }
fail:
  input_close();
  return -1;
}
#endif
