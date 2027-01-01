// Small runtime binding to the device's libvpx.so.5 (decoder ABI 11).
// Only the leading image fields through stride are accessed. No codec SDK
// or target library is distributed with this module.
#pragma once
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>

typedef struct {
  unsigned format, space, range, width, height, depth, w, h, rw, rh, sx, sy;
  uint8_t *planes[4];
  int stride[4];
} Image;

typedef struct {
  void *library;
  uint64_t context[64];
  int (*destroy)(void *);
  int (*decode)(void *, const uint8_t *, unsigned, void *, long);
  Image *(*get)(void *, void **);
  unsigned w, h;
  uint8_t pixels[800 * 450 * 3];
} Decoder;

static int decoder_open(Decoder *d, int webm) {
  d->w = webm ? 640 : 800;
  d->h = webm ? 360 : 450;
  d->library = dlopen("libvpx.so.5", RTLD_NOW | RTLD_LOCAL);
  if (!d->library) return 0;
  void *(*codec)(void) = dlsym(d->library, webm ? "vpx_codec_vp9_dx" : "vpx_codec_vp8_dx");
  int (*init)(void *, void *, void *, long, int) = dlsym(d->library, "vpx_codec_dec_init_ver");
  int (*destroy)(void *) = dlsym(d->library, "vpx_codec_destroy");
  d->decode = dlsym(d->library, "vpx_codec_decode");
  d->get = dlsym(d->library, "vpx_codec_get_frame");
  unsigned cfg[] = {2, 0, 0};
  if (!codec || !init || !destroy || !d->decode || !d->get ||
      init(d->context, codec(), cfg, 0, 11)) return 0;
  d->destroy = destroy;
  return 1;
}

static void decoder_close(Decoder *d) {
  if (d->destroy) d->destroy(d->context);
  if (d->library) dlclose(d->library);
}

static uint8_t clamp(int x) { return x < 0 ? 0 : x > 255 ? 255 : x; }

static int decode(Decoder *d, const uint8_t *data, unsigned length) {
  if (d->decode(d->context, data, length, NULL, 0)) return 0;
  void *iter = NULL;
  Image *f = d->get(d->context, &iter);
  if (!f || f->format != 0x102 || f->depth != 8 || f->sx != 1 || f->sy != 1 ||
      f->w != d->w || f->h != d->h) return 0;
  uint8_t *rgb = d->pixels;
  for (unsigned y = 0; y < f->h; y++) {
    const uint8_t *l = f->planes[0] + y * f->stride[0];
    const uint8_t *u = f->planes[1] + (y / 2) * f->stride[1];
    const uint8_t *v = f->planes[2] + (y / 2) * f->stride[2];
    for (unsigned x = 0; x < f->w; x += 2) {
      int a = u[x / 2] - 128, b = v[x / 2] - 128;
      for (unsigned j = 0; j < 2; j++) {
        int z = 298 * (l[x + j] - 16) + 128;
        *rgb++ = clamp((z + 409 * b) >> 8);
        *rgb++ = clamp((z - 100 * a - 208 * b) >> 8);
        *rgb++ = clamp((z + 516 * a) >> 8);
      }
    }
  }
  return d->get(d->context, &iter) == NULL;
}
