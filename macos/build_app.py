"""Build the native pieces of a staged macOS application, before signing."""
import argparse
from pathlib import Path
import platform
import plistlib
import subprocess
import sys

VERSION = "1.3.0"
MIN_MAC = "15.0"
HERE = Path(__file__).resolve().parent


def write_icon(target):
    from PIL import Image, ImageDraw

    # Same waveform and colours as the source edition.
    image = Image.new("RGBA", (1024, 1024))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((66, 66, 958, 958), radius=202, fill="#142932")
    draw.rounded_rectangle((130, 132, 896, 888), radius=162, fill="#1b3943")
    for i, (height, color) in enumerate(((164, "#91ded7"), (324, "#bbf1e9"),
                                         (442, "#f2fff7"), (258, "#bbf1e9"),
                                         (123, "#91ded7"))):
        x = 266 + i * 100
        draw.rounded_rectangle((x, 512-height/2, x+80, 512+height/2), radius=40, fill=color)
    image.save(target, format="ICNS")


def compile_tool(source, target, frameworks):
    args = (["/usr/bin/clang++", "-std=c++17", "-O3"] if source.suffix == ".mm"
            else ["/usr/bin/clang", "-O2"])
    args.extend(["-arch", platform.machine(), "-fobjc-arc", "-mmacosx-version-min=" + MIN_MAC])
    for framework in frameworks:
        args.extend(["-framework", framework])
    subprocess.run([*args, source, "-o", target], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path, help="已放入程序和运行库的 .app 路径")
    app = parser.parse_args().app.absolute()
    if sys.platform != "darwin" or platform.machine() not in ("arm64", "x86_64"):
        parser.error("请在 Mac 的原生构建环境中运行")
    if app.suffix != ".app":
        parser.error("目标路径须以 .app 结尾")
    contents = app / "Contents"
    resources = contents / "Resources"
    studio = resources / "studio"
    observe = studio / "templates/medical-tablet/doctor_camera/observe"
    render_source = studio / "赛博打工崽/workbench/atlas_kit/render.mm"
    renderer = studio / "runtime/metal/render"
    updater = studio / "runtime/updater/ApplyUpdate"
    executable = contents / "MacOS/SaiboStudio"
    icon = resources / "Studio.icns"
    plist = contents / "Info.plist"
    for target in (observe, renderer, updater, executable, icon, plist):
        if target.resolve() != app.parent.resolve() / app.name / target.relative_to(app):
            parser.error(f"构建路径内不能有符号链接 {target}")
    for required in (observe.with_suffix(".m"), render_source, studio / "macos/start.py",
                     studio / "runtime/python/bin/python3"):
        if not required.is_file():
            parser.error(f"缺少 {required}")
    executable.parent.mkdir(exist_ok=True)
    updater.parent.mkdir(exist_ok=True)
    compile_tool(HERE / "ApplyUpdate.m", updater, ("Cocoa",))
    renderer.parent.mkdir(exist_ok=True)
    compile_tool(render_source, renderer, ("Foundation", "Metal"))
    compile_tool(observe.with_suffix(".m"), observe, ("Foundation", "Vision", "CoreGraphics"))
    compile_tool(HERE / "Launcher.m", executable, ("Cocoa", "WebKit", "UniformTypeIdentifiers"))
    write_icon(icon)
    plist.write_bytes(plistlib.dumps({
        "CFBundleExecutable": executable.name, "CFBundleIdentifier": "studio.saibo.desktop",
        "CFBundleDisplayName": "赛博打工崽", "CFBundleName": "赛博打工崽",
        "CFBundlePackageType": "APPL", "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION, "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleIconFile": icon.name, "CFBundleDevelopmentRegion": "zh_CN",
        "LSMinimumSystemVersion": MIN_MAC, "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication", "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    }))
    print(f"已构建 {app.name} {VERSION} ({platform.machine()})，待整包签名。")


if __name__ == "__main__":
    main()
