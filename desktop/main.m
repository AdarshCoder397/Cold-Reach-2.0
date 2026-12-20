#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>

@interface Controller : NSObject <NSApplicationDelegate,WKUIDelegate,WKNavigationDelegate,WKDownloadDelegate>
@property(strong) NSWindow *window;
@property(strong) NSStatusItem *item;
@property(strong) NSTextField *notice;
@property(strong) WKWebView *web;
@property(strong) NSTask *worker;
@property(strong) NSURL *root;
@property(strong) NSURL *home;
@property(strong) NSString *nonce;
@property BOOL quitting;
@end

@implementation Controller
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    self.root = NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent;
    self.home = [NSURL URLWithString:@"http://127.0.0.1:8000/"];
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0,0,1220,780)
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskResizable|NSWindowStyleMaskMiniaturizable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.releasedWhenClosed=NO;
    self.window.minSize=NSMakeSize(920,600);
    self.window.title=@"ColdReach  ·  Jace Haus";
    [self.window center];
    [self.window setFrameAutosaveName:@"ColdReach"];
    self.item=[[NSStatusBar systemStatusBar] statusItemWithLength:NSVariableStatusItemLength];
    self.item.button.title=@"↗ CR";
    NSMenu *menu=[NSMenu new];
    for(NSString *title in @[@"Open ColdReach",@"Pause scheduled sends",@"Show project folder",@"Quit ColdReach"]){
        SEL action = [title hasPrefix:@"Open"] ? @selector(show:) : [title hasPrefix:@"Pause"] ? @selector(pause:) : [title hasPrefix:@"Show"] ? @selector(folder:) : @selector(quit:);
        NSMenuItem *mi=[menu addItemWithTitle:title action:action keyEquivalent:@""];
        mi.target=self;
    }
    self.item.menu=menu;
    NSMenu *main=[NSMenu new];
    NSMenuItem *appItem=[main addItemWithTitle:@"ColdReach" action:nil keyEquivalent:@""];
    appItem.submenu=[menu copy];
    NSMenuItem *edit=[main addItemWithTitle:@"Edit" action:nil keyEquivalent:@""];
    edit.submenu=[[NSMenu alloc] initWithTitle:@"Edit"];
    NSArray *keys=@[@"z",@"x",@"c",@"v",@"a"];
    int index=0;
    for(NSString *name in @[@"Undo",@"Cut",@"Copy",@"Paste",@"Select All"]){
        NSString *method = [name isEqual:@"Select All"] ? @"selectAll:" : [name.lowercaseString stringByAppendingString:@":"];
        [edit.submenu addItemWithTitle:name action:NSSelectorFromString(method) keyEquivalent:keys[index++]];
    }
    [main.itemArray.firstObject.submenu.itemArray.lastObject setKeyEquivalent:@"q"];
    NSApp.mainMenu=main;
    self.notice=[NSTextField labelWithString:@"Starting ColdReach in preview…"];
    self.notice.frame=NSMakeRect(35,335,1040,90);
    self.notice.font=[NSFont systemFontOfSize:16];
    [self.window.contentView addSubview:self.notice];
    [self show:nil];
    NSTask *task=[NSTask new];
    NSString *mode = @"preview";
    NSString *input = nil;
    if (NSEvent.modifierFlags & NSEventModifierFlagOption) {
        NSAlert *dialog=[NSAlert new];
        dialog.messageText=@"Choose a delivery mode";
        dialog.informativeText=@"Preview keeps delivery off. Pilot limits delivery to one recipient. Live can send all due messages from active campaigns immediately.";
        [dialog addButtonWithTitle:@"Preview"];
        [dialog addButtonWithTitle:@"Pilot"];
        [dialog addButtonWithTitle:@"Live"];
        NSModalResponse selected=[dialog runModal];
        if (selected==NSAlertSecondButtonReturn || selected==NSAlertThirdButtonReturn) {
            BOOL pilot = selected==NSAlertSecondButtonReturn;
            NSAlert *check=[NSAlert new];
            check.messageText=pilot?@"Enter the one recipient you control":@"Type LIVE to authorize scheduled delivery";
            check.informativeText=@"Cancel to continue in preview.";
            NSTextField *field=[[NSTextField alloc] initWithFrame:NSMakeRect(0,0,320,26)];
            check.accessoryView=field;
            [check addButtonWithTitle:@"Continue"];
            [check addButtonWithTitle:@"Cancel"];
            if ([check runModal]==NSAlertFirstButtonReturn) {
                NSString *v=field.stringValue;
                if ((pilot && [v containsString:@"@"] && ![v containsString:@"\n"]) || (!pilot && [v isEqual:@"LIVE"])) {
                    mode=pilot?@"pilot":@"live";
                    input=[v stringByAppendingString:@"\n"];
                }
            }
        }
    }
    task.arguments=@[mode];
    NSPipe *pipe=NSPipe.pipe;
    task.standardInput=pipe;
    self.window.title=[@"ColdReach  ·  " stringByAppendingString:mode.uppercaseString];
    self.notice.stringValue=[@"Starting ColdReach · " stringByAppendingString:mode];
    self.item.button.title=[@"↗ CR  " stringByAppendingString:mode];
    self.worker=task;
    task.executableURL=[self.root URLByAppendingPathComponent:@"Start-ColdReach.command"];
    task.currentDirectoryURL=self.root;
    NSMutableDictionary *env=[NSProcessInfo.processInfo.environment mutableCopy];
    env[@"PATH"]=@"/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin";
    self.nonce=NSUUID.UUID.UUIDString;
    env[@"CR_INSTANCE"]=self.nonce;
    task.environment=env;
    task.terminationHandler=^(NSTask *t){
        dispatch_async(dispatch_get_main_queue(), ^{
            if(self.quitting)return;
            [self.web removeFromSuperview];
            self.notice.stringValue=@"ColdReach stopped. Close other instances on port 8000 and reopen the app. Keep ColdReach.app beside Start-ColdReach.command.";
        });
    };
    NSError *err=nil;
    if(![task launchAndReturnError:&err]){self.notice.stringValue=err.localizedDescription;return;}
    if(input) [pipe.fileHandleForWriting writeData:[input dataUsingEncoding:NSUTF8StringEncoding]];
    [pipe.fileHandleForWriting closeFile];
    [self waitForWorker];
}
- (void)waitForWorker {
    if(!self.worker.running || self.quitting)return;
    NSURL *url=[self.home URLByAppendingPathComponent:@"health"];
    NSURLRequest *r=[NSURLRequest requestWithURL:url cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:1];
    [[[NSURLSession sharedSession] dataTaskWithRequest:r completionHandler:^(NSData *data, NSURLResponse *response, NSError *e){
        NSDictionary *obj=data?[NSJSONSerialization JSONObjectWithData:data options:0 error:nil]:nil;
        dispatch_async(dispatch_get_main_queue(), ^{
            if(!self.worker.running)return;
            if([obj isKindOfClass:NSDictionary.class] && [self.nonce isEqual:obj[@"instance"]]){
                self.web=[[WKWebView alloc] initWithFrame:self.window.contentView.bounds configuration:[WKWebViewConfiguration new]];
                self.web.autoresizingMask=NSViewWidthSizable|NSViewHeightSizable;
                self.web.UIDelegate=self;
                self.web.navigationDelegate=self;
                [self.window.contentView addSubview:self.web];
                [self.web loadRequest:[NSURLRequest requestWithURL:self.home]];
            } else {
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW,500*NSEC_PER_MSEC),dispatch_get_main_queue(),^{[self waitForWorker];});
            }
        });
    }] resume];
}
- (void)webView:(WKWebView *)web decidePolicyForNavigationAction:(WKNavigationAction *)a decisionHandler:(void (^)(WKNavigationActionPolicy))decide{
    NSURL *u=a.request.URL;
    if(a.shouldPerformDownload && [u.scheme isEqual:@"blob"]){decide(WKNavigationActionPolicyDownload);return;}
    if(([u.host isEqual:@"127.0.0.1"] && u.port.intValue==8000 && [u.scheme isEqual:@"http"]) || [u.scheme isEqual:@"about"]){
        decide(WKNavigationActionPolicyAllow);return;
    }
    if([u.scheme isEqual:@"https"] && (!a.targetFrame || a.navigationType==WKNavigationTypeLinkActivated || [u.host isEqual:@"accounts.google.com"] || [u.host isEqual:@"login.microsoftonline.com"]))
        [NSWorkspace.sharedWorkspace openURL:u];
    decide(WKNavigationActionPolicyCancel);
}
- (WKWebView *)webView:(WKWebView *)web createWebViewWithConfiguration:(WKWebViewConfiguration *)cfg forNavigationAction:(WKNavigationAction *)action windowFeatures:(WKWindowFeatures *)features{
    NSURL *u=action.request.URL;
    if([u.scheme isEqual:@"https"]) [NSWorkspace.sharedWorkspace openURL:u];
    return nil;
}
- (void)webView:(WKWebView *)view navigationAction:(WKNavigationAction *)a didBecomeDownload:(WKDownload *)download {download.delegate=self;}
- (void)download:(WKDownload *)download decideDestinationUsingResponse:(NSURLResponse *)r suggestedFilename:(NSString *)s completionHandler:(void (^)(NSURL *))finish{
    NSSavePanel *panel=NSSavePanel.savePanel;
    panel.nameFieldStringValue=s.lastPathComponent;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result){finish(result==NSModalResponseOK?panel.URL:nil);}];
}
- (void)webView:(WKWebView *)web runOpenPanelWithParameters:(WKOpenPanelParameters *)params initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> *))finish{
    NSOpenPanel *panel=NSOpenPanel.openPanel;
    panel.allowsMultipleSelection=params.allowsMultipleSelection;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result){finish(result==NSModalResponseOK?panel.URLs:nil);}];
}
- (void)webView:(WKWebView *)web runJavaScriptAlertPanelWithMessage:(NSString *)msg initiatedByFrame:(WKFrameInfo *)f completionHandler:(void (^)(void))finish{
    NSAlert *alert=[NSAlert new];alert.messageText=msg;[alert runModal];finish();
}
- (void)webView:(WKWebView *)web runJavaScriptConfirmPanelWithMessage:(NSString *)msg initiatedByFrame:(WKFrameInfo *)f completionHandler:(void (^)(BOOL))finish{
    NSAlert *alert=[NSAlert new];alert.messageText=msg;[alert addButtonWithTitle:@"Continue"];[alert addButtonWithTitle:@"Cancel"];finish([alert runModal]==NSAlertFirstButtonReturn);
}
- (void)webView:(WKWebView *)web runJavaScriptTextInputPanelWithPrompt:(NSString *)msg defaultText:(NSString *)text initiatedByFrame:(WKFrameInfo *)f completionHandler:(void (^)(NSString *))finish{
    NSAlert *alert=[NSAlert new];alert.messageText=msg;NSTextField *field=[[NSTextField alloc] initWithFrame:NSMakeRect(0,0,360,26)];field.stringValue=text?:@"";alert.accessoryView=field;[alert addButtonWithTitle:@"OK"];[alert addButtonWithTitle:@"Cancel"];finish([alert runModal]==NSAlertFirstButtonReturn?field.stringValue:nil);
}
- (void)pause:(id)sender{
    [self show:nil];
    [self.web evaluateJavaScript:@"if (document.querySelector('.cr-top')) { window.dispatchEvent(new Event('cr-pause')) } else { alert('Sign in to pause your workspace.') }" completionHandler:nil];
}
- (void)show:(id)sender{[self.window makeKeyAndOrderFront:nil];[NSApp activateIgnoringOtherApps:YES];}
- (void)folder:(id)sender{[NSWorkspace.sharedWorkspace openURL:self.root];}
- (void)quit:(id)sender{[NSApp terminate:nil];}
- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)flag{[self show:nil];return YES;}
- (void)applicationWillTerminate:(NSNotification *)note{self.quitting=YES;if(self.worker.running)[self.worker terminate];}
@end

int main(int argc,const char **argv){
    @autoreleasepool{
        NSApplication *app=NSApplication.sharedApplication;
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        Controller *delegate=[Controller new];app.delegate=delegate;[app run];(void)delegate;
    }
    return 0;
}
