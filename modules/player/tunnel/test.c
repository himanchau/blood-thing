#define OFFLINE
#include "tunnel.c"
#include <assert.h>
static int parse(const char *s) {
    Client c = {.fd = -1};
    c.n = strlen(s);
    memcpy(c.buf, s, c.n);
    queued = 0;
    int ret = request(&c);
    if (ret < 0)
        return -1;
    if (c.state == CONNECTING)
        return 0;
    assert(strncmp((char *)c.buf, "HTTP/1.1 200", 12) == 0);
    assert(usb[0] == 'O' && usb[4] == serial);
    return 1;
}
int main(void) {
#ifdef SERVICE_X
    assert(parse("CONNECT Video.twimg.com:443 HTTP/1.1\r\n\r\n") == 1);
    assert(queued == HDR + 15 && memcmp(usb + HDR, "video.twimg.com", 15) == 0);
    assert(parse("CONNECT video.twimg.com:444 HTTP/1.1\r\n\r\n") == -1);
    assert(parse("CONNECT video.twimg.com.evil.test:443 HTTP/1.1\r\n\r\n") == -1);
    assert(parse("CONNECT extra.video.twimg.com:443 HTTP/1.1\r\n\r\n") == -1);
    assert(parse("CONNECT www.youtube.com:443 HTTP/1.1\r\n\r\n") == -1);
#else
    assert(parse("CONNECT video.twimg.com:443 HTTP/1.1\r\n\r\n") == -1);
    assert(parse("CONNECT YouTube.com:443 HTTP/1.1\r\nHost: youtube.com:443\r\n\r\n") == 1);
    assert(queued == HDR + 11 && memcmp(usb + HDR, "youtube.com", 11) == 0);
    assert(parse("CONNECT r5---sn-abcd.googlevideo.com:443 HTTP/1.1\r\n\r\n") == 1);
    assert(parse("CONNECT www.youtube-nocookie.com:443 HTTP/1.1\r\n") == 0);
    assert(parse("CONNECT www.youtube-nocookie.com:443 HTTP/1.1\r\n\r\nabc") == 1);
    assert(usb[queued - 3 - HDR] == 'D' && !memcmp(usb + queued - 3, "abc", 3));
    assert(parse("CONNECT youtube.com:80 HTTP/1.1\r\n\r\n") == -1);
    assert(parse("CONNECT youtube.com.evil.test:443 HTTP/1.1\r\n\r\n") == -1);
    assert(parse("CONNECT youtube.com@127.0.0.1:443 HTTP/1.1\r\n\r\n") == -1);
    assert(parse("CONNECT 127.0.0.1:443 HTTP/1.1\r\n\r\n") == -1);
    assert(parse("CONNECT wrongyoutube.com:443 HTTP/1.1\r\n\r\n") == -1);
    assert(parse("GET https://www.youtube.com/ HTTP/1.1\r\n\r\n") == -1);
#endif
    assert(serial > 0);
    puts("CONNECT checks passed");
}
