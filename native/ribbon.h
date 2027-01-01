#pragma once
#include "blood_wave.h"
#include <math.h>
#include <pthread.h>
#include <string.h>

// Single render thread. Only the pure Blood strip kernel runs off-thread.
// Prepare one frame ahead while the GPU draws and KMS waits for vblank.
static pthread_t ribbon_thread;
static pthread_mutex_t ribbon_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t ribbon_ready = PTHREAD_COND_INITIALIZER;
static struct {
  bool started, busy, stop;
  unsigned index, strands, count;
  double seconds;
} ribbon_job;
enum { RIBBON_VALUES = (484 * 128 - 2) * 3 };
static _Alignas(16) uint16_t ribbon_vertices[RIBBON_VALUES];

static void *ribbon_worker(void *unused) {
  (void)unused;
  pthread_mutex_lock(&ribbon_lock);
  for (;;) {
    while (!ribbon_job.busy && !ribbon_job.stop)
      pthread_cond_wait(&ribbon_ready, &ribbon_lock);
    if (ribbon_job.stop)
      break;
    pthread_mutex_unlock(&ribbon_lock);
    unsigned count = wave_strip(ribbon_job.seconds, ribbon_job.index,
                                ribbon_job.strands, ribbon_vertices, RIBBON_VALUES);
    pthread_mutex_lock(&ribbon_lock);
    ribbon_job.count = count;
    ribbon_job.busy = false;
    pthread_cond_signal(&ribbon_ready);
  }
  pthread_mutex_unlock(&ribbon_lock);
  return NULL;
}

static bool ribbon_heavy(unsigned strands) {
  return strands > 64 && strands <= 128;
}

static const uint16_t *ribbon_prepare(double seconds, unsigned index,
                                      unsigned strands, uint16_t *out,
                                      unsigned values, unsigned *count) {
  if (ribbon_heavy(strands)) {
    if (!ribbon_job.started)
      ribbon_job.started = pthread_create(&ribbon_thread, NULL, ribbon_worker, NULL) == 0;
    if (ribbon_job.started) {
      pthread_mutex_lock(&ribbon_lock);
      while (ribbon_job.busy)
        pthread_cond_wait(&ribbon_ready, &ribbon_lock);
      pthread_mutex_unlock(&ribbon_lock);
      // Discard predictions after a pause, scene change or missed refresh.
      if (ribbon_job.strands == strands && ribbon_job.index == index &&
          fabs(ribbon_job.seconds - seconds) < 0.012) {
        *count = ribbon_job.count;
        return ribbon_vertices;
      }
    }
  }
  *count = wave_strip(seconds, index, strands, out, values);
  return out;
}

// Call only after glBufferSubData has consumed the last prepared strip.
static void ribbon_queue_next(double seconds, unsigned index, unsigned strands) {
  if (!ribbon_heavy(strands) || !ribbon_job.started)
    return;
  pthread_mutex_lock(&ribbon_lock);
  ribbon_job.seconds = seconds + 1.0 / 60.0;
  ribbon_job.index = index;
  ribbon_job.strands = strands;
  ribbon_job.busy = true;
  pthread_cond_signal(&ribbon_ready);
  pthread_mutex_unlock(&ribbon_lock);
}

static void ribbon_close(void) {
  if (!ribbon_job.started)
    return;
  pthread_mutex_lock(&ribbon_lock);
  ribbon_job.stop = true;
  pthread_cond_signal(&ribbon_ready);
  pthread_mutex_unlock(&ribbon_lock);
  pthread_join(ribbon_thread, NULL);
  memset(&ribbon_job, 0, sizeof(ribbon_job));
}
