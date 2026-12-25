"""macOS first launch. Only an explicit action opens a URL or fetches a component."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

import mac_media

HOME = Path(os.environ["SAIBO_HOME"])
CODEX = os.environ["CYBERSTUDIO_CODEX"]
DEFAULT_MODEL = HOME / "models/large-v3"
ASR = "Systran/faster-whisper-large-v3"
FILES = ("config.json", "tokenizer.json", "preprocessor_config.json", "model.bin")
progress = {}
gate = threading.Lock()
logged = checked = False


def complete(folder):
    paths = [folder / name for name in FILES]
    try:
        return (not (folder / ".downloading").exists()
                and all(p.is_file() and p.stat().st_size for p in paths)
                and any(p.is_file() and p.stat().st_size
                        for p in (folder / "vocabulary.json", folder / "vocabulary.txt")))
    except OSError:
        return False


def find_model():
    configured = Path(os.getenv("MEDICAL_ASR_MODEL") or DEFAULT_MODEL).expanduser()
    if configured != DEFAULT_MODEL or complete(DEFAULT_MODEL):
        return configured
    base = Path(os.getenv("HF_HOME") or Path.home() / ".cache/huggingface").expanduser()
    hub = Path(os.getenv("HF_HUB_CACHE") or base / "hub").expanduser()
    snapshots = hub / ("models--" + ASR.replace("/", "--")) / "snapshots"
    return next((p for p in sorted(snapshots.glob("*")) if complete(p)), DEFAULT_MODEL)


MODEL = find_model()
os.environ["MEDICAL_ASR_MODEL"] = str(MODEL)


def ensure_asr():
    if complete(MODEL):
        return
    if MODEL != DEFAULT_MODEL:
        raise ValueError("请检查指定的 MEDICAL_ASR_MODEL 目录")
    from huggingface_hub import snapshot_download
    MODEL.mkdir(parents=True, exist_ok=True)
    # Keep the Hub's incomplete blobs and metadata across retries. Don't expose
    # a partly populated folder as a usable model even after a forced quit.
    marker = MODEL / ".downloading"
    marker.touch()
    with gate:
        progress["voice"] = "正在下载约 3.1 GB，中断后可重试"
    snapshot_download(repo_id=ASR, local_dir=MODEL, token=False, max_workers=2,
                      allow_patterns=[*FILES, "vocabulary.json", "vocabulary.txt"])
    marker.unlink()
    if not complete(MODEL):
        raise ValueError("模型文件不完整")


def ensure_video():
    if not mac_media.ready():
        mac_media.ensure()
    if not mac_media.ready():
        raise ValueError("视频组件未就绪")


def login_status():
    global logged, checked
    try:
        result = subprocess.run([CODEX, "login", "status"], cwd=HOME, timeout=30,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        with gate:
            checked = logged = False
        raise
    with gate:
        checked, logged = True, result.returncode == 0
        if progress.get("check", "").startswith("失败"):
            progress.pop("check")
        if logged and progress.get("login", "").startswith("失败"):
            progress.pop("login")
        return logged


@contextmanager
def auth_session(directory):
    from runner import Session
    session = Session(directory, lambda *args: None)
    with subprocess.Popen([CODEX, "app-server"], cwd=directory, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          encoding="utf-8", errors="replace") as proc:
        try:
            session.pipe = proc
            threading.Thread(target=session.read, args=(proc, session.events), daemon=True).start()
            if not session.call("initialize", {"clientInfo": {
                    "name": "saibo-studio", "title": "Studio", "version": "1.5.0"}}, timeout=35):
                raise RuntimeError("Codex 初始化失败")
            session.write({"method": "initialized", "params": {}})
            yield session
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()


def open_login_url(url):
    # Only accept Codex's browser flow with a local callback. Never send the
    # auth URL, login IDs, CLI output or underlying exceptions to the webview.
    target = urlsplit(url)
    redirects = parse_qs(target.query).get("redirect_uri", [])
    if (target.scheme != "https" or target.netloc not in ("auth.openai.com", "chatgpt.com")
            or len(redirects) != 1 or not url.startswith("https://")
            or any(ord(c) <= 32 or c == "\\" for c in url)):
        raise ValueError("无效的授权地址")
    callback = urlsplit(redirects[0])
    if (callback.scheme != "http" or callback.hostname not in ("localhost", "127.0.0.1", "::1")
            or not callback.port or callback.username is not None or callback.path != "/auth/callback"):
        raise ValueError("无效的登录回调")
    subprocess.run(["/usr/bin/open", url], timeout=15, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def login():
    if login_status():
        return
    with auth_session(HOME) as session:
        result = session.call("account/login/start", {"type": "chatgpt"}, timeout=35)
        if result.get("type") != "chatgpt" or not result.get("loginId"):
            raise RuntimeError("登录未启动")
        open_login_url(result["authUrl"])
        with gate:
            progress["login"] = "请在系统浏览器中完成授权"
        end = time.monotonic() + 600
        while time.monotonic() < end:
            packet = session.next(max(0, end - time.monotonic()))
            params = packet.get("params") or {}
            if (packet.get("method") == "account/login/completed"
                    and params.get("loginId") == result["loginId"]):
                if not params.get("success"):
                    raise RuntimeError("登录未完成")
                break
        else:
            raise TimeoutError("登录超时")
    if not login_status():
        raise RuntimeError("登录状态未更新")


def folder():
    subprocess.run(["/usr/bin/open", str(HOME)], timeout=15, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run(action):
    operations = {"login": login, "check": login_status, "voice": ensure_asr,
                  "video": ensure_video, "folder": folder}
    errors = {"login": "登录未完成，请刷新状态或重试",
              "check": "无法检查 Codex，请重试",
              "voice": ("指定的 MEDICAL_ASR_MODEL 不完整，请检查目录后重启"
                        if MODEL != DEFAULT_MODEL else "请检查 Hugging Face 连接与可用空间后重试"),
              "video": "请检查视频组件、网络和可用空间后重试",
              "folder": "无法打开数据目录，请重试"}
    if not isinstance(action, str) or action not in operations:
        raise ValueError("未知的配置操作")

    def work():
        try:
            operations[action]()
        except Exception:
            with gate:
                progress[action] = "失败 · " + errors[action]
        else:
            with gate:
                progress.pop(action, None)

    with gate:
        if action in progress and not progress[action].startswith("失败"):
            return
        progress[action] = "处理中…"
    threading.Thread(target=work, daemon=True).start()


def status():
    with gate:
        state = dict(platform="mac", login=logged, checked=checked, progress=dict(progress))
    return dict(state, video=mac_media.ready(), videoLabel=mac_media.LABEL,
                videoConfirm=mac_media.CONFIRM, voice=complete(MODEL), voiceCustom=MODEL != DEFAULT_MODEL,
                blender=bool(shutil.which("blender")))


def require(payload):
    if not logged:
        raise ValueError("请先在页面上方登录 Codex 或刷新登录状态")
    if not mac_media.ready():
        raise ValueError("请先准备视频组件")
    if payload.get("mode") != "script" and not complete(MODEL):
        raise ValueError("请先准备本地语音模型")
    if "medical-atlas" in payload.get("styles", []) and not shutil.which("blender"):
        raise ValueError("三维图谱需要 Blender。请安装 Blender 5.2 或更新版本后重启，或选择其他画风。")


def self_test():
    with tempfile.TemporaryDirectory() as tmp:
        with auth_session(Path(tmp)):
            print("Codex app-server initialize OK")
