// Full-size *sparse* synthetic files. Exclusive creation only, no arguments.
#include <CommonCrypto/CommonDigest.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

static const char *names[] = {
    "fip_a","fip_b","logo","dtbo_a","dtbo_b","vbmeta_a","vbmeta_b","boot_a",
    "boot_b","misc","system_a","system_b","settings","data","env","bootloader"
};
static const long sizes[] = {
    8192,8192,16384,8192,8192,2048,2048,32768,32768,16384,1056856,1056856,
    524288,4476752,16384,4096
};
static const char env[] = "active_slot=_a\ndisplay_width=800\ndisplay_height=480\nfirstboot=0\n";

static void checksum(FILE *manifest, const char *name) {
    FILE *in = fopen(name, "rb");
    static unsigned char block[1024 * 1024];
    unsigned char hash[32];
    CC_SHA256_CTX ctx;
    assert(in && CC_SHA256_Init(&ctx));
    size_t n;
    while ((n = fread(block, 1, sizeof block, in))) assert(CC_SHA256_Update(&ctx, block, n));
    assert(feof(in) && !fclose(in) && CC_SHA256_Final(hash, &ctx));
    for (int i = 0; i < 32; i++) fprintf(manifest, "%02x", hash[i]);
    fprintf(manifest, "  %s\n", name);
}

static void metadata(FILE *out, const char *name, const char *value) {
    FILE *f = fopen(name, "wx");
    assert(f && fputs(value, f) >= 0 && !fclose(f));
    checksum(out, name);
}

int main(void) {
    assert(!mkdir("partitions", 0700));
    FILE *out = fopen("SHA256SUMS", "wx");
    FILE *evidence = fopen("readback.txt", "wx");
    assert(out && evidence);
    for (int i = 0; i < 16; i++) {
        char path[80];
        const char *suffix = i == 10 || i == 11 ? "ext2" : i == 12 || i == 13 ? "ext4" : "dump";
        snprintf(path, sizeof path, "partitions/%s.%s", names[i], suffix);
        FILE *image = fopen(path, "wx");
        assert(image);
        unsigned char data[65536] = {0};
        if (i == 5 || i == 6) memcpy(data, "AVB0", 4);
        if (i == 7 || i == 8) memcpy(data, "ANDROID!", 8);
        if (i >= 10 && i <= 13) memcpy(data + 1080, "\x53\xef", 2);
        if (i == 14) {
            for (size_t j = 0; j < strlen(env); j++) data[4 + j] = env[j] == '\n' ? 0 : env[j];
            unsigned long crc = crc32(0, data + 4, sizeof data - 4);
            for (int j = 0; j < 4; j++) data[j] = crc >> (8*j);
        }
        if (i == 15) data[12] = 42;
        assert(fwrite(data, 1, sizeof data, image) == sizeof data);
        assert(!fflush(image) && !ftruncate(fileno(image), sizes[i] * 512) && !fclose(image));
        fprintf(evidence, "%s matches a second read from the device\n", names[i]);
        checksum(out, path);
    }
    assert(!fclose(evidence));
    metadata(out, "partitions/env.txt", env);
    metadata(out, "tool-revision", "da05fb49f7ebb2d0aebff128d3e197fd087d1709\n");
    metadata(out, "python-dependencies.txt", "pyusb==test\npyamlboot==test\n");
    metadata(out, "identity", "00000000000000000000000000000000 "
             "1111111111111111111111111111111111111111111111111111111111111111\n");
    checksum(out, "readback.txt");
    assert(!fclose(out));
}
