// IPv4 only. The configured address and the authenticated connection must
// both be on the same directly connected private subnet. Never bind ANY.
#include <arpa/inet.h>
#include <ifaddrs.h>
#include <netdb.h>
#include <net/if.h>
#include <sys/socket.h>

typedef struct {
    struct sockaddr_in address;
    uint32_t network, mask;
} Endpoint;

static BOOL allowed(uint32_t address) {
    uint32_t ip = ntohl(address);
#ifdef DASH_SHARE_FIXTURE
    return ip == 0x7f000001;
#else
    return (ip >> 24) == 10 || (ip >> 20) == 0xac1 || (ip >> 16) == 0xc0a8;
#endif
}

static BOOL endpoint(NSString *host, int port, BOOL serve, Endpoint *result) {
    struct in_addr number;
    BOOL literal = inet_pton(AF_INET, host.UTF8String, &number) == 1;
    if (!literal && !match(host, @"(?i)\\A[a-z0-9][a-z0-9-]{0,62}\\.local\\.?\\z"))
        return NO;
#ifdef DASH_SHARE_FIXTURE
    if (!literal || !allowed(number.s_addr))
        return NO;
#endif
    struct addrinfo hints = {
        .ai_family = AF_INET, .ai_socktype = SOCK_STREAM, .ai_flags = literal ? AI_NUMERICHOST : 0};
    struct addrinfo *list = NULL;
    if (getaddrinfo(host.UTF8String, NULL, &hints, &list))
        return NO;
    struct ifaddrs *interfaces = NULL;
    BOOL found = NO;
    if (!getifaddrs(&interfaces)) {
        for (struct addrinfo *item = list; item && !found; item = item->ai_next) {
            uint32_t target = ((struct sockaddr_in *)item->ai_addr)->sin_addr.s_addr;
            if (!allowed(target))
                continue;
            for (struct ifaddrs *i = interfaces; i; i = i->ifa_next) {
                if (!i->ifa_addr || !i->ifa_netmask || i->ifa_addr->sa_family != AF_INET ||
                    !(i->ifa_flags & IFF_UP) || (i->ifa_flags & IFF_POINTOPOINT))
                    continue;
                uint32_t mask = ((struct sockaddr_in *)i->ifa_netmask)->sin_addr.s_addr;
                uint32_t local = ((struct sockaddr_in *)i->ifa_addr)->sin_addr.s_addr;
                if (!mask || !allowed(local) || ((target ^ local) & mask) || (serve && local != target))
                    continue;
                result->address = *(struct sockaddr_in *)item->ai_addr;
                result->address.sin_port = htons(port);
                result->network = local & mask;
                result->mask = mask;
                found = YES;
                break;
            }
        }
        freeifaddrs(interfaces);
    }
    freeaddrinfo(list);
    return found;
}
