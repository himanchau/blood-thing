// Dash's Mac companion. All connection state and protocol mutations live on
// the main queue. Every reply belongs to one connection and one selection.
#import "records.h"
#import "requests.h"
#import "cast.h"
#import <fcntl.h>
#import <unistd.h>

static double now(void) { return NSProcessInfo.processInfo.systemUptime; }
static void report(const char *state) {
    printf("DASH\towned\t%s\n", state);
    fflush(stdout);
}
static NSString *catalog, *serial, *adb, *radio;
static NSMutableSet *apps;
static NSDictionary *actions;
static NSSet *liveApps;

@interface Link : NSObject {
    NSTask *task;
    Clip *clip;
    NSFileHandle *reader, *writer;
    dispatch_source_t source;
    NSMutableData *input, *output;
    BOOL wireless, ready, closed, online, hints, media, shelf, shelf2, grid14, grid72, stream2, youtube, draining;
    double ping, pong, lastRead, nextArt;
    NSInteger minute;
    NSUInteger generation, inboxGeneration, focusVersion;
    NSString *active, *turnOrigin, *lastCard, *artKey;
    NSMutableArray *jobs;
    NSDictionary *latest, *card;
    NSURLSessionDataTask *polling, *working, *art;
    NSDictionary *sleeveURLs;
    NSArray *visibleSleeves;
    NSMutableDictionary *sleeveTasks, *sleeveTokens;
    NSCache *coverCache;
}
- (void)connect;
- (void)close;
- (void)tick;
@end

// Race authenticated radio against USB. Only one peer may issue host actions.
// Replacing a connection drops all pending work and never replays user input.
static Link *current, *usbLink, *radioLink;
static double usbRetry, radioRetry;
@implementation Link
- (void)select:(NSString *)app {
    generation++;
    focusVersion++;
    [clip stop];
    clip = nil;
    active = app;
    latest = nil;
    turnOrigin = artKey = nil;
    for (NSURLSessionDataTask *transfer in sleeveTasks.allValues) [transfer cancel];
    sleeveTasks = sleeveTokens = nil;
    sleeveURLs = nil;
    visibleSleeves = nil;
    [jobs removeAllObjects];
    [working cancel];
    [art cancel];
    working = art = nil;
    lastRead = 0;
}
- (void)close {
    if (closed)
        return;
    closed = YES;
    [self select:nil];
    [polling cancel];
    if (source)
        dispatch_source_cancel(source);
    [writer closeFile];
    if (task.running)
        [task terminate];
    if (wireless) {
        radioLink = nil;
        radioRetry = now() + 14;
        if (ready)
            usbRetry = 0;
    } else {
        usbLink = nil;
        usbRetry = now() + 2;
    }
    if (current == self) {
        current = nil;
        report("offline");
    }
}
- (void)flush {
    while (!closed && output.length) {
        ssize_t n = write(writer.fileDescriptor, output.bytes, output.length);
        if (n > 0)
            [output replaceBytesInRange:NSMakeRange(0, n) withBytes:NULL length:0];
        else if (n < 0 && errno == EINTR)
            continue;
        else if (n < 0 && errno == EAGAIN) {
            if (!draining) {
                draining = YES;
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 15000000), dispatch_get_main_queue(), ^{
                    self->draining = NO;
                    [self flush];
                });
            }
            return;
        } else
            [self close];
    }
}
- (void)send:(NSString *)text {
    if (closed || !ready)
        return;
    NSData *bytes = [text dataUsingEncoding:NSUTF8StringEncoding];
    if (!bytes || output.length + bytes.length > 1024 * 1024) {
        [self close];
        return;
    }
    [output appendData:bytes];
    [self flush];
}
- (void)sendArt:(NSData *)data key:(NSString *)key token:(NSString *)token offset:(NSUInteger)offset {
    BOOL album = [key hasPrefix:@"lp-"] && sleeveTokens[key] != nil;
    if (closed || (album ? sleeveTokens[key] : artKey) != token || data.length != ([key hasPrefix:@"icons-g-h-"] ? 165888 : 41472))
        return;
    NSData *block = [data subdataWithRange:NSMakeRange(offset, 1728)];
    [self send:record(@[ @"ART", key, @(offset), [block base64EncodedStringWithOptions:0] ])];
    if (offset + 1728 < data.length)
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, [key hasPrefix:@"icons-"] || album ?
                                     (wireless ? 6000000 : 0) : (wireless ? 10000000 : 0)), dispatch_get_main_queue(), ^{
            [self sendArt:data key:key token:token offset:offset + 1728];
        });
}
// Requests refer only to the current shelf and its two lookahead IDs. Limit repeated
// requests, discard superseded transfers and keep a bounded RAM cache.
- (void)sendSleeve:(NSString *)key {
    NSString *url = sleeveURLs[key];
    if (!url || sleeveTokens[key] || closed) return;

    NSString *token = NSUUID.UUID.UUIDString;
    sleeveTokens[key] = token;
    // Send the selected cover first. If the dial moves, a pending
    // preload can become the center without restarting the fetch.
    NSInteger delay = [visibleSleeves.firstObject isEqual:key] ? 0 :
        [visibleSleeves containsObject:key] ? 40 : 175;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, delay * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        if (self->sleeveTokens[key] == token) [self loadSleeve:key url:url token:token];
    });
}
- (void)loadSleeve:(NSString *)key url:(NSString *)url token:(NSString *)token {
    NSData *cached = [coverCache objectForKey:key];
    if (cached) {
        [self sendArt:cached key:key token:token offset:0];
    } else {
        sleeveTasks[key] = fetch([NSURLRequest requestWithURL:[NSURL URLWithString:url]], 2 * 1024 * 1024,
            ^(NSData *data) {
                if (self->sleeveTokens[key] != token) return;
                [self->sleeveTasks removeObjectForKey:key];
                NSData *pixels = coverPixels(data);
                if (!pixels) return;
                [self->coverCache setObject:pixels forKey:key];
                [self sendArt:pixels key:key token:token offset:0];
            });
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 2 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        if (self->sleeveTokens[key] == token) {
            [self->sleeveTasks[key] cancel];
            [self->sleeveTasks removeObjectForKey:key];
            [self->sleeveTokens removeObjectForKey:key];
        }
    });
}
- (BOOL)publish:(NSDictionary *)frame sequence:(NSNumber *)seq {
    NSString *icons = nil;
    NSInteger volume = 0;
    NSData *page = [active isEqual:@"mac"] ? switcherPage(frame[@"icons"], &icons, &volume) : nil;
    NSArray *sleeves = frame[@"sleeves"];
    BOOL browsing = shelf && media && [active isEqual:@"spotify"] && [sleeves isKindOfClass:NSArray.class] &&
        sleeves.count == 3 && [frame[@"item"][@"dial"] isEqual:@"browse"];
    NSMutableDictionary *urls = [NSMutableDictionary dictionary];
    if ([active isEqual:@"spotify"] && !coverCache) { coverCache = [NSCache new]; coverCache.countLimit = 24; }
    BOOL player = shelf2 && media && [active isEqual:@"spotify"] && !browsing &&
                  coverURL(frame[@"item"][@"artwork"]);
    visibleSleeves = nil;
    if (browsing || player) {
        NSMutableArray *keys = [NSMutableArray array];
        if (browsing) {
            for (NSString *artwork in sleeves) [keys addObject:sleeveID(artwork, urls)];
        } else {
            NSArray *metrics = frame[@"item"][@"metrics"];
            if ([metrics isKindOfClass:NSArray.class] && metrics.count == 3)
                [keys addObjectsFromArray:metrics];
            else [keys addObjectsFromArray:@[@"", @"", @""]];
            keys[0] = sleeveID(frame[@"item"][@"artwork"],urls);
        }
        visibleSleeves = keys;
        NSMutableDictionary *copy = [frame mutableCopy], *row = [frame[@"item"] mutableCopy];
        // On SHELF2 the footer labels are rendered locally. Reuse the two
        // neighbor fields for the covers beyond either edge of the screen.
        NSArray *nearby = frame[@"nearby"];
        if (shelf2 && browsing && [nearby isKindOfClass:NSArray.class] && nearby.count == 2) {
            copy[@"next"] = sleeveID(nearby[0],urls);
            copy[@"previous"] = sleeveID(nearby[1],urls);
        }
        row[@"metrics"] = keys;
        copy[@"item"] = row;
        frame = copy;
        if (!sleeveTokens) {
            sleeveTokens = [NSMutableDictionary dictionary];
            sleeveTasks = [NSMutableDictionary dictionary];
        }
    }
    for (NSString *key in sleeveTokens.allKeys) {
        if (!urls[key]) {
            [sleeveTasks[key] cancel];
            [sleeveTasks removeObjectForKey:key];
            [sleeveTokens removeObjectForKey:key];
        }
    }
    sleeveURLs = urls;
    if ([active isEqual:@"video"] && [frame[@"item"][@"id"] isEqual:@"media"]) {
        // The command bit tells the physical wheel it has a transfer
        // target. Ordinary presses remain local media-key commands.
        NSMutableDictionary *copy = [frame mutableCopy], *row = [frame[@"item"] mutableCopy];
        NSString *home = NSProcessInfo.processInfo.environment[@"DASH_HOME"];
        NSString *file = [home stringByAppendingPathComponent:@"cast.url"];
        struct stat st;
        BOOL queued = home.isAbsolutePath && !lstat(file.fileSystemRepresentation,&st) &&
                      S_ISREG(st.st_mode) && st.st_mtime >= time(NULL) - 900;
        row[@"command"] = youtube || queued ? @YES : @NO;
        copy[@"item"] = row;
        frame = copy;
    }
    NSString *data = frameRecord(frame, seq, hints, media, icons, volume, [active isEqual:@"mac"] ? @2 : nil);
    if (!data)
        return NO;
    [self send:data];
    NSString *key = icons ?: frame[@"item"][@"id"];
    NSString *url = frame[@"item"][@"artwork"];
    BOOL jpeg =
        !player && !browsing && [active isEqual:@"spotify"] && coverURL(url);
    if (!media || (!page && !jpeg)) {
        artKey = nil;
        [art cancel];
        art = nil;
        return YES;
    }
    NSString *token = [NSString stringWithFormat:@"%@:%@", key, page ? @"" : url];
    if ([token isEqual:artKey] && now() < nextArt)
        return YES;
    [art cancel];
    artKey = token;
    nextArt = INFINITY;
    // The display discards superseded sequence numbers. Do not mark a page
    // sent when a newer wheel event is already waiting for its own frame.
    if (page && jobs.count) {
        artKey = nil;
        return YES;
    }
    if (page)
        [self sendArt:page key:key token:token offset:0];
    else {
        // A click can reuse the image that was just visible on the shelf.
        NSString *albumID = sleeveID(url,[NSMutableDictionary dictionary]);
        NSData *cached = [coverCache objectForKey:albumID];
        if (cached) {
            [self sendArt:cached key:key token:token offset:0];
            return YES;
        }
        NSURLRequest *req = [NSURLRequest requestWithURL:[NSURL URLWithString:url]];
        art = fetch(req, 2 * 1024 * 1024, ^(NSData *bytes) {
            if (self->artKey != token)
                return;
            self->art = nil;
            NSData *pixels = coverPixels(bytes);
            if (pixels) {
                [self->coverCache setObject:pixels forKey:albumID];
                [self sendArt:pixels key:key token:token offset:0];
            } else
                self->nextArt = now() + 30;
        });
    }
    return YES;
}
- (void)process {
    while (!closed && !working && jobs.count) {
        NSDictionary *job = jobs[0];
        [jobs removeObjectAtIndex:0];
        NSString *action = job[@"action"], *selected = job[@"selected"];
        NSNumber *seq = job[@"seq"];
        NSMutableDictionary *body =
            [@{@"app" : active, @"action" : action, @"delta" : job[@"delta"]} mutableCopy];
        if (grid14 && [active isEqual:@"mac"]) {
            body[@"grid14"] = @YES;
            if (grid72) body[@"grid72"] = @YES;
        }
        if ([action isEqual:@"read"]) {
            if (!latest && ([active isEqual:@"spotify"] || [active isEqual:@"mac"]))
                body[@"opening"] = @YES;
        } else {
            if (!latest || !online)
                continue;
            NSString *key = latest[@"item"][@"id"];
            BOOL follow = [action isEqual:@"turn"] && ([active isEqual:@"relay"] || [active isEqual:@"mac"] ||
                ([active isEqual:@"spotify"] && [latest[@"item"][@"dial"] isEqual:@"browse"]));
            if (![job[@"matched"] boolValue] || (!follow && ![selected isEqual:key])) {
                [self publish:latest sequence:seq];
                [self send:@"N\tState changed · Check the selection\n"];
                continue;
            }
            body[@"live"] = @YES;
            body[@"selected"] = key;
        }
        NSUInteger token = generation;
        working = host(@"/input", body, ^(NSDictionary *frame) {
            if (self->closed || token != self->generation)
                return;
            self->working = nil;
            self->lastRead = now();
            BOOL valid = [frame[@"app"] isEqual:self->active];
            if (valid && jsonTrue(frame[@"live"]) && [self publish:frame sequence:seq]) {
                self->latest = frame;
                if ([self->active isEqual:@"spotify"] && [frame[@"item"][@"id"] isEqual:@"starting"])
                    self->lastRead = now() - 1.1;
                // Older displays encode an off-center tap as a turn. Both
                // settle once here. New displays send a direct page press.
                NSUInteger revision = [job[@"focusVersion"] unsignedIntegerValue];
                NSDictionary *item = frame[@"item"];
                if ([self->active isEqual:@"mac"] && [action isEqual:@"turn"] &&
                    [job[@"delta"] intValue] && self->focusVersion == revision &&
                    jsonTrue(item[@"command"]) && !jsonTrue(frame[@"detail"]) &&
                    ![item[@"id"] isEqual:@"sound"] && ![item[@"id"] isEqual:body[@"selected"]] &&
                    ![frame[@"note"] length]) {
                    NSString *target = item[@"id"];
                    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 200 * NSEC_PER_MSEC),
                                   dispatch_get_main_queue(), ^{
                        if (self->focusVersion == revision && !self->closed && self->online &&
                            [self->latest[@"item"][@"id"] isEqual:target] && !self->working)
                            [self enqueue:@"focus" selected:target delta:0 sequence:seq.intValue];
                    });
                }
            } else {
                if (self->latest)
                    [self send:record(@[ @"L", self->active ])];
                [self->clip stop];
                self->clip = nil;
                self->latest = nil;
                self->artKey = nil;
                if (!valid)
                    [self send:@"N\tHost action unavailable\n"];
            }
            [self process];
        });
    }
}
- (void)enqueue:(NSString *)action selected:(NSString *)selected delta:(int)delta sequence:(int)seq {
    if (!online || ![liveApps containsObject:active] || ![apps containsObject:active])
        return;
    BOOL turn = [action isEqual:@"turn"];
    if (![action isEqual:@"read"]) focusVersion++;
    if (![action isEqual:@"read"] && !latest)
        return;
    NSDictionary *item = latest[@"item"];
    BOOL matched = [selected isEqual:item[@"id"]] || (turn && working && [selected isEqual:turnOrigin]);
    turnOrigin = turn && matched ? selected : nil;
    BOOL adjust = turn && matched && [active isEqual:@"spotify"] &&
                  ([item[@"dial"] isEqual:@"volume"] || [item[@"dial"] isEqual:@"seek"]);
    NSDictionary *last = jobs.lastObject;
    if (adjust && [last[@"adjust"] boolValue] && [selected isEqual:last[@"selected"]] &&
        [last[@"delta"] intValue] * delta > 0) {
        delta = MAX(-100, MIN(100, delta + [last[@"delta"] intValue]));
        [jobs removeLastObject];
    }
    if (jobs.count >= 24) {
        [self send:@"N\tHost busy\n"];
        return;
    }
    [jobs addObject:@{
        @"focusVersion" : @(focusVersion),
        @"action" : action,
        @"selected" : selected,
        @"delta" : @(delta),
        @"seq" : @(seq),
        @"matched" : @(matched),
        @"adjust" : @(adjust)
    }];
    [self process];
}
- (void)readApp {
    if (!working)
        [self enqueue:@"read" selected:@"" delta:0 sequence:0];
}
- (void)poll:(NSDictionary *)answer {
    BOOL inbox = [apps containsObject:@"inbox"];
    NSString *path = inbox ? @"/inbox" : @"/boot";
    NSDictionary *body = inbox ? (answer ?: @{@"action" : @"read"}) : nil;
    NSUInteger epoch = ++inboxGeneration;
    polling = host(path, body, ^(NSDictionary *data) {
        if (self->closed || self->inboxGeneration != epoch)
            return;
        self->polling = nil;
        NSString *text = inbox ? cardRecord(data) : nil;
        if (!data || (inbox && !text) ||
            (!inbox && (!jsonTrue(data[@"native"]) || jsonTrue(data[@"preview"])))) {
            if (self->online) {
                self->online = NO;
                self->card = nil;
                self->lastCard = nil;
                [self select:self->active];
                [self send:@"S\t0\n"];
            }
            if (answer)
                [self send:@"N\tCheck connection before trying again\n"];
            return;
        }
        if (!self->online) {
            self->online = YES;
            [self send:@"S\t1\n"];
            [self readApp];
        }
        if (inbox) {
            self->card = data;
            if (![self->lastCard isEqual:text])
                [self send:text];
            self->lastCard = text;
        }
        if (answer) {
            NSString *status = data[@"status"];
            [self send:[status isEqual:@"answered"]    ? @"N\tAnswer sent\n"
                       : [status isEqual:@"dismissed"] ? @"N\tDismissed\n"
                                                       : @"N\tQuestion changed\n"];
        }
    });
}
- (void)tick {
    double time = now();
    if (time - pong > (!ready && wireless ? 45 : 12.5)) {
        [self close];
        return;
    }
    if (!ready || closed)
        return;
    if (time - ping >= 4) {
        ping = time;
        [self send:@"PING\n"];
    }
    NSDateComponents *parts = [NSCalendar.currentCalendar components:NSCalendarUnitHour | NSCalendarUnitMinute
                                                            fromDate:NSDate.date];
    NSInteger local = parts.hour * 60 + parts.minute;
    if (local != minute) {
        minute = local;
        [self send:record(@[ @"T", @(minute) ])];
    }
    if (!polling)
        [self poll:nil];
    double refresh = [active isEqual:@"video"]     ? 0.5
                     : [active isEqual:@"relay"]   ? 0.9
                     : [active isEqual:@"spotify"] ? 1.2
                                                   : 5;
    if (time - lastRead >= refresh)
        [self readApp];
}
- (void)receive:(NSString *)message {
    if ([message isEqual:@"CLOSED"] || [message isEqual:@"BUSY"] || [message isEqual:@"EXITING"]) {
        [self close];
        return;
    }
    if (!ready) {
        if (![message isEqual:@"READY"])
            return;
        if (current && !wireless) {
            [self close];
            return;
        }
        ping = pong = now();
        ready = YES;
        current = self;
        if (wireless)
            [usbLink close];
        [self send:catalog];
        if (!closed)
            report(wireless ? "Bluetooth" : "USB");
        [self tick];
        return;
    }
    NSArray<NSString *> *f = [message componentsSeparatedByString:@"\t"];
    if ([message isEqual:@"PONG"])
        pong = now();
    else if ([message isEqual:@"CAP\tHINTS1"])
        hints = YES;
    else if ([message isEqual:@"CAP\tMEDIA1"])
        media = YES;
    else if ([message isEqual:@"CAP\tGRID14"])
        grid14 = YES;
    else if ([message isEqual:@"CAP\tSHELF1"])
        shelf = YES;
    else if ([message isEqual:@"CAP\tSHELF2"])
        shelf2 = shelf = YES;
    else if (shelf && [active isEqual:@"spotify"] && f.count == 2 && [f[0] isEqual:@"SLEEVE"])
        [self sendSleeve:f[1]];
    else if ([message isEqual:@"CAP\tGRID72"])
        grid72 = YES;
    else if ([message isEqual:@"CAP\tSTREAM2"])
        stream2 = YES;
    else if ([message isEqual:@"CAP\tYOUTUBE1"])
        youtube = YES;
    else if ([message isEqual:@"COVER"])
        [self select:nil];
    else if (f.count == 2 && [f[0] isEqual:@"OPEN"] && [apps containsObject:f[1]]) {
        [self select:f[1]];
        [self readApp];
    } else if (f.count == 6 && [f[0] isEqual:@"EVENT"] && [f[1] isEqual:active] && actions[f[3]] &&
               matches(f[2], @"\\A[1-9][0-9]{0,7}\\z") && f[2].intValue <= 10000000 &&
               matches(f[4], @"\\A-?[0-9]{1,3}\\z") && abs(f[4].intValue) <= 100 && keyOK(f[5], 100)) {
        [self enqueue:actions[f[3]] selected:f[5] delta:f[4].intValue sequence:f[2].intValue];
    } else if (f.count == 3 && [f[0] isEqual:@"ANSWER"] && matches(f[2], @"\\A[0-3]\\z")) {
        if (!online || !f[1].length || ![card[@"id"] isEqual:f[1]] ||
            f[2].integerValue >= (NSInteger)[card[@"choices"] count]) {
            [self send:@"N\tCheck the current question and press again\n"];
            return;
        }
        card = nil;
        [polling cancel];
        [self poll:@{@"action" : @"answer", @"id" : f[1], @"index" : @(f[2].intValue)}];
    } else if ([message isEqual:@"MIRROR\tACK"])
        [clip ack];
    else if ([message isEqual:@"MIRROR\tSTOP"]) {
        [clip stop];
        clip = nil;
    } else if ([message isEqual:@"CAST\tTOGGLE"]) {
        [clip control:@"toggle"];
    } else if (f.count == 3 && [f[0] isEqual:@"CAST"] && [f[1] isEqual:@"SEEK"] &&
               matches(f[2], @"\\A-?[1-9][0-9]{0,2}\\z") && abs(f[2].intValue) <= 500) {
        [clip control:[NSString stringWithFormat:@"seek %d", MAX(-30, MIN(30, f[2].intValue))]];
    } else if ([message isEqual:@"CAST\tSTART"] && [active isEqual:@"video"] && online &&
               [latest[@"item"][@"id"] isEqual:@"media"]) {
        [clip stop];
        clip = [Clip new];
        clip.wireless = wireless;
        clip.stream2 = stream2;
        clip.youtube = youtube;
        __weak Link *link = self;
        clip.send = ^(NSString *text) {
            [link send:text];
        };
        [clip start];
    }
}
- (void)read {
    uint8_t bytes[16384];
    ssize_t count = read(reader.fileDescriptor, bytes, sizeof(bytes));
    if (count < 0 && (errno == EAGAIN || errno == EINTR))
        return;
    if (count <= 0) {
        [self close];
        return;
    }
    [input appendBytes:bytes length:count];
    while (!closed) {
        const uint8_t *start = input.bytes, *end = memchr(start, '\n', input.length);
        if (!end) {
            if (input.length > 4096)
                [self close];
            return;
        }
        if (end - start > 4096) {
            [self close];
            return;
        }
        NSString *line = [[NSString alloc] initWithBytes:start
                                                  length:end - start
                                                encoding:NSUTF8StringEncoding];
        if (!line) {
            [self close];
            return;
        }
        [input replaceBytesInRange:NSMakeRange(0, end - start + 1) withBytes:NULL length:0];
        [self receive:[line hasSuffix:@"\r"] ? [line substringToIndex:line.length - 1] : line];
    }
}
- (void)connect {
    input = [NSMutableData data];
    output = [NSMutableData data];
    jobs = [NSMutableArray array];
    minute = -1;
    pong = now();
    task = [NSTask new];
    wireless = self == radioLink;
    task.executableURL = [NSURL fileURLWithPath:wireless ? radio : adb];
    if (!wireless) {
        NSString *command =
            @"cd /var/blood-thing/current && test -S /tmp/blood-thing.sock && stty raw -echo && "
             "export LD_LIBRARY_PATH=. && exec ./blood-thing --attach";
        if (!radio)
            command = [command stringByAppendingString:@" --force-usb"];
        task.arguments = @[ @"-s", serial, @"shell", command ];
    }
    NSPipe *inPipe = [NSPipe pipe], *outPipe = [NSPipe pipe];
    writer = inPipe.fileHandleForWriting;
    reader = outPipe.fileHandleForReading;
    task.standardInput = inPipe;
    task.standardOutput = outPipe;
    task.standardError = NSFileHandle.fileHandleWithNullDevice;
    if (![task launchAndReturnError:nil]) {
        [self close];
        return;
    }
    if (fcntl(writer.fileDescriptor, F_SETFL, O_NONBLOCK) < 0 ||
        fcntl(reader.fileDescriptor, F_SETFL, O_NONBLOCK) < 0) {
        [self close];
        return;
    }
    source = dispatch_source_create(DISPATCH_SOURCE_TYPE_READ, reader.fileDescriptor, 0,
                                    dispatch_get_main_queue());
    dispatch_source_set_event_handler(source, ^{
        [self read];
    });
    dispatch_source_set_cancel_handler(source, ^{
        [self->reader closeFile];
    });
    dispatch_resume(source);
}
@end

int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc != 2 || strcmp(argv[1], "--menu"))
            return 2;
        NSDictionary *env = NSProcessInfo.processInfo.environment;
        adb = env[@"ADB"] ?: @".local/platform-tools/adb";
        NSString *file = env[@"DASH_CATALOG"] ?: @"installer/bundle/catalog.tsv";
        catalog = [NSString stringWithContentsOfFile:file encoding:NSUTF8StringEncoding error:nil];
        serial = env[@"DASH_SERIAL"]
                     ?: [[NSString stringWithContentsOfFile:@".local/paired-device"
                                                   encoding:NSUTF8StringEncoding
                                                      error:nil]
                            stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
        if (!matches(serial, @"\\A[A-Za-z0-9][A-Za-z0-9._-]{0,95}\\z")) {
            report("unpaired");
            return 0;
        }
        NSString *port = env[@"DASH_HOST_PORT"] ?: @"8174";
        if (!matches(port, @"\\A[1-9][0-9]{3,4}\\z") || port.intValue < 1024 || port.intValue > 65535)
            return 2;
        origin = [@"http://127.0.0.1:" stringByAppendingString:port];
        NSString *config = [env[@"DASH_HOME"] stringByAppendingPathComponent:@"radio.json"];
        if (![env[@"BLOOD_THING_TRANSPORT"] isEqual:@"usb"] && [env[@"DASH_RADIO"] isAbsolutePath] &&
            config.isAbsolutePath &&
            [NSFileManager.defaultManager isExecutableFileAtPath:env[@"DASH_RADIO"]] &&
            [NSFileManager.defaultManager fileExistsAtPath:config])
            radio = env[@"DASH_RADIO"];
        if (![catalog hasPrefix:@"B\t1\t"] || ![catalog hasSuffix:@"\nEND\n"] ||
            ![NSFileManager.defaultManager isExecutableFileAtPath:adb])
            return 2;
        apps = [NSMutableSet set];
        for (NSString *row in [catalog componentsSeparatedByString:@"\n"]) {
            NSArray *parts = [row componentsSeparatedByString:@"\t"];
            if (parts.count == 6 && [parts[0] isEqual:@"A"])
                [apps addObject:parts[1]];
        }
        liveApps = [NSSet setWithArray:@[ @"relay", @"video", @"mac", @"spotify" ]];
        actions = @{
            @"1" : @"turn",
            @"2" : @"press",
            @"3" : @"hold",
            @"4" : @"back",
            @"9" : @"previous",
            @"10" : @"next"
        };
        signal(SIGPIPE, SIG_IGN);
        report("offline");
        dispatch_source_t control =
            dispatch_source_create(DISPATCH_SOURCE_TYPE_READ, STDIN_FILENO, 0, dispatch_get_main_queue());
        dispatch_source_set_event_handler(control, ^{
            char buffer[64];
            if (read(STDIN_FILENO, buffer, sizeof(buffer)) <= 0) {
                [usbLink close];
                [radioLink close];
                exit(0);
            }
        });
        dispatch_resume(control);
        dispatch_source_t timer =
            dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0, dispatch_get_main_queue());
        dispatch_source_set_timer(timer, DISPATCH_TIME_NOW, NSEC_PER_SEC / 2, NSEC_PER_MSEC * 30);
        dispatch_source_set_event_handler(timer, ^{
            [usbLink tick];
            [radioLink tick];
            if (radio && !radioLink && now() >= radioRetry) {
                radioLink = [Link new];
                [radioLink connect];
            }
            if (!current && !usbLink && now() >= usbRetry) {
                usbLink = [Link new];
                [usbLink connect];
            }
        });
        dispatch_resume(timer);
        [NSRunLoop.mainRunLoop run];
        dispatch_source_cancel(timer);
        dispatch_source_cancel(control);
    }
    return 0;
}
