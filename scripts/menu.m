// A menu bar front end for the existing paired bridge. No new network port.
// Mode changes arrive on a pipe. EOF on the other pipe releases our worker.
#import <AppKit/AppKit.h>

static NSImage *eyes(void) {
    NSImage *image = [NSImage imageWithSize:NSMakeSize(16, 16) flipped:NO drawingHandler:^BOOL(NSRect bounds) {
        [NSColor.blackColor setFill];
        for (CGFloat x = 0; x <= 7; x += 7) {
            NSBezierPath *p = [NSBezierPath bezierPath];
            [p moveToPoint:NSMakePoint(x, 2)];
            [p lineToPoint:NSMakePoint(x+5, 14)];
            [p lineToPoint:NSMakePoint(x+9, 14)];
            [p lineToPoint:NSMakePoint(x+4, 2)];
            [p closePath];
            [p fill];
        }
        return YES;
    }];
    image.template = YES;
    return image;
}

@interface DashMenu : NSObject <NSApplicationDelegate, NSMenuDelegate>
@property(strong) NSStatusItem *item;
@property(strong) NSMenuItem *status, *mirror, *restart, *quit;
@property(strong) NSTask *worker, *viewer;
@property(strong) NSPipe *control;
@property(strong) NSURL *root;
@property(copy) NSDictionary *environment;
@property(copy) NSString *python;
@property BOOL restarting, unpaired, received, external;
@end

@implementation DashMenu
- (NSMenuItem *)row:(NSString *)title symbol:(NSString *)symbol action:(SEL)action key:(NSString *)key {
    NSMenuItem *row = [[NSMenuItem alloc] initWithTitle:title action:action keyEquivalent:key];
    row.target = self;
    row.image = [NSImage imageWithSystemSymbolName:symbol accessibilityDescription:nil];
    [self.item.menu addItem:row];
    return row;
}
- (void)show:(NSString *)message symbol:(NSString *)symbol {
    self.item.button.toolTip = [@"Dash Bridge — " stringByAppendingString:message];
    self.item.button.accessibilityLabel = self.item.button.toolTip;
    self.status.title = message;
    self.status.image = [NSImage imageWithSystemSymbolName:symbol accessibilityDescription:nil];
}
- (void)mode:(NSString *)mode external:(BOOL)external {
    self.received = YES;
    self.external = external;
    self.restart.hidden = external;
    self.quit.title = external ? @"Quit Menu Bar App" : @"Quit Dash Bridge";
    if (@available(macOS 14.4, *))
        self.status.subtitle = external ? @"Managed by another Dash process" : nil;
    if ([mode isEqual:@"Bluetooth"])
        [self show:@"Connected via Bluetooth" symbol:@"checkmark.circle.fill"];
    else if ([mode isEqual:@"USB"])
        [self show:@"Connected via USB" symbol:@"cable.connector"];
    else if ([mode isEqual:@"unpaired"]) {
        self.unpaired = YES;
        [self show:@"Pair a standalone Car Thing first" symbol:@"exclamationmark.circle"];
    } else
        [self show:@"Waiting for Car Thing" symbol:@"antenna.radiowaves.left.and.right"];
}
- (void)start {
    self.restarting = self.unpaired = self.received = NO;
    [self mode:@"offline" external:NO];
    self.received = NO;
    self.restart.enabled = YES;
    self.restart.title = @"Restart Bridge";
    NSTask *task = [NSTask new];
    task.currentDirectoryURL = self.root;
    task.environment = self.environment;
    task.executableURL = [NSURL fileURLWithPath:self.python];
    task.arguments = @[@"-I", @"-B", @"-u", @"scripts/native.py", @"--menu"];
    NSPipe *output = [NSPipe pipe];
    self.control = [NSPipe pipe];
    task.standardInput = self.control;
    task.standardOutput = output;
    task.standardError = NSFileHandle.fileHandleWithNullDevice;
    if (![task launchAndReturnError:nil]) {
        [self show:@"Run Bridge.command to repair" symbol:@"exclamationmark.circle"];
        self.restart.title = @"Try Again";
        return;
    }
    self.worker = task;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0), ^{
        // Read complete lines, including on a fast USB-to-Bluetooth handoff.
        FILE *stream = fdopen(dup(output.fileHandleForReading.fileDescriptor), "r");
        if (stream) {
            char line[256];
            while (fgets(line,sizeof line,stream)) @autoreleasepool {
                if (strncmp(line,"DASH\t",5)) continue;
                line[strcspn(line,"\r\n")]=0;
                NSArray *fields = [[NSString stringWithUTF8String:line] componentsSeparatedByString:@"\t"];
                if (fields.count != 3) continue;
                dispatch_async(dispatch_get_main_queue(), ^{
                    if (self.worker == task && !self.restarting)
                        [self mode:fields[2] external:[fields[1] isEqual:@"external"]];
                });
            }
            fclose(stream);
        }
        [task waitUntilExit];
        dispatch_async(dispatch_get_main_queue(), ^{
            if (self.worker != task) return;
            self.worker = nil;
            self.control = nil;
            if (self.restarting) { [self start]; return; }
            self.restart.hidden = NO;
            self.restart.title = @"Start Bridge";
            self.quit.title = @"Quit Dash Bridge";
            if (@available(macOS 14.4, *)) self.status.subtitle = nil;
            if (!self.unpaired) {
                if (task.terminationStatus || !self.received)
                    [self show:@"Bridge unavailable" symbol:@"exclamationmark.circle"];
                else
                    [self show:@"Bridge stopped" symbol:@"pause.circle"];
            }
        });
    });
}
- (void)restartBridge:(id)sender {
    if (!self.worker) { [self start]; return; }
    if (self.external || self.restarting) return;
    self.restarting = YES;
    self.restart.enabled = NO;
    [self show:@"Restarting bridge" symbol:@"arrow.clockwise"];
    [self.control.fileHandleForWriting closeFile];
}
- (NSRunningApplication *)openViewer {
    NSString *path = [self.root URLByAppendingPathComponent:@".local/dash-viewer"].path;
    for (NSRunningApplication *app in NSWorkspace.sharedWorkspace.runningApplications)
        if ([app.executableURL.path isEqual:path] && !app.terminated) return app;
    return nil;
}
- (void)menuNeedsUpdate:(NSMenu *)menu {
    BOOL visible = [self openViewer] != nil;
    if (@available(macOS 14.4, *))
        self.mirror.title = visible ? @"Show Mirror" : @"Open Mirror";
    else
        self.mirror.title = visible ? @"Show USB Mirror" : @"Open USB Mirror";
    self.mirror.enabled = !self.unpaired;
}
- (void)castVideo:(id)sender {
    NSAlert *dialog = [NSAlert new];
    dialog.messageText = @"Cast Video";
    dialog.informativeText = @"Paste a direct HTTPS link to an MP4 or WebM clip. Press preset 2 and click the wheel within 15 minutes to play it. Up to 5 minutes, 128 MiB, video only.";
    NSTextField *field = [[NSTextField alloc] initWithFrame:NSMakeRect(0,0,380,25)];
    field.placeholderString = @"https://…/clip.mp4";
    dialog.accessoryView = field;
    [dialog addButtonWithTitle:@"Queue Video"];
    [dialog addButtonWithTitle:@"Cancel"];
    [dialog.window setInitialFirstResponder:field];
    [NSApp activateIgnoringOtherApps:YES];
    if ([dialog runModal] != NSAlertFirstButtonReturn) return;
    NSString *url = [field.stringValue stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    NSURLComponents *parts = [NSURLComponents componentsWithString:url];
    NSData *data = [url dataUsingEncoding:NSASCIIStringEncoding];
    NSURL *dir = [self.root URLByAppendingPathComponent:@".local"];
    NSURL *dest = [dir URLByAppendingPathComponent:@"cast.url"];
    NSURL *temp = [dir URLByAppendingPathComponent:NSUUID.UUID.UUIDString];
    NSFileManager *files = NSFileManager.defaultManager;
    if (![parts.scheme.lowercaseString isEqual:@"https"] || !parts.host.length || parts.user ||
        !data.length || data.length > 4096 ||
        ![files createFileAtPath:temp.path contents:data attributes:@{NSFilePosixPermissions:@0600}] ||
        rename(temp.fileSystemRepresentation,dest.fileSystemRepresentation)) {
        [files removeItemAtURL:temp error:nil];
        NSAlert *error = [NSAlert new];
        error.messageText = @"Could not queue the link";
        error.informativeText = @"Use a direct HTTPS video link without embedded credentials.";
        [error runModal];
    }
}
- (void)showMirror:(id)sender {
    NSRunningApplication *app = [self openViewer];
    if (app) {
        [app unhide];
        [app activateWithOptions:NSApplicationActivateAllWindows];
        return;
    }
    if (self.viewer.running) return;
    NSTask *task = [NSTask new];
    task.currentDirectoryURL = self.root;
    task.executableURL = [NSURL fileURLWithPath:@"/bin/sh"];
    task.arguments = @[@"scripts/view.sh"];
    task.environment = self.environment;
    if ([task launchAndReturnError:nil]) self.viewer = task;
    else NSBeep();
}
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    NSDictionary *info = NSBundle.mainBundle.infoDictionary;
    self.python = info[@"DashPython"];
    self.root = [NSURL fileURLWithPath:info[@"DashRoot"] isDirectory:YES];
    NSMutableDictionary *env = [NSProcessInfo.processInfo.environment mutableCopy];
    env[@"PATH"] = [NSString stringWithFormat:@"%@:/opt/homebrew/bin:/usr/local/bin:%@",
                    self.python.stringByDeletingLastPathComponent, env[@"PATH"] ?: @"/usr/bin:/bin"];
    if ([info[@"DashADB"] length]) env[@"ADB"] = info[@"DashADB"];
    env[@"DASH_PYTHON"] = self.python;
    env[@"BLOOD_THING_BUNDLE"] = @"1";
    for (NSString *key in @[@"MAC", @"AGENTS", @"GHOSTTY", @"SPOTIFY"])
        env[[@"BLOOD_THING_" stringByAppendingString:key]] = @"1";
    self.environment = env;
    // Accessory apps have no default Edit menu for the URL field.
    NSMenu *main = [NSMenu new];
    NSMenuItem *edit = [main addItemWithTitle:@"Edit" action:nil keyEquivalent:@""];
    edit.submenu = [[NSMenu alloc] initWithTitle:@"Edit"];
    [edit.submenu addItemWithTitle:@"Cut" action:@selector(cut:) keyEquivalent:@"x"];
    [edit.submenu addItemWithTitle:@"Copy" action:@selector(copy:) keyEquivalent:@"c"];
    [edit.submenu addItemWithTitle:@"Paste" action:@selector(paste:) keyEquivalent:@"v"];
    [edit.submenu addItemWithTitle:@"Select All" action:@selector(selectAll:) keyEquivalent:@"a"];
    NSApp.mainMenu = main;
    self.item = [NSStatusBar.systemStatusBar statusItemWithLength:NSSquareStatusItemLength];
    self.item.button.image = eyes();
    self.item.button.imagePosition = NSImageOnly;
    self.item.menu = [[NSMenu alloc] initWithTitle:@"Dash Bridge"];
    self.item.menu.autoenablesItems = NO;
    self.item.menu.delegate = self;
    [self.item.menu addItem:[NSMenuItem sectionHeaderWithTitle:@"Dash Bridge"]];
    self.status = [self row:@"Connecting" symbol:@"circle" action:nil key:@""];
    self.status.enabled = NO;
    [self.item.menu addItem:NSMenuItem.separatorItem];
    self.mirror = [self row:@"Open Mirror" symbol:@"rectangle.on.rectangle" action:@selector(showMirror:) key:@"m"];
    if (@available(macOS 14.4, *)) self.mirror.subtitle = @"Requires a USB data cable";
    else self.mirror.title = @"Open USB Mirror";
    [self row:@"Cast Video…" symbol:@"play.rectangle" action:@selector(castVideo:) key:@""];
    self.restart = [self row:@"Restart Bridge" symbol:@"arrow.clockwise" action:@selector(restartBridge:) key:@""];
    [self.item.menu addItem:NSMenuItem.separatorItem];
    self.quit = [self row:@"Quit Dash Bridge" symbol:@"power" action:@selector(quitBridge:) key:@"q"];
    [self start];
}
- (void)quitBridge:(id)sender { [NSApp terminate:nil]; }
- (void)applicationWillTerminate:(NSNotification *)n {
    [self.control.fileHandleForWriting closeFile];
}
@end
int main(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        DashMenu *menu = [DashMenu new];
        NSApp.delegate = menu;
        [NSApp run];
    }
    return 0;
}
