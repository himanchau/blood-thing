#define _XOPEN_SOURCE 700
#include <fcntl.h>
#include <ftw.h>
#include <unistd.h>
static int visit(const char *p, const struct stat *s, int k, struct FTW *ctx) {
  (void)ctx;
  if (k == FTW_F && S_ISREG(s->st_mode) && s->st_size > 8192) {
    int f = open(p, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (f >= 0) {
      posix_fadvise(f, 0, 0, POSIX_FADV_DONTNEED);
      close(f);
    }
  }
  return 0;
}
int main() { return nftw("root", visit, 12, FTW_PHYS | FTW_MOUNT); }
