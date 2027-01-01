// Mac/Linux host integration. No live device, renderer, or bridge required.
// From the repo root, use a temporary directory for the host-only library.
// tmp=$(mktemp -d)
// (cd renderer && blood build relay --emit cdylib --emit-header "$tmp/blood_wave.h" -o "$tmp/libgames.so")
// cc -std=gnu11 -I"$tmp" tests/games.c "$tmp/libgames.so" -lm -Wl,-rpath,"$tmp" -o "$tmp/play" && "$tmp/play"
#undef NDEBUG
#define _GNU_SOURCE
#include <assert.h>
#include "../native/deck.c"
#include "../native/games.c"

// Only the draw boundary is fake. Check all submitted pixel coordinates.
static int drawing, boxes, mono;

void input_hold_ms(int ms) { (void)ms; }
void gfx_begin(unsigned rgb) {
  assert(!drawing && (rgb == BLACK || rgb == 0));
  mono = !rgb;
  boxes = 0;
  drawing = 1;
}
void gfx_rect(int x, int y, int w, int h, unsigned rgb) {
  assert(drawing && rgb <= 0xffffff);
  if (mono) assert((rgb & 0xffff) == 0);
  assert(x >= 0 && y >= 0 && w > 0 && h > 0 && x + w <= 800 && y + h <= 480);
  boxes++;
}
void gfx_dash(const int32_t pose[9], int cx, int cy, enum dash_mode mode, unsigned rgb) {
  assert(pose && !pose[0] && mode == DASH_HEADER && cx == 48 && cy == 28);
  gfx_rect(cx - 26, cy - 26, 52, 52, rgb);
}
void gfx_slash(int x, int y, int w, int h, int skew, unsigned rgb) {
  gfx_rect(x, y, w + skew, h, rgb);
}
int gfx_text(int x, int y, int size, int face, unsigned rgb, int width, const char *text) {
  assert(text && *text && face >= 0 && face <= 2);
  gfx_rect(x, y - size, width, size, rgb);
  return width;
}
int gfx_aligned(int x, int y, int size, int face, unsigned rgb, int width, const char *text, int align) {
  assert(align == 1 || align == 2);
  return gfx_text(x,y,size,face,rgb,width,text);
}
void gfx_bloom(const unsigned char *intensity) {
  assert(drawing && mono && intensity && intensity[800 * 480 - 1] > 0);
}
void gfx_end(void) {
  assert(drawing && boxes < 1024);
  drawing = 0;
}

static void action(Deck *d, int kind, int delta) {
  gesture(d, (struct input_action){.kind = kind, .value = delta});
}

int main(void) {
  static Channel row = {.level = -1, .step = 1};
  static Catalog cat = {.count = 2, .accent = 0xff383d, .apps = {
      {.id = "snake", .count = 1, .rows = &row},
      {.id = "orbit", .count = 1, .rows = &row},
  }};
  Deck d = {.db = &cat, .standalone = 1, .native_only = 1, .peer = -1, .asleep = -1};
  Deck launcher = d;
  launcher.dash = launcher.intro = launcher.menu = 1;
  tick(&launcher, 0.1);
  assert(launcher.spinning && launcher.pose[0] == 1000);
  action(&launcher, INPUT_TURN, -1);
  assert(!launcher.intro && launcher.highlight == 1 && launcher.pose[0] == 0);
  tick(&launcher, 0.225);
  assert(launcher.spinning && launcher.pose[4] == -750);
  action(&launcher, INPUT_TURN, 1);
  assert(!launcher.highlight && launcher.pose[6] == -1);
  tick(&launcher, 0.95);
  assert(!launcher.spinning && launcher.dirty && !launcher.pose[4]);
  launcher.dirty = 0;
  tick(&launcher, 1.0);
  assert(!launcher.dirty);
  launcher.reverse = 1;
  action(&launcher, INPUT_TURN, -1);
  assert(launcher.pose[6] == 1 && launcher.highlight == cat.count);
  assert(!game_tick(&d) && game_draw(&d, 0));
  action(&d, INPUT_PRESS, 0);
  action(&d, INPUT_TURN, -1); // Clockwise goes right.
  d.now = 0.225;
  game_tick(&d);
  assert(rounds[0][16] == 246 && game_draw(&d, 5));
  action(&d, INPUT_PRESS, 0);
  d.now += 12;
  game_tick(&d);
  assert(rounds[0][0] == 3 && rounds[0][16] == 246);
  action(&d, INPUT_PRESS, 0);
  for (int i = 0; i < 10; i++) {
    d.now += 0.25;
    game_tick(&d);
  }
  assert(rounds[0][0] == 4 && game_draw(&d, 5));
  gesture(&d, (struct input_action){.kind = INPUT_TAP, .x = 600, .y = 400});
  assert(rounds[0][0] == RUNNING && rounds[0][16] == 220);
  action(&d, INPUT_BACK, 0);
  assert(!game_tick(&d) && d.menu && !game_draw(&d, 0) && rounds[0][0] == 3);
  action(&d, INPUT_TURN, -1);
  action(&d, INPUT_PRESS, 0);
  assert(d.active == 1 && !d.menu && !game_tick(&d) && game_draw(&d, 0));
  action(&d, INPUT_PRESS, 0);
  assert(game_tick(&d));
  action(&d, INPUT_TURN, -4);
  for (int i = 0; i < 160; i++) {
    d.now += 0.017;
    assert(game_tick(&d) && game_draw(&d, 60));
  }
  assert(rounds[1][1] == 10);
  action(&d, INPUT_PRESS, 0);
  assert(rounds[1][9] == 0);
  action(&d, INPUT_HOLD, 0);
  assert(!game_tick(&d) && rounds[1][0] == 3);
  action(&d, INPUT_PRESS, 0);
  for (int i = 0; i < 100; i++) action(&d, INPUT_TURN, INT_MIN);
  assert(rounds[1][8] >= 0 && rounds[1][8] < 24);
  action(&d, INPUT_EXIT, 0);
  assert(!game_tick(&d) && d.settings && !game_draw(&d, 0) && !d.quit);
  // Verify a full-size cover, an interrupted transfer and optimistic
  // volume while stale, unsequenced reads are still in flight.
  strcpy(cat.apps[0].id, "spotify");
  d.settings = 0;
  open_app(&d,0);
  d.connected = 1;
  char song[] = "D\tspotify\t0\t0\t1\t\t\t\ttest\tMusic\tDemo\tArtist\t\t\t48\t2\t1\t18\tPlaying\t48% vol\t0:01";
  char poll[sizeof song];
  memcpy(poll,song,sizeof song);
  assert(record(&d,song));
  action(&d,INPUT_TURN,-1);
  assert(d.remote.level==50 && !strcmp(d.remote.metric[1],"50% vol"));
  assert(record(&d,poll) && d.remote.level==50);
  char buf[2450], payload[2305];
  memset(payload,'A',2304);
  payload[2304]=0;
  snprintf(buf,sizeof buf,"ART\tother\t0\t%s",payload);
  assert(record(&d,buf) && d.cover_used==0);
  snprintf(buf,sizeof buf,"ART\ttest\t1728\t%s",payload);
  assert(record(&d,buf) && d.cover_used==0);
  for(int i=0; i<24; i++){
    snprintf(buf,sizeof buf,"ART\ttest\t%d\t%s",1728*i,payload);
    assert(record(&d,buf) && d.cover_revision==(unsigned)(i==23));
  }
  assert(d.cover_used==sizeof d.cover);
  payload[201]='!';
  snprintf(buf,sizeof buf,"ART\ttest\t0\t%s",payload);
  assert(record(&d,buf) && d.cover_used==0);
  char seek[] = "D\tspotify\t1\t0\t1\t\t\t\ttest\tMusic\tDemo\tArtist\t\t\t48\t2\t1\t2\tPlaying\t48% vol\t0:21 / 3:02";
  assert(record(&d,seek) && d.duration==182 && d.elapsed==21);
  action(&d,INPUT_TURN,-1);
  assert(d.elapsed==26 && d.remote.level==48);
  action(&d,INPUT_TURN,2);
  assert(d.elapsed==16);
  action(&d,INPUT_TURN,100);
  assert(d.elapsed==0);
  action(&d,INPUT_TURN,-100);
  assert(d.elapsed==181);
  // The fade runs only at the deadline. A periodic read must not make
  // controls reappear. A mode change, physical turn or new view does.
  char hints[] = "D\tspotify\t0\t0\t1\t\t\t\ttest\tMusic\tDemo\tArtist\t\tTurn to scrub\t48\t2\t1\t66\tPlaying\t48% vol\t0:21 / 3:02";
  char refresh[sizeof hints];
  memcpy(refresh,hints,sizeof hints);
  tick(&d,99.0); // Sample away from the header blink at 99.91s.
  assert(record(&d,hints) && hint_strength(&d)==255);
  d.dirty=0;
  tick(&d,101.99);
  assert(!d.dirty && hint_strength(&d)==255);
  tick(&d,102.1);
  assert(d.dirty && hint_strength(&d)>0 && hint_strength(&d)<255);
  d.dirty=0;
  tick(&d,102.25);
  assert(d.dirty && !hint_strength(&d));
  d.dirty=0;
  tick(&d,104.0);
  assert(!d.dirty);
  assert(record(&d,refresh) && !hint_strength(&d));
  action(&d,INPUT_TURN,-1);
  assert(hint_strength(&d)==255);
  tick(&d,108.0);
  assert(!hint_strength(&d));
  action(&d,INPUT_MENU,0);
  assert(d.menu && hint_strength(&d)==255);
  tick(&d,112.0);
  assert(!hint_strength(&d));
  open_app(&d,1);
  assert(hint_strength(&d)==255);
  tick(&d,116.0);
  action(&d,INPUT_TURN,1);
  assert(!hint_strength(&d));
  strcpy(cat.apps[0].id, "video");
  open_app(&d,0);
  char media[] = "D\tvideo\t0\t0\t1\t\t\t\tmedia\tPlaying\tTest\tMac\t\tClick to mirror\t20\t1\t1\t66\t0:06\t\t0:30";
  assert(record(&d, media));
  action(&d,INPUT_PRESS,0);
  assert(d.mirror==1);
  char invalid[] = "V\t0\t90000\tAAAA";
  assert(record(&d,invalid) && !d.mirror);
  action(&d,INPUT_PRESS,0);
  action(&d,INPUT_BACK,0);
  assert(!d.mirror && !d.menu);
  d.dash = 1;
  strcpy(cat.apps[0].id, "bloom");
  open_app(&d, 0);
  assert(!game_tick(&d) && game_draw(&d, 0));
  action(&d, INPUT_PRESS, 0);
  action(&d, INPUT_TURN, -2);
  assert(rounds[2][8] == 2);
  action(&d, INPUT_PRESS, 0);
  assert(rounds[2][1] == 100);
  for (int i = 0; i < 90; i++) {
    d.now += 0.017;
    assert(game_tick(&d) && game_draw(&d, 60));
  }
  action(&d, INPUT_HOLD, 0);
  assert(!game_tick(&d) && rounds[2][0] == 3);
  puts("Native game controls and scene bounds passed");
  return 0;
}
