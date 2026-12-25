"""Locate a working local FFmpeg pair or install one verified native pair after consent."""
from functools import lru_cache
from pathlib import Path
import hashlib
import os
import platform
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

SIZE, SHA = {
    "arm64": (46620690,"d0384565fc656057fb547704dcf091d3013fb18a27981fd0d1c98b053208d6a2"),
    "x86_64": (53708369,"9a59aab845661a2f3293ddff462590fe8555b8eb08ceb312e526d0faf5c1880e")
}[platform.machine()]
ARCH = platform.machine()
BASE = Path(os.environ["SAIBO_HOME"])/"tools"
BIN = BASE/("ffmpeg-9.0.1-"+ARCH)
URL = f"https://github.com/video-commander/ffmpeg-builder/releases/download/v9.0.1-4/ffmpeg-9.0.1-macos-{ARCH}.zip"
LABEL = f"GitHub · {round(SIZE/1000000)} MB"
CONFIRM = (f"从 GitHub 上的 video-commander/ffmpeg-builder 下载适用于此 Mac 的 FFmpeg 9.0.1（约 {round(SIZE/1000000)} MB）。"
           "校验后保存在工作台的用户数据目录。继续吗？")


@lru_cache(maxsize=8)
def check(directory, fingerprint):
    for prog, flag, features in (("ffmpeg","-encoders",("libx264","libx265")),
                                 ("ffmpeg","-filters",("zscale",)), ("ffprobe","-version",("ffprobe",))):
        text=subprocess.check_output([str(directory/prog),"-hide_banner",flag],
                                     stdin=subprocess.DEVNULL,stderr=subprocess.STDOUT,timeout=12,
                                     encoding="utf-8",errors="replace")
        if not all(f in text for f in features):
            raise ValueError("缺少视频编码器或色彩滤镜")
    return True


def valid(directory):
    try:
        files=[(directory/tool).stat() for tool in ("ffmpeg","ffprobe")]
        return check(directory,tuple((s.st_dev,s.st_ino,s.st_mtime_ns,s.st_size) for s in files))
    except (OSError,ValueError,subprocess.SubprocessError):
        return False


def ready():
    choices = [BIN]
    if os.getenv("SAIBO_TEST_LOCAL_MEDIA") != "1":
        choices.extend([Path.home()/".local/bin",Path("/opt/homebrew/bin"),Path("/usr/local/bin")])
    for candidate in choices:
        if valid(candidate):
            if any(shutil.which(p) != str(candidate/p) for p in ("ffmpeg","ffprobe")):
                roots=[v for v in os.environ["PATH"].split(os.pathsep) if v!=str(candidate)]
                # Only give the verified video pair precedence over other video tools.
                roots.insert(3,str(candidate))
                os.environ["PATH"]=os.pathsep.join(roots)
            return True
    return False


def ensure():
    if ready():
        return
    BASE.mkdir(parents=True,exist_ok=True)
    if BIN.exists() or BIN.is_symlink():
        raise ValueError("本机视频工具目录内容不完整，请先检查并移走损坏的版本。")
    with tempfile.TemporaryDirectory(dir=BASE) as folder:
        archive=Path(folder)/"source.zip"
        with urllib.request.urlopen(URL, timeout=90) as src, archive.open("xb") as dst:
            if not src.geturl().startswith("https://"):
                raise ValueError("下载地址异常")
            for chunk in iter(lambda:src.read(1024*1024),b""):
                dst.write(chunk)
                if dst.tell()>SIZE:
                    raise ValueError("文件大小与发行版不符")
        with archive.open("rb") as f:
            if archive.stat().st_size!=SIZE or hashlib.file_digest(f,"sha256").hexdigest()!=SHA:
                raise ValueError("下载不完整或摘要不符，请重试")
        stage=Path(folder)/"bin"
        stage.mkdir()
        with zipfile.ZipFile(archive) as z:
            for prog in ("ffmpeg","ffprobe"):
                entry,=[i for i in z.infolist() if Path(i.filename).name==prog and not i.is_dir()]
                if not 0<entry.file_size<350_000_000:
                    raise ValueError("视频程序大小异常")
                with z.open(entry) as src, (stage/prog).open("xb") as dest:
                    shutil.copyfileobj(src,dest)
                (stage/prog).chmod(0o755)
                # These pinned upstream archives contain thin Mach-O binaries.
                # /usr/bin/lipo can prompt users to install Xcode tools.
                with (stage/prog).open("rb") as binary:
                    cpu = 0x0100000c if ARCH=="arm64" else 0x01000007
                    if binary.read(8) != bytes.fromhex("cffaedfe")+cpu.to_bytes(4,"little"):
                        raise ValueError("视频组件与此 Mac 架构不符")
        if not valid(stage):
            raise ValueError("视频组件缺少必需的编码能力")
        stage.rename(BIN)
    if not ready():
        raise ValueError("请检查视频组件是否能在本机启动")
