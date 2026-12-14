// Toontown: Anywhere iOS client. The WASM/Pygbag game runtime and bot modules are bundled in Client/.
// The selected server is used for normal login, game assets and the game WebSocket; it does not deliver the bot engine.
#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#import <AVFoundation/AVFoundation.h>


// The app's window scene. UIKit requires the scene lifecycle for apps built with the iOS 27 SDK, and on a two-screen phone (iPhone Duo) the screen
// the app is on is the scene's, not UIScreen.mainScreen's (the two are different displays there).
static UIWindowScene *gScene = nil;
static BOOL TTAWideScene(void) {
    return gScene != nil && gScene.screen.bounds.size.width > [UIScreen mainScreen].bounds.size.width + 1.0;
}

// The margin on the right the page has to keep its buttons inside (the same rules as the native app's TTAInsets): near-square iPhone windows
// (the Duo's inner screen) have a system bar down the right side that swallows taps and is not part of the safe area, and in full-display mode the
// strip beyond the main screen's width does not take taps either. The page reads this as env(safe-area-inset-right) and keeps its own buttons in.
static CGFloat TTARightMargin(CGRect b) {
    CGFloat r = 0;
    if (UI_USER_INTERFACE_IDIOM() == UIUserInterfaceIdiomPhone && b.size.height > 0 && b.size.width / b.size.height < 1.9) r = MAX(44.0, b.size.width * 0.065);
    if (TTAWideScene()) r = MAX(r, (gScene.screen.bounds.size.width - [UIScreen mainScreen].bounds.size.width) / 2.0 + 8.0);
    return r;
}

static void TTALog(NSString *message) {
    NSString *line = [NSString stringWithFormat:@"%@ %@\n", [[NSDate date] description], message ?: @""];
    NSLog(@"%@", message);
    NSURL *docs = [[[NSFileManager defaultManager] URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask] firstObject];
    NSURL *url = [docs URLByAppendingPathComponent:@"Toontown-Diagnostics.txt"];
    NSFileHandle *h = [NSFileHandle fileHandleForWritingAtPath:url.path];
    if (!h) { [line writeToURL:url atomically:YES encoding:NSUTF8StringEncoding error:nil]; return; }
    [h seekToEndOfFile]; [h writeData:[line dataUsingEncoding:NSUTF8StringEncoding]]; [h closeFile];
}

@interface TTALocalSchemeHandler : NSObject <WKURLSchemeHandler>
@property (nonatomic, copy) NSString *root;
@end

@implementation TTALocalSchemeHandler
- (instancetype)init {
    self = [super init];
    if (self) _root = [[[NSBundle mainBundle] resourcePath] stringByAppendingPathComponent:@"Client"];
    return self;
}
- (void)webView:(WKWebView *)webView startURLSchemeTask:(id<WKURLSchemeTask>)task {
    NSURL *url = task.request.URL;
    NSString *relative = [url.path stringByRemovingPercentEncoding] ?: @"";
    TTALog([NSString stringWithFormat:@"LOCAL_REQUEST url=%@ host=%@ path=%@", url.absoluteString, url.host, relative]);
    while ([relative hasPrefix:@"/"]) relative = [relative substringFromIndex:1];
    if ([relative containsString:@".."]) {
        NSError *bad = [NSError errorWithDomain:NSURLErrorDomain code:NSURLErrorNoPermissionsToReadFile userInfo:nil];
        [task didFailWithError:bad];
        return;
    }
    NSString *file = [[self.root stringByAppendingPathComponent:relative] stringByStandardizingPath];
    if (![file hasPrefix:[self.root stringByAppendingString:@"/"]]) {
        NSError *bad = [NSError errorWithDomain:NSURLErrorDomain code:NSURLErrorNoPermissionsToReadFile userInfo:nil];
        [task didFailWithError:bad];
        return;
    }
    NSError *error = nil;
    NSData *data = [NSData dataWithContentsOfFile:file options:NSDataReadingMappedIfSafe error:&error];
    if (!data) {
        NSError *failure = error ?: [NSError errorWithDomain:NSCocoaErrorDomain code:NSFileReadNoSuchFileError userInfo:nil];
        TTALog([NSString stringWithFormat:@"LOCAL_FILE_FAIL path=%@ domain=%@ code=%ld description=%@", relative, failure.domain, (long)failure.code, failure.localizedDescription]);
        [task didFailWithError:failure];
        return;
    }
    TTALog([NSString stringWithFormat:@"LOCAL_FILE_OK path=%@ bytes=%lu", relative, (unsigned long)data.length]);
    NSString *ext = file.pathExtension.lowercaseString;
    NSDictionary *types = @{@"html":@"text/html; charset=utf-8", @"js":@"text/javascript; charset=utf-8",
        @"mjs":@"text/javascript; charset=utf-8", @"css":@"text/css; charset=utf-8", @"json":@"application/json",
        @"wasm":@"application/wasm", @"png":@"image/png", @"jpg":@"image/jpeg", @"jpeg":@"image/jpeg",
        @"svg":@"image/svg+xml", @"woff":@"font/woff", @"woff2":@"font/woff2", @"ico":@"image/x-icon"};
    NSString *mime = types[ext] ?: @"application/octet-stream";
    NSURLResponse *response = [[NSURLResponse alloc] initWithURL:url MIMEType:mime expectedContentLength:(NSInteger)data.length textEncodingName:nil];
    [task didReceiveResponse:response];
    [task didReceiveData:data];
    [task didFinish];
}
- (void)webView:(WKWebView *)webView stopURLSchemeTask:(id<WKURLSchemeTask>)task {
    // Each bundled file is read and returned as one bounded response; there is no background stream to cancel.
}
@end

@interface WebVC : UIViewController <WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler>
@property (strong, nonatomic) WKWebView *web;
@property (strong, nonatomic) UILabel *note;
@property (strong, nonatomic) UIButton *logButton;\n@property (strong, nonatomic) UIButton *logButton;
@end

@implementation WebVC

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor colorWithRed:0.35 green:0.62 blue:0.95 alpha:1];
    WKWebViewConfiguration *cfg = [[WKWebViewConfiguration alloc] init];
    cfg.allowsInlineMediaPlayback = YES;
    WKUserContentController *ucc = [[WKUserContentController alloc] init];
    [ucc addScriptMessageHandler:self name:@"ttaLog"];
    NSString *probe = @"(function(){function send(k,v){try{window.webkit.messageHandlers.ttaLog.postMessage(k+' '+String(v));}catch(e){}}window.addEventListener('error',function(e){send('JS_ERROR',e.message+' at '+e.filename+':'+e.lineno);});window.addEventListener('unhandledrejection',function(e){send('PROMISE_REJECTION',e.reason&&e.reason.stack||e.reason);});['warn','error'].forEach(function(k){var old=console[k];console[k]=function(){send('CONSOLE_'+k.toUpperCase(),Array.prototype.join.call(arguments,' '));if(old)old.apply(console,arguments);};});})();";
    [ucc addUserScript:[[WKUserScript alloc] initWithSource:probe injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:NO]];
    cfg.userContentController = ucc;
    cfg.mediaTypesRequiringUserActionForPlayback = WKAudiovisualMediaTypeNone;
    cfg.applicationNameForUserAgent = @"TTAWebWrap/1";
    WKUserContentController *ucc = [[WKUserContentController alloc] init];
    [ucc addScriptMessageHandler:self name:@"ttaLog"];
    [ucc addUserScript:[[WKUserScript alloc] initWithSource:"(function(){function out(k,v){try{window.webkit.messageHandlers.ttaLog.postMessage(k+': '+String(v).slice(0,1200));}catch(e){}};['log','warn','error'].forEach(function(k){var old=console[k];console[k]=function(){out('JS_'+k,Array.prototype.join.call(arguments,' '));if(old)old.apply(console,arguments);};});window.addEventListener('error',function(e){out('JS_ERROR',(e.message||'')+' '+(e.filename||'')+':'+(e.lineno||''));});window.addEventListener('unhandledrejection',function(e){out('JS_REJECTION',e.reason);});var of=window.fetch;window.fetch=function(){var u=arguments[0]&&arguments[0].url||arguments[0];out('FETCH_START',u);return of.apply(this,arguments).then(function(r){out('FETCH_RESULT',u+' status='+r.status);return r;},function(e){out('FETCH_FAIL',u+' '+e);throw e;});};var xo=XMLHttpRequest.prototype.open;XMLHttpRequest.prototype.open=function(m,u){this.__ttaUrl=u;out('XHR_START',m+' '+u);this.addEventListener('loadend',function(){out('XHR_END',this.__ttaUrl+' status='+this.status);});return xo.apply(this,arguments);};})();" injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:NO]];
    cfg.userContentController = ucc;
    cfg.websiteDataStore = [WKWebsiteDataStore defaultDataStore];       // persistent storage for settings and cached game assets
    [cfg setURLSchemeHandler:[[TTALocalSchemeHandler alloc] init] forURLScheme:@"tta-local"];
    self.web = [[WKWebView alloc] initWithFrame:self.view.bounds configuration:cfg];
    self.web.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    self.web.navigationDelegate = self;
    self.web.UIDelegate = self;
    self.web.opaque = NO;
    self.web.backgroundColor = self.view.backgroundColor;
    self.web.scrollView.backgroundColor = self.view.backgroundColor;
    self.web.scrollView.contentInsetAdjustmentBehavior = UIScrollViewContentInsetAdjustmentNever;      // the page sizes itself with the safe-area values
    self.web.scrollView.scrollEnabled = NO;
    self.web.scrollView.bounces = NO;
    if (@available(iOS 16.4, *)) self.web.inspectable = YES;           // Safari's Develop menu can attach
    [self.view addSubview:self.web];
    self.logButton = [UIButton buttonWithType:UIButtonTypeSystem];
    [self.logButton setTitle:@"Share diagnostics" forState:UIControlStateNormal];
    [self.logButton setTitleColor:UIColor.whiteColor forState:UIControlStateNormal];
    self.logButton.backgroundColor = [UIColor colorWithWhite:0 alpha:0.72];
    self.logButton.layer.cornerRadius = 8;
    [self.logButton addTarget:self action:@selector(shareDiagnostics) forControlEvents:UIControlEventTouchUpInside];
    [self.view addSubview:self.logButton];
    TTALog(@"APP STARTED; diagnostics initialized");

    self.note = [[UILabel alloc] init];
    self.note.font = [UIFont boldSystemFontOfSize:14];
    self.note.textColor = [UIColor whiteColor];
    self.note.backgroundColor = [UIColor colorWithWhite:0 alpha:0.7];
    self.note.textAlignment = NSTextAlignmentCenter;
    self.note.layer.cornerRadius = 8; self.note.clipsToBounds = YES;
    self.note.adjustsFontSizeToFitWidth = YES; self.note.minimumScaleFactor = 0.6;
    self.note.hidden = YES;
    [self.view addSubview:self.note];
    self.logButton = [UIButton buttonWithType:UIButtonTypeSystem];
    [self.logButton setTitle:@"Share diagnostic log" forState:UIControlStateNormal];
    [self.logButton setTitleColor:UIColor.whiteColor forState:UIControlStateNormal];
    self.logButton.backgroundColor = [UIColor colorWithWhite:0 alpha:0.72];
    self.logButton.layer.cornerRadius = 8;
    self.logButton.frame = CGRectMake(12, 12, 180, 42);
    [self.logButton addTarget:self action:@selector(shareLog) forControlEvents:UIControlEventTouchUpInside];
    [self.view addSubview:self.logButton];
    TTALog(@"APP_LAUNCH");

    [[UIApplication sharedApplication] setIdleTimerDisabled:YES];
    [self load];
}

- (void)shareDiagnostics {
    NSURL *docs = [[[NSFileManager defaultManager] URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask] firstObject];
    NSURL *url = [docs URLByAppendingPathComponent:@"Toontown-Diagnostics.txt"];
    TTALog(@"USER REQUESTED DIAGNOSTIC EXPORT");
    UIActivityViewController *a = [[UIActivityViewController alloc] initWithActivityItems:@[url] applicationActivities:nil];
    if (a.popoverPresentationController) a.popoverPresentationController.sourceView = self.logButton;
    [self presentViewController:a animated:YES completion:nil];
}
- (void)userContentController:(WKUserContentController *)u didReceiveScriptMessage:(WKScriptMessage *)m { TTALog([NSString stringWithFormat:@"WEB %@", m.body]); }

- (void)shareLog {
    NSString *path = [NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject stringByAppendingPathComponent:@"tta-diagnostics.txt"];
    NSURL *url = [NSURL fileURLWithPath:path];
    UIActivityViewController *vc = [[UIActivityViewController alloc] initWithActivityItems:@[url] applicationActivities:nil];
    vc.popoverPresentationController.sourceView = self.logButton;
    vc.popoverPresentationController.sourceRect = self.logButton.bounds;
    [self presentViewController:vc animated:YES completion:nil];
}
- (void)userContentController:(WKUserContentController *)userContentController didReceiveScriptMessage:(WKScriptMessage *)message {
    TTALog([NSString stringWithFormat:@"WEB %@", message.body]);
}
- (void)load {
    TTALog(@"LOAD requested: tta-local://app/index.html");
    NSURL *page = [NSURL URLWithString:@"tta-local://app/index.html?install=0&bot=1"];
    [self.web loadRequest:[NSURLRequest requestWithURL:page cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:60]];
}

- (void)showNote:(NSString *)t {
    self.note.text = [NSString stringWithFormat:@"  %@  ", t];
    [self.note sizeToFit];
    CGFloat w = MIN(self.view.bounds.size.width - 40, self.note.bounds.size.width + 20), h = 34;
    self.note.frame = CGRectMake((self.view.bounds.size.width - w) / 2, self.view.safeAreaInsets.top + 10, w, h);
    self.note.hidden = NO;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 6 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{ self.note.hidden = YES; });
}

// iOS ended the page's process (almost always memory): quietly start the game page again.
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)webView {
    TTALog(@"WEB_CONTENT_PROCESS_TERMINATED");
    [self load];
}

- (void)webView:(WKWebView *)webView didStartProvisionalNavigation:(WKNavigation *)navigation {
    TTALog([NSString stringWithFormat:@"NAV_STARTED %@", webView.URL.absoluteString ?: @"(no URL)"]);
}
- (void)webView:(WKWebView *)webView didFinishNavigation:(WKNavigation *)navigation {
    TTALog([NSString stringWithFormat:@"NAV_FINISHED %@", webView.URL.absoluteString ?: @"(no URL)"]);
    [self showNote:@"Client page loaded"];
}
- (void)webView:(WKWebView *)webView didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    TTALog([NSString stringWithFormat:@"NAV_PROVISIONAL_FAIL domain=%@ code=%ld description=%@ userInfo=%@", error.domain, (long)error.code, error.localizedDescription, error.userInfo]);
    NSString *detail = [NSString stringWithFormat:@"Load error %ld: %@", (long)error.code, error.localizedDescription ?: error.domain];
    [self showNote:detail];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 4 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{ [self load]; });
}

- (void)webView:(WKWebView *)webView decidePolicyForNavigationAction:(WKNavigationAction *)action decisionHandler:(void (^)(WKNavigationActionPolicy))handler {
    NSURL *u = action.request.URL;
    BOOL ours = [u.host hasSuffix:@"puffsco.com"] || [u.scheme isEqualToString:@"tta-local"] || [u.scheme isEqualToString:@"about"] || [u.scheme isEqualToString:@"blob"] || [u.scheme isEqualToString:@"data"];
    if (action.navigationType == WKNavigationTypeLinkActivated && !ours) {          // a link to another site opens in Safari
        [[UIApplication sharedApplication] openURL:u options:@{} completionHandler:nil];
        handler(WKNavigationActionPolicyCancel);
        return;
    }
    TTALog([NSString stringWithFormat:@"NAV_POLICY scheme=%@ host=%@ type=%ld", u.scheme, u.host, (long)action.navigationType]);\n    handler(WKNavigationActionPolicyAllow);
}

- (WKWebView *)webView:(WKWebView *)webView createWebViewWithConfiguration:(WKWebViewConfiguration *)c forNavigationAction:(WKNavigationAction *)a windowFeatures:(WKWindowFeatures *)f {
    if (a.request.URL) [[UIApplication sharedApplication] openURL:a.request.URL options:@{} completionHandler:nil];
    return nil;
}

// the page's alert() / confirm() (a web view shows nothing unless the app does)
- (void)webView:(WKWebView *)w runJavaScriptAlertPanelWithMessage:(NSString *)m initiatedByFrame:(WKFrameInfo *)fr completionHandler:(void (^)(void))done {
    UIAlertController *a = [UIAlertController alertControllerWithTitle:nil message:m preferredStyle:UIAlertControllerStyleAlert];
    [a addAction:[UIAlertAction actionWithTitle:@"OK" style:UIAlertActionStyleDefault handler:^(UIAlertAction *x) { done(); }]];
    [self presentViewController:a animated:YES completion:nil];
}
- (void)webView:(WKWebView *)w runJavaScriptConfirmPanelWithMessage:(NSString *)m initiatedByFrame:(WKFrameInfo *)fr completionHandler:(void (^)(BOOL))done {
    UIAlertController *a = [UIAlertController alertControllerWithTitle:nil message:m preferredStyle:UIAlertControllerStyleAlert];
    [a addAction:[UIAlertAction actionWithTitle:@"Cancel" style:UIAlertActionStyleCancel handler:^(UIAlertAction *x) { done(NO); }]];
    [a addAction:[UIAlertAction actionWithTitle:@"OK" style:UIAlertActionStyleDefault handler:^(UIAlertAction *x) { done(YES); }]];
    [self presentViewController:a animated:YES completion:nil];
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    self.web.frame = self.view.bounds;
    self.logButton.frame = CGRectMake(12, 12, 180, 42);
    self.logButton.frame = CGRectMake(12, self.view.safeAreaInsets.top + 10, 150, 42);\n    self.logButton.frame = CGRectMake(12, 12, 180, 42);
    // top up the right safe-area margin to what TTARightMargin asks for (the system's own value is left as it is)
    UIEdgeInsets add = self.additionalSafeAreaInsets;
    CGFloat inherent = self.view.safeAreaInsets.right - add.right;
    CGFloat want = MAX(0, TTARightMargin(self.view.bounds) - inherent);
    if (fabs(want - add.right) > 0.5) { add.right = want; self.additionalSafeAreaInsets = add; }
}

- (BOOL)prefersStatusBarHidden { return YES; }
- (BOOL)prefersHomeIndicatorAutoHidden { return YES; }
- (UIRectEdge)preferredScreenEdgesDeferringSystemGestures { return UIRectEdgeAll; }      // (on the Duo in full-display mode iOS otherwise holds back taps at the right edge)
- (UIInterfaceOrientationMask)supportedInterfaceOrientations { return UIInterfaceOrientationMaskLandscape; }

@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@end

@implementation AppDelegate
- (BOOL)application:(UIApplication *)app didFinishLaunchingWithOptions:(NSDictionary *)o {
    NSError *e = nil;
    [[AVAudioSession sharedInstance] setCategory:AVAudioSessionCategoryPlayback error:&e];      // sound plays with the silent switch on, as in the native app
    [[AVAudioSession sharedInstance] setActive:YES error:&e];\n    TTALog([NSString stringWithFormat:@"APP_AUDIO_SESSION error=%@", e.localizedDescription ?: @"none"]);
    return YES;
}
@end

@interface SceneDelegate : UIResponder <UIWindowSceneDelegate>
@property (strong, nonatomic) UIWindow *window;
@end

@implementation SceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:[UIWindowScene class]]) return;
    gScene = (UIWindowScene *)scene;
    self.window = [[UIWindow alloc] initWithWindowScene:gScene];       // sized by the scene, which is the right display on a two-screen phone
    self.window.rootViewController = [[WebVC alloc] init];
    [self.window makeKeyAndVisible];
}
@end

int main(int argc, char *argv[]) {
    @autoreleasepool { return UIApplicationMain(argc, argv, nil, NSStringFromClass([AppDelegate class])); }
}
