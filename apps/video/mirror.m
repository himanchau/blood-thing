// One window, no audio, no files. The picker grants access only to the
// selected window when the host lacks general screen recording permission.
#import <AppKit/AppKit.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#import <webp/encode.h>

static BOOL radio;

static void encode(const uint8_t *bgra, int w, int h, int stride) {
    uint8_t *data = NULL;
    size_t len = WebPEncodeBGRA(bgra, w, h, stride, radio ? 32 : 62, &data);
    if (!len || len > 65536) { WebPFree(data); return; }
    // Keep the wire format to a single opaque lossy VP8 frame.
    if (len > 20 && !memcmp(data+12, "VP8 ", 4)) {
        NSData *frame = [NSData dataWithBytesNoCopy:data length:len freeWhenDone:NO];
        puts([frame base64EncodedStringWithOptions:0].UTF8String);
        fflush(stdout);
    }
    WebPFree(data);
}

@interface Mirror : NSObject <SCStreamDelegate,SCStreamOutput,SCContentSharingPickerObserver>
@property(strong) SCStream *stream;
@end

@implementation Mirror
- (void)stream:(SCStream *)s didStopWithError:(NSError *)error { exit(2); }
- (void)stream:(SCStream *)s didOutputSampleBuffer:(CMSampleBufferRef)sample ofType:(SCStreamOutputType)t {
    @autoreleasepool {
        if (t != SCStreamOutputTypeScreen || !CMSampleBufferIsValid(sample)) return;
        CVPixelBufferRef buf = CMSampleBufferGetImageBuffer(sample);
        if (!buf || CVPixelBufferGetPixelFormatType(buf) != kCVPixelFormatType_32BGRA ||
            CVPixelBufferLockBaseAddress(buf, kCVPixelBufferLock_ReadOnly)) return;
        int w = (int)CVPixelBufferGetWidth(buf), h = (int)CVPixelBufferGetHeight(buf);
        int stride = (int)CVPixelBufferGetBytesPerRow(buf);
        // ScreenCaptureKit can supply transparent letterboxing. Encode
        // opaque black bars instead of transmitting an alpha plane.
        const uint8_t *source = CVPixelBufferGetBaseAddress(buf);
        uint8_t *pixels = malloc(w*h*4);
        if (!pixels) exit(4);
        for (int y=0; y<h; y++) {
            memcpy(pixels+y*w*4, source+y*stride, w*4);
            for (int x=0; x<w; x++) pixels[(y*w+x)*4+3] = 255;
        }
        CVPixelBufferUnlockBaseAddress(buf, kCVPixelBufferLock_ReadOnly);
        encode(pixels, w, h, w*4);
        free(pixels);
    }
}

- (void)begin:(SCContentFilter *)filter {
    if (self.stream) return;
    SCStreamConfiguration *c = [SCStreamConfiguration new];
    c.width = radio ? 256 : 512;
    c.height = radio ? 144 : 288;
    c.minimumFrameInterval = CMTimeMake(1, radio ? 10 : 24);
    c.queueDepth = 3;
    c.showsCursor = NO;
    c.capturesAudio = NO;
    c.preservesAspectRatio = YES;
    c.scalesToFit = YES;
    c.ignoreShadowsSingleWindow = YES;
    c.pixelFormat = kCVPixelFormatType_32BGRA;
    self.stream = [[SCStream alloc] initWithFilter:filter configuration:c delegate:self];
    if (![self.stream addStreamOutput:self type:SCStreamOutputTypeScreen
          sampleHandlerQueue:dispatch_queue_create("dash.video", DISPATCH_QUEUE_SERIAL) error:nil]) exit(3);
    [self.stream startCaptureWithCompletionHandler:^(NSError *error){ if (error) exit(3); }];
}
- (void)contentSharingPicker:(SCContentSharingPicker *)p didCancelForStream:(SCStream *)s { exit(0); }
- (void)contentSharingPickerStartDidFailWithError:(NSError *)e { exit(3); }
- (void)contentSharingPicker:(SCContentSharingPicker *)p didUpdateWithFilter:(SCContentFilter *)f
                  forStream:(SCStream *)s {
    dispatch_async(dispatch_get_main_queue(), ^{ [self begin:f]; });
}
- (void)choose {
    puts("PICK"); fflush(stdout);
    SCContentSharingPicker *picker = SCContentSharingPicker.sharedPicker;
    SCContentSharingPickerConfiguration *config = [SCContentSharingPickerConfiguration new];
    config.allowedPickerModes = SCContentSharingPickerModeSingleWindow;
    picker.defaultConfiguration = config;
    [picker addObserver:self];
    picker.active = YES;
    [picker presentPickerUsingContentStyle:SCShareableContentStyleWindow];
}
- (void)start:(pid_t)pid {
    if (pid <= 0 || !CGPreflightScreenCaptureAccess()) { [self choose]; return; }
    [SCShareableContent getShareableContentExcludingDesktopWindows:YES onScreenWindowsOnly:YES
        completionHandler:^(SCShareableContent *content, NSError *error){
            SCWindow *target = nil;
            for (SCWindow *win in content.windows) {
                if (win.owningApplication.processID != pid || win.windowLayer != 0 ||
                    win.frame.size.width < 180 || win.frame.size.height < 100) continue;
                if (target) { target = nil; break; }
                target = win;
            }
            dispatch_async(dispatch_get_main_queue(), ^{
                if (target) [self begin:[[SCContentFilter alloc] initWithDesktopIndependentWindow:target]];
                else [self choose];
            });
        }];
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 3) return 1;
        radio = !strcmp(argv[1], "Bluetooth");
        if (!strcmp(argv[2], "check")) {
            printf("%s\n", CGPreflightScreenCaptureAccess() ? "ready" : "picker");
            return 0;
        }
        if (!strcmp(argv[2], "fixture")) {
            int w = radio ? 256 : 512, h = w * 9/16;
            uint32_t *pixels = calloc(w*h, 4);
            for (int i = 0; i < w*h; i++)
                pixels[i] = i%w < w/3 ? 0xffff383d : i%w < 2*w/3 ? 0xff35cd86 : 0xff3366ff;
            encode((uint8_t *)pixels,w,h,w*4);
            free(pixels);
            return 0;
        }
        // A terminated bridge must also release a paused capture or picker.
        pid_t host = getppid();
        [NSTimer scheduledTimerWithTimeInterval:1 repeats:YES block:^(NSTimer *timer) {
            if (host <= 1 || getppid() != host) exit(0);
        }];
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        Mirror *mirror = [Mirror new];
        dispatch_async(dispatch_get_main_queue(), ^{ [mirror start:atoi(argv[2])]; });
        [NSApp run];
    }
    return 0;
}
