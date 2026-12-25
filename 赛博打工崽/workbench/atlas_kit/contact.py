"""Prepare every frame of a standalone clip for inspection. No source edits."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import tempfile


def prepare(folder):
    plan = json.loads(Path("plan.json").read_text(encoding="utf-8"))
    width, height, fps = (plan[key] for key in ("width", "height", "fps"))
    count = plan["seconds"] * fps
    clip = Path("output.mp4")
    if (plan.get("mode") != "script" or fps != 24 or
            not all(type(n) is int and n > 0 for n in (width, height, count))):
        raise ValueError("仅用于独立素材，请核对 plan.json 的帧率、画幅和时长")
    if clip.is_symlink() or not clip.is_file():
        raise ValueError("请先在本期工程生成 output.mp4")
    if folder.exists() or folder.is_symlink() or not folder.resolve().is_relative_to(Path.cwd()):
        raise ValueError("请在本期目录内选择新的审片目录")
    timeout = max(120, 3 * plan["seconds"])
    metadata = subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-of", "json",
        "-show_entries", "stream=codec_type,codec_name,width,height,pix_fmt,sample_aspect_ratio,"
        "avg_frame_rate,time_base,duration:stream_side_data=rotation:format=duration", str(clip)
    ], timeout=timeout)
    data = json.loads(metadata)
    if len(data["streams"]) != 1:
        raise ValueError("需单视频轨，无音轨和字幕轨")
    s = data["streams"][0]
    if (s["codec_type"] != "video" or s["codec_name"] != "h264" or s["pix_fmt"] != "yuv420p"
            or (s["width"], s["height"]) != (width, height) or s.get("sample_aspect_ratio") not in (None, "1:1")
            or any(float(d.get("rotation", 0)) for d in s.get("side_data_list", []))
            or Fraction(s["avg_frame_rate"]) != fps
            or any(abs(float(d["duration"]) - plan["seconds"]) > .001 for d in (s, data["format"]))):
        raise ValueError("编码、画幅、帧率或时长与独立素材要求不一致")
    # Keep the original stream time base for hashing so irregular PTS are visible.
    w, h = width // 3, height // 3
    grid = "4x3" if w <= h else "3x4"
    with tempfile.TemporaryDirectory(dir=Path.cwd(), prefix=".inspect-") as tmp:
        stage = Path(tmp)
        subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n", "-protocol_whitelist", "file",
            "-copyts", "-i", str(clip), "-filter_threads", "2",
            "-map", "0:v:0", "-fps_mode", "passthrough", "-enc_time_base", s["time_base"],
            "-f", "framehash", str(stage/"frames.sha256"),
            "-map", "0:v:0", "-vf", f"scale={w}:{h}:flags=lanczos,tile={grid}",
            "-fps_mode", "passthrough", "-q:v", "2", "-start_number", "0", str(stage/"sheet-%04d.jpg")
        ], check=True, timeout=timeout)
        rows = (stage/"frames.sha256").read_text().splitlines()
        clock = Fraction(next(row.split(":", 1)[1].strip() for row in rows if row.startswith("#tb ")))
        frames = [row.split(",") for row in rows if row and not row.startswith("#")]
        sheets = sorted(stage.glob("sheet-*.jpg"))
        if (len(frames) != count or len(sheets) != (count + 11) // 12
                or any(int(row[2]) * clock != Fraction(i, fps) for i, row in enumerate(frames))):
            raise ValueError("帧数、时间戳或拼图不完整，请检查成片")
        hashes = [row[-1].strip() for row in frames]
        report = dict(stream=s, frames=count, unique=len(set(hashes)), grid=grid, sheets=len(sheets),
                      adjacentRepeats=[i for i in range(1, count) if hashes[i] == hashes[i-1]])
        (stage/"summary.json").write_text(json.dumps(report, indent=2) + "\n")
        folder.parent.mkdir(parents=True, exist_ok=True)
        stage.rename(folder)
        print(folder/"summary.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="本期工程内的新目录")
    try:
        prepare(parser.parse_args().out)
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, StopIteration, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
