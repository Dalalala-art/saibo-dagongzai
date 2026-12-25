"""Resume a confirmed failed model turn, never infer a failure from a quiet process."""
try:
    import fcntl
except ModuleNotFoundError:  # Windows
    from atlas_kit import win_io as fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

# These delays apply only after the CLI itself has exhausted stream recovery.
DELAYS = (5, 30, 120, 300, 600)
POLL = 5
WAIT_WAKE = "等待电脑正常唤醒"
WAIT_NET = "等待网络恢复"
WAIT_SOURCE = "等待原片可读，请保持素材盘连接"
WAIT_RENDER = "原工程仍在渲染"
WAIT_WRITER = "原会话还在使用中"
WAIT_STABLE = "连接已中断，正在确认网络和工程状态"
STOPPED = "已停止自动重连，可手动重试"
LIMIT = "连接仍不稳定，已暂停自动重连。请检查网络后重试此项。"


class Disconnected(RuntimeError):
    """Only emitted after the matching turn/completed failure."""
    def __init__(self, turn_id, message):
        super().__init__(message)
        self.turn_id = turn_id


class Busy(RuntimeError):
    """Resume became unsafe before starting a turn. No turn was sent."""


def broken_stream(turn):
    if turn.get("status") != "failed" or not turn.get("id"):
        return False
    err = turn.get("error") or {}
    msg = str(err.get("message", "")).lower() if isinstance(err, dict) else ""
    classification = str(err.get("codexErrorInfo") or "") if isinstance(err,dict) else ""
    if re.search(r'\b(?:400|401|402|403|404|407|413|422|429)\b|unauthori[sz]ed|authentication|'
                 r'forbidden|rate.?limit|usage.?limit|quota|billing|cancel[l]?ed|invalid api key|'
                 r'context.?window|permission denied|access denied|sign in|not logged in|'
                 r'额度|限流|登录|权限不足|已取消', msg+" "+classification, re.I):
        return False
    return (msg.strip().rstrip(".") == "workspace routing discovery failed" or
            "stream disconnected before completion" in msg or
            ("network error" in msg and "error decoding response body" in msg))


def confirm_thread(thread, thread_id, turn_id, directory):
    """Don't branch, replay a later edit, or retry a turn of unknown outcome."""
    if (thread.get("id") != thread_id or not thread.get("cwd")
            or Path(thread["cwd"]).resolve() != directory.resolve()):
        raise RuntimeError("原会话与本期工程不符，已停止自动重连。")
    turns = thread.get("turns") or []
    if not turns or turns[-1].get("id") != turn_id or not broken_stream(turns[-1]):
        raise RuntimeError("原会话已有新进度或上次结果无法确认，已停止自动重连以免重复制作。")


def wake_state(info):
    # IOPM System Capabilities must have both CPU and graphics (not a maintenance wake).
    match = re.search(r'"System Capabilities"\s*=\s*(\d+)', info)
    if not match or int(match[1]) & 3 != 3 or re.search(r'"AppleClamshellState"\s*=\s*Yes', info):
        return None
    generation = re.search(r'"SleepWakeUUID"\s*=\s*"([^"]+)"', info)
    return generation[1] if generation else "awake"


def routed(info):
    # Reachable, without ConnectionRequired or InterventionRequired. No HTTP probe.
    return any((int(bits, 16) & 0x16) == 2 for bits in
               re.findall(r'^\s*REACH\s*:\s*flags\s+0x([0-9a-fA-F]+)', info, re.M))


def probe():
    if sys.platform == "win32":
        # Check local network status without an HTTP request. The difference
        # between uptime and awake time changes across sleep/resume.
        import ctypes as ct
        try:
            flags = ct.c_ulong()
            if not ct.WinDLL("wininet").InternetGetConnectedState(ct.byref(flags), 0):
                return WAIT_NET, None
            kernel = ct.WinDLL("kernel32")
            kernel.GetTickCount64.restype = ct.c_ulonglong
            awake = ct.c_ulonglong()
            if not kernel.QueryUnbiasedInterruptTime(ct.byref(awake)):
                return WAIT_WAKE, None
            suspended_ms = kernel.GetTickCount64() - awake.value // 10000
            return "", "awake-" + str(round(suspended_ms / 1000))
        except (AttributeError, OSError):
            return WAIT_NET, None
    if sys.platform != "darwin":
        return WAIT_WAKE, None
    def query(*args):
        return subprocess.check_output(args, text=True, errors="replace", timeout=4,
                                       stderr=subprocess.DEVNULL, env={**os.environ, "LC_ALL":"C"})
    try:
        generation = wake_state(query("/usr/sbin/ioreg", "-r", "-n", "IOPMrootDomain", "-d", "1", "-w", "0"))
        if not generation:
            return WAIT_WAKE, None
        if routed(query("/usr/sbin/scutil", "--nwi")):
            return "", generation
    except (OSError, subprocess.SubprocessError):
        pass
    return WAIT_NET, None


def rendering(directory):
    """Check advisory locks without modifying the worker or any cache."""
    def walk_error(exc):
        raise exc
    for root, _, files in os.walk(directory,onerror=walk_error):
        for name in (".atlas.lock", "render.lock"):
            if name not in files:
                continue
            lock = Path(root) / name
            try:
                if lock.is_symlink() or not lock.is_file():
                    return True
                with lock.open("rb") as f:
                    fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except OSError:
                return True
    return False


def resources(directory, source, check_hash=False):
    """Read only. A detached volume and an active Blender batch both block a resume."""
    if not directory.is_dir() or directory.is_symlink() or directory.parent.is_symlink():
        raise ValueError("原工程目录不可用，已停止自动重连。")
    try:
        if rendering(directory):
            return WAIT_RENDER
    except OSError:
        return WAIT_RENDER
    if source:
        try:
            if not Path(source).is_file():
                return WAIT_SOURCE
            with Path(source).open("rb") as f:
                if not f.read(1):
                    return WAIT_SOURCE
                if check_hash:
                    meta = directory.parent / "video" / "project.json"
                    if not meta.is_file() or meta.is_symlink():
                        raise ValueError("无法核对原片记录，已停止自动重连，请先检查原工程。")
                    expected = json.loads(meta.read_bytes()).get("sourceSha256")
                    if not expected:
                        raise ValueError("原工程缺少原片校验记录，已停止自动重连。")
                    f.seek(0)
                    digest = hashlib.sha256()
                    for chunk in iter(lambda: f.read(1024*1024), b""):
                        digest.update(chunk)
                    if digest.hexdigest() != expected:
                        raise ValueError("同一路径下的原片已变化，已停止自动重连，请先核对素材。")
                    if not os.path.samestat(os.fstat(f.fileno()), Path(source).stat()):
                        return WAIT_SOURCE
        except OSError:
            return WAIT_SOURCE
    return ""


def valid(item):
    rec = item.get("reconnect") or {}
    return (item.get("status") == "reconnecting" and not item.get("cancelRequested") and
            isinstance(item.get("threadId"),str) and bool(item["threadId"]) and
            not item.get("question") and isinstance(rec,dict) and
            isinstance(rec.get("id"),str) and bool(rec["id"]) and
            rec.get("version") == 1 and isinstance(rec.get("turn"),str) and bool(rec["turn"]) and
            type(rec.get("attempt")) is int and 1 <= rec["attempt"] <= len(DELAYS)
            and type(rec.get("after")) in (float,int) and math.isfinite(rec["after"]))


def ticket(turn_id, attempt, delay=None):
    return dict(version=1, id=uuid.uuid4().hex, turn=turn_id, attempt=attempt,
                after=time.time()+(DELAYS[attempt-1] if delay is None else delay))


def wait_until_ready(rec, directory, source, update):
    """Only a queued part gets a watcher. update also tests ownership under the store lock."""
    previous = None
    while update(None):
        now = time.time()
        if rec["after"] > now:
            time.sleep(min(POLL, rec["after"]-now))
            continue
        message, generation = probe()
        stable = previous and previous[0] == generation and 0 < now-previous[1] <= POLL*3
        if not message:
            message = resources(directory, source, bool(stable))
        if not message and stable:
            # Hashing a long external video may span another sleep.
            message, current = probe()
            if not message and current == generation:
                message = resources(directory, source)
                if not message:
                    return generation
        previous = None if message else (generation, now)
        if not update(message or WAIT_STABLE):
            break
        time.sleep(POLL)
    return False


def before_start(rec, directory):
    """CLI startup may itself straddle another sleep. Recheck while owning the writer."""
    message, current = probe()
    if message or not current or current != rec["generation"]:
        raise Busy(message or WAIT_STABLE)
    message = resources(directory, rec.get("source"))
    if message:
        raise Busy(message)


def continuation(part):
    return ("\n\n【响应断开后接回原任务】继续此会话上轮尚未完成的"+part+"分项。"
            "原任务要求、版本和用户最新修改意见继续有效。先检查当前目录、已有文件、进程和上次工具结果。"
            "沿用已验证的工程、素材、时间线和输出，只补未完成部分。不要重新建项目或重做其他分项。"
            "若渲染仍在运行，等它完成并核验；已有可校验帧须沿用原工程与参数续渲，跳过有效帧。"
            "若本项已做完，检查可用性后按原约定返回结果。外部生成、计费或写入结果不明时先查原任务，"
            "不要重复提交；不能确认则以“待确认：”说明。保留原有审阅和保存步骤。")


def queue_interruption(item, error, session, rec):
    """One ticket for a known terminal failure. A busy writer never spends a turn."""
    pending = None
    message = WAIT_STABLE
    if item.get("threadId") and not item.get("question"):
        if isinstance(error, Busy) and rec:
            message = str(error)
            pending = ticket(rec["turn"],rec["attempt"],30 if message==WAIT_WRITER else POLL)
        elif isinstance(error, Disconnected) and error.turn_id and session.thread_id == item["threadId"]:
            attempt = (rec["attempt"] if rec else 0)+1
            if attempt <= len(DELAYS):
                pending = ticket(error.turn_id,attempt)
            else:
                error = LIMIT
    if pending:
        item.update(status="reconnecting",message=message,reconnect=pending)
    else:
        item.update(status="failed",message=str(error)[:1800])
