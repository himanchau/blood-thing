// The pinned image consists of zeros except for a 32-byte slot record. Verify
// its exact SHA-256 at build time before emitting the seven valid live records.
#include "api.h"
#include <CommonCrypto/CommonDigest.h>
#include <stdio.h>

int main(void) {
    static uint8_t image[8388608];
    uint8_t data[32], digest[32];
    puts("static const unsigned char records[7][32] = {");
    for (unsigned left = 1; left <= 7; left++) {
        if (!dash_record(left, data, sizeof data) ||
            dash_slot(data, sizeof data, image + 2048, 32) != left ||
            !CC_SHA256(image, sizeof image, digest) ||
            !dash_misc_digest(digest, sizeof digest)) return 1;
        printf("  {");
        for (unsigned i = 0; i < 32; ++i) printf("%s0x%02x", i ? "," : "", data[i]);
        puts("},");
    }
    puts("};");
    return ferror(stdout) ? 1 : 0;
}
