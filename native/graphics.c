#include "graphics.h"
#include "ribbon.h"
#include "surface.h"
#include <dlfcn.h>
#include <fcntl.h>
#include <math.h>
#include <sys/stat.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned U;
// clang-format off
#define API(X) \
  X(U, GetError, (void)) \
  X(U, CreateShader, (U)) \
  X(void, CompileShader, (U)) \
  X(void, GetShaderiv, (U, U, int *)) \
  X(void, GetShaderInfoLog, (U, int, int *, char *)) \
  X(U, CreateProgram, (void)) \
  X(void, AttachShader, (U, U)) \
  X(void, LinkProgram, (U)) \
  X(void, GetProgramiv, (U, U, int *)) \
  X(void, UseProgram, (U)) \
  X(int, GetUniformLocation, (U, const char *)) \
  X(void, Uniform2f, (int, float, float)) \
  X(void, Uniform3f, (int, float, float, float)) \
  X(void, GenBuffers, (int, U *)) \
  X(void, BindBuffer, (U, U)) \
  X(void, BufferData, (U, ptrdiff_t, const void *, U)) \
  X(void, BufferSubData, (U, ptrdiff_t, ptrdiff_t, const void *)) \
  X(void, VertexAttribPointer, (U, int, U, unsigned char, int, const void *)) \
  X(void, EnableVertexAttribArray, (U)) \
  X(void, ClearColor, (float, float, float, float)) \
  X(void, Enable, (U)) \
  X(void, BlendFuncSeparate, (U,U,U,U)) \
  X(void, BlendFunc, (U, U)) \
  X(void, Clear, (U)) \
  X(void, DrawArrays, (U, int, int)) \
  X(void, BindAttribLocation, (U,U,const char *)) \
  X(void, DisableVertexAttribArray, (U)) \
  X(void, Disable, (U)) \
  X(void, GenTextures, (int,U *)) \
  X(void, BindTexture, (U,U)) \
  X(void, TexParameteri, (U,U,int)) \
  X(void, PixelStorei, (U,int)) \
  X(void, TexImage2D, (U,int,int,int,int,int,U,U,const void *)) \
  X(void, TexSubImage2D, (U,int,int,int,int,int,U,U,const void *)) \
  X(void, DeleteTextures, (int,const U *)) \
  X(void, DeleteBuffers, (int,const U *)) \
  X(void, DeleteShader, (U)) \
  X(void, DeleteProgram, (U))
// clang-format on
#define DECL(t, n, a) static t(*gl##n) a;
API(DECL)
#define CHECK(test)                                                            \
  do {                                                                         \
    if (!(test)) {                                                             \
      fprintf(stderr, "graphics: %s failed\n", #test);                         \
      goto fail;                                                               \
    }                                                                          \
  } while (0)
#define LOAD(t, n, a)                                                          \
  gl##n = surface_proc("gl" #n);                                               \
  CHECK(gl##n);

enum {
  W = 800,
  H = 480,
  ATLAS = 1024,
  MAX_SIZE = 128,
  CACHE = 4096,
  QUADS = 1024,
  TEX = 0x0de1,
  ALPHA = 0x1906,
  BYTE = 0x1401,
  SHORT = 0x1402,
  USHORT = 0x1403,
  BUFFER = 0x8892,
  DYNAMIC = 0x88e8,
  BLEND = 0x0be2,
  TRIANGLES = 4
};
typedef struct {
  int16_t x, y, u, v;
  uint8_t r, g, b, a;
} Vertex;
static Vertex batch[QUADS * 6];
static int used;
static U text_slot, atlas_revision;
static U ui, wave, sleeve, texture, buffers[2], cover_program, cover_textures[5], cover_versions[5];
static U video_texture, video_uploaded, bloom_texture;
static int sleeve_style;
static int accent;
static _Alignas(16) uint64_t model;
static _Alignas(16) uint16_t xy[4320 * 128];
static const char vertex[] = "attribute vec4 position; attribute vec4 tint;"
                             "varying mediump vec2 uv; varying lowp vec4 color;"
                             "void "
                             "main(){gl_Position=vec4(position.xy*vec2(1./"
                             "400.,-1./240.)+vec2(-1.,1.),0.,1.);"
                             "uv=position.zw/1024.;color=tint;}";
static const char fragment[] =
    "precision mediump float; uniform sampler2D atlas;"
    "varying mediump vec2 uv; varying lowp vec4 color;"
    "void main(){gl_FragColor=vec4(color.rgb,color.a*texture2D(atlas,uv).a);}";

static U program(const char *vs, const char *fs) {
  U p = glCreateProgram();
  for (int i = 0; i < 2; i++) {
    U s = glCreateShader(i ? 0x8b30 : 0x8b31);
    const char *source = i ? fs : vs;
    surface_source(s, !i, source, -1);
    glCompileShader(s);
    int ok = 0;
    glGetShaderiv(s, 0x8b81, &ok);
    if (!ok) {
      char log[512] = {0};
      glGetShaderInfoLog(s, sizeof log, NULL, log);
      fprintf(stderr, "graphics shader: %s\n", log);
    } else
      glAttachShader(p, s);
    glDeleteShader(s);
    if (!ok) {
      glDeleteProgram(p);
      return 0;
    }
  }
  glBindAttribLocation(p, 0, "position");
  glBindAttribLocation(p, 1, "tint");
  glLinkProgram(p);
  int ok = 0;
  glGetProgramiv(p, 0x8b82, &ok);
  if (!ok) {
    glDeleteProgram(p);
    return 0;
  }
  return p;
}

static void flush_program(U shader) {
  if (!used)
    return;
  glUseProgram(shader);
  surface_viewport(0, 0, W, H);
  glEnable(BLEND);
  glBlendFuncSeparate(0x0302, 0x0303, 0, 1);
  glBindBuffer(BUFFER, buffers[0]);
  glBufferSubData(BUFFER, 0, used * sizeof(Vertex), batch);
  glEnableVertexAttribArray(1);
  glVertexAttribPointer(0, 4, SHORT, 0, sizeof(Vertex), NULL);
  glVertexAttribPointer(1, 4, BYTE, 1, sizeof(Vertex),
                        (const void *)offsetof(Vertex, r));
  glDrawArrays(TRIANGLES, 0, used);
  used = 0;
}

static void flush(void) { flush_program(ui); }

static void quad(int x, int y, int w, int h, int u, int v, int du, int dv,
                 U rgb) {
  if (w <= 0 || h <= 0)
    return;
  if (used == QUADS * 6)
    flush();
  uint8_t r = rgb >> 16, g = rgb >> 8, b = rgb;
  Vertex *q = batch + used;
  q[0] = (Vertex){x, y, u, v, r, g, b, 255};
  q[1] = (Vertex){x, y + h, u, v + dv, r, g, b, 255};
  q[2] = (Vertex){x + w, y + h, u + du, v + dv, r, g, b, 255};
  q[3] = q[0];
  q[4] = q[2];
  q[5] = (Vertex){x + w, y, u + du, v, r, g, b, 255};
  used += 6;
}
void gfx_rect(int x, int y, int w, int h, U rgb) {
  quad(x, y, w, h, 1, 1, 0, 0, rgb);
}
void gfx_slash(int x, int y, int w, int h, int skew, U rgb) {
  if (w <= 0 || h <= 0) return;
  quad(x, y, w, h, 1, 1, 0, 0, rgb);
  Vertex *q = batch + used - 6;
  q[0].x += skew;
  q[3].x += skew;
  q[5].x += skew;
}
void gfx_begin(U rgb) {
  text_slot = 0;
  glClearColor((rgb >> 16 & 255) / 255.f, (rgb >> 8 & 255) / 255.f,
               (rgb & 255) / 255.f, 1);
  glClear(0x4000);
}
void gfx_end(void) { flush(); }

static void image(int x, int y, int size, const unsigned char *pixels, U revision, int slot, int grid, int unit, U tint) {
  flush();
  U *name = &cover_textures[unit];
  if (!*name) {
    glGenTextures(1, name);
    glBindTexture(TEX, *name);
    glTexParameteri(TEX, 0x2801, 0x2601);
    glTexParameteri(TEX, 0x2800, 0x2601);
    glTexParameteri(TEX, 0x2802, 0x812f);
    glTexParameteri(TEX, 0x2803, 0x812f);
  } else glBindTexture(TEX, *name);
  if (cover_versions[unit] != revision) {
    int side = grid == 2 ? 288 : 144;
    glTexImage2D(TEX, 0, 0x1907, side, side, 0, 0x1907, 0x8363, pixels);
    cover_versions[unit] = revision;
  }
  if (slot < 0) quad(x, y, size, size, 0, 0, 1024, 1024, tint);
  // Exact texel centers for the 72px icons. No inset or resampling.
  else if (grid == 2) quad(x, y, size, size, slot % 4 * 256, slot / 4 * 256,
                           256, 256, 0xffffff);
  else if (grid) quad(x, y, size, size, slot % 4 * 256 + 4, slot / 4 * 256 + 4,
                      248, 248, 0xffffff);
  else quad(x, y, size, size, slot % 3 * 1024 / 3 + 3, slot / 3 * 1024 / 3 + 3,
            335, 335, 0xffffff);
  flush_program(cover_program);
  glBindTexture(TEX, texture);
}
void gfx_cover(int x, int y, int size, const unsigned char *pixels, U revision, int cache, int muted) {
  if ((unsigned)cache < 5)
    image(x, y, size, pixels, revision, -1, 0, cache, muted ? 0x898989 : 0xffffff);
}
// One 8-bit intensity per panel pixel. Reuse the UI alpha shader over black.
void gfx_bloom(const unsigned char *intensity) {
  flush();
  if (!bloom_texture) {
    glGenTextures(1, &bloom_texture);
    glBindTexture(TEX, bloom_texture);
    glTexParameteri(TEX, 0x2801, 0x2600);
    glTexParameteri(TEX, 0x2800, 0x2600);
    glTexParameteri(TEX, 0x2802, 0x812f);
    glTexParameteri(TEX, 0x2803, 0x812f);
    glTexImage2D(TEX, 0, ALPHA, W, H, 0, ALPHA, BYTE, NULL);
  } else glBindTexture(TEX, bloom_texture);
  glTexSubImage2D(TEX, 0, 0, 0, W, H, ALPHA, BYTE, intensity);
  quad(0, 0, W, H, 0, 0, 1024, 1024, 0xff0000);
  flush();
  glBindTexture(TEX, texture);
}

void gfx_video(const unsigned char *rgb, int w, int h, unsigned revision) {
  flush();
  if (!video_texture) {
    glGenTextures(1, &video_texture);
    glBindTexture(TEX, video_texture);
    glTexParameteri(TEX, 0x2801, 0x2601);
    glTexParameteri(TEX, 0x2800, 0x2601);
    glTexParameteri(TEX, 0x2802, 0x812f);
    glTexParameteri(TEX, 0x2803, 0x812f);
  } else glBindTexture(TEX, video_texture);
  if (video_uploaded != revision) {
    glTexImage2D(TEX, 0, 0x1907, w, h, 0, 0x1907, BYTE, rgb);
    video_uploaded = revision;
  }
  quad(0,15,800,450,0,0,1024,1024,0xffffff);
  flush_program(cover_program);
  glBindTexture(TEX, texture);
}
void gfx_wave(int x, int y, int w, int h, U rgb, double seconds, U index,
              U strands) {
  if (w <= 0 || h <= 0 || strands > 128)
    return;
  flush();
  U values = strands ? strands * 4320 : 1080;
  U n;
  const uint16_t *data = xy;
  if (strands)
    data = ribbon_prepare(seconds, index, strands, xy, values, &n);
  else
    n = wave_gpu_step(&model, 1, seconds, index, xy, values);
  if (n != (strands ? 484 * strands - 2 : 540))
    return;
  surface_viewport(x, H - y - h, w, h);
  glUseProgram(wave);
  glUniform3f(accent, (rgb >> 16 & 255) / 255.f, (rgb >> 8 & 255) / 255.f,
              (rgb & 255) / 255.f);
  if (strands) {
    glEnable(BLEND);
    glBlendFunc(1, 1);
  } else
    glDisable(BLEND);
  glBindBuffer(BUFFER, buffers[1]);
  if (strands) values = n*3;
  glBufferSubData(BUFFER, 0, values * sizeof(*xy), data);
  ribbon_queue_next(seconds, index, strands);
  glDisableVertexAttribArray(1);
  glVertexAttribPointer(0, strands ? 3 : 2, USHORT, 0, 0, NULL);
  glDrawArrays(strands ? 5 : TRIANGLES, 0, n);
}

// Closed orbital paths share the fixed-point ribbon shader. Precompute the
// unit circle once, then transform each loop by two projected basis vectors.
enum { SEGMENTS = 96, LOOPS = 38 };
static float unit[SEGMENTS + 1][2];
void gfx_orb(int x, int y, int size, U rgb, double seconds, int index) {
  if (size <= 0)
    return;
  flush();
  float t = (float)fmod(seconds * 0.48, 6.28318530718);
  int n = 0;
  for (int i = 0; i < LOOPS; i++) {
    float f = (float)i / (LOOPS - 1);
    float phase = t + index * 0.43f;
    float skew = phase + f * 3.28f;
    float theta = skew + 0.3f * sinf(skew + phase);
    float major = 0.82f + 0.12f * cosf(2.f * skew + phase);
    float minor = 0.38f + 0.23f * sinf(skew + phase * 2.f);
    float c = cosf(theta), s = sinf(theta);
    float ax = major * c, ay = major * s, bx = -minor * s, by = minor * c;
    uint16_t intensity = (uint16_t)(9500 + 19500 * f);
    for (int j = 0; j <= SEGMENTS; j++) {
      float u = unit[j][0], v = unit[j][1];
      uint16_t px = (uint16_t)((1.f + ax * u + bx * v) * 23040.f);
      uint16_t py = (uint16_t)((1.f + ay * u + by * v) * 3008.f);
      if (j) {
        xy[n++] = px;
        xy[n++] = py;
        xy[n++] = intensity;
      }
      if (j < SEGMENTS) {
        xy[n++] = px;
        xy[n++] = py;
        xy[n++] = intensity;
      }
    }
  }
  surface_viewport(x, H - y - size, size, size);
  glUseProgram(wave);
  glUniform3f(accent, (rgb >> 16 & 255) / 255.f, (rgb >> 8 & 255) / 255.f,
              (rgb & 255) / 255.f);
  glEnable(BLEND);
  glBlendFunc(1, 1);
  glBindBuffer(BUFFER, buffers[1]);
  glBufferSubData(BUFFER, 0, n * sizeof(*xy), xy);
  glDisableVertexAttribArray(1);
  glVertexAttribPointer(0, 3, USHORT, 0, 0, NULL);
  glDrawArrays(1, 0, n / 3); // GL_LINES
}

static const char disc_vertex[] =
    "attribute vec2 position; varying mediump vec2 p;"
    "void main(){p=position;gl_Position=vec4(p,0.,1.);}";
// One small GLES2 quad for Dash. The Blood timeline drives both the entrance
// and dial response. Evaluate the artwork in its original 208-unit view box
// so the same edges are antialiased at boot and at header size.
static U startup_program(const char *path, const char *vs, const char *fs);
static U dash_program;
static int dash_attempted, dash_color, dash_axis, dash_face, dash_trail;
static const char dash_fragment[] =
    "precision mediump float; varying mediump vec2 p;"
    "uniform vec3 ink,axis,face,trail;"
    "float edge(float d){return 1.-smoothstep(-axis.z,axis.z,d);}"
    "void main(){"
    " vec2 pt=vec2(p.x,-p.y)*104.;"
    " vec2 q=vec2(dot(pt,axis.xy),dot(pt,vec2(-axis.y,axis.x)));"
    " float r=length(q);"
    " float l=max(0.,-face.x), h=max(0.,face.x);"
    " vec2 v=q+vec2(65.*l-11.*h,7.5);"
    " v.x+=v.y*(.39-.41*l);"
    " vec2 corner=max(abs(v-vec2(20.,0.))-vec2(68.,16.5),0.);"
    " float visor=edge(length(corner)-15.);"
    " float head=trail.z;"
    " vec2 e=q-head*vec2(16.5+min(face.y,0.)*47.+max(face.y,0.)*22.,-8.);"
    " float lean=.475-.73*l+.10*h-.14*max(face.z-1.,0.)*4.;"
    // At the end of the roll the 52px viewport is four units per pixel.
    // Match shell_layout's 9x24 slashes, 15px apart, with a 12px lean.
    " float eyeX=abs(e.x+e.y*mix(.5,lean,head));"
    " vec3 dims=mix(vec3(30.,18.,48.),vec3(15.75,10.5,21.),head);"
    " float eyes=edge(max(abs(eyeX-dims.x)-dims.y,abs(e.y)-dims.z*face.z));"
    " float x=clamp((q.x+55.*l-12.*h-4.)/41.,0.,1.);"
    " float y=q.y-43.+9.*x+l*(9.3-17.4*x);"
    " float grin=edge(max(-y,y-51.*x*(1.-x)))*step(.001,x)*step(x,.999);"
    " float body=edge(r-85.);"
    " float mark=body*(1.-visor)*(1.-grin);"
    " float dy=q.y*trail.y;"
    " float side=step(0.,q.x*dy);"
    " float tail=edge(max(r-100.,100.-abs(dy)*.089-r))*side*trail.x;"
    " vec3 shell=mix(vec3(.043,.047,.055),ink,mark+tail);"
    " float backing=head*edge(r-102.);"
    " float alpha=mix(backing,1.,eyes);"
    " vec3 color=mix(shell,ink,eyes/max(alpha,.001));"
    " gl_FragColor=vec4(color,alpha);"
    "}";

void gfx_dash(const int32_t pose[9], int cx, int cy, enum dash_mode mode, U rgb) {
  int size = mode == DASH_HEADER ? 52 : 92;
  // Shed the silhouette and both trails on approach. Stand-by keeps the face.
  float head = mode == DASH_CLOCK ? 1.f : fminf(1.f, pose[0] / 115.f);
  if (!dash_attempted) {
    dash_attempted = 1;
    dash_program = startup_program("/var/blood-thing/dash.gles", disc_vertex, dash_fragment);
    if (dash_program) {
      dash_color = glGetUniformLocation(dash_program, "ink");
      dash_axis = glGetUniformLocation(dash_program, "axis");
      dash_face = glGetUniformLocation(dash_program, "face");
      dash_trail = glGetUniformLocation(dash_program, "trail");
    }
  }
  // An unsupported effect must never prevent a working launcher.
  if (!dash_program) {
    gfx_slash(cx-17, cy-11, 9, 22, 10, rgb);
    gfx_slash(cx-2, cy-11, 9, 22, 10, rgb);
    return;
  }
  // Reveal the already interactive grid as Dash rolls into the title bar.
  if (pose[0]) {
    quad(0, 0, W, H, 1, 1, 0, 0, 0x0b0c0e);
    for (int i = used - 6; i < used; ++i)
      batch[i].a = (uint8_t)(pose[0] * 212 / 1000);
  }
  flush();
  // Approach from below the mark so the fading face clears the app title.
  int t = pose[0];
  cx += (400-cx)*t*t/1000000;
  cy += (240-cy)*t*(1500-t/2)/1000000;
  size += (208-size)*pose[0]/1000;
  float turn = pose[1]*.001f;
  float a = pose[4]*.0062831853f + turn*(turn < 0 ? .105f : .052f);
  surface_viewport(cx-size/2, H-cy-size/2, size, size);
  glUseProgram(dash_program);
  glUniform3f(dash_color, (rgb>>16&255)/255.f, (rgb>>8&255)/255.f, (rgb&255)/255.f);
  glUniform3f(dash_axis, cosf(a), sinf(a), 135.f/size);
  glUniform3f(dash_face, turn, pose[2]*.001f, pose[3]*.001f);
  glUniform3f(dash_trail, pose[5]*.001f, pose[6], head);
  glEnable(BLEND);
  glBlendFuncSeparate(0x0302, 0x0303, 0, 1);
  glDisableVertexAttribArray(1);
  glBindBuffer(BUFFER, 0);
  static const float corners[] = {-1,-1,1,-1,-1,1,1,1};
  glVertexAttribPointer(0, 2, 0x1406, 0, 0, corners);
  glDrawArrays(5, 0, 4);
}

// The skeleton shares the bitmap bounds and corner radius.
#include "../apps/spotify/sleeve.h"

void gfx_sleeve(int x, int y, int size, const char *key, int muted) {
  flush();
  int kind = !strcmp(key,"section:liked") ? 1 : !strcmp(key,"section:recent") ? 2 :
             !strcmp(key,"section:playlists") ? 3 : !strcmp(key,"back") ? 4 : 0;
  static const float corners[] = {-1, -1, 1, -1, -1, 1, 1, 1};
  surface_viewport(x, H - y - size, size, size);
  glUseProgram(sleeve);
  glUniform2f(sleeve_style, kind, muted ? .54f : 1.f);
  glEnable(BLEND);
  glBlendFuncSeparate(0x0302, 0x0303, 0, 1);
  glDisableVertexAttribArray(1);
  glBindBuffer(BUFFER, 0);
  glVertexAttribPointer(0, 2, 0x1406, 0, 0, corners);
  glDrawArrays(5, 0, 4); // GL_TRIANGLE_STRIP
}

// Public ABI prefixes only. Read bitmaps via FT_FaceRec.glyph after
// FT_LOAD_RENDER. Long, pointer and FT_Pos widths follow the target C ABI.
typedef struct {
  U rows, width;
  int pitch;
  uint8_t *buffer;
  uint16_t grays;
  uint8_t mode, palette_mode;
  void *palette;
} Bitmap;
typedef struct {
  void *library, *face, *next;
  U index;
  void *generic[2];
  long metrics[8], linear[2], advance[2];
  U format;
  Bitmap bitmap;
  int left, top;
} Slot;
typedef struct {
  long info[5];
  char *family, *style;
  int sizes;
  void *fixed_sizes;
  int maps;
  void *charmaps, *generic[2];
  long bbox[4];
  int16_t metrics[8];
  Slot *glyph;
} Face;
typedef struct {
  U codepoint, mask, cluster, private_data[2];
} Info;
typedef struct {
  int advance, dy, x, y, reserved;
} Position;
static void *ft, *hb, *library, *buffer, *fonts[3];
static Face *faces[3];
static int sizes[3];
#define FONTS(X)                                                               \
  X(ft, int, FT_Init_FreeType, (void **))                                      \
  X(ft, int, FT_New_Face, (void *, const char *, long, Face **))               \
  X(ft, int, FT_Set_Pixel_Sizes, (Face *, U, U))                               \
  X(ft, U, FT_Get_Char_Index, (Face *, unsigned long))                         \
  X(ft, int, FT_Load_Glyph, (Face *, U, int))                                  \
  X(ft, int, FT_Done_Face, (Face *))                                           \
  X(ft, int, FT_Done_FreeType, (void *))                                       \
  X(hb, void *, hb_ft_font_create_referenced, (Face *))                        \
  X(hb, void, hb_ft_font_changed, (void *))                                    \
  X(hb, void, hb_font_destroy, (void *))                                       \
  X(hb, void *, hb_buffer_create, (void))                                      \
  X(hb, void, hb_buffer_destroy, (void *))                                     \
  X(hb, void, hb_buffer_clear_contents, (void *))                              \
  X(hb, void, hb_buffer_add_utf8, (void *, const char *, int, U, int))         \
  X(hb, void, hb_buffer_guess_segment_properties, (void *))                    \
  X(hb, void, hb_shape, (void *, void *, const void *, U))                     \
  X(hb, Info *, hb_buffer_get_glyph_infos, (void *, U *))                      \
  X(hb, Position *, hb_buffer_get_glyph_positions, (void *, U *))
#define FN(lib, t, n, a) static t(*n) a;
FONTS(FN)
#define LOAD_FN(lib, t, n, a)                                                  \
  n = dlsym(lib, #n);                                                          \
  CHECK(n);

typedef struct {
  U id;
  int size, font, u, v, w, h, left, top;
} Glyph;
#include "icons.h"
enum { MARKS = sizeof marks / sizeof marks[0] };
_Static_assert(MARK_SIZE * MARKS + RADIUS <= ATLAS, "Launcher marks exceed the reserved strip");
static Glyph cache[CACHE];
static int cx, cy, row;
static void reset_atlas(void) {
  flush();
  atlas_revision++;
  memset(cache, 0, sizeof cache);
  cx = 3;
  cy = MARK_SIZE + 2;
  row = 2;
}

static Glyph *glyph(int font, int size, U id) {
  U hash = (id * 2654435761u + size * 37u + font * 413u) % CACHE;
  U i = hash;
  while (cache[i].size) {
    Glyph *g = cache + i;
    if (g->size == size && g->font == font && g->id == id)
      return g;
    i = (i + 1) % CACHE;
    if (i == hash) {
      reset_atlas();
      break;
    }
  }
  if (FT_Load_Glyph(faces[font], id, 4 | 8)) // RENDER | NO_BITMAP
    return NULL;
  Slot *s = faces[font]->glyph;
  Bitmap b = s->bitmap;
  if (b.width > MAX_SIZE * 2 || b.rows > MAX_SIZE * 2)
    return NULL;
  int w = b.width, h = b.rows;
  if (w && h) {
    if (b.mode != 2 || !b.buffer) // FT_PIXEL_MODE_GRAY
      return NULL;
    if (cx + w > ATLAS) {
      cx = 0;
      cy += row + 1;
      row = 0;
    }
    if (cy + h > ATLAS) {
      reset_atlas();
      i = hash;
    }
    static uint8_t packed[MAX_SIZE * MAX_SIZE * 4];
    if (b.pitch != w) {
      for (int j = 0; j < h; j++)
        memcpy(packed + j * w, b.buffer + j * b.pitch, w);
      b.buffer = packed;
    }
    glTexSubImage2D(TEX, 0, cx, cy, w, h, ALPHA, BYTE, b.buffer);
  }
  cache[i] = (Glyph){id, size, font, cx, cy, w, h, s->left, s->top};
  cx += w + 1;
  if (h > row)
    row = h;
  return cache + i;
}

// Isolated ASCII characters need no shaping. Reuse the mono atlas and
// the same batch as the clock without evicting cached text runs.
void gfx_mono_glyph(int x, int baseline, U code, U rgb) {
  if (sizes[2] != 16) {
    if (FT_Set_Pixel_Sizes(faces[2], 0, 16)) return;
    hb_ft_font_changed(fonts[2]);
    sizes[2] = 16;
  }
  Glyph *g = glyph(2, 16, FT_Get_Char_Index(faces[2], code));
  if (g && g->w)
    quad(x + g->left, baseline - g->top, g->w, g->h, g->u, g->v, g->w, g->h, rgb);
}

// Dashboard labels normally keep the same draw order between frames. Cache
// their clipped runs by slot so changing color and position needs no shaping.
// A recycled atlas invalidates every saved UV, including a run in progress.
typedef struct {
  int16_t x, y, w, h, u, v;
} Mark;
typedef struct {
  U revision, count;
  int font, size, width, advance;
  char text[192];
  Mark marks[96];
} Run;
static Run runs[48];

// Shape once per title. Cache glyph IDs instead of UVs so an atlas reset
// during a scroll can never invalidate the rest of the run.
double gfx_marquee(int x, int baseline, int size, U rgb, int width,
                    const char *text, int center, double age) {
  static struct { unsigned id; int x, y; } marks[256];
  static char last[241];
  static int px, advance;
  static U count;
  if (!text || !*text || !width || size < 1 || size > MAX_SIZE || strlen(text) >= sizeof last) return 0;
  if (sizes[1] != size) {
    if (FT_Set_Pixel_Sizes(faces[1], 0, size)) return 0;
    hb_ft_font_changed(fonts[1]);
    sizes[1] = size;
  }
  if (px != size || strcmp(text,last)) {
    hb_buffer_clear_contents(buffer);
    hb_buffer_add_utf8(buffer,text,-1,0,-1);
    hb_buffer_guess_segment_properties(buffer);
    hb_shape(fonts[1],buffer,NULL,0);
    Info *ids = hb_buffer_get_glyph_infos(buffer,&count);
    Position *p = hb_buffer_get_glyph_positions(buffer,&count);
    if (count > 256) count = 256;
    int pen = 0;
    for (U i = 0; i < count; i++) {
      marks[i].id = ids[i].codepoint;
      marks[i].x = (pen + p[i].x + 32) >> 6;
      marks[i].y = (p[i].y + 32) >> 6;
      pen += p[i].advance;
    }
    advance = (pen + 32) >> 6;
    px = size;
    strcpy(last,text);
  }
  int overflow = advance - width, shift = center && overflow < 0 ? overflow/2 : 0;
  double delay = 0;
  if (overflow > 0) {
    double travel = overflow / 48.0, cycle = 1.35 + travel + 1.15;
    double t = fmod(fmax(0,age),cycle);
    if (t < 1.35) delay = 1.35 - t;
    else if (t < 1.35 + travel) { shift = (int)((t-1.35)*48); delay = 0.001; }
    else { shift = overflow; delay = cycle - t; }
  }
  for (U i = 0; i < count; i++) {
    int dx = marks[i].x - shift;
    if (dx < -2*size || dx > width + size) continue;
    Glyph *g = glyph(1,size,marks[i].id);
    if (!g || !g->w) continue;
    dx += g->left;
    int skip = dx < 0 ? -dx : 0;
    int end = dx + g->w > width ? width - dx : g->w;
    if (end > skip)
      quad(x+dx+skip,baseline-marks[i].y-g->top,end-skip,g->h,g->u+skip,g->v,end-skip,g->h,rgb);
  }
  return delay;
}

int gfx_aligned(int x, int baseline, int size, int font, U rgb,
                     int max_width, const char *text, int alignment) {
  if (!text || !*text || font < 0 || font > 2 || size < 1 || size > MAX_SIZE ||
      x >= W)
    return 0;
  if (max_width <= 0 || max_width > W - x)
    max_width = W - x;
  Run *run = &runs[text_slot++ % (sizeof runs / sizeof runs[0])];
  if (run->revision == atlas_revision && run->font == font &&
      run->size == size && run->width == max_width &&
      !strcmp(run->text, text)) {
    if (alignment) x += (max_width - run->advance) * alignment / 2;
    for (U i = 0; i < run->count; i++) {
      const Mark *m = run->marks + i;
      quad(x + m->x, baseline + m->y, m->w, m->h, m->u, m->v, m->w, m->h, rgb);
    }
    return run->advance;
  }
  // Fit labels on cache misses. Keep the requested size as the cache key.
  int requested = size;
  U n;
  Info *ids;
  Position *p;
  int width;
  for (;;) {
    if (sizes[font] != size) {
      if (FT_Set_Pixel_Sizes(faces[font], 0, size))
        return 0;
      hb_ft_font_changed(fonts[font]);
      sizes[font] = size;
    }
    hb_buffer_clear_contents(buffer);
    hb_buffer_add_utf8(buffer, text, -1, 0, -1);
    hb_buffer_guess_segment_properties(buffer);
    hb_shape(fonts[font], buffer, NULL, 0);
    ids = hb_buffer_get_glyph_infos(buffer, &n);
    p = hb_buffer_get_glyph_positions(buffer, &n);
    width = 0;
    for (U i = 0; i < n; i++)
      width += p[i].advance;
    if (width <= max_width * 64 || size <= 15)
      break;
    size = size * max_width * 64 / width;
    if (size < 15)
      size = 15;
  }
  run->revision = 0;
  run->count = 0;
  if (n <= sizeof run->marks / sizeof run->marks[0] &&
      strlen(text) < sizeof run->text) {
    run->revision = atlas_revision;
    run->font = font;
    run->size = requested;
    run->width = max_width;
    strcpy(run->text, text);
  }
  if (alignment && width < max_width * 64)
    x += (max_width - ((width + 32) >> 6)) * alignment / 2;
  int pen = 0;
  for (U i = 0; i < n; i++) {
    Glyph *g = glyph(font, size, ids[i].codepoint);
    if (g && g->w) {
      int dx = ((pen + p[i].x + 32) >> 6) + g->left;
      int y = baseline - ((p[i].y + 32) >> 6) - g->top;
      int skip = dx < 0 ? -dx : 0;
      int w = g->w;
      if (dx + w > max_width)
        w = max_width - dx;
      if (w > skip) {
        if (run->revision)
          run->marks[run->count++] = (Mark){dx + skip, y - baseline, w - skip,
                                            g->h,      g->u + skip,  g->v};
        quad(x + dx + skip, y, w - skip, g->h, g->u + skip, g->v, w - skip,
             g->h, rgb);
      }
    }
    pen += p[i].advance;
    if (pen >= max_width * 64) {
      pen = max_width * 64;
      break;
    }
  }
  run->advance = (pen + 32) >> 6;
  return run->advance;
}

int gfx_preload(void) {
  if (ft)
    return 1;
  static const char *paths[] = {"/usr/share/fonts/NotoSans-Regular.ttf",
                                "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
                                "/usr/share/fonts/dejavu/DejaVuSansMono.ttf"};
  ft = dlopen("libfreetype.so.6", RTLD_NOW);
  hb = dlopen("libharfbuzz.so.0", RTLD_NOW);
  CHECK(ft && hb);
  FONTS(LOAD_FN)
  CHECK(!FT_Init_FreeType(&library));
  for (int i = 0; i < 3; i++) {
    if (FT_New_Face(library, paths[i], 0, &faces[i])) {
      fprintf(stderr, "Missing font %s\n", paths[i]);
      goto fail;
    }
    CHECK(!FT_Set_Pixel_Sizes(faces[i], 0, 16));
    fonts[i] = hb_ft_font_create_referenced(faces[i]);
    CHECK(fonts[i]);
    sizes[i] = 16;
  }
  buffer = hb_buffer_create();
  CHECK(buffer);
  return 1;
fail:
  gfx_close();
  return 0;
}

// The launcher only uses the UI program. Keep the larger ribbon buffer and
// the three app-specific programs off the critical path to its first frame.
int gfx_effects(void) {
  if (!ui || wave || sleeve || cover_program)
    return 0;
  char vs[512] = {0}, fs[512] = {0};
  CHECK(wave_vertex_shader((uint8_t *)vs, sizeof vs - 1));
  CHECK(wave_fragment_shader((uint8_t *)fs, sizeof fs - 1));
  sleeve = program(disc_vertex, sleeve_fragment);
  CHECK(sleeve);
  sleeve_style = glGetUniformLocation(sleeve, "style");
  CHECK(sleeve_style >= 0);
  for (int i = 0; i <= SEGMENTS; i++) {
    float a = i * 6.28318530718f / SEGMENTS;
    unit[i][0] = cosf(a);
    unit[i][1] = sinf(a);
  }
  wave = program(vs, fs);
  cover_program = program(vertex,
      "precision mediump float; uniform sampler2D atlas;"
      "varying mediump vec2 uv; varying lowp vec4 color; void main(){"
      "vec2 edge=max(abs(uv-0.5)-0.418,0.0);"
      "float mask=1.0-smoothstep(0.079,0.085,length(edge));"
      "gl_FragColor=vec4(texture2D(atlas,uv).rgb*color.rgb,mask);}");
  CHECK(wave && cover_program);
  accent = glGetUniformLocation(wave, "accent");
  CHECK(accent >= 0);
  glBindBuffer(BUFFER, buffers[1]);
  glBufferData(BUFFER, sizeof xy, NULL, DYNAMIC);
  CHECK(!glGetError());
  wave_open(&model, 1);
  return 1;
fail:
  return 0;
}

// Only reuse a driver-produced program on its original device. A missing,
// stale or rejected binary must leave the normal GLSL path available.
typedef struct {
  uint32_t source, format, len, check;
  unsigned char bytes[16384];
} ProgramCache;

static uint32_t checksum(uint32_t seed, const void *bytes, size_t len) {
  const unsigned char *p = bytes;
  while (len--) seed = (seed ^ *p++) * 16777619u;
  return seed;
}

static uint32_t cache_key(const char *vs, const char *fs) {
  const unsigned char *(*name)(U) = surface_proc("glGetString");
  if (!name || !getenv("BLOOD_THING_NATIVE")) return 0;
  uint32_t key = checksum(surface_rotated() ? 0x4b4d5301u : 2166136261u, vs, strlen(vs) + 1);
  key = checksum(key, fs, strlen(fs) + 1);
  for (U field = 0x1f00; field <= 0x1f02; field++) { // vendor, renderer, version
    const char *text = (const char *)name(field);
    if (!text) return 0;
    key = checksum(key, text, strlen(text) + 1);
  }
  return key;
}

static U cached_program(const char *cache_path, uint32_t key) {
  void (*load)(U, U, const void *, int) = surface_proc("glProgramBinaryOES");
  if (!key || !load) return 0;
  int fd = open(cache_path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
  if (fd < 0) return 0;
  struct stat st;
  ProgramCache c;
  int valid = !fstat(fd, &st) && S_ISREG(st.st_mode) && !st.st_uid &&
              st.st_nlink == 1 && !(st.st_mode & 077) &&
              st.st_size > (off_t)offsetof(ProgramCache, bytes) &&
              st.st_size <= (off_t)sizeof c && read(fd, &c, sizeof c) == st.st_size;
  close(fd);
  if (!valid || c.source != key || c.len != st.st_size - offsetof(ProgramCache, bytes) ||
      c.check != checksum(key ^ c.format, c.bytes, c.len))
    return 0;
  U p = glCreateProgram();
  if (!p) return 0;
  load(p, c.format, c.bytes, (int)c.len);
  int ok = 0;
  glGetProgramiv(p, 0x8b82, &ok);
  if (!glGetError() && ok) return p;
  glDeleteProgram(p);
  return 0;
}

static void save_program(const char *cache_path, uint32_t key, U compiled) {
  void (*get)(U, int, int *, U *, void *) = surface_proc("glGetProgramBinaryOES");
  if (!key || !get) return;
  int n = 0;
  ProgramCache c;
  glGetProgramiv(compiled, 0x8741, &n); // GL_PROGRAM_BINARY_LENGTH_OES
  if (glGetError() || n <= 0 || n > (int)sizeof c.bytes) return;
  get(compiled, sizeof c.bytes, &n, &c.format, c.bytes);
  if (glGetError() || n <= 0 || n > (int)sizeof c.bytes) return;
  c.source = key;
  c.len = n;
  c.check = checksum(key ^ c.format, c.bytes, c.len);
  char tmp[] = "/var/blood-thing/.grid-XXXXXX";
  int fd = mkstemp(tmp);
  if (fd < 0) return;
  size_t size = offsetof(ProgramCache, bytes) + c.len;
  int written = write(fd, &c, size) == (ssize_t)size;
  if (close(fd) || !written || rename(tmp, cache_path)) unlink(tmp);
}

static U startup_program(const char *path, const char *vs, const char *fs) {
  uint32_t key = cache_key(vs, fs);
  U compiled = cached_program(path, key);
  if (compiled) {
    puts(vs == vertex ? "GRID_CACHE hit" : "DASH_CACHE hit");
    return compiled;
  }
  compiled = program(vs, fs);
  if (compiled) save_program(path, key, compiled);
  return compiled;
}

int gfx_open(void) {
  if (ui || !gfx_preload())
    return 0;
  API(LOAD)
  ui = startup_program("/var/blood-thing/grid.gles", vertex, fragment);
  CHECK(ui);
  glGenBuffers(2, buffers);
  glBindBuffer(BUFFER, buffers[0]);
  glBufferData(BUFFER, sizeof batch, NULL, DYNAMIC);
  glEnableVertexAttribArray(0);
  glGenTextures(1, &texture);
  glBindTexture(TEX, texture);
  glTexParameteri(TEX, 0x2801, 0x2600); // NEAREST
  glTexParameteri(TEX, 0x2800, 0x2600);
  glTexParameteri(TEX, 0x2802, 0x812f); // CLAMP_TO_EDGE
  glTexParameteri(TEX, 0x2803, 0x812f);
  glPixelStorei(0x0cf5, 1);
  glTexImage2D(TEX, 0, ALPHA, ATLAS, ATLAS, 0, ALPHA, BYTE, NULL);
  const uint8_t white[] = {255, 255, 255, 255};
  glTexSubImage2D(TEX, 0, 0, 0, 2, 2, ALPHA, BYTE, white);
  for (int i = 0; i < (int)MARKS; i++)
    glTexSubImage2D(TEX, 0, MARK_SIZE * i, 2, MARK_SIZE, MARK_SIZE, ALPHA, BYTE, marks[i]);
  glTexSubImage2D(TEX, 0, MARK_SIZE * MARKS, 2, RADIUS, RADIUS, ALPHA, BYTE, corner);
  reset_atlas();
  CHECK(!glGetError());
  return 1;
fail:
  return 0;
}
void gfx_close(void) {
  ribbon_close();
  used = 0;
  if (model)
    wave_close(&model, 1);
  if (ui)
    glUseProgram(0);
  model = 0;
  if (wave)
    glDeleteProgram(wave);
  if (ui)
    glDeleteProgram(ui);
  if (sleeve)
    glDeleteProgram(sleeve);
  if (dash_program) glDeleteProgram(dash_program);
  dash_program = dash_attempted = 0;
  if (bloom_texture) glDeleteTextures(1, &bloom_texture);
  bloom_texture = 0;
  if (video_texture) glDeleteTextures(1, &video_texture);
  video_texture = video_uploaded = 0;
  if (cover_program) glDeleteProgram(cover_program);
  if (glDeleteTextures) glDeleteTextures(5, cover_textures);
  memset(cover_textures, 0, sizeof cover_textures);
  memset(cover_versions, 0, sizeof cover_versions);
  cover_program = 0;
  if (texture)
    glDeleteTextures(1, &texture);
  if (buffers[0])
    glDeleteBuffers(2, buffers);
  sleeve = wave = ui = texture = buffers[0] = buffers[1] = 0;
  if (buffer)
    hb_buffer_destroy(buffer);
  for (int i = 0; i < 3; i++) {
    if (fonts[i])
      hb_font_destroy(fonts[i]);
    if (faces[i])
      FT_Done_Face(faces[i]);
    fonts[i] = NULL;
    faces[i] = NULL;
  }
  if (library)
    FT_Done_FreeType(library);
  if (hb)
    dlclose(hb);
  if (ft)
    dlclose(ft);
  memset(runs, 0, sizeof runs);
  library = buffer = hb = ft = NULL;
}
int gfx_read(unsigned char *pixels) {
  return surface_read(0, 0, W, H, pixels) && !glGetError();
}
int gfx_capture(const char *path) {
  if (!path)
    return 0;
  uint8_t *pixels = malloc(W * H * 4);
  if (!pixels)
    return 0;
  FILE *file = gfx_read(pixels) ? fopen(path, "wb") : NULL;
  int ok = file && fprintf(file, "P6\n%d %d\n255\n", W, H) > 0;
  for (int y = H - 1; ok && y >= 0; y--) {
    uint8_t *line = pixels + y * W * 4;
    for (int x = 0; x < W; x++)
      for (int c = 0; c < 3; c++)
        line[x * 3 + c] = line[x * 4 + c];
    ok = fwrite(line, 3, W, file) == W;
  }
  free(pixels);
  if (file && fclose(file))
    ok = 0;
  return ok;
}

int gfx_text(int x, int baseline, int size, int font, U rgb, int max_width,
             const char *text) {
  return gfx_aligned(x, baseline, size, font, rgb, max_width, text, 0);
}

static void rounded(int x, int y, int w, int h, U bg) {
  // Reuse one antialiased quarter circle at all four corners. Mirroring
  // UVs keeps these and the icon in the same draw call as the text.
  int r = RADIUS, u = MARK_SIZE * MARKS;
  gfx_rect(x, y + r, w, h - 2 * r, bg);
  gfx_rect(x + r, y, w - 2 * r, r, bg);
  gfx_rect(x + r, y + h - r, w - 2 * r, r, bg);
  quad(x, y, r, r, u, 2, r, r, bg);
  quad(x + w - r, y, r, r, u + r, 2, -r, r, bg);
  quad(x, y + h - r, r, r, u, 2 + r, r, -r, bg);
  quad(x + w - r, y + h - r, r, r, u + r, 2 + r, -r, -r, bg);
}

void gfx_switch(int x, int y, int size, U accent, int focus, int slot,
                const unsigned char *pixels, U revision, int volume, int grid) {
  if (slot < 0 || slot >= (grid ? 14 : 7)) return;
  if (focus) rounded(x, y, size, size, accent);
  rounded(x+3, y+3, size-6, size-6, 0x191b20);
  int inset = grid == 2 ? (size - 72) / 2 : 9;
  if (pixels && !volume) image(x+inset, y+inset, size-2*inset, pixels, revision, slot, grid, 0, 0xffffff);
  else {
    char n[4];
    snprintf(n, sizeof n, "%d", slot + 1);
    gfx_aligned(x, y+56, 22, 1, focus ? accent : 0xb7bac2, size, volume ? "VOL" : n, 1);
  }
}

void gfx_tile(int x, int y, int w, int h, U bg, int focus,
              const char *id, const char *name) {
  int icon = 0;
  for (int i = 1; i < (int)MARKS; i++)
    if (!strcmp(mark_ids[i], id)) { icon = i; break; }
  U fg = focus ? ((bg >> 16) * 299 + ((bg >> 8) & 255) * 587 +
                  (bg & 255) * 114 >= 120000 ? 0x0b0c0e : 0xffffff) : 0xe4e6eb;
  rounded(x, y, w, h, bg);
  quad(x + (w - MARK_SIZE) / 2, y + (h - 68) / 2, MARK_SIZE, MARK_SIZE,
       icon * MARK_SIZE, 2, MARK_SIZE, MARK_SIZE, fg);
  gfx_aligned(x + 12, y + (h + 64) / 2, 21, 1, fg, w - 24, name, 1);
}
