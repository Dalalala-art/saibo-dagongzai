// Runs from a private staging directory outside both .app bundles.
// No administrator privileges, forced quits, or changes to Gatekeeper.
#import <Cocoa/Cocoa.h>
#include <signal.h>
#include <stdio.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

typedef enum { Opened, Refused, Unconfirmed } LaunchResult;
typedef LaunchResult (*OpenApp)(NSString *, NSString *);

static BOOL gone(pid_t pid) {
    return kill(pid, 0) == -1 && errno == ESRCH;
}

static BOOL identity(NSString *path, struct stat *st) {
    return lstat(path.fileSystemRepresentation, st)==0 && S_ISDIR(st->st_mode);
}

static BOOL same(NSString *path, const struct stat *prior) {
    struct stat now;
    return identity(path,&now) && prior->st_dev==now.st_dev && prior->st_ino==now.st_ino;
}

static BOOL signedApp(NSString *path) {
    NSTask *task=[NSTask new];
    task.executableURL=[NSURL fileURLWithPath:@"/usr/bin/codesign"];
    task.arguments=@[@"--verify",@"--strict",path];
    if (![task launchAndReturnError:nil]) return NO;
    [task waitUntilExit];
    return task.terminationStatus==0;
}

static BOOL otherInstance(void) {
    return [NSRunningApplication runningApplicationsWithBundleIdentifier:@"studio.saibo.desktop"].count>0;
}

static LaunchResult openWithSystem(NSString *app, NSString *approval) {
    NSURL *url=[NSURL fileURLWithPath:app isDirectory:YES];
    NSWorkspaceOpenConfiguration *config=[NSWorkspaceOpenConfiguration configuration];
    NSString *nonce=NSUUID.UUID.UUIDString;
    NSString *receipt=[approval.stringByDeletingLastPathComponent
        stringByAppendingPathComponent:[@"ready-" stringByAppendingString:nonce]];
    config.environment=@{@"SAIBO_UPDATE_PROBE":nonce};
    __block BOOL done=NO;
    __block NSRunningApplication *launched=nil;
    [NSWorkspace.sharedWorkspace openApplicationAtURL:url configuration:config
        completionHandler:^(NSRunningApplication *application, NSError *error) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (error) NSLog(@"macOS: %@",error.localizedDescription);
                launched=application;
                done=YES;
            });
        }];
    // Give the user time for macOS' own confirmation. A timeout never authorizes
    // replacing files beneath a running app or bypassing a pending system prompt.
    NSDate *until=[NSDate dateWithTimeIntervalSinceNow:180];
    while (!done && until.timeIntervalSinceNow>0)
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.1]];
    if (!done) return Unconfirmed;
    if (!launched) return Refused;
    if (![launched.bundleURL.path isEqual:app]) return Unconfirmed;
    until=[NSDate dateWithTimeIntervalSinceNow:90];
    while (until.timeIntervalSinceNow>0) {
        NSString *text=[NSString stringWithContentsOfFile:receipt encoding:NSUTF8StringEncoding error:nil];
        if ([text isEqual:@(launched.processIdentifier).stringValue]) {
            unlink(receipt.fileSystemRepresentation);
            return Opened;
        }
        if (launched.terminated) return Refused;
        [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.2]];
    }
    return Unconfirmed;
}

// Remember a single rollback copy per installation. Never sweep Applications
// or remove an unrecorded directory, a modified app, or a user's project files.
static void recordBackup(NSString *backup, NSString *image, const struct stat *old) {
    NSString *dir=backup.stringByDeletingLastPathComponent;
    NSString *index=[image.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent
        stringByAppendingPathComponent:@"mac-backup.plist"];
    NSDictionary *prior=[NSDictionary dictionaryWithContentsOfURL:[NSURL fileURLWithPath:index] error:nil];
    NSDictionary *entry=@{@"directory":dir.lastPathComponent,@"inode":@(old->st_ino),@"volume":@(old->st_dev)};
    if (![entry writeToURL:[NSURL fileURLWithPath:index] error:nil]) return;
    NSString *name=prior[@"directory"];
    if (![name isKindOfClass:NSString.class] || ![name hasPrefix:@".saibo-backup-"] ||
        ![name isEqual:name.lastPathComponent] || [name isEqual:dir.lastPathComponent]) return;
    NSString *older=[dir.stringByDeletingLastPathComponent stringByAppendingPathComponent:name];
    NSString *app=[older stringByAppendingPathComponent:@"赛博打工崽.app"];
    struct stat parent, copy;
    if (identity(older,&parent) && parent.st_uid==geteuid() && identity(app,&copy) &&
        [@(copy.st_ino) isEqual:prior[@"inode"]] && [@(copy.st_dev) isEqual:prior[@"volume"]] &&
        signedApp(app) && same(app,&copy) && [NSFileManager.defaultManager removeItemAtPath:app error:nil]) {
        unlink([older stringByAppendingPathComponent:@"ApplyUpdate"].fileSystemRepresentation);
        rmdir(older.fileSystemRepresentation);
    }
}

static int transact(int argc, const char *argv[], OpenApp openApp) {
    if (argc!=8 || geteuid()==0) return 1;
    NSString *app=@(argv[1]), *next=@(argv[2]), *approval=@(argv[3]);
    pid_t launcher=atoi(argv[4]), service=atoi(argv[5]);
    int ready=atoi(argv[6]);
    NSString *image=@(argv[7]);
    struct stat original, candidate, download;
    if (![image.lastPathComponent hasPrefix:@"SaiboStudio-"] || ![image.pathExtension isEqual:@"dmg"] ||
        ![image.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent.lastPathComponent isEqual:@"updates"] ||
        lstat(image.fileSystemRepresentation,&download)!=0 || !S_ISREG(download.st_mode) || download.st_uid!=geteuid() ||
        launcher<=1 || service<=1 || ready<3 || ![app.lastPathComponent isEqual:@"赛博打工崽.app"] ||
        ![next.lastPathComponent isEqual:app.lastPathComponent] ||
        ![next.stringByDeletingLastPathComponent.stringByDeletingLastPathComponent
            isEqual:app.stringByDeletingLastPathComponent] ||
        ![next.stringByDeletingLastPathComponent.lastPathComponent hasPrefix:@".saibo-backup-"] ||
        ![approval.lastPathComponent hasPrefix:@"apply-"] ||
        !identity(app,&original) || !identity(next,&candidate) || original.st_dev!=candidate.st_dev ||
        [NSFileManager.defaultManager fileExistsAtPath:approval] || write(ready,"1",1)!=1) return 1;
    close(ready);
    NSLog(@"正在等待工作台退出。更新成功后，旧版保留于 %@",next);
    for (int i=0; i<600 && (!gone(launcher) || !gone(service)); ++i) usleep(100000);
    NSString *text=[NSString stringWithContentsOfFile:approval encoding:NSUTF8StringEncoding error:nil];
    if (!gone(launcher) || !gone(service) || ![text isEqual:@"approved"]) return 1;
    unlink(approval.fileSystemRepresentation);
    if (!signedApp(next) || !signedApp(app) || otherInstance() ||
        !same(app,&original) || !same(next,&candidate) ||
        getxattr(next.fileSystemRepresentation,"com.apple.quarantine",NULL,0,0,XATTR_NOFOLLOW)<=0 ||
        renamex_np(app.fileSystemRepresentation,next.fileSystemRepresentation,RENAME_SWAP)!=0) return 1;
    LaunchResult state=openApp(app,approval);
    if (state==Opened) {
        if (same(next,&original)) recordBackup(next,image,&original);
        struct stat file;
        if (lstat(image.fileSystemRepresentation,&file)==0 && file.st_ino==download.st_ino &&
            file.st_dev==download.st_dev) unlink(image.fileSystemRepresentation);
        NSLog(@"新版已启动并连接工作台。");
        return 0;
    }
    if (state==Refused && !otherInstance() && same(app,&candidate) && same(next,&original) &&
        renamex_np(app.fileSystemRepresentation,next.fileSystemRepresentation,RENAME_SWAP)==0)
        return 2;
    // The app may still be opening. Leave both complete copies untouched.
    return 3;
}

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        int result=transact(argc,argv,openWithSystem);
        if (result && argc==8) {
            [NSApplication sharedApplication];
            NSAlert *alert=[NSAlert new];
            alert.messageText=@"赛博打工崽更新提示";
            alert.informativeText=result==3
                ? [NSString stringWithFormat:@"还未确认新版成功打开。请查看系统提示。旧版已保留在 %@",@(argv[2])]
                : (result==2 ? @"macOS 未能打开新版，已恢复原版。请按系统提示检查后再试。"
                             : @"未完成更新，原应用已保留。请检查是否另有工作台运行或应用目录不可写。");
            NSLog(@"%@",alert.informativeText);
            [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
            [NSApp activate];
            [alert runModal];
        }
        return result;
    }
}
