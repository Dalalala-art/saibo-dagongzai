#import <Cocoa/Cocoa.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#import <WebKit/WebKit.h>

static NSString *const Base = @"http://127.0.0.1:4899";
static BOOL localOrigin(NSURL *url) {
    return [url.scheme isEqual:@"http"] && [url.host isEqual:@"127.0.0.1"] && [url.port integerValue] == 4899;
}
static BOOL videoURL(NSURL *url) {
    if (!url.isFileURL) return NO;
    UTType *type = [UTType typeWithFilenameExtension:url.pathExtension];
    if (![type conformsToType:UTTypeMovie] && ![@[@"mkv",@"webm",@"m4v",@"mts",@"m2ts"] containsObject:url.pathExtension.lowercaseString]) return NO;
    NSNumber *regular=nil;
    return [url getResourceValue:&regular forKey:NSURLIsRegularFileKey error:nil] && regular.boolValue;
}
@interface Studio : NSObject <NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler>
@property(nonatomic,strong) NSWindow *window;
@property(nonatomic,strong) WKWebView *web;
@property(nonatomic,strong) NSProgressIndicator *spinner;
@property(nonatomic,strong) NSTask *backend;
@property(nonatomic) BOOL smokeTest;
@property(nonatomic) BOOL showingError;
@property(nonatomic) BOOL ready;
@end

@implementation Studio
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    self.smokeTest=[NSProcessInfo.processInfo.arguments containsObject:@"--smoke-test"];
    NSMenu *main = [NSMenu new];
    NSMenuItem *appItem=[main addItemWithTitle:@"" action:NULL keyEquivalent:@""];
    NSMenu *appMenu=[NSMenu new]; appItem.submenu=appMenu;
    [appMenu addItemWithTitle:@"退出赛博打工崽" action:@selector(terminate:) keyEquivalent:@"q"];
    NSMenuItem *editItem=[main addItemWithTitle:@"编辑" action:NULL keyEquivalent:@""];
    NSMenu *edit=[[NSMenu alloc] initWithTitle:@"编辑"]; editItem.submenu=edit;
    [edit addItemWithTitle:@"撤销" action:@selector(undo:) keyEquivalent:@"z"];
    [edit addItemWithTitle:@"剪切" action:@selector(cut:) keyEquivalent:@"x"];
    [edit addItemWithTitle:@"复制" action:@selector(copy:) keyEquivalent:@"c"];
    [edit addItemWithTitle:@"粘贴" action:@selector(paste:) keyEquivalent:@"v"];
    [edit addItemWithTitle:@"全选" action:@selector(selectAll:) keyEquivalent:@"a"];
    NSApp.mainMenu=main;
    self.window=[[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,1120,790)
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskMiniaturizable|NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.title=@"赛博打工崽"; self.window.minSize=NSMakeSize(680,530);
    self.window.releasedWhenClosed=NO;
    [self.window setFrameAutosaveName:@"CyberStudioMain"];
    if (![self.window setFrameUsingName:@"CyberStudioMain"]) [self.window center];
    WKWebViewConfiguration *config=[WKWebViewConfiguration new];
    if (self.smokeTest) config.websiteDataStore=WKWebsiteDataStore.nonPersistentDataStore;
    config.mediaTypesRequiringUserActionForPlayback=WKAudiovisualMediaTypeNone;
    [config.userContentController addScriptMessageHandler:self name:@"chooseVideo"];
    // A trusted DOM file drop is bridged from an isolated content world. Other page drops stay with WebKit.
    WKContentWorld *dropWorld=[WKContentWorld worldWithName:@"CyberStudioFileDrop"];
    [config.userContentController addScriptMessageHandler:self contentWorld:dropWorld name:@"fileDrop"];
    NSString *dropJS=@"addEventListener('dragover',e=>{if(e.isTrusted&&e.target.closest?.('[data-video-drop]')&&[...e.dataTransfer.types].includes('Files'))e.preventDefault()},true);"
    "addEventListener('drop',e=>{const f=e.dataTransfer?.files?.[0]; if(!e.isTrusted||!f||!e.target.closest?.('[data-video-drop]'))return; e.preventDefault(); e.stopImmediatePropagation();window.webkit.messageHandlers.fileDrop.postMessage({name:f.name,size:f.size})},true);";
    [config.userContentController addUserScript:[[WKUserScript alloc] initWithSource:dropJS injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES inContentWorld:dropWorld]];
    self.web=[[WKWebView alloc] initWithFrame:self.window.contentView.bounds configuration:config];
    self.web.navigationDelegate=self;self.web.UIDelegate=self;
    self.web.autoresizingMask=NSViewWidthSizable|NSViewHeightSizable;
    [self.window.contentView addSubview:self.web];
    self.spinner=[[NSProgressIndicator alloc] initWithFrame:NSMakeRect(0,0,28,28)];
    self.spinner.style=NSProgressIndicatorStyleSpinning; self.spinner.translatesAutoresizingMaskIntoConstraints=NO;
    self.spinner.displayedWhenStopped=NO;
    [self.window.contentView addSubview:self.spinner];
    [NSLayoutConstraint activateConstraints:@[[self.spinner.centerXAnchor constraintEqualToAnchor:self.window.contentView.centerXAnchor],[self.spinner.centerYAnchor constraintEqualToAnchor:self.window.contentView.centerYAnchor]]];
    [self.window makeKeyAndOrderFront:nil];
    if (!self.smokeTest) [NSApp activate];
    [self startBackend];
}

- (void)stopBackend {
    NSTask *task=self.backend;
    self.backend=nil;
    if (task.running) {
        // Only the child this instance launched. Never signal a PID read from the port.
        [task terminate];
        [task waitUntilExit];
    }
}

- (void)fail:(NSString *)message {
    if (self.showingError) return;
    self.showingError=YES;
    [self.web stopLoading];
    [self.spinner stopAnimation:nil];
    [self stopBackend];
    if (self.smokeTest) {
        fprintf(stderr,"Mac smoke test failed: %s\n",message.UTF8String);
        exit(EXIT_FAILURE);
    }
    NSAlert *alert=[NSAlert new];
    alert.messageText=@"赛博打工崽未能连接本机服务";
    alert.informativeText=message;
    [alert addButtonWithTitle:@"重试"];
    [alert addButtonWithTitle:@"关闭"];
    [alert beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result){
        if (result==NSAlertFirstButtonReturn) [self startBackend];
        else [NSApp terminate:nil];
    }];
}

- (void)startBackend {
    self.showingError=NO;
    self.ready=NO;
    [self.spinner startAnimation:nil];
    NSURL *root=[NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:@"studio" isDirectory:YES];
    NSFileManager *fm=NSFileManager.defaultManager;
    NSURL *support=[fm URLsForDirectory:NSApplicationSupportDirectory inDomains:NSUserDomainMask].firstObject;
    NSURL *dataRoot=[support URLByAppendingPathComponent:@"SaiboStudio" isDirectory:YES];
    NSError *error=nil;
    if (![fm createDirectoryAtURL:dataRoot withIntermediateDirectories:YES attributes:@{NSFilePosixPermissions:@0700} error:&error]) {
        [self fail:error.localizedDescription];
        return;
    }
    NSURL *log=[dataRoot URLByAppendingPathComponent:@"launcher.log"];
    if (![fm fileExistsAtPath:log.path])
        [fm createFileAtPath:log.path contents:nil attributes:@{NSFilePosixPermissions:@0600}];
    NSFileHandle *handle=[NSFileHandle fileHandleForWritingToURL:log error:&error];
    if (!handle) { [self fail:error.localizedDescription]; return; }
    [handle seekToEndOfFile];
    NSTask *task=[NSTask new];
    task.executableURL=[root URLByAppendingPathComponent:@"runtime/python/bin/python3"];
    task.currentDirectoryURL=root;
    task.arguments=@[@"-B",@"-X",@"utf8",@"-u",@"macos/start.py"];
    NSMutableDictionary *env=[NSProcessInfo.processInfo.environment mutableCopy];
    [env removeObjectsForKeys:@[@"PYTHONHOME",@"PYTHONPATH",@"VIRTUAL_ENV"]];
    env[@"PYTHONNOUSERSITE"]=@"1";
    NSURL *approval=[dataRoot URLByAppendingPathComponent:
        [@"apply-" stringByAppendingString:NSUUID.UUID.UUIDString]];
    env[@"SAIBO_LAUNCHER_PID"]=@(NSProcessInfo.processInfo.processIdentifier).stringValue;
    env[@"SAIBO_UPDATE_APPROVAL"]=approval.path;
    task.environment=env;
    task.standardInput=NSFileHandle.fileHandleWithNullDevice;
    task.standardOutput=handle;
    task.standardError=handle;
    task.terminationHandler=^(NSTask *finished){
        dispatch_async(dispatch_get_main_queue(),^{
            if (self.backend!=finished) return;
            if (!self.smokeTest && finished.terminationReason==NSTaskTerminationReasonExit &&
                finished.terminationStatus==77) {
                // Only a prepared update exits with 77. A crash or an ordinary quit
                // must never authorize a staged helper to replace the app.
                NSData *ack=[@"approved" dataUsingEncoding:NSUTF8StringEncoding];
                if (![ack writeToURL:approval options:NSDataWritingWithoutOverwriting error:nil]) {
                    [self fail:@"无法确认更新，已保留当前版本。请检查用户数据目录权限。"];
                    return;
                }
                self.backend=nil;
                [NSApp terminate:nil];
                return;
            }
            [self fail:@"本机服务已退出。请检查是否有其他工作台占用 4899 端口。\n日志位于 ~/Library/Application Support/SaiboStudio/launcher.log"];
        });
    };
    BOOL launched=[task launchAndReturnError:&error];
    [handle closeFile];
    if (!launched) { [self fail:error.localizedDescription]; return; }
    self.backend=task;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,60*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        if (self.backend==task && !self.ready)
            [self fail:@"等待本机工作台启动超时。请检查 ~/Library/Application Support/SaiboStudio/launcher.log"];
    });
    [self connect:task];
}

- (void)connect:(NSTask *)task {
    if (task!=self.backend || !task.running) return;
    NSURL *url=[NSURL URLWithString:[Base stringByAppendingString:@"/api/health"]];
    NSURLRequest *req=[NSURLRequest requestWithURL:url cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:1.5];
    [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(NSData *data,NSURLResponse *response,NSError *error){
        dispatch_async(dispatch_get_main_queue(),^{
            if (task!=self.backend || !task.running) return;
            if (error) {
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW,250*NSEC_PER_MSEC),dispatch_get_main_queue(),^{[self connect:task];});
                return;
            }
            NSDictionary *json=data?[NSJSONSerialization JSONObjectWithData:data options:0 error:nil]:nil;
            NSString *version=[NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleShortVersionString"];
            if (![response.URL isEqual:url] || ![response isKindOfClass:NSHTTPURLResponse.class] ||
                [(NSHTTPURLResponse *)response statusCode]!=200 || ![json isKindOfClass:NSDictionary.class] ||
                ![json[@"app"] isEqual:@"赛博打工崽"] || ![json[@"macVersion"] isEqual:version] ||
                ![json[@"pid"] isEqual:@(task.processIdentifier)]) {
                [self fail:@"本机 4899 端口由其他服务占用。请先关闭另一份工作台，再重试。"];
                return;
            }
            [self.web loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:Base] cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:15]];
        });
    }] resume];
}

- (void)checkInterface:(NSTask *)task {
    if (task!=self.backend || !task.running) return;
    NSString *probe=@"typeof window.receiveVideoPath==='function' && document.querySelectorAll('#edit-options input').length===4 && !!document.querySelector('#edit-options input[value=mixed]')";
    [self.web evaluateJavaScript:probe completionHandler:^(id result,NSError *error){
        if (task!=self.backend || !task.running) return;
        if (error) { [self fail:error.localizedDescription]; return; }
        if (![result isEqual:@YES]) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,250*NSEC_PER_MSEC),dispatch_get_main_queue(),^{[self checkInterface:task];});
            return;
        }
        self.ready=YES;
        [self stopBackend];
        puts("Mac smoke test passed: own service, native WKWebView, video bridge and four edit modes.");
        exit(EXIT_SUCCESS);
    }];
}

- (void)webView:(WKWebView *)view runJavaScriptConfirmPanelWithMessage:(NSString *)message
 initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(BOOL))completionHandler {
    if (!self.backend.running || self.smokeTest || view!=self.web || !frame.mainFrame || !localOrigin(frame.request.URL) || !localOrigin(view.URL)) {
        completionHandler(NO);
        return;
    }
    NSAlert *alert=[NSAlert new];
    alert.messageText=@"赛博打工崽";
    alert.informativeText=message;
    [alert addButtonWithTitle:@"确认"];
    [alert addButtonWithTitle:@"取消"];
    [alert beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result){
        completionHandler(result==NSAlertFirstButtonReturn && localOrigin(view.URL));
    }];
}

- (void)passFile:(NSURL *)url {
    if (!self.backend.running || !localOrigin(self.web.URL)) return;
    if (!videoURL(url)) {NSBeep();return;}
    [self.web callAsyncJavaScript:@"return window.receiveVideoPath(path)" arguments:@{@"path":url.path}
        inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
}
- (void)webView:(WKWebView *)webView runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters
 initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> *))completionHandler {
    if (!self.backend.running || webView != self.web || !frame.isMainFrame || !localOrigin(frame.request.URL) || !localOrigin(webView.URL)) {
        completionHandler(nil);
        return;
    }
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.canChooseDirectories = NO;
    panel.canChooseFiles = YES;
    panel.allowsMultipleSelection = parameters.allowsMultipleSelection;
    NSMutableArray<UTType *> *types = [NSMutableArray array];
    for (NSString *ext in [@"png jpg jpeg webp gif heic mp4 mov m4v webm mp3 m4a wav aac flac ogg pdf txt md srt mkv avi mts m2ts mpeg mpg" componentsSeparatedByString:@" "]) {
        UTType *type = [UTType typeWithFilenameExtension:ext];
        if (type) [types addObject:type];
    }
    panel.allowedContentTypes = types;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
        completionHandler(result == NSModalResponseOK && localOrigin(webView.URL) ? panel.URLs : nil);
    }];
}
- (void)pickVideo {
    NSOpenPanel *panel=[NSOpenPanel openPanel]; panel.allowedContentTypes=@[UTTypeMovie,[UTType typeWithFilenameExtension:@"mkv"],[UTType typeWithFilenameExtension:@"webm"]];
    panel.allowsMultipleSelection=NO;panel.canChooseDirectories=NO;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse r){if(r==NSModalResponseOK && panel.URL)[self passFile:panel.URL];}];
}
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)msg {
    if(!self.backend.running || !msg.frameInfo.mainFrame || !localOrigin(msg.frameInfo.request.URL) || !localOrigin(self.web.URL)) return;
    if([msg.name isEqual:@"chooseVideo"]){[self pickVideo]; return;}
    if(![msg.name isEqual:@"fileDrop"]||![msg.body isKindOfClass:NSDictionary.class])return;
    NSPasteboard *pb=[NSPasteboard pasteboardWithName:NSPasteboardNameDrag];
    for(NSURL *url in [pb readObjectsForClasses:@[NSURL.class] options:@{NSPasteboardURLReadingFileURLsOnlyKey:@YES}]){
        NSNumber *size=nil; [url getResourceValue:&size forKey:NSURLFileSizeKey error:nil];
        if([url.lastPathComponent isEqual:msg.body[@"name"]] && [size isEqual:msg.body[@"size"]] && videoURL(url)){
            [self passFile:url]; return;
        }
    }
    // The source may have cleared its drag pasteboard. Reopen Finder to obtain the native path.
    [self pickVideo];
}
- (void)webView:(WKWebView *)v decidePolicyForNavigationAction:(WKNavigationAction *)a decisionHandler:(void (^)(WKNavigationActionPolicy))decide {
    decide(self.backend.running && localOrigin(a.request.URL) ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}
- (void)webView:(WKWebView *)view didFinishNavigation:(WKNavigation *)navigation {
    if (!self.backend.running || !localOrigin(view.URL)) return;
    [self.spinner stopAnimation:nil];
    if (self.smokeTest) [self checkInterface:self.backend];
    else if (!self.ready) {
        self.ready=YES;
        NSString *probe=NSProcessInfo.processInfo.environment[@"SAIBO_UPDATE_PROBE"];
        if (probe && [[NSUUID alloc] initWithUUIDString:probe]) {
            NSFileManager *fm=NSFileManager.defaultManager;
            NSURL *support=[fm URLsForDirectory:NSApplicationSupportDirectory inDomains:NSUserDomainMask].firstObject;
            NSURL *receipt=[support URLByAppendingPathComponent:
                [@"SaiboStudio/ready-" stringByAppendingString:probe]];
            [@(NSProcessInfo.processInfo.processIdentifier).stringValue writeToURL:receipt
                atomically:YES encoding:NSUTF8StringEncoding error:nil];
        }
    }
}
- (void)webView:(WKWebView *)view didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if (error.code!=NSURLErrorCancelled) [self fail:error.localizedDescription];
}
- (void)webView:(WKWebView *)view didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if (error.code!=NSURLErrorCancelled) [self fail:error.localizedDescription];
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)app { return YES; }
- (void)applicationWillTerminate:(NSNotification *)note { [self stopBackend]; }
@end

int main(int argc,const char *argv[]) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        __attribute__((objc_precise_lifetime)) Studio *app=[Studio new];
        NSApp.delegate=app;
        [NSApp run];
    }
    return 0;
}
