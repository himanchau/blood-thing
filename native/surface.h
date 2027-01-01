#ifndef BLOOD_THING_SURFACE_H
#define BLOOD_THING_SURFACE_H

int surface_open(int width, int height, int offscreen);
int surface_swap(void);
void surface_close(void);
void *surface_proc(const char *name);

#endif
