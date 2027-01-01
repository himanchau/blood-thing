#import <AppKit/AppKit.h>

@interface Viewer : NSObject <NSWindowDelegate>
@property(strong) NSTask *adb;
@property(strong) NSWindow *window;
@property(strong) NSImageView *display;
@end
@implementation Viewer
- (void)windowWillClose:(NSNotification *)n {
    if (self.adb.running) [self.adb terminate];
    [NSApp terminate:nil];
}
- (void)start {
    self.adb = [NSTask new];
    self.adb.executableURL = [NSURL fileURLWithPath:NSProcessInfo.processInfo.arguments[1]];
    self.adb.arguments = @[@"-s",NSProcessInfo.processInfo.arguments[2],@"shell",
        @"stty raw -echo && cd /var/blood-thing/current && LD_LIBRARY_PATH=. exec ./blood-thing --view"];
    NSPipe *pipe = [NSPipe pipe];
    self.adb.standardOutput = pipe;
    if (![self.adb launchAndReturnError:nil]) exit(1);
    NSRect rect = NSMakeRect(0,0,800,480);
    self.window = [[NSWindow alloc] initWithContentRect:rect styleMask:NSWindowStyleMaskTitled |
        NSWindowStyleMaskClosable | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.delegate = self;
    self.window.releasedWhenClosed = NO;
    self.window.contentAspectRatio = rect.size;
    self.window.title = @"Dash   /   Connecting over USB";
    self.window.backgroundColor = NSColor.blackColor;
    self.display = [[NSImageView alloc] initWithFrame:rect];
    self.display.imageScaling = NSImageScaleProportionallyUpOrDown;
    self.window.contentView = self.display;
    [self.window center];
    [self.window makeKeyAndOrderFront:nil];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        for (;;) @autoreleasepool {
            NSBitmapImageRep *frame = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL
                pixelsWide:800 pixelsHigh:480 bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES
                isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:3200 bitsPerPixel:32];
            // GLES emits rows from the bottom. Never cache images on disk.
            for (int y=479; y>=0; y--) {
                unsigned char *dst = frame.bitmapData + 3200*y;
                for (int have=0; have<3200;) {
                    ssize_t n=read(pipe.fileHandleForReading.fileDescriptor,dst+have,3200-have);
                    if (n<=0) {
                        dispatch_async(dispatch_get_main_queue(), ^{
                            self.window.title=@"Dash   /   Reconnect USB and reopen the viewer";
                            self.display.image=nil;
                        });
                        return;
                    }
                    have += n;
                }
            }
            dispatch_sync(dispatch_get_main_queue(), ^{
                NSImage *image=[[NSImage alloc] initWithSize:rect.size];
                [image addRepresentation:frame];
                self.display.image=image;
                self.window.title=@"Dash   /   USB   ·   Read only";
            });
        }
    });
}
@end

int main(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        Viewer *viewer = [Viewer new];
        [viewer start];
        [NSApp run];
    }
    return 0;
}
