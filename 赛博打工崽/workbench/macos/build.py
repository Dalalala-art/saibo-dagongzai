from pathlib import Path
import plistlib
import subprocess
import tempfile
import sys

if sys.platform != "darwin":
    raise SystemExit("桌面应用与 Vision 取景器需要 macOS 13 或更高版本。")
if len(sys.argv) != 1:
    raise SystemExit("用法  ./start.sh --build")
try:
    from PIL import Image, ImageDraw
except ImportError:
    raise SystemExit("构建图标需要 Pillow，请检查 Python 环境。")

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

def icon_image(size):
    large = 1024
    image = Image.new("RGBA", (large, large))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((66,66,958,958),radius=202,fill="#142932")
    draw.rounded_rectangle((130,132,896,888),radius=162,fill="#1b3943")
    for dx, height, color in [(0,164,"#91ded7"),(100,324,"#bbf1e9"),(200,442,"#f2fff7"),(300,258,"#bbf1e9"),(400,123,"#91ded7")]:
        x=266+dx
        draw.rounded_rectangle((x,512-height/2,x+80,512+height/2),radius=40,fill=color)
    return image.resize((size,size), Image.Resampling.LANCZOS)

info = {"CFBundleExecutable":"CyberStudio", "CFBundleIdentifier":"local.cyberstudio.opensource",
        "CFBundleDisplayName":"赛博打工崽","CFBundleName":"赛博打工崽","CFBundlePackageType":"APPL",
        "CFBundleShortVersionString":"1.0.0","CFBundleVersion":"1","CFBundleInfoDictionaryVersion":"6.0",
        "CFBundleIconFile":"Studio.icns","CFBundleDevelopmentRegion":"zh_CN","LSMinimumSystemVersion":"13.0",
        "NSHighResolutionCapable":True, "NSPrincipalClass":"NSApplication",
        "NSAppTransportSecurity":{"NSAllowsLocalNetworking":True}}
with (contents/"Info.plist").open("wb") as out: plistlib.dump(info,out)
with tempfile.TemporaryDirectory() as temp:
    iconset = Path(temp)/"Studio.iconset"
    iconset.mkdir()
    for size in (16,32,128,256,512):
        for scale in (1,2):
            suffix="@2x" if scale==2 else ""
            icon_image(size*scale).save(iconset/f"icon_{size}x{size}{suffix}.png")
    # The ICNS modern family accepts PNG-compressed representations.
    import struct
    chunks=[]
    for code,size in [('icp4',16),('icp5',32),('icp6',64),('ic07',128),('ic08',256),('ic09',512),('ic10',1024)]:
        iconfile=iconset/(f"icon_{size}x{size}.png" if size in (16,32,128,256,512) else
                         ("icon_32x32@2x.png" if size==64 else "icon_512x512@2x.png"))
        data=iconfile.read_bytes()
        chunks.append(code.encode()+struct.pack('>I',len(data)+8)+data)
    body=b''.join(chunks)
    (resources/"Studio.icns").write_bytes(b'icns'+struct.pack('>I',len(body)+8)+body)
subprocess.run(["/usr/bin/clang","-fobjc-arc","-mmacosx-version-min=13.0",
                "-framework","Cocoa","-framework","WebKit","-framework","UniformTypeIdentifiers",
                str(here/"Studio.m"),"-o",str(binary)],check=True)
subprocess.run(["/usr/bin/codesign","--force","--sign","-",str(app)],check=True)
subprocess.run(["/usr/bin/codesign","--verify","--strict",str(app)],check=True)
print(app)
