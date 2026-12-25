"""Stage a verified Mac release. Swap only after a normal update exit."""
import hashlib
import os
from pathlib import Path
import platform
import plistlib
import re
import select
import shutil
import subprocess
import tempfile
import time

APP = "赛博打工崽.app"
BUNDLE = "studio.saibo.desktop"
SYSTEM = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home())}


def _run(*args, timeout=300):
    return subprocess.run(args, env=SYSTEM, timeout=timeout, check=True, capture_output=True,
                          stdin=subprocess.DEVNULL).stdout


def _mark_download(path):
    # Keep the Internet download flag even when the downloader was not a browser.
    if b"com.apple.quarantine" not in _run("/usr/bin/xattr", path).splitlines():
        _run("/usr/bin/xattr", "-w", "com.apple.quarantine",
             f"0083;{int(time.time()):x};SaiboStudio;", path)
    _run("/usr/bin/xattr", "-p", "com.apple.quarantine", path)


def _verify(app, version, arch):
    plist = app / "Contents/Info.plist"
    binary = app / "Contents/MacOS/SaiboStudio"
    if any(p.resolve() != p for p in (app, plist, binary)) or not os.access(binary, os.X_OK):
        raise ValueError("应用路径或启动文件无效，原版本已保留")
    info = plistlib.loads(plist.read_bytes())
    if (info.get("CFBundleIdentifier"), info.get("CFBundleShortVersionString"),
            info.get("CFBundleExecutable")) != (BUNDLE, version, "SaiboStudio"):
        raise ValueError("应用标识或版本不符，已停止更新")
    minimum = tuple(map(int, info["LSMinimumSystemVersion"].split(".")))
    if (tuple(map(int, platform.mac_ver()[0].split("."))) + (0, 0)) < minimum:
        raise ValueError("当前 macOS 版本低于新版要求，已保留当前工作台")
    if arch.encode() not in _run("/usr/bin/file", "-b", binary):
        raise ValueError("安装包与本机芯片不匹配，已保留当前工作台")
    _run("/usr/bin/codesign", "--verify", "--strict", app)


def _version(value):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value):
        raise ValueError("无法识别更新版本号")
    return tuple(map(int, value.split(".")))


def _copy_image(path, stage, version, arch):
    mount = Path(tempfile.mkdtemp(prefix=".mount-", dir=path.parent))
    _run("/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen",
         "-quiet", "-mountpoint", mount, path)
    try:
        _verify(mount / APP, version, arch)
        _run("/usr/bin/ditto", mount / APP, stage / APP, timeout=900)
    finally:
        _run("/usr/bin/hdiutil", "detach", "-quiet", mount)
        if mount.exists():
            mount.rmdir()
    _mark_download(stage / APP)
    _verify(stage / APP, version, arch)


def _handoff(app, stage, approval, launcher, path):
    # This native executable has no dependency on the old bundle's Python runtime.
    helper = stage / "ApplyUpdate"
    _run("/usr/bin/ditto", app / "Contents/Resources/studio/runtime/updater/ApplyUpdate", helper)
    _run("/usr/bin/codesign", "--verify", "--strict", helper)
    read, write = os.pipe()
    try:
        with (path.parent / "mac-update.log").open("ab") as report:
            subprocess.Popen(
                [helper, app, stage / APP, approval, str(launcher), str(os.getpid()), str(write), path],
                stdin=subprocess.DEVNULL, stdout=report, stderr=report, start_new_session=True,
                env=SYSTEM, cwd=stage, pass_fds=(write,))
        os.close(write)
        write = -1
        if not select.select([read], [], [], 10)[0] or os.read(read, 1) != b"1":
            raise ValueError("更新助手启动失败，当前应用未更改，请查看更新日志")
    finally:
        os.close(read)
        if write != -1:
            os.close(write)


def _prepare(path, version, digest):
    app = Path(__file__).resolve().parents[4]
    allowed = (Path("/Applications") / APP, Path.home() / "Applications" / APP)
    if app not in allowed or os.geteuid() == 0 or not os.access(app.parent, os.W_OK):
        raise ValueError("请从可写的“应用程序”目录启动已安装的赛博打工崽，再进行更新")
    current = os.environ["SAIBO_MAC_VERSION"]
    if _version(version) <= _version(current):
        raise ValueError("只能安装比当前版本更新的正式版")
    launcher = int(os.environ["SAIBO_LAUNCHER_PID"])
    approval = Path(os.environ["SAIBO_UPDATE_APPROVAL"])
    support = Path.home() / "Library/Application Support/SaiboStudio"
    if (launcher <= 1 or os.getppid() != launcher or approval.parent != support
            or not re.fullmatch(r"apply-[0-9A-Fa-f-]{36}", approval.name)
            or approval.exists() or approval.is_symlink()):
        raise ValueError("请在当前 Mac 原生工作台窗口内更新")
    arch = platform.machine()
    if arch == "x86_64" and _run("/usr/sbin/sysctl", "-in", "hw.optional.arm64").strip() == b"1":
        arch = "arm64"
    updates = Path(os.environ["SAIBO_HOME"]) / "updates"
    if (arch not in ("arm64", "x86_64") or not path.is_absolute() or path.resolve() != path
            or path.parent.parent != updates or not re.fullmatch(r"[0-9a-f]{32}", path.parent.name)
            or path.name != f"SaiboStudio-{version}-macOS-{arch}.dmg" or not path.is_file()
            or not re.fullmatch(r"[0-9a-fA-F]{64}", digest)):
        raise ValueError("安装包的路径、架构或校验信息不正确")
    with path.open("rb") as package:
        if hashlib.file_digest(package, "sha256").hexdigest() != digest.lower():
            raise ValueError("安装包校验未通过，请重新下载")
    _mark_download(path)
    _verify(app, current, platform.machine())
    stage = Path(tempfile.mkdtemp(prefix=f".saibo-backup-{current}-", dir=app.parent))
    try:
        _copy_image(path, stage, version, arch)
        _handoff(app, stage, approval, launcher, path)
    except Exception:
        # The helper needs both process exits and a fresh launcher approval to swap.
        shutil.rmtree(stage, ignore_errors=True)
        raise


def prepare(path: Path, version: str, digest: str):
    """Success means the caller should shut down and exit 77, not that the app has restarted."""
    try:
        _prepare(path, version, digest)
    except subprocess.SubprocessError as exc:
        raise ValueError("Mac 无法挂载、复制或验证安装包。请检查磁盘空间、签名和系统权限，原应用已保留") from exc
    except OSError as exc:
        raise ValueError("更新暂存失败，请检查磁盘空间和应用目录权限。原应用已保留") from exc
    except (KeyError, plistlib.InvalidFileException) as exc:
        raise ValueError("启动位置或版本信息不完整，请从应用程序目录启动工作台后重试") from exc
