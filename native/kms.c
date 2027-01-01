// One fixed LVDS panel. Use the device's libdrm / Mali GBM ABI, no target SDK.
#include "kms.h"
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

typedef uint32_t U;
typedef void *H;
typedef struct {
  U clock;
  uint16_t hdisplay, hsync_start, hsync_end, htotal, hskew;
  uint16_t vdisplay, vsync_start, vsync_end, vtotal, vscan;
  U vrefresh, flags, type;
  char name[32];
} Mode;
typedef struct {
  int nf; U *fbs; int nc; U *crtcs; int count; U *connectors;
} Resources;
typedef struct {
  U id, encoder, type, index, connection, width, height, subpixel;
  int count; Mode *modes;
} Connector;
typedef union { void *ptr; U u32; uint64_t u64; } BoHandle;
static struct {
  int fd, test;
  H drm, gbm, window, front, retiring;
  U connector, crtc;
  Mode mode;
  struct { H bo; U fb; } frames[8];
  Resources *(*resources)(int);
  void (*free_resources)(Resources *);
  Connector *(*get)(int,U);
  void (*free_connector)(Connector *);
  int (*master)(int);
  int (*add)(int,U,U,uint8_t,uint8_t,U,U,U *);
  int (*remove)(int,U);
  int (*set)(int,U,U,U,U,U *,int,Mode *);
  int (*flip)(int,U,U,U,H);
  H (*device)(int);
  H (*create)(H,U,U,U,U);
  void (*destroy_device)(H), (*destroy)(H);
  H (*lock)(H);
  void (*release)(H,H);
  U (*stride)(H);
  BoHandle (*handle)(H);
} k = {.fd = -1};

#define SYM(lib,field,symbol) do { k.field = dlsym(lib,#symbol); \
  if (!k.field) { fprintf(stderr,"kms: missing %s\n",#symbol); return NULL; } } while (0)
void *kms_open(void *mali, int test) {
  k.test = test;
  k.drm = dlopen("libdrm.so.2", RTLD_NOW);
  if (!k.drm) return NULL;
  SYM(k.drm,resources,drmModeGetResources);
  SYM(k.drm,free_resources,drmModeFreeResources);
  SYM(k.drm,get,drmModeGetConnector);
  SYM(k.drm,free_connector,drmModeFreeConnector);
  SYM(k.drm,master,drmSetMaster);
  SYM(k.drm,add,drmModeAddFB);
  SYM(k.drm,remove,drmModeRmFB);
  SYM(k.drm,set,drmModeSetCrtc);
  SYM(k.drm,flip,drmModePageFlip);
  SYM(mali,device,gbm_create_device);
  SYM(mali,destroy_device,gbm_device_destroy);
  SYM(mali,create,gbm_surface_create);
  SYM(mali,destroy,gbm_surface_destroy);
  SYM(mali,lock,gbm_surface_lock_front_buffer);
  SYM(mali,release,gbm_surface_release_buffer);
  SYM(mali,stride,gbm_bo_get_stride);
  SYM(mali,handle,gbm_bo_get_handle);
  k.fd = open("/dev/dri/card0",O_RDWR|O_CLOEXEC);
  if (k.fd < 0) return NULL;
  if (!test && k.master(k.fd)) { perror("kms: DRM master"); return NULL; }
  Resources *r = k.resources(k.fd);
  if (!r) return NULL;
  if (r->nc == 1) k.crtc = r->crtcs[0];
  for (int i=0; i<r->count; i++) {
    Connector *c = k.get(k.fd,r->connectors[i]);
    if (!c) continue;
    if (c->type == 7 && c->connection == 1) { // LVDS, connected
      for (int j=0; j<c->count; j++) {
        Mode m = c->modes[j];
        if (m.hdisplay == 480 && m.vdisplay == 800) {
          k.connector=c->id;
          k.mode=m;
          break;
        }
      }
    }
    k.free_connector(c);
  }
  k.free_resources(r);
  if (!k.connector || !k.crtc) { fprintf(stderr,"kms: unexpected panel\n"); return NULL; }
  k.gbm = k.device(k.fd);
  if (!k.gbm) return NULL;
  // GBM_BO_USE_SCANOUT | GBM_BO_USE_RENDERING
  k.window = k.create(k.gbm,480,800,DASH_XRGB8888,5);
  return k.window ? k.gbm : NULL;
}
void *kms_window(void) { return k.window; }

static U framebuffer(H bo) {
  for (unsigned i=0; i<sizeof k.frames/sizeof k.frames[0]; i++) {
    if (k.frames[i].bo == bo) return k.frames[i].fb;
    if (!k.frames[i].bo) {
      U fb;
      if (k.add(k.fd,480,800,24,32,k.stride(bo),k.handle(bo).u32,&fb)) {
        perror("kms: framebuffer"); return 0;
      }
      k.frames[i].bo=bo;
      k.frames[i].fb=fb;
      return fb;
    }
  }
  return 0;
}

// Submit the next scene while the panel scans out the previous one.
int kms_wait(void) {
  if (k.retiring) {
    // Only this fd submits flips and there is exactly one outstanding event.
    struct pollfd p={k.fd,POLLIN,0};
    U event[64];
    if (poll(&p,1,500) != 1 || !(p.revents & POLLIN) ||
        read(k.fd,event,sizeof event)<8 || event[0]!=2) {
      fprintf(stderr,"kms: no page flip completion\n"); return 0;
    }
    k.release(k.window,k.retiring);
    k.retiring=NULL;
  }
  return 1;
}

int kms_present(void) {
  H bo=k.lock(k.window);
  if (!bo) return 0;
  if (k.test) { k.release(k.window,bo); return 1; }
  U fb=framebuffer(bo);
  if (!fb) goto fail;
  if (!k.front) {
    if (k.set(k.fd,k.crtc,fb,0,0,&k.connector,1,&k.mode)) {
      perror("kms: set mode"); goto fail;
    }
  } else {
    if (k.flip(k.fd,k.crtc,fb,1,NULL)) { perror("kms: page flip"); goto fail; }
    k.retiring= k.front;
  }
  k.front=bo;
  return 1;
fail:
  k.release(k.window,bo);
  return 0;
}

void kms_close(void) {
  kms_wait();
  for (unsigned i=0; i<sizeof k.frames/sizeof k.frames[0]; i++)
    if (k.frames[i].fb) k.remove(k.fd,k.frames[i].fb);
  if (k.front) k.release(k.window,k.front);
  if (k.window) k.destroy(k.window);
  if (k.gbm) k.destroy_device(k.gbm);
  if (k.fd>=0) close(k.fd);
  if (k.drm) dlclose(k.drm);
  memset(&k,0,sizeof k);
  k.fd=-1;
}
