// Native protocol limits match the ARM shell's Channel and Card structures.
#import <Foundation/Foundation.h>
#import <CommonCrypto/CommonDigest.h>

static BOOL jsonTrue(id value) { return value == (__bridge id)kCFBooleanTrue; }
static BOOL matches(NSString *s, NSString *pattern) {
    return [s isKindOfClass:NSString.class] &&
           [s rangeOfString:pattern options:NSRegularExpressionSearch].location != NSNotFound;
}
// Only public Spotify images enter the cover decoder. Neither an access
// token nor an image URL is sent to the panel.
static BOOL coverURL(NSString *url) {
    return matches(url, @"\\Ahttps://(?:(?:i\\.scdn\\.co|image-cdn-(?:ak|fa)\\.spotifycdn\\.com)/image/[0-9a-f]{40}|mosaic\\.scdn\\.co/(?:300|640)/(?:[0-9a-f]{160}|[0-9a-f]{40}(?:/[0-9a-f]{40}){3}))\\z");
}
static NSString *sleeveID(NSString *value, NSMutableDictionary *sources) {
    if (!coverURL(value)) {
        return [@[@"section:recent", @"section:liked", @"section:playlists", @"back"] containsObject:value]
            ? value : @"sleeve";
    }
    uint8_t digest[CC_SHA256_DIGEST_LENGTH];
    // Spotify's 300px library and 640px desktop variants share an album
    // suffix. Canonicalize only these two known album size tags.
    NSString *canonical = value;
    if ([value hasPrefix:@"https://i.scdn.co/image/ab67616d00001e02"])
        canonical = [@"https://i.scdn.co/image/ab67616d0000b273"
                     stringByAppendingString:[value substringFromIndex:value.length-24]];
    CC_SHA256(canonical.UTF8String, (CC_LONG)canonical.length, digest);
    NSMutableString *key = [NSMutableString stringWithString:@"lp-"];
    for (int i = 0; i < 12; i++) [key appendFormat:@"%02x", digest[i]];
    sources[key] = value;
    return key;
}
static BOOL integer(id n, int low, int high) {
    return [n isKindOfClass:NSNumber.class] && CFGetTypeID((__bridge CFTypeRef)n) == CFNumberGetTypeID() &&
           [n doubleValue] == [n intValue] && [n intValue] >= low && [n intValue] <= high;
}
static NSString *field(id value, NSUInteger limit) {
    if (!value || value == NSNull.null)
        return @"";
    if (![value isKindOfClass:NSString.class] ||
        [value lengthOfBytesUsingEncoding:NSUTF8StringEncoding] > limit)
        return nil;
    return [value stringByReplacingOccurrencesOfString:@"[\\x00-\\x1f\\x7f]"
                                            withString:@" "
                                               options:NSRegularExpressionSearch
                                                 range:NSMakeRange(0, [value length])];
}
static BOOL keyOK(NSString *s, NSUInteger max) {
    return [field(s, max) isEqual:s] &&
           [s stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet].length;
}
static NSString *record(NSArray *fields) {
    return [[fields componentsJoinedByString:@"\t"] stringByAppendingString:@"\n"];
}

static NSString *cardRecord(NSDictionary *card) {
    NSArray *choices = card[@"choices"] ?: @[];
    NSNumber *count = card[@"count"];
    NSString *source = field(card[@"source"], 32), *prompt = field(card[@"prompt"], 100);
    if (!integer(count, 0, 12) || ![choices isKindOfClass:NSArray.class] || choices.count > 4 ||
        !!choices.count != count.boolValue || !source || !prompt ||
        (choices.count && !keyOK(card[@"id"], 64)))
        return nil;
    NSMutableArray *fields =
        [@[ @"C", count, choices.count ? card[@"id"] : @"", source, prompt ] mutableCopy];
    for (int i = 0; i < 4; ++i) {
        if (i < (int)choices.count && !keyOK(choices[i], 36))
            return nil;
        [fields addObject:i < (int)choices.count ? choices[i] : @""];
    }
    return record(fields);
}

// Pack up to fourteen RGB565 app icons into a 4x4 page. Legacy one-row pages use 3x3.
static NSData *switcherPage(NSArray *icons, NSString **key, NSInteger *volume) {
    if (![icons isKindOfClass:NSArray.class] || !icons.count || icons.count > 14)
        return nil;
    if (![icons[0] isKindOfClass:NSString.class]) return nil;
    BOOL hd = [icons[0] length] == 13824;
    BOOL grid = hd || [icons[0] length] == 3456;
    if (!grid && icons.count > 7) return nil;
    NSUInteger side = hd ? 72 : grid ? 36 : 48, cols = grid ? 4 : 3, stride = side * 2;
    NSUInteger width = cols * side;
    NSMutableData *page = [NSMutableData dataWithLength:width * width * 2];
    for (NSUInteger i = 0; i < icons.count; i++) {
        NSString *icon = icons[i];
        if ([icon isEqual:@""]) {
            if (!*volume)
                *volume = i + 1;
            continue;
        }
        if (![icon isKindOfClass:NSString.class] || icon.length != side * stride / 3 * 4)
            return nil;
        NSData *tile = [[NSData alloc] initWithBase64EncodedString:icon options:0];
        if (tile.length != stride * side)
            return nil;
        for (NSUInteger y = 0; y < side; y++)
            memcpy((uint8_t *)page.mutableBytes + (i / cols * side + y) * width * 2 + i % cols * stride,
                   (const uint8_t *)tile.bytes + y * stride, stride);
    }
    uint8_t hash[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(page.bytes, (CC_LONG)page.length, hash);
    NSMutableString *name = [NSMutableString stringWithString:hd ? @"icons-g-h-" : grid ? @"icons-g-" : @"icons-"];
    for (int i = 0; i < 12; ++i)
        [name appendFormat:@"%02x", hash[i]];
    *key = name;
    return page;
}

static NSString *frameRecord(NSDictionary *frame, NSNumber *seq, BOOL hints, BOOL media, NSString *icons,
                             NSInteger volume, NSNumber *overrideStep) {
    NSDictionary *item = frame[@"item"];
    NSString *app = frame[@"app"];
    if (![item isKindOfClass:NSDictionary.class] || !keyOK(item[@"id"], 100) ||
        !integer(frame[@"count"], 1, 1024) || !integer(frame[@"index"], 0, [frame[@"count"] intValue] - 1))
        return nil;
    NSArray *metrics = item[@"metrics"] ?: @[];
    NSNumber *level = item[@"level"], *step = overrideStep ?: item[@"step"] ?: @1;
    if (!level || (id)level == NSNull.null)
        level = @-1;
    if (!integer(level, -1, 100) || !integer(step, 1, 100) || ![metrics isKindOfClass:NSArray.class] ||
        metrics.count > 3)
        return nil;
    int flags = jsonTrue(item[@"command"]) | (jsonTrue(item[@"transport"]) << 1);
    if (hints && jsonTrue(item[@"status_hint"]))
        flags |= 64;
    if ([app isEqual:@"spotify"] && media) {
        if ([item[@"dial"] isEqual:@"volume"])
            flags |= 16;
        if (jsonTrue(frame[@"detail"]))
            flags |= 32;
    } else if (icons && jsonTrue(frame[@"detail"]))
        flags |= 32;
    NSMutableArray *fields = [@[ @"D", app, seq, frame[@"index"], frame[@"count"] ] mutableCopy];
    for (NSString *name in @[ @"previous", @"next", @"note" ]) {
        NSString *text = field(frame[name], 240);
        if (!text)
            return nil;
        [fields addObject:text];
    }
    [fields addObject:item[@"id"]];
    for (NSString *name in @[ @"label", @"title", @"subtitle", @"description", @"status" ]) {
        NSString *text = field(item[name], 240);
        if (!text)
            return nil;
        [fields addObject:text];
    }
    [fields addObjectsFromArray:@[ level, step, @((int)jsonTrue(item[@"on"])), @(flags) ]];
    for (int i = 0; i < 3; ++i) {
        NSString *text = i < (int)metrics.count ? field(metrics[i], 72) : @"";
        if (!text)
            return nil;
        [fields addObject:text];
    }
    if (icons) {
        fields[19] = @(volume);
        fields[20] = icons;
    }
    return record(fields);
}
