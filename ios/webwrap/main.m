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

static void TTAAppendBoundedLog(NSString *line, NSURL *url) {
    NSData *addition = [line dataUsingEncoding:NSUTF8StringEncoding];
    NSMutableData *existing = [NSMutableData dataWithContentsOfURL:url];
    if (!existing) existing = [NSMutableData data];
    const NSUInteger limit = 64 * 1024;
    if (existing.length + addition.length > limit) {
        NSUInteger keep = limit > addition.length ? limit - addition.length : 0;
        NSUInteger start = existing.length > keep ? existing.length - keep : 0;
        NSData *tail = [existing subdataWithRange:NSMakeRange(start, existing.length - start)];
        existing = [tail mutableCopy];
    }
    [existing appendData:addition];
    [existing writeToURL:url atomically:YES];
}
static void TTALog(NSString *message) {
    NSString *safe = message ?: @"";
    NSArray *patterns = @[@"(?i)(password|passwd|token|authorization|cookie|sessionid)(\\s*[:=]\\s*)[^&\\s,;]+", @"(?i)(://[^:/@\\s]+:)[^@/\\s]+(@)"];
    for (NSString *pattern in patterns) { NSRegularExpression *re = [NSRegularExpression regularExpressionWithPattern:pattern options:0 error:nil]; safe = [re stringByReplacingMatchesInString:safe options:0 range:NSMakeRange(0, safe.length) withTemplate:@"$1[REDACTED]$2"]; }
    NSString *line = [NSString stringWithFormat:@"%@ %@\n", [[NSDate date] description], safe];
    NSLog(@"%@", safe);
    NSURL *docs = [[[NSFileManager defaultManager] URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask] firstObject];
    TTAAppendBoundedLog(line, [docs URLByAppendingPathComponent:@"Toontown-Diagnostics.txt"]);
    NSString *lower = safe.lowercaseString;
    BOOL startup = [lower containsString:@"startup"] || [lower containsString:@"resource_proxy"] ||
        [lower containsString:@"js_error"] || [lower containsString:@"js_rejection"] ||
        [lower containsString:@"local_file_fail"] || [lower containsString:@"load requested"] ||
        [lower containsString:@"app_launch"];
    if (startup) TTAAppendBoundedLog(line, [docs URLByAppendingPathComponent:@"Toontown-Startup-Diagnostics.txt"]);
}

@interface TTALocalSchemeHandler : NSObject <WKURLSchemeHandler, NSURLSessionDataDelegate>
@property (nonatomic, copy) NSString *root;
@property (nonatomic, strong) NSURLSession *proxySession;
@property (nonatomic, strong) NSMutableDictionary<NSNumber *, id<WKURLSchemeTask>> *proxyTasks;
- (void)startResourceProxyForTask:(id<WKURLSchemeTask>)schemeTask relativePath:(NSString *)relativePath;
- (id<WKURLSchemeTask>)schemeTaskForDataTask:(NSURLSessionTask *)dataTask;
@end

@implementation TTALocalSchemeHandler
- (instancetype)init {
    self = [super init];
    if (self) {
        NSString *bundleRoot = [[NSBundle mainBundle] resourcePath];
        _root = [[[bundleRoot stringByAppendingPathComponent:@"Client"] stringByStandardizingPath] stringByResolvingSymlinksInPath];
        _proxyTasks = [NSMutableDictionary dictionary];
        NSURLSessionConfiguration *sessionConfig = [NSURLSessionConfiguration ephemeralSessionConfiguration];
        sessionConfig.timeoutIntervalForRequest = 45.0;
        sessionConfig.timeoutIntervalForResource = 600.0;
        _proxySession = [NSURLSession sessionWithConfiguration:sessionConfig delegate:self delegateQueue:[NSOperationQueue mainQueue]];
        BOOL isDir = NO;
        BOOL exists = [[NSFileManager defaultManager] fileExistsAtPath:_root isDirectory:&isDir];
        TTALog([NSString stringWithFormat:@"LOCAL_ROOT path=%@ exists=%@ isDirectory=%@", _root, exists ? @"yes" : @"no", isDir ? @"yes" : @"no"]);
    }
    return self;
}
- (void)webView:(WKWebView *)webView startURLSchemeTask:(id<WKURLSchemeTask>)task {
    NSURL *url = task.request.URL;
    NSString *relative = [url.path stringByRemovingPercentEncoding] ?: @"";
    TTALog([NSString stringWithFormat:@"LOCAL_REQUEST url=%@ host=%@ path=%@", url.absoluteString, url.host, relative]);
    while ([relative hasPrefix:@"/"]) relative = [relative substringFromIndex:1];
    // Pygbag emits a tiny environment beacon at /__d; it is telemetry, not a bundled file.
    if ([relative isEqualToString:@"__d"]) {
        NSHTTPURLResponse *empty = [[NSHTTPURLResponse alloc] initWithURL:url statusCode:204 HTTPVersion:@"HTTP/1.1" headerFields:@{}];
        [task didReceiveResponse:empty]; [task didFinish]; return;
    }
    if ([relative hasPrefix:@"__resource/"]) {
        [self startResourceProxyForTask:task relativePath:[relative substringFromIndex:@"__resource/".length]];
        return;
    }
    if ([relative containsString:@".."]) {
        NSError *bad = [NSError errorWithDomain:NSURLErrorDomain code:NSURLErrorNoPermissionsToReadFile userInfo:nil];
        [task didFailWithError:bad];
        return;
    }
    NSString *root = [[self.root stringByStandardizingPath] stringByResolvingSymlinksInPath];
    NSString *file = [[[root stringByAppendingPathComponent:relative] stringByStandardizingPath] stringByResolvingSymlinksInPath];
    NSString *rootPrefix = [root hasSuffix:@"/"] ? root : [root stringByAppendingString:@"/"];
    if (![file hasPrefix:rootPrefix]) {
        TTALog([NSString stringWithFormat:@"LOCAL_PATH_REJECT relative=%@ root=%@ resolved=%@ prefix=%@", relative, root, file, rootPrefix]);
        NSError *bad = [NSError errorWithDomain:NSURLErrorDomain code:NSURLErrorNoPermissionsToReadFile userInfo:@{NSLocalizedDescriptionKey:@"Bundled client path escaped its resource directory"}];
        [task didFailWithError:bad];
        return;
    }
    TTALog([NSString stringWithFormat:@"LOCAL_RESOLVED path=%@ exists=%@", file, [[NSFileManager defaultManager] fileExistsAtPath:file] ? @"yes" : @"no"]);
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
    NSDictionary *types = @{@"html":@"text/html", @"js":@"text/javascript",
        @"mjs":@"text/javascript", @"css":@"text/css", @"json":@"application/json",
        @"wasm":@"application/wasm", @"png":@"image/png", @"jpg":@"image/jpeg", @"jpeg":@"image/jpeg",
        @"svg":@"image/svg+xml", @"woff":@"font/woff", @"woff2":@"font/woff2", @"ico":@"image/x-icon"};
    NSString *mime = types[ext] ?: @"application/octet-stream";
    NSString *encoding = ([@[@"html", @"js", @"mjs", @"css", @"json", @"svg"] containsObject:ext]) ? @"utf-8" : nil;
    NSDictionary *headers = @{@"Content-Type": mime, @"Content-Length": [NSString stringWithFormat:@"%lu", (unsigned long)data.length], @"Cache-Control": @"no-store"};
    NSHTTPURLResponse *response = [[NSHTTPURLResponse alloc] initWithURL:url statusCode:200 HTTPVersion:@"HTTP/1.1" headerFields:headers];
    [task didReceiveResponse:response];
    [task didReceiveData:data];
    [task didFinish];
}
- (void)startResourceProxyForTask:(id<WKURLSchemeTask>)schemeTask relativePath:(NSString *)relativePath {
    NSString *base = [schemeTask.request valueForHTTPHeaderField:@"X-TTA-Resource-Base"];
    NSURLComponents *target = [NSURLComponents componentsWithString:base ?: @""];
    if (![target.scheme.lowercaseString isEqualToString:@"https"] && ![target.scheme.lowercaseString isEqualToString:@"http"]) target = nil;
    if (!target.host.length || target.user.length || target.password.length || [relativePath containsString:@".."]) target = nil;
    if (!target) {
        TTALog([NSString stringWithFormat:@"RESOURCE_PROXY_REJECT path=%@", relativePath]);
        NSError *e = [NSError errorWithDomain:NSURLErrorDomain code:NSURLErrorBadURL userInfo:@{NSLocalizedDescriptionKey:@"Invalid resource server address"}];
        [schemeTask didFailWithError:e]; return;
    }
    NSString *prefix = [target.path stringByTrimmingCharactersInSet:[NSCharacterSet characterSetWithCharactersInString:@"/"]];
    target.path = prefix.length ? [NSString stringWithFormat:@"/%@/%@", prefix, relativePath] : [NSString stringWithFormat:@"/%@", relativePath];
    target.query = schemeTask.request.URL.query;
    target.fragment = nil;
    NSURL *remoteURL = target.URL;
    if (!remoteURL) { [schemeTask didFailWithError:[NSError errorWithDomain:NSURLErrorDomain code:NSURLErrorBadURL userInfo:nil]]; return; }
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:remoteURL cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:600.0];
    request.HTTPMethod = schemeTask.request.HTTPMethod ?: @"GET";
    request.HTTPBody = schemeTask.request.HTTPBody;
    NSMutableDictionary *headers = [NSMutableDictionary dictionary];
    [schemeTask.request.allHTTPHeaderFields enumerateKeysAndObjectsUsingBlock:^(NSString *key, NSString *value, BOOL *stop) {
        NSString *lower = key.lowercaseString;
        if (![lower isEqualToString:@"x-tta-resource-base"] && ![lower isEqualToString:@"origin"] && ![lower isEqualToString:@"referer"] && ![lower isEqualToString:@"host"] && ![lower isEqualToString:@"content-length"]) headers[key] = value;
    }];
    request.allHTTPHeaderFields = headers;
    NSURLSessionDataTask *dataTask = [self.proxySession dataTaskWithRequest:request];
    @synchronized (self) { self.proxyTasks[@(dataTask.taskIdentifier)] = schemeTask; }
    TTALog([NSString stringWithFormat:@"RESOURCE_PROXY_START %@ %@", request.HTTPMethod, remoteURL.absoluteString]);
    [dataTask resume];
}
- (id<WKURLSchemeTask>)schemeTaskForDataTask:(NSURLSessionTask *)dataTask {
    @synchronized (self) { return self.proxyTasks[@(dataTask.taskIdentifier)]; }
}
- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)dataTask didReceiveResponse:(NSURLResponse *)response completionHandler:(void (^)(NSURLSessionResponseDisposition))completionHandler {
    id<WKURLSchemeTask> schemeTask = [self schemeTaskForDataTask:dataTask];
    if (!schemeTask) { completionHandler(NSURLSessionResponseCancel); return; }
    if ([response isKindOfClass:[NSHTTPURLResponse class]]) {
        NSHTTPURLResponse *http = (NSHTTPURLResponse *)response;
        NSHTTPURLResponse *local = [[NSHTTPURLResponse alloc] initWithURL:schemeTask.request.URL statusCode:http.statusCode HTTPVersion:@"HTTP/1.1" headerFields:http.allHeaderFields];
        [schemeTask didReceiveResponse:local];
        TTALog([NSString stringWithFormat:@"RESOURCE_PROXY_RESPONSE status=%ld url=%@", (long)http.statusCode, response.URL.absoluteString]);
        completionHandler(NSURLSessionResponseAllow);
    } else {
        completionHandler(NSURLSessionResponseCancel);
    }
}
- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)dataTask didReceiveData:(NSData *)data {
    id<WKURLSchemeTask> schemeTask = [self schemeTaskForDataTask:dataTask];
    if (schemeTask) [schemeTask didReceiveData:data];
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)dataTask didCompleteWithError:(NSError *)error {
    id<WKURLSchemeTask> schemeTask = nil;
    @synchronized (self) { schemeTask = self.proxyTasks[@(dataTask.taskIdentifier)]; [self.proxyTasks removeObjectForKey:@(dataTask.taskIdentifier)]; }
    if (!schemeTask) return;
    if (error) { TTALog([NSString stringWithFormat:@"RESOURCE_PROXY_FAIL domain=%@ code=%ld description=%@", error.domain, (long)error.code, error.localizedDescription]); [schemeTask didFailWithError:error]; }
    else { TTALog(@"RESOURCE_PROXY_FINISHED"); [schemeTask didFinish]; }
}
- (void)webView:(WKWebView *)webView stopURLSchemeTask:(id<WKURLSchemeTask>)task {
    NSNumber *cancelID = nil;
    @synchronized (self) {
        for (NSNumber *key in self.proxyTasks.allKeys) {
            if (self.proxyTasks[key] == task) { cancelID = key; [self.proxyTasks removeObjectForKey:key]; break; }
        }
    }
    if (cancelID) [self.proxySession getTasksWithCompletionHandler:^(NSArray *dataTasks, NSArray *uploadTasks, NSArray *downloadTasks) {
        for (NSURLSessionTask *t in dataTasks) if (t.taskIdentifier == cancelID.integerValue) [t cancel];
    }];
}
@end

@interface WebVC : UIViewController <WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler>
@property (strong, nonatomic) WKWebView *web;
@property (strong, nonatomic) UILabel *note;
@property (strong, nonatomic) UIButton *logButton;
@end

@implementation WebVC

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor colorWithRed:0.35 green:0.62 blue:0.95 alpha:1];
    WKWebViewConfiguration *cfg = [[WKWebViewConfiguration alloc] init];
    cfg.allowsInlineMediaPlayback = YES;

    cfg.mediaTypesRequiringUserActionForPlayback = WKAudiovisualMediaTypeNone;
    cfg.applicationNameForUserAgent = @"TTAWebWrap/1";
    WKUserContentController *ucc = [[WKUserContentController alloc] init];
    [ucc addUserScript:[[WKUserScript alloc] initWithSource:@"window.TTA_NATIVE_RESOURCE_PROXY=true;" injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:NO]];
    [ucc addScriptMessageHandler:self name:@"ttaLog"];
    [ucc addUserScript:[[WKUserScript alloc] initWithSource:@"(function(){function out(k,v){try{window.webkit.messageHandlers.ttaLog.postMessage(k+': '+String(v).slice(0,1200));}catch(e){}};['log','warn','error'].forEach(function(k){var old=console[k];console[k]=function(){out('JS_'+k,Array.prototype.join.call(arguments,' '));if(old)old.apply(console,arguments);};});window.addEventListener('error',function(e){out('JS_ERROR',(e.message||'')+' '+(e.filename||'')+':'+(e.lineno||''));});window.addEventListener('unhandledrejection',function(e){out('JS_REJECTION',e.reason);});var of=window.fetch;window.fetch=function(){var u=arguments[0]&&arguments[0].url||arguments[0];out('FETCH_START',u);return of.apply(this,arguments).then(function(r){out('FETCH_RESULT',u+' status='+r.status);return r;},function(e){out('FETCH_FAIL',u+' '+e);throw e;});};var WS=window.WebSocket;window.WebSocket=function(u,p){out('WS_CONNECT',u);var w=new WS(u,p);w.addEventListener('open',function(){out('WS_OPEN',u);});w.addEventListener('error',function(){out('WS_ERROR',u);});w.addEventListener('close',function(e){out('WS_CLOSE',u+' code='+e.code+' reason='+e.reason);});return w;};window.WebSocket.prototype=WS.prototype;var xo=XMLHttpRequest.prototype.open;XMLHttpRequest.prototype.open=function(m,u){this.__ttaUrl=u;out('XHR_START',m+' '+u);this.addEventListener('loadend',function(){out('XHR_END',this.__ttaUrl+' status='+this.status);});return xo.apply(this,arguments);};})();" injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:NO]];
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
    [self.logButton setTitle:@"Share startup log" forState:UIControlStateNormal];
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

- (void)shareLog {
    NSString *docs = NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES).firstObject;
    NSString *compact = [docs stringByAppendingPathComponent:@"Toontown-Startup-Diagnostics.txt"];
    NSString *full = [docs stringByAppendingPathComponent:@"Toontown-Diagnostics.txt"];
    NSString *path = [[NSFileManager defaultManager] fileExistsAtPath:compact] ? compact : full;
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
    TTALog([NSString stringWithFormat:@"NAV_POLICY scheme=%@ host=%@ type=%ld", u.scheme, u.host, (long)action.navigationType]);
    handler(WKNavigationActionPolicyAllow);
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
    self.logButton.frame = CGRectMake(12, self.view.safeAreaInsets.top + 10, 180, 42);
    self.logButton.frame = CGRectMake(12, 12, 180, 42);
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
    [[AVAudioSession sharedInstance] setActive:YES error:&e];
    TTALog([NSString stringWithFormat:@"APP_AUDIO_SESSION error=%@", e.localizedDescription ?: @"none"]);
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
