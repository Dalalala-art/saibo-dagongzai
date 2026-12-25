from pathlib import Path
import plistlib
import subprocess
import shutil
import sys

if sys.platform != "darwin":
    raise SystemExit("桌面应用与 Vision 取景器需要 macOS 13 或更高版本。")
if len(sys.argv) != 1:
    raise SystemExit("用法  ./start.sh --build")

here = Path(__file__).resolve().parent
camera = here.parents[2] / "templates" / "medical-tablet" / "doctor_camera"
observe = camera / "observe"
if not observe.with_suffix(".m").is_file():
    raise SystemExit("缺少 templates/medical-tablet/doctor_camera/observe.m")
if observe.is_symlink():
    raise SystemExit("取景器路径不能为符号链接。")
subprocess.run(["/usr/bin/clang", "-O2", "-fobjc-arc", "-mmacosx-version-min=13.0",
                "-framework", "Foundation", "-framework", "Vision", "-framework", "CoreGraphics",
                str(observe.with_suffix(".m")), "-o", str(observe)], check=True)
print(observe)

app = here.parent / "赛博打工崽.app"
contents = app / "Contents"
binary = contents / "MacOS" / "CyberStudio"
resources = contents / "Resources"
if any(path.is_symlink() for path in (app, contents, binary.parent, binary, resources,
                                     contents/"Info.plist", resources/"Studio.icns")):
    raise SystemExit("应用构建路径不能为符号链接。")
binary.parent.mkdir(parents=True, exist_ok=True)
resources.mkdir(parents=True, exist_ok=True)

info = {"CFBundleExecutable":"CyberStudio", "CFBundleIdentifier":"local.cyberstudio.opensource",
        "CFBundleDisplayName":"赛博打工崽","CFBundleName":"赛博打工崽","CFBundlePackageType":"APPL",
        "CFBundleShortVersionString":"1.0.0","CFBundleVersion":"1","CFBundleInfoDictionaryVersion":"6.0",
        "CFBundleIconFile":"Studio.icns","CFBundleDevelopmentRegion":"zh_CN","LSMinimumSystemVersion":"13.0",
        "NSHighResolutionCapable":True, "NSPrincipalClass":"NSApplication",
        "NSAppTransportSecurity":{"NSAllowsLocalNetworking":True}}
with (contents/"Info.plist").open("wb") as out: plistlib.dump(info,out)
shutil.copyfile(here/"Studio.icns", resources/"Studio.icns")
subprocess.run(["/usr/bin/clang","-fobjc-arc","-mmacosx-version-min=13.0",
                "-framework","Cocoa","-framework","WebKit","-framework","UniformTypeIdentifiers",
                str(here/"Studio.m"),"-o",str(binary)],check=True)
subprocess.run(["/usr/bin/codesign","--force","--sign","-",str(app)],check=True)
subprocess.run(["/usr/bin/codesign","--verify","--strict",str(app)],check=True)
print(app)
