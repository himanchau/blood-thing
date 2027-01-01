// Paired VP8 player. A live Mac player owns its clock and audio. Downloaded
// clips have an independent playback clock and seek within a rolling window.
#pragma once

enum { CAST_LEGACY, CAST_CLIP, CAST_LIVE };
enum { CAST_LIMIT = 24*1024*1024, CAST_PACKET = 65535, CAST_IN_FLIGHT = 6 };
typedef struct {
  unsigned fmt, space, range, width, height, depth, w, h, rw, rh, sx, sy;
  unsigned char *planes[4];
  int stride[4];
} CastImage;
typedef struct {
  unsigned char *data;
  unsigned length;
} CastPacket;
struct Cast {
  int mode, fps, paused, eof, waiting, slots;
  int64_t first, next, count, seek;
  size_t size;
  double due;
  void *lib;
  // Opaque libvpx context storage, aligned for the 32-bit ARM ABI.
  uint64_t context[64];
  int (*destroy)(void *);
  int (*decode)(void *,const unsigned char *,unsigned,void *,long);
  CastImage *(*get)(void *,void **);
  unsigned char pixels[640*360*3];
  CastPacket frames[];
};

static CastPacket *cast_packet(struct Cast *c, int64_t index) {
  return &c->frames[index % c->slots];
}

static void cast_drop(struct Cast *c) {
  CastPacket *p = cast_packet(c, c->first++);
  c->size -= p->length;
  free(p->data);
}

static void cast_free(Deck *d) {
  struct Cast *c = d->cast;
  if (!c) return;
  if (c->destroy) c->destroy(c->context);
  if (c->lib) dlclose(c->lib);
  while (c->first < c->count) cast_drop(c);
  free(c);
  d->cast = NULL;
}

static struct Cast *cast_buffer(int fps, int mode) {
  // Limit retained RAM, never the total stream duration. Live video needs
  // only the pending frames. Release those immediately after decoding.
  int slots = mode == CAST_LIVE ? 2 : 8192;
  struct Cast *c = calloc(1, sizeof *c + slots * sizeof(CastPacket));
  if (!c) return NULL;
  c->slots = slots;
  c->mode = mode;
  c->fps = fps;
  c->seek = -1;
  return c;
}

static int cast_start(Deck *d, int fps, int mode) {
  if ((fps != 20 && fps != 24) || d->cast) return 0;
  struct Cast *c = cast_buffer(fps, mode);
  if (!c) return 0;
  d->cast = c;
  c->lib = dlopen("libvpx.so.5", RTLD_NOW|RTLD_LOCAL);
  if (!c->lib) return 0;
  void *(*vp8)(void) = dlsym(c->lib, "vpx_codec_vp8_dx");
  int (*init)(void *,void *,void *,long,int) = dlsym(c->lib, "vpx_codec_dec_init_ver");
  int (*destroy)(void *) = dlsym(c->lib, "vpx_codec_destroy");
  c->decode = dlsym(c->lib, "vpx_codec_decode");
  c->get = dlsym(c->lib, "vpx_codec_get_frame");
  unsigned cfg[] = {2,0,0};
  if (!vp8 || !init || !destroy || !c->decode || !c->get ||
      init(c->context, vp8(), cfg, 0, 11)) return 0;
  c->destroy = destroy;
  return 1;
}

// A CLIP sender may have six frames outstanding. Reserve space for every
// credit before releasing it, including when the wheel has just wound back.
// Evict whole, already played GOPs so the oldest retained frame is seekable.
static void cast_credit(Deck *d) {
  struct Cast *c = d->cast;
  if (c->mode != CAST_CLIP || !c->waiting || c->paused ||
      c->count - c->next >= c->fps * 10) return;
  while (c->count - c->first > c->slots - CAST_IN_FLIGHT ||
         c->size > CAST_LIMIT - CAST_IN_FLIGHT * CAST_PACKET) {
    int64_t key = c->first + 1;
    while (key < c->next && (cast_packet(c,key)->data[0] & 1)) key++;
    if (key >= c->next) return;
    while (c->first < key) cast_drop(c);
  }
  while (c->waiting) {
    deck_send(d, "MIRROR\tACK\n");
    c->waiting--;
  }
}

static int cast_append(Deck *d, const unsigned char *p, int length) {
  struct Cast *c = d->cast;
  if (!c || c->eof || length < 3 || length > CAST_PACKET ||
      c->count - c->first >= c->slots || c->size + length > CAST_LIMIT ||
      c->waiting >= CAST_IN_FLIGHT || !(p[0] & 16)) return 0;
  if (!(p[0] & 1)) {
    if (length < 10 || p[3] != 0x9d || p[4] != 1 || p[5] != 0x2a) return 0;
    int w = p[6] + 256*p[7], h = p[8] + 256*p[9];
    if (!((w == 640 && h == 360) || (w == 384 && h == 216))) return 0;
  } else if (!c->count) return 0;
  CastPacket *frame = cast_packet(c, c->count);
  frame->data = malloc(length);
  if (!frame->data) return 0;
  memcpy(frame->data, p, length);
  frame->length = length;
  c->size += length;
  c->count++;
  if (c->mode == CAST_LEGACY) deck_send(d, "MIRROR\tACK\n");
  else if (c->mode == CAST_CLIP) {
    c->waiting++;
    cast_credit(d);
  }
  return 1;
}

static void cast_ended(Deck *d) {
  notify(d, d->cast->first ? "Press to replay buffer" : "Press to replay");
}

static unsigned char cast_limit(int x) { return x<0?0:x>255?255:x; }
static int cast_tick(Deck *d) {
  struct Cast *c = d->cast;
  if (!c || (c->paused && c->seek < 0) || c->next >= c->count) return 1;
  int live = c->mode == CAST_LIVE;
  if (!live && ((c->next == 0 && !c->eof && c->count < 8) || d->now < c->due)) return 1;
  CastPacket *frame = cast_packet(c, c->next++);
  if (c->decode(c->context, frame->data, frame->length, NULL, 0)) return 0;
  void *iter = NULL;
  CastImage *f = c->get(c->context, &iter);
  if (!f || f->fmt!=0x102 || f->depth!=8 || f->sx!=1 || f->sy!=1 ||
      !((f->w==640 && f->h==360) || (f->w==384 && f->h==216))) return 0;
  if (live) {
    cast_drop(c);
    deck_send(d, "MIRROR\tACK\n");
  } else cast_credit(d);
  if (c->next <= c->seek) return 1;
  c->seek = -1;
  unsigned char *rgb = c->pixels;
  for (unsigned y=0;y<f->h;y++) {
    const unsigned char *l=f->planes[0]+y*f->stride[0];
    const unsigned char *u=f->planes[1]+(y/2)*f->stride[1];
    const unsigned char *v=f->planes[2]+(y/2)*f->stride[2];
    for (unsigned x=0;x<f->w;x+=2) {
      int a=u[x/2]-128, b=v[x/2]-128;
      for (unsigned j=0;j<2;j++) {
        int z=298*(l[x+j]-16)+128;
        *rgb++=cast_limit((z+409*b)>>8);
        *rgb++=cast_limit((z-100*a-208*b)>>8);
        *rgb++=cast_limit((z+516*a)>>8);
      }
    }
  }
  d->video_pixels = c->pixels;
  d->video_width = f->w;
  d->video_height = f->h;
  d->video_revision++;
  if (d->mirror == 1) d->note[0] = 0;
  d->mirror = 2;
  d->dirty = 1;
  if (!live) {
    double step = 1.0/c->fps;
    c->due = (c->due < d->now-step ? d->now : c->due) + step;
    if (c->eof && c->next == c->count) cast_ended(d);
  }
  return 1;
}

static void cast_control(Deck *d, int delta) {
  struct Cast *c = d->cast;
  if (c->mode == CAST_LIVE) {
    // Never freeze the local picture independently of the Mac's audio.
    if (!delta) deck_send(d, "CAST\tTOGGLE\n");
    else deck_send(d, "CAST\tSEEK\t%d\n", delta*5);
    return;
  }
  if (!delta) {
    if (c->eof && c->next == c->count) {
      c->next = c->first;
      c->paused = 0;
    } else c->paused = !c->paused;
    notify(d, c->paused ? "Paused" : "Playing");
  } else if (c->count) {
    int64_t target = (c->seek >= 0 ? c->seek : c->next) + delta*5*c->fps;
    if (target >= c->count) target = c->count - 1;
    if (target < c->first) target = c->first;
    c->seek = c->next = target;
    while (c->next > c->first && (cast_packet(c,c->next)->data[0] & 1)) c->next--;
    char label[72];
    long long at=target/c->fps, end=c->count/c->fps;
    snprintf(label,sizeof label,"%lld:%02lld  /  %lld:%02lld%s",at/60,at%60,
             end/60,end%60,c->eof?"":" buffered");
    notify(d,label);
  }
  c->due = 0;
  cast_credit(d);
}
