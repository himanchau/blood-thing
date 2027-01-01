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

// Exercise the actual queue and wheel protocol without a decoder dependency.
static void video_stream(Deck *d) {
  unsigned char frame[4096] = {16, 0, 0, 0x9d, 1, 0x2a, 128, 2, 104, 1};
  struct Cast *c = d->cast = cast_buffer(24, CAST_CLIP);
  assert(c);
  frame[0] = 17;
  assert(!cast_append(d, frame, sizeof frame)); // must start on a keyframe
  for (int i=0; i<20000; ++i) {
    frame[0] = i % 12 ? 17 : 16;
    assert(cast_append(d, frame, sizeof frame));
    assert(c->size <= CAST_LIMIT && c->count - c->first <= c->slots);
    assert(!(cast_packet(c, c->first)->data[0] & 1));
    if (c->count - c->next >= 240) {
      assert(c->waiting == 1);
      c->next++;
      cast_credit(d);
      assert(!c->waiting);
    }
  }
  assert(c->first > 0 && c->count == 20000);
  cast_control(d, 0);
  assert(c->paused);
  for (int i=0; i<CAST_IN_FLIGHT; ++i)
    assert(cast_append(d, frame, sizeof frame));
  assert(c->waiting == CAST_IN_FLIGHT && !cast_append(d, frame, sizeof frame));
  cast_control(d, -100);
  assert(c->next == c->first && c->seek == c->first);
  cast_control(d, 100);
  assert(c->seek == c->count - 1);
  cast_control(d, 0);
  assert(!c->paused && !c->waiting);
  cast_free(d);

  int pair[2];
  assert(socketpair(AF_UNIX, SOCK_STREAM, 0, pair) == 0);
  d->peer = pair[0];
  d->mirror = 1;
  d->cast = cast_buffer(24, CAST_LIVE);
  assert(d->cast);
  action(d, INPUT_PRESS, 0);
  action(d, INPUT_TURN, -1);
  action(d, INPUT_TURN, 2);
  d->mirror = 2;
  gesture(d, (struct input_action){.kind = INPUT_TAP, .x = 12, .y = 12});
  gesture(d, (struct input_action){.kind = INPUT_TAP, .x = 400, .y = 240});
  gesture(d, (struct input_action){.kind = INPUT_TAP, .x = 790, .y = 465});
  assert(!d->menu && !d->cast->paused && d->cast->seek == -1);
  char actual[120] = {0};
  const char expected[] = "CAST\tTOGGLE\nCAST\tSEEK\t5\nCAST\tSEEK\t-10\n"
                          "CAST\tSEEK\t-5\nCAST\tTOGGLE\nCAST\tSEEK\t5\n";
  assert(recv(pair[1],actual,sizeof actual,MSG_DONTWAIT)==sizeof expected-1);
  assert(!strcmp(actual,expected));
  frame[0] = 16;
  assert(cast_append(d,frame,sizeof frame) && cast_append(d,frame,sizeof frame));
  assert(!cast_append(d,frame,sizeof frame)); // no ACK before decode
  char end[] = "VEND\tPlayer closed";
  assert(record(d,end) && !d->cast && !d->mirror && !strcmp(d->note,"Player closed"));
  d->peer = -1;
  close(pair[0]);
  close(pair[1]);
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
  assert(!launcher.spinning && launcher.eye_dx == 5 && !launcher.pose[4]);
  action(&launcher, INPUT_TURN, 1);
  assert(!launcher.highlight && launcher.eye_dx == -5);
  tick(&launcher, 0.51);
  assert(launcher.eye_dx < 0 && launcher.eye_dx > -5);
  tick(&launcher, 0.95);
  assert(!launcher.eye_dx);
  assert(!launcher.spinning && launcher.dirty && !launcher.pose[4]);
  launcher.dirty = 0;
  tick(&launcher, 1.0);
  assert(!launcher.dirty);
  launcher.reverse = 1;
  action(&launcher, INPUT_TURN, -1);
  assert(launcher.eye_dx == 5 && launcher.highlight == cat.count);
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
  // One click per ring. Turns cannot steer, a second click during
  // feedback cannot skip a ring, and the third stop ends the run.
  for (int i = 0; i < 3; i++) {
    assert(rounds[1][7] == i);
    int old = rounds[1][8];
    action(&d, INPUT_TURN, INT_MIN);
    assert(rounds[1][8] == old);
    int target = i == 2 ? 960 : 1080;
    while (rounds[1][3] < target) {
      d.now += 0.016;
      assert(game_tick(&d) && game_draw(&d, 60));
    }
    action(&d, INPUT_PRESS, 0);
    assert(rounds[1][19+i] >= 900 && game_draw(&d, 60));
    if (i < 2) {
      action(&d, INPUT_PRESS, 0);
      assert(rounds[1][7] == i);
      for (int j = 0; j < 43; j++) {
        d.now += 0.016;
        assert(game_tick(&d) && game_draw(&d, 60));
      }
    }
  }
  assert(rounds[1][0] == 5 && !game_tick(&d) && rounds[1][1] >= 2700);
  action(&d, INPUT_PRESS, 0);
  assert(game_tick(&d) && rounds[1][7] == 0);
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
  assert(d.cover_used==ART_BYTES);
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
  // Interleaved sleeve transfers survive navigation and repeated reads.
  open_app(&d,0);
  d.connected = 1;
  const char *covers[] = {"lp-000000000000000000000001","lp-000000000000000000000002"};
  const char *shelf = "D\tspotify\t0\t1\t4\tLeft\tRight\t\tpick:test\tLiked Songs\tTitle\tArtist\t\t\t-1\t1\t0\t33\t%s\t%s\tback";
  snprintf(buf,sizeof buf,shelf,covers[0],covers[1]);
  assert(record(&d,buf));
  int first=sleeve_slot(&d,covers[0]), second=sleeve_slot(&d,covers[1]);
  assert(first>=0 && second>=0 && first!=second);
  double since=d.title_since;
  for (int i=0; i<24; i++) {
    for (int j=0; j<2; j++) {
      memset(payload,'A'+j,2304);
      snprintf(buf,sizeof buf,"ART\t%s\t%d\t%s",covers[j],1728*i,payload);
      assert(record(&d,buf));
    }
  }
  tick(&d,118.0);
  snprintf(buf,sizeof buf,shelf,covers[1],covers[0]);
  assert(record(&d,buf) && d.title_since==since);
  assert(sleeve_slot(&d,covers[1])==second && d.sleeves[second].used==ART_BYTES);
  assert(sleeve_slot(&d,covers[0])==first && d.sleeves[first].used==ART_BYTES);
  assert(d.cover[first*ART_BYTES]==0 && d.cover[second*ART_BYTES]==4);
  // A player that already has the selected album must not request or
  // discard the shelf on entry, exit or a change of track on that album.
  snprintf(buf,sizeof buf,"D\tspotify\t0\t0\t1\t\t\t\ttrack\tPlaying\tTitle\tArtist\t\t\t50\t2\t1\t34\t%s\t50%% vol\t0:00 / 1:00",covers[0]);
  assert(record(&d,buf) && sleeve_slot(&d,covers[0])==first && d.sleeves[first].used==ART_BYTES);
  snprintf(buf,sizeof buf,shelf,covers[0],covers[1]);
  assert(record(&d,buf) && d.sleeves[second].used==ART_BYTES);
  memset(payload,'A',2304);
  strcpy(cat.apps[0].id, "mac");
  open_app(&d,0);
  const char grid[] = "D\tmac\t0\t0\t14\t\t\t\teditor\tRunning\tTest\t\t\t\t-1\t2\t1\t1\t\t0\ticons-g-fixture";
  strcpy(buf,grid);
  assert(record(&d,buf) && !d.cover_used);
  payload[201]='A';
  for (int i=0; i<24; i++) {
    snprintf(buf,sizeof buf,"ART\ticons-g-fixture\t%d\t%s",1728*i,payload);
    assert(record(&d,buf));
  }
  assert(d.cover_used==ART_BYTES);
  open_app(&d,0);
  strcpy(buf,grid);
  assert(record(&d,buf) && d.cover_used==ART_BYTES);
  snprintf(buf,sizeof buf,"ART\ticons-g-fixture\t0\t%s",payload);
  assert(record(&d,buf) && d.cover_used==ART_BYTES);
  strcpy(buf,grid);
  buf[strlen(buf)-1]='X';
  assert(record(&d,buf) && !d.cover_used);
  const char hd[] = "D\tmac\t0\t0\t14\t\t\t\teditor\tRunning\tTest\t\t\t\t-1\t2\t1\t1\t\t0\ticons-g-h-fixture";
  strcpy(buf,hd);
  assert(record(&d,buf) && !d.cover_used && art_bytes(&d)==GRID72_BYTES);
  unsigned rev=d.cover_revision;
  for (int i=0; i<96; i++) {
    assert(d.cover_revision==rev);
    snprintf(buf,sizeof buf,"ART\ticons-g-h-fixture\t%d\t%s",1728*i,payload);
    assert(record(&d,buf));
  }
  assert(d.cover_revision==rev+1 && d.cover_used==GRID72_BYTES);
  // A non-artwork app may replace the remote metadata between visits.
  strcpy(d.remote.metric[2], "other");
  open_app(&d,0);
  strcpy(buf,hd);
  assert(record(&d,buf) && d.cover_used==GRID72_BYTES);
  strcpy(cat.apps[0].id, "video");
  open_app(&d,0);
  char media[] = "D\tvideo\t0\t0\t1\t\t\t\tmedia\tPlaying\tTest\tMac\t\tClick to mirror\t20\t1\t1\t66\t0:06\t\t0:30";
  assert(record(&d, media));
  action(&d,INPUT_PRESS,0);
  assert(!d.mirror); // A normal playback click never starts screen capture.
  d.remote.flags |= 1;
  action(&d,INPUT_PRESS,0);
  assert(d.mirror==1);
  char invalid[] = "V\t0\t90000\tAAAA";
  assert(record(&d,invalid) && !d.mirror);
  action(&d,INPUT_PRESS,0);
  action(&d,INPUT_BACK,0);
  assert(!d.mirror && !d.menu);
  video_stream(&d);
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
