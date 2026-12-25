"""Windows bootstrap. Only user-initiated actions fetch components or start login."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ["SAIBO_HOME"])
BIN = HOME/"tools/ffmpeg-9.1"
MODEL = Path(os.environ["MEDICAL_ASR_MODEL"])
CODEX = os.environ["CYBERSTUDIO_CODEX"]
URL = "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-full_build.zip"
SHA = "f9a83be8f97b8989a223a15e4af234accd0842bacf7c126af5a3aae759785e48"
ASR = "Systran/faster-whisper-large-v3"
progress = {}
gate = threading.Lock()
logged = False
checked = False


def installed():
    return all((BIN/(x+".exe")).is_file() for x in ("ffmpeg","ffprobe"))


def whisper():
    return all((MODEL/x).is_file() for x in ("model.bin","config.json","tokenizer.json"))


def verify_ffmpeg(path=BIN):
    for name, args, flags in (
        ("ffmpeg", ["-encoders"], ["libx264","libx265"]),
        ("ffmpeg", ["-filters"], ["zscale"]),
        ("ffprobe", ["-version"], ["ffprobe"])):
        out = subprocess.check_output([str(path/(name+".exe")), "-hide_banner", *args],
                                      timeout=20, encoding="utf-8", errors="replace")
        if not all(flag in out for flag in flags):
            raise ValueError("缺少视频编码组件，请核对 FFmpeg 版本。")


def ensure_ffmpeg():
    if installed():
        verify_ffmpeg()
        return
    BIN.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BIN.parent) as folder:
        target = Path(folder)/"ffmpeg.zip"
        digest = hashlib.sha256()
        with urllib.request.urlopen(URL, timeout=120) as src, target.open("xb") as dst:
            size = 0
            for chunk in iter(lambda: src.read(1024*1024), b""):
                size += len(chunk)
                if size > 300_000_000:
                    raise ValueError("下载大小与版本不符")
                progress["video"] = f"已下载 {size//1000000} MB / 264 MB"
                digest.update(chunk)
                dst.write(chunk)
        if digest.hexdigest() != SHA:
            raise ValueError("校验失败，已停止安装")
        stage = Path(folder)/"bin"
        stage.mkdir()
        with zipfile.ZipFile(target) as z:
            for exe in ("ffmpeg.exe","ffprobe.exe"):
                entry, = [p for p in z.namelist() if p.endswith("/bin/"+exe)]
                with z.open(entry) as f, (stage/exe).open("xb") as dst:
                    shutil.copyfileobj(f,dst)
        verify_ffmpeg(stage)
        if BIN.exists():
            raise ValueError("目标目录已存在，请保留已有文件并检查工具目录")
        stage.rename(BIN)


def ensure_asr():
    from huggingface_hub import snapshot_download
    if whisper():
        return
    if MODEL != HOME/"models/large-v3":
        raise ValueError("请检查指定的 MEDICAL_ASR_MODEL 目录")
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"]="1"
    os.environ["HF_HUB_DISABLE_XET"]="1"
    progress["voice"]="正在下载大约 3.1 GB，断开后可重试"
    snapshot_download(repo_id=ASR, local_dir=MODEL,
                      allow_patterns=["model.bin","config.json","tokenizer.json","preprocessor_config.json","vocabulary.*"],
                      token=False, max_workers=2)
    if not whisper():
        raise ValueError("模型文件不完整")


def login_status():
    global logged, checked
    status=subprocess.run([CODEX,"login","status"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
    logged = status.returncode==0
    checked = True


def login():
    subprocess.run([CODEX,"login"], creationflags=subprocess.CREATE_NEW_CONSOLE, timeout=600)
    login_status()
    if not logged:
        raise ValueError("登录未完成，请重新打开登录页。")


def console():
    subprocess.Popen([CODEX],cwd=HOME,creationflags=subprocess.CREATE_NEW_CONSOLE)


def run(action):
    operations={"login":login,"video":ensure_ffmpeg,"voice":ensure_asr,"check":login_status,
                "console":console, "folder":lambda:os.startfile(str(HOME))}
    if action not in operations:
        raise ValueError("未知的配置操作")
    def work():
        try:
            operations[action]()
            with gate:
                progress.pop(action,None)
        except Exception as e:
            note=str(e) if isinstance(e, ValueError) and type(e) is ValueError else "未完成，请核对网络与可用空间后重试"
            with gate:
                progress[action]="失败 · "+note[:125]
    with gate:
        if action in progress and not progress[action].startswith("失败"):
            return
        progress[action]="处理中…"
        threading.Thread(target=work,daemon=True).start()


def status():
    with gate:
        return dict(video=installed(),voice=whisper(),login=logged,checked=checked,
                    progress=dict(progress),blender=bool(shutil.which("blender")))


def require(payload):
    if not logged:
        raise ValueError("请先在页面上方登录 Codex 或刷新登录状态")
    if not installed():
        raise ValueError("请先准备视频组件")
    if payload.get("mode")!="script" and not whisper():
        raise ValueError("请先下载本地语音模型")
    if "medical-atlas" in payload.get("styles",[]) and not shutil.which("blender"):
        raise ValueError("三维图谱需要 Blender。请安装 Blender 5.2 或更新版本后重启，或选择其他画风。")


def self_test():
    from doctor_camera.observe_cv import cascades
    from runner import Session
    import queue
    cascades()
    subprocess.run([sys.executable,str(ROOT/"templates/medical-tablet/doctor_camera/observe_cv.py"),
                    "320","480","5"],input=bytes(320*480*4),check=True,timeout=30)
    with tempfile.TemporaryDirectory() as tmp:
        session=Session(Path(tmp), lambda *args:None)
        with subprocess.Popen([CODEX,"app-server"],cwd=tmp,stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,encoding="utf-8") as proc:
            try:
                session.pipe=proc
                threading.Thread(target=session.read,args=(proc,session.events),daemon=True).start()
                info=session.call("initialize",{"clientInfo":{"name":"saibo-studio","title":"Studio","version":os.environ["SAIBO_WIN_VERSION"]}},timeout=35)
                assert info
                session.write({"method":"initialized","params":{}})
                print("Codex app-server initialize OK")
            finally:
                proc.terminate()
