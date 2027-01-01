#include <stdint.h>
#define GREETING "DASHAUD1"
enum { RATE = 48000, FRAME = 4, BYTES = RATE * FRAME / 100 };
typedef struct {
    uint8_t magic[4];
    uint32_t sequence;
    uint8_t pcm[BYTES];
} Block;
_Static_assert(sizeof(Block) == BYTES + 8, "unexpected audio framing");
