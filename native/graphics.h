#ifndef BLOOD_THING_GRAPHICS_H
#define BLOOD_THING_GRAPHICS_H
#include <stdint.h>

// Optionally load fonts before Weston is ready. This uses no GL resources.
int gfx_preload(void);
// Open the grid renderer after surface_open and load app effects before
// drawing any app. Close both before surface_close. Coordinates are pixels
// from the top left. Colors are 0xRRGGBB. All calls share one GLES2 context.
int gfx_open(void);
int gfx_effects(void);
void gfx_close(void);
void gfx_begin(unsigned rgb);
enum dash_mode { DASH_HEADER, DASH_CLOCK };
void gfx_dash(const int32_t pose[9], int cx, int cy, enum dash_mode mode, unsigned rgb);
void gfx_slash(int x, int y, int w, int h, int skew, unsigned rgb);
void gfx_rect(int x, int y, int w, int h, unsigned rgb);
void gfx_mono_glyph(int x, int baseline, unsigned code, unsigned rgb);
void gfx_tile(int x, int y, int w, int h, unsigned bg, int focus,
              const char *id, const char *name);
// Font 0 regular, 1 bold, 2 mono. Nonpositive max_width uses the remaining
// screen width. Returns the clipped advance, relative to x.
int gfx_text(int x, int baseline, int size, int font, unsigned rgb,
             int max_width, const char *utf8);
// Alignment 0 left, 1 centered, 2 right.
int gfx_aligned(int x, int baseline, int size, int font, unsigned rgb,
                int max_width, const char *utf8, int alignment);
void gfx_switch(int x, int y, int size, unsigned accent, int focus, int slot,
                const unsigned char *pixels, unsigned revision, int volume, int grid);
void gfx_bloom(const unsigned char *intensity);
void gfx_video(const unsigned char *rgb, int w, int h, unsigned revision);
void gfx_cover(int x, int y, int size, const unsigned char *pixels, unsigned revision, int cache, int muted);
void gfx_sleeve(int x, int y, int size, const char *key, int muted);
// Returns seconds until the next change, or zero for a static title.
double gfx_marquee(int x, int baseline, int size, unsigned rgb, int width,
                    const char *text, int center, double age);
// Zero strands selects bars, 1..128 selects ribbons.
void gfx_wave(int x, int y, int w, int h, unsigned rgb, double seconds,
              unsigned index, unsigned strands);
void gfx_orb(int x, int y, int size, unsigned rgb, double seconds, int index);
void gfx_end(void);
// Save a top-down binary PPM after gfx_end and before surface_swap.
int gfx_read(unsigned char *pixels);
int gfx_capture(const char *path);
#endif
