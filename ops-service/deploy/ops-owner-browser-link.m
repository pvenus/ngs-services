#import <AppKit/AppKit.h>

// The URL conveys no command, credential, deploy intent, or application path.
@interface OwnerBrowserLink : NSObject <NSApplicationDelegate>
@property (nonatomic) BOOL opening;
@end

@implementation OwnerBrowserLink
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC),
                   dispatch_get_main_queue(), ^{
        if (!self.opening) [NSApp terminate:nil];
    });
}
- (void)application:(NSApplication *)application openURLs:(NSArray<NSURL *> *)urls {
    if (self.opening) return;
    NSString *url = urls.firstObject.absoluteString;
    if (urls.count != 1 || !([url isEqualToString:@"vinus-ops-owner://open"] ||
                             [url isEqualToString:@"vinus-ops-owner://open/"])) {
        [application terminate:nil];
        return;
    }
    self.opening = YES;
    NSURL *launcher = [NSURL fileURLWithPath:
        [NSHomeDirectory() stringByAppendingPathComponent:@"Applications/OPS 배포 열기.app"]
        isDirectory:YES];
    if (![[NSBundle bundleWithURL:launcher].bundleIdentifier
            isEqualToString:@"com.vinus.ops.owner-launcher"]) {
        [application terminate:nil];
        return;
    }
    [NSWorkspace.sharedWorkspace openApplicationAtURL:launcher
        configuration:[NSWorkspaceOpenConfiguration configuration]
        completionHandler:^(NSRunningApplication *running, NSError *error) {
            dispatch_async(dispatch_get_main_queue(), ^{ [application terminate:nil]; });
        }];
}
@end

int main(void) {
    @autoreleasepool {
        NSApplication *app = NSApplication.sharedApplication;
        OwnerBrowserLink *delegate = [OwnerBrowserLink new];
        app.delegate = delegate;
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        [app run];
        return 0;
    }
}
