// Build an exact allow-list on both ends. No URL, workspace path, session
// name, message, tool argument, terminal reference or action crosses the wire.
#import <Foundation/Foundation.h>
#import <sys/stat.h>
#import <unistd.h>
#import <fcntl.h>

#define ROW_LIMIT 65536
static NSString *only;
static int directory = -1;
static const char snapshot[] = "remote-agents.json";

static BOOL match(id value, NSString *pattern) {
    return [value isKindOfClass:NSString.class] && [value length] <= 240 &&
           [value rangeOfString:pattern options:NSRegularExpressionSearch].location != NSNotFound;
}
static BOOL validID(id value) { return match(value, @"\\Aagent:[0-9a-f]{24}\\z"); }
static NSString *metadata(id value, BOOL branch) {
    if (!match(value, branch ? @"\\A[\\p{L}\\p{N}][\\p{L}\\p{N}._ /+-]{0,35}\\z"
                             : @"\\A[\\p{L}\\p{N}][\\p{L}\\p{N}._ +-]{0,17}\\z") ||
        match(value, @"(?i)sk-|bearer |token=|secret|password|\\.\\.|^[a-f0-9]{24,}"))
        return @"";
    return value;
}
static NSData *project(NSData *input, BOOL importing) {
    if (!input.length || input.length > (importing ? ROW_LIMIT : 256 * 1024))
        return nil;
    NSArray *items = [NSJSONSerialization JSONObjectWithData:input options:0 error:nil];
    if (![items isKindOfClass:NSArray.class] || items.count > 64)
        return nil;
    NSMutableArray *rows = [NSMutableArray array];
    NSMutableSet *seen = [NSMutableSet set];
    for (NSDictionary *item in items) {
        if (![item isKindOfClass:NSDictionary.class])
            return nil;
        NSString *ident = item[@"id"];
        if (only && ![only isEqual:ident])
            continue;
        if (!validID(ident) || item[@"command"] != (__bridge id)kCFBooleanFalse ||
            [seen containsObject:ident])
            continue;
        NSString *label = item[@"label"];
        if (!match(label, @"\\A(Codex|Claude Code|OpenCode)\\z"))
            continue;
        NSString *source = item[@"status"];
        if (![source isKindOfClass:NSString.class] || source.length > 240)
            continue;
        NSArray *parts = [source componentsSeparatedByString:@"   ·   "];
        NSString *state = parts.firstObject;
        if (!match(state, @"\\A(Working|Active|Recent|Complete|Stopped|Idle|Waiting|Open)\\z"))
            continue;
        NSMutableArray *status = [NSMutableArray arrayWithObject:state];
        BOOL activity =
            parts.count > 1 &&
            match(parts[1], @"\\A(Reading files|Editing files|Writing files|Running a command|Searching "
                            @"code|Finding files|Searching the web|Delegating work|Using tools)\\z");
        if (activity)
            [status addObject:parts[1]];
        NSString *name = parts.count > (activity ? 2 : 1) ? metadata(parts.lastObject, NO) : @"";
        if (name.length)
            [status addObject:name];
        NSString *subtitle = @"No Git branch";
        NSString *raw = item[@"subtitle"];
        if ([raw isKindOfClass:NSString.class]) {
            for (NSString *prefix in @[ @"Branch · ", @"Last branch · " ]) {
                if ([raw hasPrefix:prefix]) {
                    NSString *ref = metadata([raw substringFromIndex:prefix.length], YES);
                    if (ref.length)
                        subtitle = [prefix stringByAppendingString:ref];
                }
            }
        }
        NSArray *values = item[@"metrics"];
        NSMutableArray *metrics = [NSMutableArray array];
        if ([values isKindOfClass:NSArray.class] && values.count <= 3) {
            for (id metric in values) {
                BOOL valid =
                    match(metric, @"\\A[0-9.,KMBT—% /]{1,29}( context| ctx| tokens| last turn| output)?\\z");
                [metrics addObject:valid ? metric : @""];
            }
        }
        [seen addObject:ident];
        [rows addObject:@{
            @"id" : ident,
            @"command" : @NO,
            @"label" : label,
            @"title" : name.length ? name : label,
            @"status" : [status componentsJoinedByString:@"   ·   "],
            @"subtitle" : subtitle,
            @"metrics" : metrics
        }];
    }
    NSData *data = [NSJSONSerialization dataWithJSONObject:rows options:0 error:nil];
    if (data.length > ROW_LIMIT)
        return nil;
    return data;
}

static BOOL publish(NSData *data) {
    if (!data.length || data.length > ROW_LIMIT)
        return NO;
    NSString *name = NSUUID.UUID.UUIDString;
    int fd = openat(directory, name.UTF8String, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0)
        return NO;
    BOOL ok = write(fd, data.bytes, data.length) == (ssize_t)data.length;
    if (close(fd) || !ok || renameat(directory, name.UTF8String, directory, snapshot)) {
        unlinkat(directory, name.UTF8String, 0);
        return NO;
    }
    return YES;
}

// Never start the provider until the peer proves possession of the key.
// Only run the packaged read-only subcommand. Its arguments are constant.
static NSData *readAgents(void) {
    NSURL *provider = [NSBundle.mainBundle.executableURL.URLByDeletingLastPathComponent
        URLByAppendingPathComponent:@"dash-agents"];
    NSDictionary *env = NSProcessInfo.processInfo.environment;
    NSTask *task = [NSTask new];
    task.executableURL = provider;
    task.arguments = @[ @"agents" ];
    task.environment = @{
        @"DASH_LOCAL_ONLY" : @"1",
        @"BLOOD_THING_AGENTS" : @"1",
        @"DASH_HOME" : env[@"DASH_HOME"],
        @"HOME" : env[@"HOME"]
    };
    task.standardInput = NSFileHandle.fileHandleWithNullDevice;
    task.standardError = NSFileHandle.fileHandleWithNullDevice;
    NSPipe *pipe = [NSPipe pipe];
    task.standardOutput = pipe;
    if (![task launchAndReturnError:nil])
        return nil;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 1500 * NSEC_PER_MSEC),
                   dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
                       if (task.running)
                           [task terminate];
                   });
    NSMutableData *bytes = [NSMutableData data];
    while (bytes.length <= 256 * 1024) {
        NSData *chunk = [pipe.fileHandleForReading readDataUpToLength:16384 error:nil];
        if (!chunk.length)
            break;
        [bytes appendData:chunk];
    }
    [pipe.fileHandleForReading closeFile];
    if (bytes.length > 256 * 1024 && task.running)
        [task terminate];
    [task waitUntilExit];
    if (task.terminationStatus)
        return nil;
    return project(bytes, NO);
}
