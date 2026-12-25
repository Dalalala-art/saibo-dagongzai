"""Original-camera and original-sound cuts. No compositing or project scripts."""
import json
import os
from pathlib import Path
import tempfile

import doctor_export as video


def _plain(path):
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError("粗剪工程和原片不能使用符号链接或目录联接")


def _snapshot(source, folder):
    plan = folder / "plan.json"
    dest = folder / "output.mp4"
    for path in (source, folder.parent, folder, plan, dest):
        _plain(path)
    if not source.is_file() or not plan.is_file():
        raise ValueError("请检查本次粗剪的原片和 plan.json")
    if dest.exists() and (not dest.is_file() or source.samefile(dest)):
        raise ValueError("粗剪不能覆盖原片或目录")
    stat = source.stat()
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns), plan.read_bytes()


def render(source: Path, folder: Path) -> dict:
    """Take only ordered keep ranges in source seconds from the untrusted plan."""
    source, folder = Path(source).absolute(), Path(folder).absolute()
    snapshot = _snapshot(source, folder)
    plan = json.loads(snapshot[1])
    if not isinstance(plan, dict) or not plan.get("keep"):
        raise ValueError("请填写仅粗剪的原片保留区间 keep")
    clock = video._timeline(source, {"ranges": plan["keep"]})
    clock.camera_only = True
    with tempfile.TemporaryDirectory(prefix="rough-", dir=folder) as temp:
        work = Path(temp).resolve()
        result = work / "result.mp4"
        if clock.whole:
            # Remux just the reviewed camera and sound streams, without transcoding.
            maps = [arg for stream in (clock.video, *clock.audio)
                    for arg in ("-map", f"0:{stream['index']}")]
            video._ff(work, "-copyts", "-i", source, *maps, "-map_chapters", "-1",
                      "-c", "copy", "-video_track_timescale", clock.tick.denominator,
                      "-movflags", "+faststart", "-strict", "unofficial", result)
        else:
            picture = video._choose(work, source, clock)
            video._mux(work, source, picture, clock, result, {})
        report = video._verify(source, clock, result)
        if snapshot != _snapshot(source, folder):
            raise ValueError("粗剪期间原片或保留区间发生了变化，请重新核对")
        os.replace(result, folder / "output.mp4")
    return dict(report, roughOnly=True, videoCopied=clock.whole, cuts=len(clock.cuts))
