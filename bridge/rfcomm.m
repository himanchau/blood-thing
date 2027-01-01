// The launcher selects a single address provisioned over USB. This helper is
// just a byte pipe. The Node bridge performs TLS before accepting any events.
#import <Foundation/Foundation.h>
#import <CoreBluetooth/CoreBluetooth.h>
#import <IOBluetooth/IOBluetooth.h>
#include <unistd.h>
#include <errno.h>
#include <signal.h>

@interface Transport : NSObject <IOBluetoothRFCOMMChannelDelegate, CBCentralManagerDelegate>
@property(nonatomic, strong) CBCentralManager *radio;
@property(nonatomic, copy) NSString *address;
@property(nonatomic) BOOL opening;
@property(nonatomic, strong) IOBluetoothDevice *target;
@property(nonatomic, strong) IOBluetoothRFCOMMChannel *link;
@property(nonatomic, strong) dispatch_source_t input;
@end

@implementation Transport
- (void)centralManagerDidUpdateState:(CBCentralManager *)central {
    if (central.state == CBManagerStateUnauthorized) exit(3);
    if (central.state == CBManagerStatePoweredOff || central.state == CBManagerStateUnsupported) exit(4);
    if (central.state != CBManagerStatePoweredOn || self.opening) return;
    self.opening = YES;
    // On macOS a successful async RFCOMM request can still stall while the
    // underlying Classic link is connecting. Wait for the actual callback.
    self.target = [IOBluetoothDevice deviceWithAddressString:self.address];
    if (!self.target || [self.target openConnection:self] != kIOReturnSuccess) exit(5);
}
- (void)connectionComplete:(IOBluetoothDevice *)device status:(IOReturn)status {
    if (status != kIOReturnSuccess) exit(6);
    IOBluetoothRFCOMMChannel *channel = nil;
    if ([device openRFCOMMChannelAsync:&channel withChannelID:23 delegate:self] != kIOReturnSuccess) exit(6);
    self.link = channel;
}
- (void)rfcommChannelClosed:(IOBluetoothRFCOMMChannel *)channel {
    exit(0);
}
- (void)rfcommChannelData:(IOBluetoothRFCOMMChannel *)channel data:(void *)ptr length:(size_t)n {
    const uint8_t *p = ptr;
    while (n) {
        ssize_t w = write(STDOUT_FILENO, p, n);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) exit(1);
        p += w;
        n -= (size_t)w;
    }
}
- (void)rfcommChannelOpenComplete:(IOBluetoothRFCOMMChannel *)channel status:(IOReturn)result {
    if (result != kIOReturnSuccess || channel.getMTU == 0) exit(1);
    self.link = channel;
    self.input = dispatch_source_create(DISPATCH_SOURCE_TYPE_READ, STDIN_FILENO, 0, dispatch_get_main_queue());
    dispatch_source_set_event_handler(self.input, ^{
        uint8_t buf[2048];
        ssize_t n = read(STDIN_FILENO, buf, MIN(sizeof(buf), (size_t)self.link.getMTU));
        if (n < 0 && errno == EINTR) return;
        if (n <= 0) {
            [self.link closeChannel];
            exit(0);
        }
        if ([self.link writeSync:buf length:(UInt16)n] != kIOReturnSuccess) exit(1);
    });
    dispatch_resume(self.input);
}
@end

int main(void) {
    @autoreleasepool {
        signal(SIGPIPE, SIG_IGN);
        NSString *address = NSProcessInfo.processInfo.environment[@"BLOOD_THING_RADIO_ADDRESS"];
        if (address.length != 17) return 2;
        Transport *owner = [[Transport alloc] init];
        owner.address = address;
        owner.radio = [[CBCentralManager alloc] initWithDelegate:owner queue:dispatch_get_main_queue()
            options:@{CBCentralManagerOptionShowPowerAlertKey: @NO}];
        CFRunLoopRun();
        [owner.link closeChannel];
    }
    return 0;
}
