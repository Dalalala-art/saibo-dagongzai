"""Manual updates for the installed editions. No release URL is supplied by the client."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import sys
import subprocess
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
import urllib.request

REPO = "Dalalala-art/saibo-dagongzai"
API = "https://api.github.com/repos/" + REPO + "/releases"
BASE = "https://github.com/" + REPO + "/releases/download"
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}")
TRUSTED = {"api.github.com", "github.com", "release-assets.githubusercontent.com",
           "objects.githubusercontent.com", "github-releases.githubusercontent.com"}


class UpdateError(Exception):
    pass


class Cancelled(Exception):
    pass


def numbers(version):
    if not VERSION.fullmatch(version):
        raise UpdateError("无法识别版本号，请检查安装版本。")
    return tuple(map(int, version.split(".")))


def target():
    if sys.platform == "win32":
        return "Windows-x64-Setup.exe", "Windows · x64", os.environ["SAIBO_WIN_VERSION"]
    if sys.platform == "darwin":
        arch = platform.machine()
        if arch == "x86_64" and subprocess.run(
                ["/usr/sbin/sysctl", "-in", "hw.optional.arm64"], capture_output=True,
                timeout=5).stdout.strip() == b"1":
            arch = "arm64"
        if arch in ("arm64", "x86_64"):
            label = "Apple 芯片" if arch == "arm64" else "Intel"
            return f"macOS-{arch}.dmg", "macOS · "+label, os.environ["SAIBO_MAC_VERSION"]
    raise UpdateError("本机暂不支持自动更新。")


def validate_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in TRUSTED:
        raise UpdateError("更新来源异常，已停止下载。")


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url):
    validate_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": "SaiboStudio-Updater",
                                               "Cache-Control": "no-cache"})
    stream = urllib.request.build_opener(Redirect).open(req, timeout=25)
    if stream.status != 200:
        stream.close()
        raise UpdateError("下载响应不完整，请稍后重试。")
    return stream


@dataclass(frozen=True)
class Package:
    version: str
    name: str
    url: str
    size: int
    digest: str
    sidecar: str
    notes: str


def select(releases, suffix):
    candidates = []
    for release in releases:
        tag = release["tag_name"]
        if release["draft"] or release["prerelease"] or not tag.startswith("v") or not VERSION.fullmatch(tag[1:]):
            continue
        version = tag[1:]
        name = f"SaiboStudio-{version}-{suffix}"
        hits = [a for a in release["assets"] if a["name"] in (name, name+".sha256")]
        if hits:
            candidates.append((numbers(version), version, name, hits, release))
    if not candidates:
        raise UpdateError("暂未找到本平台的正式安装包，请稍后再试。")
    _, version, name, hits, release = max(candidates, key=lambda row: row[0])
    url = f"{BASE}/v{version}/{name}"
    hashes = []
    for tail in ("", ".sha256"):
        matches = [a for a in hits if a["name"] == name+tail]
        if len(matches) != 1:
            raise UpdateError("新版文件或校验文件不完整，请稍后重新检查。")
        item = matches[0]
        digest = item.get("digest") or ""
        if (item["state"] != "uploaded" or item["browser_download_url"] != url+tail
                or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest)):
            raise UpdateError("无法验证新版安装包的来源或校验值。")
        hashes.append(digest[7:])
        if not tail:
            size = item["size"]
            if type(size) != int or not 0 < size <= 2**31:
                raise UpdateError("安装包大小异常。")
    # Only short, plain-text release highlights belong in the UI.
    body = release.get("body") or ""
    notes = "\n".join(s.strip(" -#*") for s in body.splitlines()
                      if s.strip() and "http" not in s and not s.startswith(("|", ">")))[:600]
    return Package(version, name, url, size, *hashes, notes)


def latest(suffix):
    releases = []
    for page in range(1, 21):
        with fetch(f"{API}?per_page=100&page={page}") as stream:
            data = stream.read(8_000_001)
        if len(data) > 8_000_000:
            raise UpdateError("版本列表过大，已停止检查。")
        batch = json.loads(data)
        if not isinstance(batch, list):
            raise UpdateError("版本列表不可用。")
        releases.extend(batch)
        if len(batch) < 100:
            return select(releases, suffix)
    raise UpdateError("未能读取完整版本列表，已停止检查。")


def download(pkg, folder, progress, cancel):
    with fetch(pkg.url+".sha256") as response:
        body = response.read(513)
    line = f"{pkg.digest}  {pkg.name}".encode("ascii")
    if hashlib.sha256(body).hexdigest() != pkg.sidecar or body not in (line, line+b"\n", line+b"\r\n"):
        raise UpdateError("校验文件不匹配，已停止下载。")
    if shutil.disk_usage(folder).free < pkg.size * 4:
        raise UpdateError("工作台数据目录所在磁盘空间不足，请清理空间后重试。")
    path = folder/pkg.name
    end = time.monotonic()+3600
    with fetch(pkg.url) as stream, path.open("xb") as out:
        while True:
            if cancel.is_set():
                raise Cancelled()
            if time.monotonic() > end:
                raise UpdateError("下载超时，请重新检查更新。")
            block = stream.read(512*1024)
            if not block:
                break
            if out.tell()+len(block) > pkg.size:
                raise UpdateError("下载大小与发布记录不一致。")
            out.write(block)
            progress(out.tell())
    if path.stat().st_size != pkg.size:
        raise UpdateError("下载中断，请重新检查更新。")
    return path


def busy(store, portal):
    with store.lock:
        if store.active or store.doctor_runs or any(
                job.get("status") in ("processing","saving") or job.get("cleanupPending")
                or any(part.get("status") in ("running","reconnecting") for part in job.get("parts",{}).values())
                for job in store.rows.values()):
            return True
    return any(not value.startswith("失败") for value in portal.status()["progress"].values())


def handoff(path, pkg):
    if os.environ.get("SAIBO_LAUNCHER_PID") != str(os.getppid()):
        raise UpdateError("请从工作台应用启动后再更新。")
    if sys.platform == "darwin":
        import mac_update
        mac_update.prepare(path, pkg.version, pkg.digest)
    elif sys.platform == "win32":
        expected = Path(os.environ["LOCALAPPDATA"])/"SaiboStudio/updates"
        if path.parent.parent.resolve() != expected.resolve():
            raise UpdateError("当前数据目录不支持安装交接。")
        print("SAIBO_UPDATE", path.parent.name, pkg.version, pkg.digest, flush=True)
    else:
        raise UpdateError("无法识别当前平台。")


class Updater:
    def __init__(self, server):
        self.server = server
        self.suffix, label, current = target()
        self.current = numbers(current)
        self.lock = threading.RLock()
        self.writers = 0
        self.frozen = False
        self.exiting = False
        self.cancel = threading.Event()
        self.offer = None
        self.state = dict(current=current, platform=label, phase="idle", version="", size=0,
                          received=0, message="", notes="")

    def status(self):
        with self.lock:
            return self.state.copy()

    def change(self, **values):
        with self.lock:
            self.state.update(values)

    @contextmanager
    def writing(self):
        with self.lock:
            if self.frozen:
                raise ValueError("即将重启，请更新完成后再操作。")
            self.writers += 1
        try:
            yield
        finally:
            with self.lock:
                self.writers -= 1

    def idle(self):
        if self.writers or busy(self.server.store, self.server.portal):
            raise UpdateError("工作台仍在处理任务、上传、保存或配置，请完成后再更新。")

    def run(self, payload):
        action = payload.get("action")
        with self.lock:
            phase = self.state["phase"]
            if action == "cancel" and phase == "downloading":
                self.cancel.set()
                self.change(message="正在取消下载…")
            elif phase in ("checking","downloading","verifying","installing"):
                raise ValueError("已有更新操作正在进行。")
            elif payload == {"action":"check"}:
                self.offer = None
                self.change(phase="checking", version="", received=0, size=0,
                            notes="", message="正在检查 GitHub 正式版本…")
                threading.Thread(target=self.work, daemon=True).start()
            elif (phase == "available" and self.offer
                  and payload == {"action":"install", "version":self.offer.version}):
                try:
                    self.idle()
                except UpdateError as exc:
                    raise ValueError(str(exc)) from exc
                self.cancel.clear()
                self.change(phase="downloading", message="正在下载安装包…")
                threading.Thread(target=self.work, args=(self.offer,), daemon=True).start()
            else:
                raise ValueError("请先检查更新并确认版本。")
            return self.status()

    def work(self, pkg=None):
        folder = None
        problem = "更新失败，请检查网络和可用空间后重试。"
        try:
            if pkg is None:
                offer = latest(self.suffix)
                with self.lock:
                    if numbers(offer.version) > self.current:
                        self.offer = offer
                        self.change(phase="available", version=offer.version, size=offer.size,
                                    notes=offer.notes, message="有新版本可用")
                    else:
                        self.change(phase="current", message="当前已是最新版本。")
                return
            root = Path(os.environ["SAIBO_HOME"])/"updates"
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            if root.is_symlink() or getattr(root, "is_junction", lambda: False)():
                raise UpdateError("更新目录不能使用符号链接或目录联接。")
            stage = root/secrets.token_hex(16)
            stage.mkdir(mode=0o700)
            folder = stage
            path = download(pkg, folder, lambda n:self.change(received=n), self.cancel)
            with self.lock:
                if self.cancel.is_set():
                    raise Cancelled()
                self.change(phase="verifying", message="正在核验安装包…")
            with path.open("rb") as file:
                if hashlib.file_digest(file,"sha256").hexdigest() != pkg.digest:
                    raise UpdateError("安装包校验失败，未安装。")
            with self.lock:
                self.idle()
                self.frozen = True
                self.change(phase="installing", message="正在准备安装，工作台会自动重启…")
            handoff(path, pkg)
            self.exiting = True
            self.server.shutdown()
            return
        except Cancelled:
            problem = "下载已取消。"
        except (UpdateError, ValueError) as exc:
            if isinstance(exc, UpdateError) or self.frozen:
                problem = str(exc)
            else:
                problem = "版本信息无效，请稍后重试。"
        except HTTPError as exc:
            problem = f"GitHub 暂时无法提供更新（HTTP {exc.code}），请稍后重试。"
        except (OSError, http.client.HTTPException):
            problem = "连接中断或文件无法写入，请检查网络、权限和剩余空间。"
        except Exception:
            problem = "无法核对版本或启动更新程序，请重新检查。"
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
        with self.lock:
            self.frozen = False
            cancelled = self.cancel.is_set() and pkg is not None
            self.change(phase="cancelled" if cancelled else "error",
                        message="下载已取消。" if cancelled else problem)
