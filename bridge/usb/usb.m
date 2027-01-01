// Dash USB for an already configured Car Thing. Enumerate the existing
// FunctionFS interface. Never seize it, reset a device or change configuration.
#import <Foundation/Foundation.h>
#import <IOKit/IOCFPlugIn.h>
#import <IOKit/usb/IOUSBLib.h>
#include <signal.h>
#include <unistd.h>
#include "channel.h"

typedef IOUSBInterfaceInterface220 **Interface;
typedef struct {
    Interface usb;
    UInt8 input, output;
    UInt16 outPacket;
} Device;

static id property(io_registry_entry_t entry, CFStringRef key) {
    return CFBridgingRelease(IORegistryEntryCreateCFProperty(entry, key, kCFAllocatorDefault, 0));
}

static NSString *serial_number(io_service_t entry) {
    if (![property(entry, CFSTR("bInterfaceClass")) isEqual:@255] ||
        ![property(entry, CFSTR("bInterfaceSubClass")) isEqual:@66] ||
        ![property(entry, CFSTR("bInterfaceProtocol")) isEqual:@1]) return nil;
    io_registry_entry_t ancestor = entry;
    IOObjectRetain(ancestor);
    for (int depth = 0; depth < 4; ++depth) {
        io_registry_entry_t next = 0;
        kern_return_t rc = IORegistryEntryGetParentEntry(ancestor, kIOServicePlane, &next);
        IOObjectRelease(ancestor);
        if (rc != KERN_SUCCESS) return nil;
        ancestor = next;
        if (IOObjectConformsTo(ancestor, "IOUSBHostDevice")) break;
    }
    NSString *serial = nil;
    if (IOObjectConformsTo(ancestor, "IOUSBHostDevice") &&
        [property(ancestor, CFSTR("idVendor")) isEqual:@0x1d6b] &&
        [property(ancestor, CFSTR("idProduct")) isEqual:@0x1014]) {
        id vendor = property(ancestor, CFSTR("kUSBVendorString")) ?: property(ancestor, CFSTR("USB Vendor Name"));
        id product = property(ancestor, CFSTR("kUSBProductString")) ?: property(ancestor, CFSTR("USB Product Name"));
        id value = property(ancestor, CFSTR("kUSBSerialNumberString")) ?: property(ancestor, CFSTR("USB Serial Number"));
        if ([vendor isEqual:@"Spotify"] && [product isEqual:@"Superbird"] &&
            [value isKindOfClass:NSString.class] && valid_serial([value UTF8String]) &&
            strlen([value UTF8String]) == [value lengthOfBytesUsingEncoding:NSUTF8StringEncoding]) serial = value;
    }
    IOObjectRelease(ancestor);
    return serial;
}

static bool read_packet(void *ctx, void *data, uint32_t length) {
    Device *d = ctx;
    Interface usb = d->usb;
    for (int attempt = 0; attempt < 2; ++attempt) {
        UInt32 size = length;
        IOReturn status = (*usb)->ReadPipeTO(usb, d->input, data, &size, 15000, 15000);
        if (status != kIOReturnSuccess) return false;
        if (size) return size == length;
        // A zero-length packet may follow an exact multiple of wMaxPacketSize.
    }
    return false;
}

static bool write_packet(void *ctx, const void *data, uint32_t length) {
    Device *d = ctx;
    Interface usb = d->usb;
    if ((*usb)->WritePipeTO(usb, d->output, (void *)data, length, 4000, 4000)) return false;
    return length % d->outPacket || !(*usb)->WritePipeTO(usb, d->output, (void *)data, 0, 4000, 4000);
}

static void cancel_read(void *ctx) {
    Device *d = ctx;
    (*d->usb)->AbortPipe(d->usb, d->input);
}

static bool endpoints(Device *d) {
    Interface usb = d->usb;
    UInt8 count = 0;
    if ((*usb)->GetNumEndpoints(usb, &count) || count != 2) return false;
    for (UInt8 pipe = 1; pipe <= count; ++pipe) {
        UInt8 direction, number, transfer, interval;
        UInt16 packet;
        if ((*usb)->GetPipeProperties(usb, pipe, &direction, &number, &transfer, &packet, &interval) ||
            transfer != kUSBBulk || !number || !packet) return false;
        if (direction == kUSBIn) d->input = pipe;
        if (direction == kUSBOut) {
            d->output = pipe;
            d->outPacket = packet;
        }
    }
    return d->input && d->output;
}

static int connect_display(io_service_t service, Operation mode) {
    IOCFPlugInInterface **plugin = NULL;
    SInt32 score;
    if (IOCreatePlugInInterfaceForService(service, kIOUSBInterfaceUserClientTypeID,
                                         kIOCFPlugInInterfaceID, &plugin, &score) || !plugin) return 1;
    Interface usb = NULL;
    HRESULT rc = (*plugin)->QueryInterface(plugin, CFUUIDGetUUIDBytes(kIOUSBInterfaceInterfaceID220),
                                           (LPVOID *)&usb);
    (*plugin)->Release(plugin);
    if (rc || !usb) return 1;
    int result = 1;
    UInt16 vendor, product;
    UInt8 kind, subclass, protocol;
    if (!(*usb)->GetDeviceVendor(usb, &vendor) && vendor == 0x1d6b &&
        !(*usb)->GetDeviceProduct(usb, &product) && product == 0x1014 &&
        !(*usb)->GetInterfaceClass(usb, &kind) && kind == 255 &&
        !(*usb)->GetInterfaceSubClass(usb, &subclass) && subclass == 66 &&
        !(*usb)->GetInterfaceProtocol(usb, &protocol) && protocol == 1 &&
        !(*usb)->USBInterfaceOpen(usb)) {
        Device d = {.usb = usb};
        if (endpoints(&d)) {
            Bulk bulk = {&d, read_packet, write_packet, cancel_read};
            result = tunnel(bulk, mode, STDIN_FILENO, STDOUT_FILENO);
        }
        (*usb)->USBInterfaceClose(usb);
    }
    (*usb)->Release(usb);
    return result;
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        signal(SIGPIPE, SIG_IGN);
        BOOL listing = argc == 3 && !strcmp(argv[1], "devices") && !strcmp(argv[2], "-l");
        Operation mode = DENY;
        if (!listing) {
            if (argc != 5 || strcmp(argv[1], "-s") || !valid_serial(argv[2]) ||
                strcmp(argv[3], "shell") || (mode = operation(argv[4])) == DENY) return 2;
        }
        io_iterator_t it;
        if (IOServiceGetMatchingServices(kIOMainPortDefault, IOServiceMatching("IOUSBHostInterface"), &it))
            return 1;
        io_service_t entry, selected = 0;
        unsigned count = 0;
        if (listing) puts("List of devices attached");
        while ((entry = IOIteratorNext(it))) {
            NSString *serial = serial_number(entry);
            if (serial) {
                ++count;
                if (listing) {
                    uint64_t location = 0;
                    IORegistryEntryGetRegistryEntryID(entry, &location);
                    printf("%s device usb:%llu model:Car_Thing device:superbird\n",
                           serial.UTF8String, (unsigned long long)location);
                } else if (!selected && !strcmp(serial.UTF8String, argv[2])) {
                    IOObjectRetain(entry);
                    selected = entry;
                }
            }
            IOObjectRelease(entry);
        }
        IOObjectRelease(it);
        if (listing) return 0;
        if (!selected) return 1;
        int result = count == 1 ? connect_display(selected, mode) : 1;
        IOObjectRelease(selected);
        return result;
    }
}
