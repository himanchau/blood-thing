// Small AppKit boundary for the loopback Blood host. No window titles,
// screenshots, browser integration, or simulated typing.
#import <AppKit/AppKit.h>
#import <AudioToolbox/AudioHardwareService.h>
#import <IOKit/hidsystem/ev_keymap.h>

static int media(NSString *action, BOOL dry) {
    NSNumber *key = @{@"play": @(NX_KEYTYPE_PLAY), @"previous": @(NX_KEYTYPE_REWIND),
                      @"next": @(NX_KEYTYPE_FAST)}[action];
    if (!key) return 1;
    if (!dry && !CGPreflightPostEventAccess()) {
        puts("permission");
        return 0;
    }
    CGEventRef pair[2] = {NULL, NULL};
    for (int i = 0; i < 2; i++) {
        NSInteger code = key.intValue << 16 | ((10 + i) << 8);
        NSEvent *event = [NSEvent otherEventWithType:NSEventTypeSystemDefined
            location:NSZeroPoint modifierFlags:(10 + i) << 8 timestamp:NSProcessInfo.processInfo.systemUptime
            windowNumber:0 context:nil subtype:8 data1:code data2:-1];
        pair[i] = event.CGEvent;
        if (!pair[i]) return 1;
        if (dry) printf("%ld\n", (long)[NSEvent eventWithCGEvent:pair[i]].data1);
    }
    if (!dry) {
        CGEventPost(kCGHIDEventTap, pair[0]);
        CGEventPost(kCGHIDEventTap, pair[1]);
        puts("sent");
    }
    return 0;
}

static NSString *identity(NSRunningApplication *app) {
    return [NSString stringWithFormat:@"%d-%.0f", app.processIdentifier,
            app.launchDate.timeIntervalSince1970 * 1000];
}

// Same RGB565 layout as the player's artwork. Composite alpha on the tile.
static NSString *tile(NSImage *icon, int side) {
    uint8_t rgba[72*72*4] = {0};
    uint16_t pixels[72*72];
    CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
    CGContextRef ctx = CGBitmapContextCreate(rgba,side,side,8,side*4,space,
        kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    CGColorSpaceRelease(space);
    if (!ctx) return @"";
    CGContextSetRGBFillColor(ctx, 0x19/255., 0x1b/255., 0x20/255., 1);
    CGContextFillRect(ctx, CGRectMake(0,0,side,side));
    // Prefer the high-resolution representation before filtering down.
    NSRect box = NSMakeRect(0,0,side*2,side*2);
    CGImageRef image = [icon CGImageForProposedRect:&box context:nil hints:nil];
    if (image) {
        CGContextSetInterpolationQuality(ctx, kCGInterpolationHigh);
        CGContextDrawImage(ctx, CGRectMake(0,0,side,side), image);
    }
    CGContextRelease(ctx);
    for (int i=0; i<side*side; i++) {
        uint8_t *p = rgba + 4*i;
        pixels[i] = (p[0]>>3)<<11 | (p[1]>>2)<<5 | (p[2]>>3);
    }
    return [[NSData dataWithBytes:pixels length:side*side*2] base64EncodedStringWithOptions:0];
}

// Include the output level in the app snapshot. Avoid a second process and
// a synchronous Apple event on every Switcher open and periodic refresh.
static NSDictionary *systemAudio(void) {
    AudioObjectPropertyAddress p = { kAudioHardwarePropertyDefaultOutputDevice,
        kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain };
    AudioDeviceID device = kAudioObjectUnknown;
    UInt32 size = sizeof device, mute = 0;
    Float32 volume = 0;
    if (AudioObjectGetPropertyData(kAudioObjectSystemObject, &p, 0, NULL, &size, &device) ||
        device == kAudioObjectUnknown) return nil;
    p.mScope = kAudioDevicePropertyScopeOutput;
    p.mSelector = kAudioHardwareServiceDeviceProperty_VirtualMainVolume;
    size = sizeof volume;
    if (AudioObjectGetPropertyData(device, &p, 0, NULL, &size, &volume) ||
        !(volume >= 0 && volume <= 1)) return nil;
    p.mSelector = kAudioDevicePropertyMute;
    size = sizeof mute;
    AudioObjectGetPropertyData(device, &p, 0, NULL, &size, &mute);
    return @{@"id":@"sound", @"title":@"Volume", @"label":@"System audio",
             @"subtitle":@"System output", @"level":@(lroundf(volume * 100)),
             @"on":mute ? @NO : @YES, @"step":@2};
}

static int apps(NSString *target, int side) {
    NSWorkspace *workspace = NSWorkspace.sharedWorkspace;
    NSArray *running = workspace.runningApplications;
    NSMutableArray *rows = [NSMutableArray array];
    NSMutableOrderedSet *order = [NSMutableOrderedSet orderedSet];
    [order addObject:@(workspace.frontmostApplication.processIdentifier)];
    if (!target) {
        NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(
            kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID));
        for (NSDictionary *w in windows)
            if ([w[(id)kCGWindowLayer] intValue] == 0 && w[(id)kCGWindowOwnerPID])
                [order addObject:w[(id)kCGWindowOwnerPID]];
    }
    for (NSRunningApplication *app in running) [order addObject:@(app.processIdentifier)];
    for (NSNumber *pid in order) {
        NSRunningApplication *app = [NSRunningApplication runningApplicationWithProcessIdentifier:pid.intValue];
        if (!app || app.activationPolicy != NSApplicationActivationPolicyRegular ||
            app.terminated || !app.finishedLaunching || !app.localizedName.length) continue;
        NSString *uid = identity(app);
        if (target) {
            if (![target isEqualToString:uid]) continue;
            if (!(app.active || [app activateWithOptions:0])) return 1;
            // A successful request can still leave the app in the background.
            for (int i=0; i<25; i++) {
                if (workspace.frontmostApplication.processIdentifier == app.processIdentifier) break;
                [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.02]];
            }
            if (workspace.frontmostApplication.processIdentifier != app.processIdentifier) return 1;
            puts("focused");
            return 0;
        }
        NSString *name = [[app.localizedName componentsSeparatedByCharactersInSet:
            NSCharacterSet.controlCharacterSet] componentsJoinedByString:@" "];
        if (name.length > 48) name = [name substringWithRange:
            [name rangeOfComposedCharacterSequencesForRange:NSMakeRange(0,48)]];
        if ([name lengthOfBytesUsingEncoding:NSUTF8StringEncoding] > 200) continue;
        [rows addObject:@{@"id":uid, @"title":name, @"command":@YES,
            @"label":app.active ? @"Frontmost" : app.hidden ? @"Hidden" : @"Running",
            @"artwork":tile(app.icon, side)}];
        if (rows.count == 63) break;
    }
    if (target) return 1;
    NSDictionary *audio = systemAudio();
    if (audio) [rows addObject:audio];
    NSData *json = [NSJSONSerialization dataWithJSONObject:rows options:0 error:nil];
    if (!json) return 1;
    [NSFileHandle.fileHandleWithStandardOutput writeData:json];
    return 0;
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        NSArray *args = NSProcessInfo.processInfo.arguments;
        if (argc < 2) return 1;
        if (argc == 2 && [args[1] isEqual:@"list"]) return apps(nil,48);
        if (argc == 2 && [args[1] isEqual:@"grid"]) return apps(nil,36);
        if (argc == 2 && [args[1] isEqual:@"grid72"]) return apps(nil,72);
        if (argc == 3 && [args[1] isEqual:@"focus"]) return apps(args[2],0);
        if (argc == 2 && [args[1] isEqual:@"access"]) {
            puts(CGPreflightPostEventAccess() ? "ready" : "permission");
            return 0;
        }
        if (argc == 3 && [args[1] isEqual:@"check"]) return media(args[2], YES);
        return argc == 2 ? media(args[1], NO) : 1;
    }
}
