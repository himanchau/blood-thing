// A signed URL never crosses USB or appears on a command line. Consume only
// the one private file queued from the menu and only on a live panel request.
#import <Foundation/Foundation.h>
#import <sys/stat.h>
#import <fcntl.h>
#import <unistd.h>

static NSString *takeClipURL(void) {
    NSString *home = NSProcessInfo.processInfo.environment[@"DASH_HOME"];
    if (!home.isAbsolutePath)
        return nil;
    NSString *path = [home stringByAppendingPathComponent:@"cast.url"];
    int fd = open(path.fileSystemRepresentation, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0)
        return nil;
    struct stat st, entry;
    uint8_t buf[4097];
    ssize_t n = 0;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == getuid() && !(st.st_mode & 077) &&
        st.st_nlink == 1 && !lstat(path.fileSystemRepresentation, &entry) && st.st_ino == entry.st_ino &&
        st.st_dev == entry.st_dev && !unlink(path.fileSystemRepresentation))
        n = read(fd, buf, sizeof(buf));
    close(fd);
    if (n <= 0 || n > 4096 || n != st.st_size || st.st_mtime > time(NULL) || st.st_mtime < time(NULL) - 900)
        return nil;
    for (ssize_t i = 0; i < n; ++i)
        if (buf[i] < 33 || buf[i] > 126 || buf[i] == '"' || buf[i] == '\\')
            return nil;
    NSString *text = [[NSString alloc] initWithBytes:buf length:n encoding:NSASCIIStringEncoding];
    NSURLComponents *parts = [NSURLComponents componentsWithString:text];
    if (![parts.scheme.lowercaseString isEqual:@"https"] || !parts.host.length || parts.user ||
        parts.password)
        return nil;
    return text;
}

// A single background reader waits for panel credits. No network, encoding or
// pipe reads block wheel events. The main queue controls cancellation and ACKs.
@interface Clip : NSObject {
    dispatch_semaphore_t credits;
    NSUInteger pending;
}
@property(nonatomic) BOOL wireless, stream2, youtube;
@property(atomic, strong) NSTask *capture;
@property(atomic, strong) NSFileHandle *controls;
@property(atomic, copy) NSString *reason;
@property(atomic) BOOL stopped;
@property(atomic, strong) NSTask *worker;
@property(nonatomic, copy) void (^send)(NSString *);
- (void)start;
- (void)stop;
- (void)ack;
- (void)control:(NSString *)command;
@end

@implementation Clip
- (void)stop {
    if (self.stopped)
        return;
    self.stopped = YES;
    dispatch_semaphore_signal(credits);
    NSTask *source = self.capture;
    if (source.running)
        [source terminate];
    NSTask *p = self.worker;
    if (p.running)
        [p terminate];
}
- (void)ack {
    if (pending) {
        pending--;
        dispatch_semaphore_signal(credits);
    }
}
- (void)emit:(NSString *)text frame:(BOOL)frame {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (!self.stopped) {
            if (frame)
                self->pending++;
            self.send(text);
        }
    });
}
- (BOOL)launch:(NSTask *)p {
    if (self.stopped)
        return NO;
    self.worker = p;
    p.standardError = NSFileHandle.fileHandleWithNullDevice;
    if (![p launchAndReturnError:nil])
        return NO;
    if (self.stopped) {
        [p terminate];
        return NO;
    }
    return YES;
}
- (BOOL)download:(NSString *)url to:(NSString *)dest {
    NSTask *p = [NSTask new];
    NSPipe *pipe = [NSPipe pipe];
#ifdef DASH_CLIP_FIXTURE
    p.executableURL = [NSURL fileURLWithPath:NSProcessInfo.processInfo.environment[@"FIXTURE_CURL"]];
#else
    p.executableURL = [NSURL fileURLWithPath:@"/usr/bin/curl"];
#endif
    p.arguments = @[
        @"--disable", @"--silent", @"--fail", @"--globoff", @"--location", @"--proto", @"=https",
        @"--proto-redir", @"=https", @"--max-redirs", @"4", @"--max-filesize", @"134217728", @"--max-time",
        @"90", @"--output", dest, @"--config", @"-"
    ];
    p.standardInput = pipe;
    p.standardOutput = NSFileHandle.fileHandleWithNullDevice;
    if (![self launch:p])
        return NO;
    NSString *config = [NSString stringWithFormat:@"url = \"%@\"\n", url];
    BOOL sent = [pipe.fileHandleForWriting writeData:[config dataUsingEncoding:NSASCIIStringEncoding]
                                               error:nil];
    [pipe.fileHandleForWriting closeFile];
    [p waitUntilExit];
    NSDictionary *attrs = [NSFileManager.defaultManager attributesOfItemAtPath:dest error:nil];
    return sent && p.terminationStatus == 0 && attrs.fileSize > 0 && attrs.fileSize <= 128 * 1024 * 1024;
}
- (BOOL)stream:(FILE *)file live:(BOOL)live {
    uint8_t header[32];
    if (fread(header, 1, 32, file) != 32 || memcmp(header, "DKIF", 4) || memcmp(header + 8, "VP80", 4))
        return NO;
    NSString *mode = self.stream2 ? (live ? @"\tLIVE" : @"\tCLIP") : @"";
    [self emit:[NSString stringWithFormat:@"VSTART\t%d%@\n", self.wireless ? 20 : 24, mode] frame:NO];
    BOOL started = NO;
    // Only legacy displays retain the entire clip.
    size_t legacyBytes = 0, legacyFrames = 0;
    while (!self.stopped)
        @autoreleasepool {
            size_t bytes = fread(header, 1, 12, file);
            if (!bytes && feof(file))
                return started;
            if (bytes != 12)
                return NO;
            uint32_t n;
            memcpy(&n, header, sizeof(n));
            n = CFSwapInt32LittleToHost(n);
            if (n < 3 || n > 65535)
                return NO;
            if (!self.stream2 && ((legacyBytes += n) > 24 * 1024 * 1024 || ++legacyFrames > 7200)) {
                self.reason = @"Update the display for longer clips";
                return NO;
            }
            started = YES;
            NSMutableData *data = [NSMutableData dataWithLength:n];
            if (fread(data.mutableBytes, 1, n, file) != n)
                return NO;
            dispatch_time_t deadline = self.stream2 && !live ? DISPATCH_TIME_FOREVER :
                dispatch_time(DISPATCH_TIME_NOW, 12 * NSEC_PER_SEC);
            if (dispatch_semaphore_wait(credits, deadline) || self.stopped)
                return NO;
            NSString *base64 = [data base64EncodedStringWithOptions:0];
            NSMutableString *packet = [NSMutableString string];
            for (NSUInteger i = 0; i < base64.length; i += 3072) {
                NSRange range = NSMakeRange(i, MIN(3072, base64.length - i));
                [packet appendFormat:@"V\t%lu\t%lu\t%@\n", (unsigned long)i, (unsigned long)base64.length,
                                     [base64 substringWithRange:range]];
            }
            [self emit:packet frame:YES];
        }
    return NO;
}
- (BOOL)encode:(NSString *)encoder source:(NSString *)file raw:(NSFileHandle *)raw {
    NSTask *p = [NSTask new];
    NSPipe *pipe = [NSPipe pipe];
    p.executableURL = [NSURL fileURLWithPath:encoder];
    NSString *filter = self.wireless ? @"fps=20,scale=384:216:force_original_aspect_ratio=decrease,pad=384:"
                                       @"216:(ow-iw)/2:(oh-ih)/2,format=yuv420p"
                                     : @"fps=24,scale=640:360:force_original_aspect_ratio=decrease,pad=640:"
                                       @"360:(ow-iw)/2:(oh-ih)/2,format=yuv420p";
    NSMutableArray *args = [@[ @"-nostdin", @"-loglevel", @"error" ] mutableCopy];
    if (raw) {
        [args addObjectsFromArray:@[
            @"-protocol_whitelist", @"pipe", @"-f", @"rawvideo", @"-pixel_format", @"bgra",
            @"-video_size", self.wireless ? @"384x216" : @"640x360",
            @"-framerate", self.wireless ? @"20" : @"24", @"-probesize", @"32",
            @"-analyzeduration", @"1", @"-threads", @"1", @"-i", @"pipe:0",
            @"-vf", @"format=yuv420p", @"-fps_mode", @"passthrough"
        ]];
    } else {
        [args addObjectsFromArray:@[
            @"-protocol_whitelist", @"file", @"-format_whitelist", @"mov,matroska,webm",
            @"-i", file, @"-vf", filter
        ]];
    }
    [args addObjectsFromArray:@[
        @"-map", @"0:v:0", @"-an", @"-sn", @"-dn", @"-flush_packets", @"1",
        @"-c:v",
        @"libvpx",
        @"-threads",
        @"3",
        @"-deadline",
        @"realtime",
        @"-cpu-used",
        @"5",
        @"-g",
        self.wireless ? @"10" : @"12",
        @"-lag-in-frames",
        @"0",
        @"-auto-alt-ref",
        @"0",
        @"-b:v",
        self.wireless ? @"240k" : @"500k",
        @"-f",
        @"ivf",
        @"pipe:1"
    ]];
    p.arguments = args;
    p.standardInput = raw ?: NSFileHandle.fileHandleWithNullDevice;
    p.standardOutput = pipe;
    if (![self launch:p])
        return NO;
    int fd = dup(pipe.fileHandleForReading.fileDescriptor);
    [pipe.fileHandleForReading closeFile];
    FILE *stream = fd >= 0 ? fdopen(fd, "rb") : NULL;
    BOOL ok = stream && [self stream:stream live:raw != nil];
    if (stream)
        fclose(stream);
    else if (fd >= 0)
        close(fd);
    if (!ok && p.running)
        [p terminate];
    [p waitUntilExit];
    return ok && p.terminationStatus == 0;
}
// The capture process owns the window picker. Its output is raw pixels only.
// Audio never enters this pipeline. A blocked transport backs up at most two
// unacknowledged frames, then the capture helper drops new samples.
- (void)control:(NSString *)command {
    NSFileHandle *channel = self.controls;
    if (!channel || self.stopped)
        return;
    NSData *line = [[command stringByAppendingString:@"\n"] dataUsingEncoding:NSASCIIStringEncoding];
    // One atomic, nonblocking write. Never stall the bridge behind a Mac player.
    ssize_t sent = write(channel.fileDescriptor, line.bytes, line.length);
    if (sent < 0 && errno == EAGAIN)
        self.send(@"N\tPlayer busy\n");
}

- (void)watchStatus:(NSFileHandle *)handle {
    @autoreleasepool {
        FILE *stream = fdopen(dup(handle.fileDescriptor), "r");
        if (!stream)
            return;
        char line[256];
        while (fgets(line, sizeof line, stream)) {
            if (!strcmp(line, "PICK\n"))
                [self emit:@"N\tChoose the PiP window on your Mac\n" frame:NO];
            else if (!strcmp(line, "NEED_CAPTURE\n"))
                [self emit:@"N\tChoose the PiP window on your Mac\n" frame:NO];
            else if (!strcmp(line, "NEED_AX\n"))
                [self emit:@"N\tOpen Chrome PiP or enable Accessibility in Dash\n" frame:NO];
            else if (!strcmp(line, "NO_PLAYER\n"))
                [self emit:@"N\tNo active player · Select a PiP window on Mac\n" frame:NO];
            else if (!strcmp(line, "NO_PIP\n"))
                [self emit:@"N\tOpen Picture in Picture, then select it on Mac\n" frame:NO];
            else if (!strcmp(line, "CONTROL\n"))
                [self emit:@"N\tUse the player controls on your Mac\n" frame:NO];
            else if (!strcmp(line, "CANCEL\n"))
                self.reason = @"PiP canceled";
            else if (!strcmp(line, "ENDED\n"))
                self.reason = @"PiP ended";
            else if (!strcmp(line, "ERROR\n"))
                self.reason = @"Open a PiP window and try again";
        }
        fclose(stream);
    }
}

- (void)live:(NSString *)encoder {
    NSString *helper = NSProcessInfo.processInfo.environment[@"DASH_PIP"];
    if (!helper.isAbsolutePath || ![NSFileManager.defaultManager isExecutableFileAtPath:helper]) {
        [self emit:@"VEND\tUpdate the Dash Mac app for PiP\n" frame:NO];
        return;
    }
    NSTask *source = [NSTask new];
    NSPipe *raw = [NSPipe pipe], *input = [NSPipe pipe], *status = [NSPipe pipe];
    source.executableURL = [NSURL fileURLWithPath:helper];
    source.arguments = @[ self.wireless ? @"Bluetooth" : @"USB" ];
    source.standardInput = input;
    source.standardOutput = raw;
    source.standardError = status;
    self.capture = source;
    if (self.stopped || ![source launchAndReturnError:nil]) {
        [self emit:@"VEND\tCould not start PiP on the Mac\n" frame:NO];
        return;
    }
    dispatch_group_t group = dispatch_group_create();
    dispatch_group_async(group, dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        [self watchStatus:status.fileHandleForReading];
    });
    NSFileHandle *writer = input.fileHandleForWriting;
    int fd = writer.fileDescriptor;
    if (!self.stopped && fcntl(fd, F_SETFL, O_NONBLOCK) == 0 && write(fd, "active\n", 7) == 7) {
        self.controls = writer;
        [self encode:encoder source:nil raw:raw.fileHandleForReading];
    }
    self.controls = nil;
    [writer closeFile];
    [raw.fileHandleForReading closeFile];
    if (source.running)
        [source terminate];
    [source waitUntilExit];
    dispatch_group_wait(group, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC));
    self.capture = self.worker = nil;
    [self emit:record(@[ @"VEND", self.reason ?: @"PiP stopped" ]) frame:NO];
}

// Only an explicit wheel request from a receiver advertising the YouTube
// player can read the URL. Send the video ID and clock, never query strings
// or credentials. Failure must not launch a capture picker on this path.
- (BOOL)handoff {
    NSString *path = NSProcessInfo.processInfo.environment[@"DASH_HANDOFF"];
    if (!path.isAbsolutePath) return NO;
    NSTask *source = [NSTask new];
    source.executableURL = [NSURL fileURLWithPath:path];
    source.standardInput = NSFileHandle.fileHandleWithNullDevice;
    NSPipe *pipe = [NSPipe pipe];
    source.standardOutput = pipe;
    if (![self launch:source]) return NO;
    NSData *body = [pipe.fileHandleForReading readDataToEndOfFile];
    [source waitUntilExit];
    self.worker = nil;
    if (self.stopped || source.terminationStatus || !body.length || body.length > 512) return NO;
    NSDictionary *data = [NSJSONSerialization JSONObjectWithData:body options:0 error:nil];
    if (![data isKindOfClass:NSDictionary.class] ||
        !matches(data[@"id"], @"\\A[A-Za-z0-9_-]{11}\\z") ||
        ![data[@"position"] isKindOfClass:NSNumber.class] ||
        ![data[@"playing"] isKindOfClass:NSNumber.class] ||
        CFGetTypeID((__bridge CFTypeRef)data[@"playing"]) != CFBooleanGetTypeID() ||
        CFGetTypeID((__bridge CFTypeRef)data[@"position"]) == CFBooleanGetTypeID()) return NO;
    double seconds = [data[@"position"] doubleValue];
    if (!(seconds >= 0 && seconds <= 604800)) return NO;
    [self emit:record(@[@"YOUTUBE",data[@"id"],@((long long)(seconds * 1000)),
                        @(jsonTrue(data[@"playing"]) ? 1 : 0)]) frame:NO];
    return YES;
}

- (void)run {
    NSString *home = NSProcessInfo.processInfo.environment[@"DASH_HOME"];
    NSString *path = [home stringByAppendingPathComponent:@"cast.url"];
    struct stat st;
    BOOL empty = home.isAbsolutePath && lstat(path.fileSystemRepresentation, &st) && errno == ENOENT;
    NSString *url = empty ? nil : takeClipURL();
    if (empty && self.youtube) {
        if (![self handoff]) [self emit:@"VEND\tCannot identify the current YouTube video\n" frame:NO];
        return;
    }
    // Older panels sent START unconditionally. A URL-only companion
    // must not start window capture when no receiver is available.
    if (empty && NSProcessInfo.processInfo.environment[@"DASH_HANDOFF"]) {
        [self emit:@"VEND\tPlayback stays on the Mac · Hold to play or pause\n" frame:NO];
        return;
    }
    if (!url && !(empty && self.stream2)) {
        [self emit:@"VEND\tNo queued video\n" frame:NO];
        return;
    }
    NSFileManager *fm = NSFileManager.defaultManager;
    NSString *encoder = NSProcessInfo.processInfo.environment[@"DASH_FFMPEG"];
    if (!encoder)
        encoder = [fm isExecutableFileAtPath:@"/opt/homebrew/bin/ffmpeg"] ? @"/opt/homebrew/bin/ffmpeg"
                                                                          : @"/usr/local/bin/ffmpeg";
    if (!encoder.isAbsolutePath || ![fm isExecutableFileAtPath:encoder]) {
        [self emit:@"VEND\tInstall FFmpeg with VP8 on the Mac\n" frame:NO];
        return;
    }
    if (!url) {
        [self live:encoder];
        return;
    }
    for (int i = 0; i < 4; ++i)
        dispatch_semaphore_signal(credits);
    NSString *dir = [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    if (![fm createDirectoryAtPath:dir
            withIntermediateDirectories:NO
                             attributes:@{NSFilePosixPermissions : @0700}
                                  error:nil]) {
        [self emit:@"VEND\tNo temporary storage available\n" frame:NO];
        return;
    }
    NSString *file = [dir stringByAppendingPathComponent:@"clip"];
    [self emit:@"N\tDownloading video…\n" frame:NO];
    BOOL ok = [self download:url to:file] && [self encode:encoder source:file raw:nil];
    [fm removeItemAtPath:dir error:nil];
    self.worker = nil;
    [self emit:ok ? @"VEOF\n" : record(@[ @"VEND", self.reason ?: @"Use a direct HTTPS MP4 or WebM clip" ]) frame:NO];
}
- (void)start {
    // A canceled transfer can still have six frames in flight. Start at
    // zero so releasing the semaphore never requires ACKs from a lost link.
    credits = dispatch_semaphore_create(0);
    for (int i = 0; i < 2; i++)
        dispatch_semaphore_signal(credits);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        [self run];
    });
}
@end
