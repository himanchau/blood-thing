#ifndef BLOOD_THING_SURFACE_H
#define BLOOD_THING_SURFACE_H

int surface_open(int width, int height, int offscreen);
int surface_swap(void);
void surface_close(void);
void *surface_proc(const char *name);

int surface_rotated(void);
void surface_viewport(int x, int y, int w, int h);
void surface_source(unsigned shader, int vertex, const char *source, int length);
int surface_read(int x, int y, int w, int h, unsigned char *pixels);
#endif
