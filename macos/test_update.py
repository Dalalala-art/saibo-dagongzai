"""GitHub runner only. Exercise the signed DMG handoff without opening a quarantined app."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

HERE = Path(__file__).resolve().parent
APP = "赛博打工崽.app"
OLD = "1.3.0"
NEW = "1.4.0"

# Compile the actual transaction with a substitute for the OS launch result.
# The packaged helper has no test flags and always asks Launch Services to open.
STUB = r'''
#define main packaged_main
#include "ApplyUpdate.m"
#undef main
static LaunchResult simulate(NSString *app, NSString *approval) {
    NSString *path=[app stringByAppendingPathComponent:@"Contents/Info.plist"];
    NSDictionary *info=[NSDictionary dictionaryWithContentsOfURL:[NSURL fileURLWithPath:path] error:nil];
    if (![info[@"CFBundleShortVersionString"] isEqual:@"1.4.0"]) return Unconfirmed;
    return [NSFileManager.defaultManager fileExistsAtPath:
        [app.stringByDeletingLastPathComponent stringByAppendingPathComponent:@"simulate-refusal"]]
        ? Refused : Opened;
}
int main(int argc,const char *argv[]) {
    @autoreleasepool {
        int result=transact(argc,argv,simulate);
        printf("TEST_RESULT=%d\n",result);
        return result;
    }
}
'''
SERVICE = r'''
import os, sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import mac_update
dmg=Path(sys.argv[2])
try:
    mac_update.prepare(dmg,sys.argv[3],"0"*64)
except ValueError as exc:
    assert "安装包校验未通过" in str(exc), str(exc)
else:
    raise AssertionError("bad digest accepted")
mac_update.prepare(dmg,sys.argv[3],sys.argv[4])
raise SystemExit(77)
'''
LAUNCHER = r'''
import os, subprocess, sys
from pathlib import Path
os.environ["SAIBO_LAUNCHER_PID"]=str(os.getpid())
child=subprocess.run([sys.executable,"-I","-B","-c",*sys.argv[1:]])
assert child.returncode==77, child.returncode
Path(os.environ["SAIBO_UPDATE_APPROVAL"]).write_text("approved")
'''


def run(*args):
    subprocess.run(args, check=True, timeout=300)


def fixture(home, refusal):
    app = home / "Applications" / APP
    contents = app / "Contents"
    source = HERE.parents[2]
    studio = contents / "Resources/studio"
    helper = studio / "runtime/updater/ApplyUpdate"
    for directory in (contents / "MacOS", studio / "macos", helper.parent):
        directory.mkdir(parents=True)
    if refusal:
        (app.parent / "simulate-refusal").touch()
    plist = plistlib.loads((source / "Info.plist").read_bytes())
    plist["CFBundleShortVersionString"] = plist["CFBundleVersion"] = OLD
    (contents / "Info.plist").write_bytes(plistlib.dumps(plist))
    shutil.copy(source / "MacOS/SaiboStudio", contents / "MacOS")
    shutil.copy(HERE / "mac_update.py", studio / "macos")
    (home / "test.m").write_text(STUB)
    run("/usr/bin/clang", "-O2", "-fobjc-arc", "-framework", "Cocoa", "-I", HERE,
        home / "test.m", "-o", helper)
    for binary in (helper, app):
        run("/usr/bin/codesign", "--force", "--sign", "-", binary)
    return app


def check(home, dmg, digest, refusal):
    app = fixture(home, refusal)
    data = home / "Library/Application Support/SaiboStudio"
    files = ("jobs/jobs/project/state.json", "exports/sample.txt", "media/doctor_sfx/example.txt",
             "config.json", "models/test.dat")
    for name in files:
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        (data / name).write_bytes(b'{"preserve":true}')
    download = data / "updates" / uuid.uuid4().hex / dmg.name
    download.parent.mkdir(parents=True)
    shutil.copyfile(dmg, download)
    env = dict(os.environ, HOME=str(home), SAIBO_HOME=str(data), SAIBO_MAC_VERSION=OLD,
               SAIBO_UPDATE_APPROVAL=str(data / ("apply-" + str(uuid.uuid4()))))
    subprocess.run([sys.executable, "-I", "-B", "-c", LAUNCHER, SERVICE,
                    app / "Contents/Resources/studio/macos", download, NEW, digest],
                   env=env, check=True, timeout=600)
    log = download.parent / "mac-update.log"
    for _ in range(600):
        if "TEST_RESULT=" in log.read_text():
            break
        time.sleep(.2)
    report = log.read_text()
    print(report)
    assert ("TEST_RESULT=2" if refusal else "TEST_RESULT=0") in report
    run("/usr/bin/codesign", "--verify", "--strict", app)
    assert plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"] == (OLD if refusal else NEW)
    if not refusal:
        assert not download.exists()
        run("/usr/bin/xattr", "-p", "com.apple.quarantine", app)
        entry = plistlib.loads((data / "updates/mac-backup.plist").read_bytes())
        backup = app.parent / entry["directory"] / APP
        assert backup.stat().st_ino == entry["inode"]
        assert plistlib.loads((backup / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"] == OLD
    assert all((data / name).read_bytes() == b'{"preserve":true}' for name in files)


if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Use an isolated GitHub Actions runner.")
    root = Path(os.environ["RUNNER_TEMP"]).resolve()
    image = Path(os.environ["STUDIO_DMG"]).resolve()
    assert image.is_relative_to(root) and HERE.is_relative_to(root)
    digest = image.with_suffix(".dmg.sha256").read_text().split()[0]
    for denied in (True, False):
        with tempfile.TemporaryDirectory(dir=root, prefix="Mac 更新 ") as tmp:
            check(Path(tmp), image, digest, denied)
    print("Verified real DMG swap, backup, simulated OS refusal/rollback, and preserved user data.")
