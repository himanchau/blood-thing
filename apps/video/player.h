// Paired VP8 clip player. The bridge transcodes once. Timing, decoding, pause
// and seek live on the Car Thing. No browser, network client or file writes.
#pragma once
enum { CAST_FRAMES=7200, CAST_LIMIT=24*1024*1024 };
typedef struct {
  unsigned fmt, space, range, width, height, depth, w, h, rw, rh, sx, sy;
  unsigned char *planes[4];
  int stride[4];
} CastImage;
struct Cast {
  int fps, count, next, paused, eof, seek;
  size_t size, allocated;
  double due;
  unsigned char *data;
  size_t offsets[CAST_FRAMES+1];
  void *lib;
  // Opaque libvpx context storage, aligned for the 32-bit ARM ABI.
  uint64_t context[64];
  int (*destroy)(void *);
  int (*decode)(void *,const unsigned char *,unsigned,void *,long);
  CastImage *(*get)(void *,void **);
  unsigned char pixels[640*360*3];
};

static void cast_free(Deck *d) {
  struct Cast *c=d->cast;
  if (!c) return;
  if (c->destroy) c->destroy(c->context);
  if (c->lib) dlclose(c->lib);
  free(c->data);
  free(c);
  d->cast=NULL;
}

static int cast_start(Deck *d,int fps) {
  if ((fps!=20 && fps!=24) || d->cast) return 0;
  struct Cast *c=calloc(1,sizeof *c);
  if (!c) return 0;
  d->cast=c;
  c->fps=fps;
  c->seek=-1;
  c->lib=dlopen("libvpx.so.5",RTLD_NOW|RTLD_LOCAL);
  if (!c->lib) return 0;
  void *(*vp8)(void)=dlsym(c->lib,"vpx_codec_vp8_dx");
  int (*init)(void *,void *,void *,long,int)=dlsym(c->lib,"vpx_codec_dec_init_ver");
  int (*destroy)(void *)=dlsym(c->lib,"vpx_codec_destroy");
  c->decode=dlsym(c->lib,"vpx_codec_decode");
  c->get=dlsym(c->lib,"vpx_codec_get_frame");
  unsigned cfg[]={2,0,0};
  if (!vp8 || !init || !destroy || !c->decode || !c->get ||
      init(c->context,vp8(),cfg,0,11)) return 0;
  c->destroy=destroy;
  return 1;
}

static int cast_append(Deck *d,const unsigned char *p,int length) {
  struct Cast *c=d->cast;
  if (!c || c->eof || length<3 || c->count>=CAST_FRAMES ||
      c->size+length>CAST_LIMIT || !(p[0]&16)) return 0;
  if (!(p[0]&1)) {
    if (length<10 || p[3]!=0x9d || p[4]!=1 || p[5]!=0x2a) return 0;
    int w=p[6]+256*p[7], h=p[8]+256*p[9];
    if (!((w==640 && h==360) || (w==384 && h==216))) return 0;
  } else if (!c->count) return 0;
  if (c->size+length>c->allocated) {
    size_t size=(c->size+length+262143)&~(size_t)262143;
    unsigned char *more=realloc(c->data,size);
    if (!more) return 0;
    c->allocated=size;
    c->data=more;
  }
  memcpy(c->data+c->size,p,length);
  c->size+=length;
  c->offsets[++c->count]=c->size;
  deck_send(d,"MIRROR\tACK\n");
  return 1;
}

static unsigned char cast_limit(int x) { return x<0?0:x>255?255:x; }
static int cast_tick(Deck *d) {
  struct Cast *c=d->cast;
  if (!c || (c->paused && c->seek<0) || c->next>=c->count ||
      (c->next==0 && !c->eof && c->count<8) || d->now<c->due) return 1;
  size_t offset=c->offsets[c->next++];
  if (c->decode(c->context,c->data+offset,c->offsets[c->next]-offset,NULL,0))
    return 0;
  void *iter=NULL;
  CastImage *f=c->get(c->context,&iter);
  if (!f || f->fmt!=0x102 || f->depth!=8 || f->sx!=1 || f->sy!=1 ||
      !((f->w==640 && f->h==360) || (f->w==384 && f->h==216))) return 0;
  if (c->next<=c->seek) return 1;
  c->seek=-1;
  unsigned char *rgb=c->pixels;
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
  d->video_pixels=c->pixels;
  d->video_width=f->w;
  d->video_height=f->h;
  d->video_revision++;
  if (d->mirror==1) d->note[0]=0;
  d->mirror=2;
  d->dirty=1;
  double step=1.0/c->fps;
  c->due=(c->due<d->now-step?d->now:c->due)+step;
  if (c->eof && c->next==c->count) notify(d,"Press to replay");
  return 1;
}

static void cast_control(Deck *d,int delta) {
  struct Cast *c=d->cast;
  if (!delta) {
    if (c->eof && c->next==c->count) c->next=c->paused=0;
    else c->paused=!c->paused;
    notify(d,c->paused?"Paused":"Playing");
  } else if (c->count) {
    int target=c->next+(delta>0?5:-5)*c->fps;
    if (target>=c->count) target=c->count-1;
    if (target<0) target=0;
    c->seek=c->next=target;
    while (c->next && (c->data[c->offsets[c->next]]&1)) c->next--;
    char label[52];
    snprintf(label,sizeof label,"%d:%02d  /  %d:%02d%s",target/c->fps/60,target/c->fps%60,
             c->count/c->fps/60,c->count/c->fps%60,c->eof?"":" buffered");
    notify(d,label);
  }
  c->due=0;
}
