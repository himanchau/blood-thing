#pragma once
#include "deck.h"

// Resident arcade games. Call tick even when another page covers them.
// Event receives deck-normalized physical gestures (negative is clockwise).
// Draw owns gfx_begin/end when it returns true.
int game_tick(Deck *deck);
int game_event(Deck *deck, struct input_action action);
int game_draw(Deck *deck, double fps);
