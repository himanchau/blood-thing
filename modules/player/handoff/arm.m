// Single-use entry point. Reuse the companion's wire and helper contracts.
// Compile in this directory only. Never install over the normal companion.
#define main original_menu_entry
#import "../../../bridge/native/session.m"
#undef main

// Only the handoff branch is reachable. No cast.url, PiP, encoder or downloader.
@interface HandoffClip : Clip
@end
@implementation HandoffClip
- (void)run {
    if (!self.stopped && ![self handoff])
        [self emit:@"VEND\tCannot identify the current YouTube video\n" frame:NO];
}
@end

@interface HandoffLink : Link {
    BOOL video, armed, resolving, finishing;
    NSString *result;
    int status;
    double endAt;
}
- (void)arm:(unsigned)seconds;
- (void)finish:(int)code message:(const char *)message;
@end

@implementation HandoffLink
- (void)complete {
    [super close];
    if (!status && result) {
        fputs(result.UTF8String, stdout);
        fflush(stdout);
    }
    exit(status);
}
- (void)finish:(int)code message:(const char *)message {
    if (finishing)
        return;
    finishing = YES;
    status = code;
    if (message)
        fprintf(stderr, "%s\n", message);
    [clip stop];
    if (!ready)
        [self complete];
    [self send:@"Q\n"];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 500 * NSEC_PER_MSEC), dispatch_get_main_queue(),
                   ^{
                     [self complete];
                   });
}
- (void)close {
    if (!finishing) {
        status = 1;
        fprintf(stderr, "Panel connection ended\n");
    }
    [self complete];
}
- (void)arm:(unsigned)seconds {
    endAt = now() + seconds;
    ping = pong = now();
    [self connect];
}
- (void)tick {
    double time = now();
    if (finishing)
        return;
    if (time >= endAt || time - pong > 12) {
        [self finish:1 message:"Handoff timed out"];
        return;
    }
    if (ready && time - ping > 4) {
        ping = time;
        [self send:@"PING\n"];
    }
}
- (void)show {
    if (armed || !video || !stream2 || !media || finishing)
        return;
    NSDictionary *row = @{
        @"id" : @"media",
        @"label" : @"YouTube",
        @"title" : @"Play on Dash",
        @"subtitle" : @"Press the wheel to transfer from your Mac",
        @"status" : @"Press to transfer",
        @"command" : @YES,
        @"transport" : @YES
    };
    NSString *frame = frameRecord(@{@"app" : @"video", @"count" : @1, @"index" : @0, @"item" : row},
                                  @0, NO, YES, nil, 0, nil);
    if (!frame) {
        [self finish:1 message:"Video frame unavailable"];
        return;
    }
    [self send:frame];
    armed = YES;
    fprintf(stderr, "Video ready. Press the wheel.\n");
}
- (void)resolved:(NSString *)line {
    if (!resolving || finishing || !video)
        return;
    NSArray<NSString *> *fields = [line componentsSeparatedByString:@"\t"];
    if (fields.count != 4 || ![fields[0] isEqual:@"YOUTUBE"] ||
        !matches(fields[1], @"\\A[A-Za-z0-9_-]{11}\\z") ||
        !matches(fields[2], @"\\A[0-9]{1,9}\\z") || fields[2].longLongValue > 604800000 ||
        !matches(fields[3], @"\\A[01]\\n\\z")) {
        [self send:@"VEND\tCannot identify the current YouTube video\n"];
        [self finish:1 message:"Handoff unavailable"];
        return;
    }
    result = [NSString stringWithFormat:@"%@\t%lld\n", fields[1], fields[2].longLongValue / 1000];
    [self send:@"VEND\tOpening YouTube…\n"];
    [self finish:0 message:NULL];
}
- (void)receive:(NSString *)message {
    if ([message isEqual:@"BUSY"]) {
        [self finish:75 message:"Another session already owns forced USB"];
        return;
    }
    if ([message isEqual:@"CLOSED"] || [message isEqual:@"EXITING"]) {
        [self close];
        return;
    }
    if (finishing)
        return;
    if (!ready) {
        if (![message isEqual:@"READY"]) {
            [self finish:1 message:"Invalid panel greeting"];
            return;
        }
        ready = YES;
        ping = pong = now();
        [self send:@"S\t1\n"];
        fprintf(stderr, "USB handoff armed. Select Video (preset 2).\n");
        return;
    }
    if ([message isEqual:@"PONG"]) {
        pong = now();
        return;
    }
    if ([message isEqual:@"CAP\tMEDIA1"])
        media = YES;
    if ([message isEqual:@"CAP\tSTREAM2"])
        stream2 = YES;
    if ([message hasPrefix:@"OPEN\t"] || [message isEqual:@"COVER"] ||
        [message isEqual:@"MIRROR\tSTOP"]) {
        if (resolving || (armed && ![message isEqual:@"OPEN\tvideo"])) {
            [self finish:1 message:"Video selection cancelled"];
            return;
        }
        video = [message isEqual:@"OPEN\tvideo"];
        armed = NO;
    }
    [self show];
    if ([message isEqual:@"CAST\tSTART"] && video && armed && !resolving) {
        resolving = YES;
        endAt = MIN(endAt, now() + 7);
        clip = [HandoffClip new];
        __weak HandoffLink *weak = self;
        clip.send = ^(NSString *line) {
          [weak resolved:line];
        };
        [clip start];
    }
}
@end

// The bridge reads DASH_HANDOFF from its process environment. Resolve one
// trusted app location before starting the USB session or invoking the helper.
static BOOL resolveTools(void) {
    if (getenv("DASH_HANDOFF") && getenv("DASH_MEDIA_CONTROL"))
        return YES;
    NSString *app = nil;
    const char *override = getenv("DASH_APP");
    if (override) {
        app = [NSString stringWithUTF8String:override];
        if (!app.isAbsolutePath)
            return NO;
    } else {
        for (NSString *dir in NSSearchPathForDirectoriesInDomains(
                 NSApplicationDirectory, NSUserDomainMask | NSLocalDomainMask, YES)) {
            NSString *candidate = [dir stringByAppendingPathComponent:@"Dash.app"];
            if ([NSFileManager.defaultManager fileExistsAtPath:candidate]) {
                app = candidate;
                break;
            }
        }
    }
    NSDictionary *tools = @{
        @"DASH_HANDOFF" : @"Contents/MacOS/dash-handoff",
        @"DASH_MEDIA_CONTROL" : @"Contents/Resources/media/bin/media-control"
    };
    for (NSString *key in tools) {
        if (getenv(key.UTF8String))
            continue;
        NSString *path = [app stringByAppendingPathComponent:tools[key]];
        if (!path || setenv(key.UTF8String, path.fileSystemRepresentation, 0))
            return NO;
    }
    return YES;
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc != 2 || strcmp(argv[1], "--arm")) {
            fprintf(stderr, "Usage: arm --arm\n");
            return 2;
        }
        if (!resolveTools()) {
            fprintf(stderr, "Could not locate Dash.app\n");
            return 2;
        }
        NSDictionary *env = NSProcessInfo.processInfo.environment;
        adb = env[@"ADB"];
        serial = env[@"DASH_SERIAL"];
        NSString *timeout = env[@"DASH_ARM_SECONDS"] ?: @"60";
        if (!matches(serial, @"\\A[A-Za-z0-9][A-Za-z0-9._-]{0,95}\\z") ||
            !matches(timeout, @"\\A[1-9][0-9]{0,2}\\z") || timeout.integerValue > 300)
            return 2;
        for (NSString *key in @[ @"ADB", @"DASH_HANDOFF", @"DASH_MEDIA_CONTROL" ]) {
            NSString *path = env[key];
            if (!path.isAbsolutePath ||
                ![NSFileManager.defaultManager isExecutableFileAtPath:path]) {
                fprintf(stderr, "Missing executable %s\n", key.UTF8String);
                return 2;
            }
        }
        signal(SIGPIPE, SIG_IGN);
        HandoffLink *link = [HandoffLink new];
        dispatch_source_t signals[3];
        int names[3] = {SIGTERM, SIGINT, SIGHUP};
        for (int i = 0; i < 3; i++) {
            signal(names[i], SIG_IGN);
            signals[i] = dispatch_source_create(DISPATCH_SOURCE_TYPE_SIGNAL, names[i], 0,
                                                dispatch_get_main_queue());
            dispatch_source_set_event_handler(signals[i], ^{
              [link finish:1 message:"Cancelled"];
            });
            dispatch_resume(signals[i]);
        }
        dispatch_source_t timer =
            dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
        dispatch_source_set_timer(timer, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_MSEC * 200),
                                  NSEC_PER_MSEC * 200, NSEC_PER_MSEC * 20);
        dispatch_source_set_event_handler(timer, ^{
          [link tick];
        });
        dispatch_resume(timer);
        [link arm:(unsigned)timeout.integerValue];
        [NSRunLoop.mainRunLoop run];
        for (int i = 0; i < 3; i++)
            dispatch_source_cancel(signals[i]);
        dispatch_source_cancel(timer);
        return 1;
    }
}
