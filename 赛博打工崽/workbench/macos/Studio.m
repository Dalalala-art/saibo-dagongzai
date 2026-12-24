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
@end

@implementation Studio
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSMenu *main = [NSMenu new];
    NSMenuItem *appItem=[main addItemWithTitle:@"" action:nil keyEquivalent:@""];
    NSMenu *appMenu=[NSMenu new]; appItem.submenu=appMenu;
    [appMenu addItemWithTitle:@"退出赛博打工崽" action:@selector(terminate:) keyEquivalent:@"q"];
    NSMenuItem *editItem=[main addItemWithTitle:@"编辑" action:nil keyEquivalent:@""];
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
    [self.spinner startAnimation:nil];[self.window makeKeyAndOrderFront:nil];[NSApp activateIgnoringOtherApps:YES];
    [self connect:0];
}
- (NSURL *)workbench {
    return NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent;
}
- (NSString *)startBackend {
    NSURL *root=self.workbench; NSURL *script=[root URLByAppendingPathComponent:@"server.py"];
    NSFileManager *fm=NSFileManager.defaultManager;
    if (![fm isReadableFileAtPath:script.path]) return @"工作台内缺少 server.py，请将本应用与工作台程序放在同一文件夹。";
    NSURL *launch=[root.URLByDeletingLastPathComponent.URLByDeletingLastPathComponent URLByAppendingPathComponent:@"start.sh"];
    if (![fm isReadableFileAtPath:launch.path]) return @"缺少 start.sh。请保持仓库的目录结构，在原处打开本应用。";
    NSURL *logs=[root URLByAppendingPathComponent:@"data" isDirectory:YES]; NSError *error=nil;
    if (![fm createDirectoryAtURL:logs withIntermediateDirectories:YES attributes:nil error:&error]) return error.localizedDescription;
    NSURL *log=[logs URLByAppendingPathComponent:@"launcher.log"];
    if (![fm fileExistsAtPath:log.path]) [fm createFileAtPath:log.path contents:nil attributes:@{NSFilePosixPermissions:@0600}];
    NSFileHandle *handle=[NSFileHandle fileHandleForWritingToURL:log error:&error];
    if (!handle) return error.localizedDescription;
    [handle seekToEndOfFile];
    NSTask *task=[NSTask new];task.executableURL=[NSURL fileURLWithPath:@"/bin/sh"];task.currentDirectoryURL=root;
    task.arguments=@[launch.path,@"--serve",@"--port",@"4899"];
    task.standardInput=NSFileHandle.fileHandleWithNullDevice;task.standardOutput=handle;task.standardError=handle;
    self.backend=task;
    BOOL ok=[task launchAndReturnError:&error];[handle closeFile];return ok?nil:error.localizedDescription;
}
- (void)fail:(NSString *)message {
    [self.spinner stopAnimation:nil]; NSAlert *alert=[NSAlert new]; alert.messageText=@"赛博打工崽未能启动";
    alert.informativeText=message; [alert addButtonWithTitle:@"重试"]; [alert addButtonWithTitle:@"关闭"];
    [alert beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse r){if(r==NSAlertFirstButtonReturn){[self.spinner startAnimation:nil];[self connect:0];}else [NSApp terminate:nil];}];
}
- (void)connect:(NSInteger)attempt {
    NSURL *url=[NSURL URLWithString:[Base stringByAppendingString:@"/api/health"]];
    NSURLRequest *req=[NSURLRequest requestWithURL:url cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:1.5];
    [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(NSData *data,NSURLResponse *response,NSError *error){
        dispatch_async(dispatch_get_main_queue(),^{
            if (!error && [response isKindOfClass:NSHTTPURLResponse.class]){
                NSDictionary *json=data?[NSJSONSerialization JSONObjectWithData:data options:0 error:nil]:nil;
                if (!localOrigin(response.URL)||[(NSHTTPURLResponse *)response statusCode]!=200||![json isKindOfClass:NSDictionary.class]||![json[@"app"] isEqual:@"赛博打工崽"]||![json[@"version"] isEqual:@1]){
                    [self fail:@"本机 4899 端口已经被其他服务占用。"];return;
                }
                [self.web loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:Base] cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:15]];return;
            }
            if(attempt==0 && !self.backend.running){
                NSString *reason=[self startBackend];if(reason){[self fail:reason];return;}
            }
            if(attempt>=42){[self fail:@"服务启动超时，可在工作台 data/launcher.log 查看原因。"];return;}
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,250*NSEC_PER_MSEC),dispatch_get_main_queue(),^{[self connect:attempt+1];});
        });
    }] resume];
}
- (void)passFile:(NSURL *)url {
    if (!localOrigin(self.web.URL)) return;
    if (!videoURL(url)) {NSBeep();return;}
    [self.web callAsyncJavaScript:@"return window.receiveVideoPath(path)" arguments:@{@"path":url.path}
        inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:nil];
}
- (void)webView:(WKWebView *)webView runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters
 initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> *))completionHandler {
    if (webView != self.web || !frame.isMainFrame || !localOrigin(frame.request.URL) || !localOrigin(webView.URL)) {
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
    if(!msg.frameInfo.mainFrame || !localOrigin(msg.frameInfo.request.URL) || !localOrigin(self.web.URL)) return;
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
    decide(localOrigin(a.request.URL) ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
}
- (void)webView:(WKWebView *)v didCommitNavigation:(WKNavigation *)navigation { [self.spinner stopAnimation:nil]; }
- (void)webView:(WKWebView *)v didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if(error.code!=NSURLErrorCancelled)[self fail:error.localizedDescription];
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)app{return NO;}
- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
    if (!visible) [self.window makeKeyAndOrderFront:nil];
    return YES;
}
@end

int main(int argc,const char *argv[]){@autoreleasepool{
    [NSApplication sharedApplication];[NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
    Studio *app=[Studio new];NSApp.delegate=app;[NSApp run];(void)app;
}return 0;}
