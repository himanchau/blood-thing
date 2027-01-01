// Read validated ten millisecond blocks. --probe never opens a system output.
#include <AudioToolbox/AudioToolbox.h>
#include <dispatch/dispatch.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "wire.h"

enum { DEPTH = 4 };
static dispatch_semaphore_t released;
static AudioQueueRef output;
static AudioQueueBufferRef buffers[DEPTH];
static void completed(void *ctx, AudioQueueRef q, AudioQueueBufferRef buffer) {
    (void)ctx;
    (void)q;
    (void)buffer;
    dispatch_semaphore_signal(released);
}
static int prepare(void) {
    AudioStreamBasicDescription fmt = {.mSampleRate = RATE,
                                       .mFormatID = kAudioFormatLinearPCM,
                                       .mFormatFlags = kLinearPCMFormatFlagIsSignedInteger |
                                                       kAudioFormatFlagIsPacked,
                                       .mBytesPerPacket = FRAME,
                                       .mFramesPerPacket = 1,
                                       .mBytesPerFrame = FRAME,
                                       .mChannelsPerFrame = 2,
                                       .mBitsPerChannel = 16};
    released = dispatch_semaphore_create(DEPTH);
    if (AudioQueueNewOutput(&fmt, completed, NULL, NULL, NULL, 0, &output))
        return -1;
    for (int i = 0; i < DEPTH; i++)
        if (AudioQueueAllocateBuffer(output, BYTES, &buffers[i]))
            return -1;
    return 0;
}
static int enqueue(const Block *b) {
    if (dispatch_semaphore_wait(released, dispatch_time(DISPATCH_TIME_NOW, 2 * NSEC_PER_SEC)))
        return -1;
    AudioQueueBufferRef buf = buffers[b->sequence % DEPTH];
    memcpy(buf->mAudioData, b->pcm, BYTES);
    buf->mAudioDataByteSize = BYTES;
    if (AudioQueueEnqueueBuffer(output, buf, 0, NULL))
        return -1;
    if (b->sequence == 2 && AudioQueueStart(output, NULL))
        return -1;
    return 0;
}
int main(int argc, char **argv) {
    int probe = argc == 2 && !strcmp(argv[1], "--probe");
    if (!probe && (argc != 2 || strcmp(argv[1], "--play"))) {
        fprintf(stderr, "usage: play --probe | --play\n");
        return 2;
    }
    char greeting[8];
    if (fread(greeting, 1, sizeof greeting, stdin) != 8 || memcmp(greeting, GREETING, 8)) {
        fprintf(stderr, "Audio endpoint unavailable.\n");
        return 1;
    }
    fprintf(stderr, "Private audio ready, 48 kHz stereo (%s)\n", probe ? "probe" : "play");
    unsigned count = 0, nonzero = 0;
    int status = 0;
    for (;;) {
        Block b;
        size_t got = fread(&b, 1, sizeof b, stdin);
        if (!got && feof(stdin))
            break;
        if (got != sizeof b || memcmp(b.magic, "PCM1", 4) || b.sequence != count) {
            fprintf(stderr, "Invalid or incomplete PCM frame\n");
            status = 1;
            break;
        }
        if (probe) {
            for (size_t i = 0; i < BYTES; i++)
                if (b.pcm[i]) {
                    nonzero++;
                    break;
                }
            if (count % 100 == 99 || (nonzero == 1 && b.pcm[0]))
                fprintf(stderr, "%u blocks, %u nonzero\n", count + 1, nonzero);
        } else if ((!count && prepare()) || enqueue(&b)) {
            fprintf(stderr, "AudioQueue failed\n");
            status = 1;
            break;
        }
        count++;
    }
    if (output) {
        AudioQueueStop(output, true);
        AudioQueueDispose(output, true);
    }
    fprintf(stderr, "%u blocks received\n", count);
    return status || !count;
}
