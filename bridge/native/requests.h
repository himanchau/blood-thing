// An ephemeral, bounded request per transaction. No proxy, redirect, cookie,
// or disk cache can carry a local control or a signed URL to another host.
#import <Foundation/Foundation.h>
#import <ImageIO/ImageIO.h>
#import <CoreGraphics/CoreGraphics.h>

typedef void (^FetchResult)(NSData *);
@interface Fetch : NSObject <NSURLSessionDataDelegate>
@property(nonatomic) NSMutableData *data;
@property(nonatomic) NSUInteger limit;
@property(nonatomic, copy) FetchResult done;
@end
@implementation Fetch
- (void)URLSession:(NSURLSession *)session
                          task:(NSURLSessionTask *)task
    willPerformHTTPRedirection:(NSHTTPURLResponse *)response
                    newRequest:(NSURLRequest *)request
             completionHandler:(void (^)(NSURLRequest *))reply {
    reply(nil);
}
- (void)URLSession:(NSURLSession *)session
              dataTask:(NSURLSessionDataTask *)task
    didReceiveResponse:(NSURLResponse *)response
     completionHandler:(void (^)(NSURLSessionResponseDisposition))reply {
    BOOL ok = [(NSHTTPURLResponse *)response statusCode] == 200 &&
              response.expectedContentLength <= (int64_t)self.limit;
    reply(ok ? NSURLSessionResponseAllow : NSURLSessionResponseCancel);
}
- (void)URLSession:(NSURLSession *)session
          dataTask:(NSURLSessionDataTask *)task
    didReceiveData:(NSData *)chunk {
    if (self.data.length + chunk.length > self.limit)
        [task cancel];
    else
        [self.data appendData:chunk];
}
- (void)URLSession:(NSURLSession *)session
                    task:(NSURLSessionTask *)task
    didCompleteWithError:(NSError *)error {
    self.done(error ? nil : self.data);
    [session finishTasksAndInvalidate];
}
@end
static NSURLSessionDataTask *fetch(NSURLRequest *req, NSUInteger limit, FetchResult done) {
    Fetch *delegate = [Fetch new];
    delegate.data = [NSMutableData data];
    delegate.limit = limit;
    delegate.done = done;
    NSURLSessionConfiguration *config = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    config.connectionProxyDictionary = @{};
    config.URLCache = nil;
    config.HTTPCookieStorage = nil;
    config.URLCredentialStorage = nil;
    config.timeoutIntervalForResource = 6;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:config
                                                          delegate:delegate
                                                     delegateQueue:NSOperationQueue.mainQueue];
    NSURLSessionDataTask *task = [session dataTaskWithRequest:req];
    [task resume];
    return task;
}

static NSString *origin;
static NSURLSessionDataTask *host(NSString *path, NSDictionary *body, void (^reply)(NSDictionary *)) {
    NSURL *url = [NSURL URLWithString:[origin stringByAppendingString:path]];
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:url];
    req.timeoutInterval = body ? 4.5 : 0.9;
    if (body) {
        req.HTTPMethod = @"POST";
        req.HTTPBody = [NSJSONSerialization dataWithJSONObject:body options:0 error:nil];
        [req setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
        BOOL inbox = [path isEqual:@"/inbox"];
        [req setValue:inbox ? @"display" : @"dial" forHTTPHeaderField:@"X-Blood-Thing"];
        if (!inbox)
            [req setValue:origin forHTTPHeaderField:@"Origin"];
    }
    return fetch(req, 512 * 1024, ^(NSData *data) {
        id json = data.length ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        reply([json isKindOfClass:NSDictionary.class] ? json : nil);
    });
}

// Keep the JPEG decoder's output bounded even for oversized source images.
static NSData *coverPixels(NSData *jpeg) {
    if (jpeg.length < 2 || memcmp(jpeg.bytes, "\xff\xd8", 2))
        return nil;
    CGImageSourceRef source = CGImageSourceCreateWithData((__bridge CFDataRef)jpeg, NULL);
    if (!source)
        return nil;
    NSDictionary *options = @{
        (id)kCGImageSourceThumbnailMaxPixelSize : @144,
        (id)kCGImageSourceCreateThumbnailFromImageAlways : @YES
    };
    CGImageRef image = CGImageSourceCreateThumbnailAtIndex(source, 0, (__bridge CFDictionaryRef)options);
    CFRelease(source);
    if (!image)
        return nil;
    NSMutableData *pixels = [NSMutableData dataWithLength:144 * 144 * 4];
    CGColorSpaceRef rgb = CGColorSpaceCreateDeviceRGB();
    CGContextRef context =
        CGBitmapContextCreate(pixels.mutableBytes, 144, 144, 8, 144 * 4, rgb,
                              (CGBitmapInfo)kCGImageAlphaNoneSkipLast | kCGBitmapByteOrder32Big);
    CGColorSpaceRelease(rgb);
    if (context) {
        CGContextDrawImage(context, CGRectMake(0, 0, 144, 144), image);
        CGContextRelease(context);
    }
    CGImageRelease(image);
    if (!context)
        return nil;
    NSMutableData *out = [NSMutableData dataWithLength:144 * 144 * 2];
    const uint8_t *p = pixels.bytes;
    for (int i = 0; i < 144 * 144; ++i, p += 4)
        ((uint16_t *)out.mutableBytes)[i] = ((p[0] & 248) << 8) | ((p[1] & 252) << 3) | (p[2] >> 3);
    return out;
}
