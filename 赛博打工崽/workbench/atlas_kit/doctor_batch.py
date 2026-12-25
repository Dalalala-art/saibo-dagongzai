"""A doctor project's render slot and atomic frame counts. No Blender import.

Use the copy of this module inside the current video's atlas_kit.
Only caller-verified frames count. This module never loads or executes the slot.
"""
from contextlib import contextmanager
try:
    import fcntl
except ModuleNotFoundError:  # Windows, also run directly from a copied Blender kit
    if __package__:
        from . import win_io as fcntl
    else:
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            import win_io as fcntl
        finally:
            sys.path.pop(0)
import json
import os
from pathlib import Path
import stat
import tempfile
import time


class _Progress:
    def __init__(self, total, config, settings):
        self.total = total
        self.config = config
        self.settings = settings
        self.cache = config.parent.parent / "cache"
        if self.cache.is_symlink():
            raise ValueError("三维进度目录不能使用符号链接")
        self.cache.mkdir(exist_ok=True)
        self.stage = "waiting-atlas"
        self.started = time.monotonic()
        self.reused = self.rendered = 0
        self.waited = 0.0
        self.summary = dict(batches=0, rendered=0, reused=0, seconds=0., waiting=0.)
        # The per-project guard serialises batches, including those in separate
        # Blender processes. A receipt only carries counters for the same turn.
        last = self.cache / "atlas-progress.json"
        try:
            if not last.is_symlink() and last.is_file() and last.stat().st_size <= 4096:
                old = json.loads(last.read_bytes())
                if isinstance(old, dict) and old.get("run") == settings["run"]:
                    counts = old.get("completed")
                    if isinstance(counts, dict) and all(
                            type(counts.get(k)) in ((int,) if k in ("batches","rendered","reused") else (int,float))
                            and 0 <= counts[k] < 1e9 for k in self.summary):
                        self.summary.update({k:counts[k] for k in self.summary})
        except (ValueError, TypeError, OSError, RecursionError):
            pass

    def current(self):
        try:
            return (not self.config.is_symlink()
                    and json.loads(self.config.read_bytes()) == self.settings)
        except (OSError, ValueError):
            return False

    def update(self, status="running"):
        if not self.current():
            raise RuntimeError("医生任务会话已变更，停止旧批次")
        done = self.reused + self.rendered
        seconds = time.monotonic() - self.started
        eta = None
        if status == "done":
            eta = 0
        elif status == "running" and self.rendered:
            eta = round(seconds * (self.total - done) / self.rendered, 2)
        data = dict(run=self.settings["run"], stage=self.stage, done=done, total=self.total,
                    reused=self.reused, rendered=self.rendered, seconds=round(seconds, 3),
                    etaSeconds=eta, status=status, at=time.time())
        summary = dict(self.summary)
        if status == "done":
            summary["batches"] += 1
            summary["rendered"] += self.rendered
            summary["reused"] += self.reused
            summary["waiting"] = round(summary["waiting"] + self.waited, 3)
            summary["seconds"] = round(summary["seconds"] + seconds, 3)
        data["completed"] = summary
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.cache, prefix=".atlas-progress-",
                                             delete=False) as f:
                tmp = Path(f.name)
                f.write(payload)
            if not self.current():
                raise RuntimeError("医生任务会话已变更，停止旧批次")
            if os.name == "nt":
                fcntl.publish_status(tmp, self.cache / "atlas-progress.json")
            else:
                tmp.replace(self.cache / "atlas-progress.json")
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)

    def frame(self, *, reused=False):
        """Report one completed, verified frame from inside the context."""
        if self.stage != "atlas" or self.reused + self.rendered >= self.total:
            raise ValueError("三维批次进度超出范围")
        if reused:
            self.reused += 1
        else:
            self.rendered += 1
        self.update()


@contextmanager
def doctor_batch(total):
    """Hold one slot for a complete batch. Reuse belongs to the render pipeline."""
    if type(total) is not int or total <= 0:
        raise ValueError("三维批次需有明确的正整数帧数")
    config = Path(__file__).resolve().with_name("doctor.json")
    if config.is_symlink() or not config.is_file():
        raise RuntimeError("请从本期医生工作目录调用三维批次")
    settings = json.loads(config.read_bytes())
    if not isinstance(settings.get("run"), str) or not settings["run"].strip():
        raise ValueError("缺少三维渲染会话")
    # recovery.rendering probes this project's lock, including while we are
    # waiting on another project's shared slot. Keep the inode after close.
    local = config.with_name(".atlas.lock")
    def open_guard(p, flags):
        if os.name == "nt":
            return fcntl.open_read(p, create=True)
        return os.open(p, flags | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)

    with open(local, "rb", opener=open_guard) as guard:
        info = os.fstat(guard.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("本期三维渲染锁需要独立普通文件")
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("ATLAS_WAIT 等待本期其他批次完成", flush=True)
            fcntl.flock(guard, fcntl.LOCK_EX)
        with _scheduled(total, config, settings) as progress:
            yield progress


@contextmanager
def _scheduled(total, config, settings):
    progress = _Progress(total, config, settings)
    try:
        if not progress.current():
            raise RuntimeError("医生任务会话已变更，停止旧批次")
        slot = Path(settings["slot"])
        if not slot.is_absolute() or slot.name != "render_slot.py" or slot.is_symlink() or not slot.is_file():
            raise ValueError("三维渲染队列路径无效")
        # The workbench owns this file. Open it only for a kernel lock, never as code.
        def open_slot(p, flags):
            if os.name == "nt":
                return fcntl.open_read(p)
            return os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)

        with open(slot, "rb", opener=open_slot) as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ValueError("三维渲染队列需要普通文件")
            announced = False
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if not announced:
                        print("ATLAS_WAIT 等待其他渲染完成", flush=True)
                        announced = True
                    progress.update()
                    time.sleep(0.5)
            if announced:
                progress.waited = time.monotonic() - progress.started
            progress.stage = "atlas"
            progress.started = time.monotonic()
            progress.update()
            yield progress
            if progress.reused + progress.rendered != total:
                raise RuntimeError("三维批次未完成全部指定帧")
            progress.update("done")
    except BaseException:
        if progress.current():
            progress.update("failed")
        raise
