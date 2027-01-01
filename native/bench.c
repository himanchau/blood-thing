// Blood owns the retained scene, vertex stream and both shaders. This adapter
// binds the GLES2 ABI for either the bars or the ribbon stress scene.
#include "blood_wave.h"
#include "surface.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef unsigned U;
// clang-format off
#define API(X) \
  X(const char *, GetString, (U)) \
  X(U, GetError, (void)) \
  X(U, CreateShader, (U)) \
  X(void, ShaderSource, (U, int, const char *const *, const int *)) \
  X(void, CompileShader, (U)) \
  X(void, GetShaderiv, (U, U, int *)) \
  X(void, GetShaderInfoLog, (U, int, int *, char *)) \
  X(U, CreateProgram, (void)) \
  X(void, AttachShader, (U, U)) \
  X(void, LinkProgram, (U)) \
  X(void, GetProgramiv, (U, U, int *)) \
  X(void, UseProgram, (U)) \
  X(int, GetAttribLocation, (U, const char *)) \
  X(int, GetUniformLocation, (U, const char *)) \
  X(void, Uniform3f, (int, float, float, float)) \
  X(void, GenBuffers, (int, U *)) \
  X(void, BindBuffer, (U, U)) \
  X(void, BufferData, (U, ptrdiff_t, const void *, U)) \
  X(void, BufferSubData, (U, ptrdiff_t, ptrdiff_t, const void *)) \
  X(void, VertexAttribPointer, (U, int, U, unsigned char, int, const void *)) \
  X(void, EnableVertexAttribArray, (U)) \
  X(void, ClearColor, (float, float, float, float)) \
  X(void, Enable, (U)) \
  X(void, BlendFunc, (U, U)) \
  X(void, Viewport, (int, int, int, int)) \
  X(void, Clear, (U)) \
  X(void, DrawArrays, (U, int, int)) \
  X(void, ReadPixels, (int, int, int, int, U, U, void *)) \
  X(void, Finish, (void))
// clang-format on
#define DECL(type, name, args) static type(*gl##name) args;
API(DECL)
#define REQUIRE(cond)                                                          \
  do {                                                                         \
    if (!(cond)) {                                                             \
      fprintf(stderr, "Failed %s\n", #cond);                                   \
      exit(1);                                                                 \
    }                                                                          \
  } while (0)
#define LOAD(type, name, args)                                                 \
  gl##name = surface_proc("gl" #name);                                         \
  REQUIRE(gl##name);
enum {
  VERTEX = 0x8b31,
  FRAGMENT = 0x8b30,
  ARRAY_BUFFER = 0x8892,
  DYNAMIC_DRAW = 0x88e8,
  UNSIGNED_SHORT = 0x1403,
  TRIANGLES = 4,
  COLOR_BUFFER_BIT = 0x4000,
  WIDTH = 720,
  HEIGHT = 94
};
static _Alignas(16) uint64_t model;
static _Alignas(16) uint16_t xy[4320 * 128];
static unsigned strands;
static int values;
static double clock_ms(void) {
  struct timespec t;
  REQUIRE(!clock_gettime(CLOCK_MONOTONIC, &t));
  return t.tv_sec * 1000. + t.tv_nsec * 1e-6;
}
static U shader(U kind, uint32_t (*copy)(uint8_t *, size_t)) {
  char src[512], log[512] = {0};
  const char *p = src;
  int len = (int)copy((uint8_t *)src, sizeof src), ok = 0;
  REQUIRE(len > 0 && len <= (int)sizeof src);
  U s = glCreateShader(kind);
  glShaderSource(s, 1, &p, &len);
  glCompileShader(s);
  glGetShaderiv(s, 0x8b81, &ok);
  if (!ok) {
    glGetShaderInfoLog(s, sizeof log, NULL, log);
    fprintf(stderr, "%s\n", log);
  }
  REQUIRE(ok);
  return s;
}
static void setup(void) {
  API(LOAD)
  fprintf(stderr, "GL %s · %s\n", glGetString(0x1f01), glGetString(0x1f02));
  U p = glCreateProgram(), buffer;
  glAttachShader(p, shader(VERTEX, wave_vertex_shader));
  glAttachShader(p, shader(FRAGMENT, wave_fragment_shader));
  glLinkProgram(p);
  int ok = 0;
  glGetProgramiv(p, 0x8b82, &ok);
  REQUIRE(ok);
  glUseProgram(p);
  int a = glGetAttribLocation(p, "position"),
      c = glGetUniformLocation(p, "accent");
  REQUIRE(a >= 0 && c >= 0);
  glUniform3f(c, 1, 56 / 255.f, 61 / 255.f);
  glGenBuffers(1, &buffer);
  glBindBuffer(ARRAY_BUFFER, buffer);
  glBufferData(ARRAY_BUFFER, values * sizeof(uint16_t), NULL, DYNAMIC_DRAW);
  if (strands) {
    glEnable(0x0be2);
    glBlendFunc(1, 1);
  }
  glVertexAttribPointer(a, strands ? 3 : 2, UNSIGNED_SHORT, 0, 0, NULL);
  glEnableVertexAttribArray(a);
  glClearColor(11 / 255.f, 12 / 255.f, 14 / 255.f, 1);
  glViewport(40, 142, WIDTH, HEIGHT);
  REQUIRE(glGetError() == 0);
}
static void render(double t) {
  unsigned count = strands ? wave_ribbon(t, 0, strands, xy, values)
                           : wave_gpu_step(&model, 1, t, 0, xy, 1080);
  REQUIRE(count == (strands ? strands * 1440 : 540));
  glClear(COLOR_BUFFER_BIT);
  glBufferSubData(ARRAY_BUFFER, 0, values * sizeof(uint16_t), xy);
  glDrawArrays(TRIANGLES, 0, count);
}
// Read back once before timing. Check every pixel, tolerating RGB565 rounding.
static void verify(void) {
  static uint8_t rgba[WIDTH * HEIGHT * 4], mask[WIDTH * HEIGHT];
  glReadPixels(40, 142, WIDTH, HEIGHT, 0x1908, 0x1401, rgba);
  REQUIRE(glGetError() == 0);
  if (strands) {
    int lit = 0;
    for (int i = 0; i < WIDTH * HEIGHT; i++)
      if (rgba[i * 4] > 24)
        lit++;
    REQUIRE(lit > 100 && lit < WIDTH * HEIGHT);
    fprintf(stderr, "Ribbon %u strands, %d lit pixels, %u vertices\n", strands,
            lit, strands * 1440);
    return;
  }
  int mismatches = 0;
  for (int i = 0; i < 1080; i += 12) {
    int x = xy[i], y = xy[i + 1], r = xy[i + 4], b = xy[i + 5];
    REQUIRE(x == i / 12 * 8 && r == x + 5 && b <= HEIGHT && y < b);
    for (int j = y; j < b; j++)
      memset(mask + (HEIGHT - 1 - j) * WIDTH + x, 1, r - x);
  }
  for (int i = 0; i < WIDTH * HEIGHT; i++) {
    uint8_t *p = rgba + i * 4;
    mismatches += abs(p[0] - (mask[i] ? 255 : 11)) > 8 ||
                  abs(p[1] - (mask[i] ? 56 : 12)) > 8 ||
                  abs(p[2] - (mask[i] ? 61 : 14)) > 8;
  }
  fprintf(stderr, "Verified %d pixels, %d mismatches\n", WIDTH * HEIGHT,
          mismatches);
  REQUIRE(!mismatches);
}
static int compare(const void *a, const void *b) {
  double l = *(const double *)a, r = *(const double *)b;
  return (l > r) - (l < r);
}
static double gap[16384], submit[16384];
int main(int argc, char **argv) {
  int ms = argc >= 2 ? atoi(argv[1]) : 7000;
  strands = argc == 3 ? atoi(argv[2]) : 0;
  REQUIRE(argc <= 3 && ms >= 0 && ms <= 60000 && strands <= 128);
  values = strands ? 4320 * strands : 1080;
  alarm(ms / 1000 + 15);
  wave_open(&model, 1);
  REQUIRE(surface_open(800, 480, ms == 0));
  atexit(surface_close);
  setup();
  render(0);
  verify();
  if (ms) {
    double start = clock_ms(), last = start;
    do {
      render((last - start) * 0.001);
      REQUIRE(surface_swap());
      last = clock_ms();
    } while (last - start < 500);
    start = last;
    int n = 0;
    do {
      REQUIRE(n < 16384);
      render((last - start) * 0.001);
      submit[n] = clock_ms() - last;
      REQUIRE(surface_swap());
      double now = clock_ms();
      gap[n++] = now - last;
      last = now;
    } while (last - start < ms);
    glFinish();
    REQUIRE(glGetError() == 0);
    qsort(gap, n, sizeof(double), compare);
    qsort(submit, n, sizeof(double), compare);
    printf("{\"frames\":%d,\"ms\":%.3f,\"fps\":%.3f,\"p50\":%.3f,\"p95\":%.3f,"
           "\"p99\":%.3f,\"max\":%.3f,\"submitP95\":%.3f}\n",
           n, last - start, n * 1000. / (last - start), gap[(n - 1) / 2],
           gap[(n * 95 - 1) / 100], gap[(n * 99 - 1) / 100], gap[n - 1],
           submit[(n * 95 - 1) / 100]);
  }
  REQUIRE(wave_close(&model, 1));
  return 0;
}
