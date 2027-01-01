// Hardware status is sampled only while Settings is visible. Never open a
// recording device. ALSA's status describes the PDM capture stream itself.
#pragma once
#include <sys/wait.h>
#ifndef SHIFT_MANAGED
#define SHIFT_MANAGED "/run/shift-managed"
#endif
#ifndef MIC_STATUS
#define MIC_STATUS "/proc/asound/card0/pcm0c/sub0/status"
#endif
#ifndef BACKLIGHT_ACTUAL
#define BACKLIGHT_ACTUAL "/sys/class/backlight/aml-bl/actual_brightness"
#endif

static int microphone_status(void) {
  FILE *f = fopen(MIC_STATUS, "r");
  if (!f) return 0;
  char line[80] = "";
  int read_ok = fgets(line, sizeof line, f) != NULL;
  fclose(f);
  if (!read_ok) return 0;
  if (!strcmp(line, "closed\n")) return 1;
  return !strncmp(line, "state:", 6) ? 2 : 0;
}
static int backlight_percent(void) {
  FILE *f = fopen(BACKLIGHT_ACTUAL, "r");
  if (!f) return 0;
  unsigned raw = 0;
  int ok = fscanf(f, "%u", &raw) == 1 && raw <= 255;
  fclose(f);
  // Inverted PWM on the Car Thing. The kernel exposes duty, not luminance.
  return ok ? (int)(((255 - raw) * 100 + 127) / 255) : 0;
}

static void controls_tick(Deck *d, int managed) {
  // Supervisor can take a second. Keep all input and drawing responsive.
  // Early startup queues the saved brightness until the service takes over.
  static pid_t child;
  if (d->light_pending && managed) {
    if (!child) {
      char choice[12];
      snprintf(choice, sizeof choice, "%d", d->light_pending - 1);
      child = fork();
      if (!child) {
        close(9); // Do not retain the launcher lock in a helper.
        execl("/bin/sh", "sh", "./standalone-service.sh", "brightness", choice,
              (char *)NULL);
        _exit(1);
      }
    }
    int status = 0;
    pid_t rc = child < 0 ? -1 : waitpid(child, &status, WNOHANG);
    if (rc > 0 || (rc < 0 && (child < 0 || errno != EINTR))) {
      if (rc > 0 && WIFEXITED(status) && !WEXITSTATUS(status)) {
        int next = d->light_pending - 1;
        if (d->brightness != next) {
          d->brightness = next;
          save_preferences(d);
        }
      } else {
        snprintf(d->note, sizeof d->note, "Brightness change failed");
        d->expiry = d->now + 3;
      }
      child = 0;
      d->light_pending = 0;
      d->status_at = 0;
      d->dirty = 1;
    }
  }
  if (!d->settings || d->now < d->status_at) return;
  d->status_at = d->now + 1;
  int mic = microphone_status(), light = backlight_percent();
  if (mic != d->mic || light != d->measured) d->dirty = 1;
  d->mic = mic;
  d->measured = light;
}
