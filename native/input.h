#ifndef BLOOD_THING_INPUT_H
#define BLOOD_THING_INPUT_H

enum input_kind {
  INPUT_TURN = 1, INPUT_PRESS, INPUT_HOLD, INPUT_BACK, INPUT_PRESET,
  INPUT_TAP, INPUT_MENU, INPUT_EXIT, INPUT_STANDBY
};
struct input_action {
  int kind, value, x, y;
};

int input_open(void); // 1 on success, 0 if any control is unavailable
void input_close(void);
void input_hold_ms(int ms);
void input_press_on_down(int enabled);
// One action (1), timeout (0), or error (-1). A zero timeout never blocks.
int input_next(int timeout_ms, struct input_action *event);

#endif
