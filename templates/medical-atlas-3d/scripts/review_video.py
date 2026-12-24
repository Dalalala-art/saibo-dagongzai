#!/usr/bin/env python3
"""本地复核短片，完整解码并按实际显示时间抽取相邻帧。依赖 Python 3、ffmpeg、ffprobe。"""
import argparse
import bisect
import json
import math
import subprocess
import sys
from fractions import Fraction
from pathlib import Path


def run(cmd, out):
    r = subprocess.run(cmd, cwd=out, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=600)
    if r.returncode or r.stderr.strip():
        raise ValueError(r.stderr.decode("utf8", "replace")[-1200:] or f"{cmd[0]} 执行失败")
    return r.stdout


def seconds(value):
    t = float(value)
    if not math.isfinite(t) or t < 0:
        raise ValueError("秒数需为有限的非负数")
    return t


def ratio(text):
    w, h = map(int, text.split(":"))
    if min(w, h) < 1:
        raise ValueError("画幅示例为 9:16，宽高必须是正整数")
    return Fraction(w, h)


def review(a, report):
    src = str(a.video.resolve(strict=True))
    if not Path(src).is_file():
        raise ValueError("需要本地视频文件")
    expect = ratio(a.aspect) if a.aspect is not None else None
    duration = seconds(a.duration) if a.duration is not None else None
    if duration == 0:
        raise ValueError("预期时长需大于零")
    targets = None if a.at is None else list(map(seconds, a.at.split(",")))
    probe = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-of", "json"]
    info = json.loads(run(probe + ["-show_streams", "-show_format", src], a.out))
    streams = info.get("streams", [])
    v = next((s for s in streams if s["codec_type"] == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    if v is None:
        raise ValueError("缺少视频轨")
    aspect = Fraction(v["width"], v["height"])
    sar = v.get("sample_aspect_ratio")
    if sar not in (None, "N/A", "0:1"):
        aspect *= ratio(sar)
    angle = int(next((s["rotation"] for s in v.get("side_data_list", []) if "rotation" in s),
                     v.get("tags", {}).get("rotate", 0)))
    if angle % 90:
        raise ValueError("画面旋转角度并非整直角，需人工确认显示比例")
    if angle % 180:
        aspect = 1 / aspect
    audio = [{k: s.get(k) for k in ("index", "codec_name", "channels", "sample_rate", "duration")}
             for s in streams if s["codec_type"] == "audio"]
    report.update(width=v["width"], height=v["height"], rotation=angle, pixel_aspect=sar,
                  display_aspect=f"{aspect.numerator}:{aspect.denominator}", codec=v.get("codec_name"),
                  pixel_format=v.get("pix_fmt"), avg_frame_rate=v.get("avg_frame_rate"),
                  audio_tracks=audio, audio_track_count=len(audio),
                  expected_duration=duration, expected_aspect=a.aspect)
    # 用展示顺序中的真实 PTS 匹配帧号，兼容可变帧率及非零起点。
    frames = json.loads(run(probe + ["-select_streams", str(v["index"]), "-show_frames",
        "-show_entries", "frame=best_effort_timestamp_time,duration_time,pkt_duration_time", src],
        a.out)).get("frames", [])
    if not frames:
        raise ValueError("没有可解码的视频帧")
    pts = [float(f["best_effort_timestamp_time"]) for f in frames]
    t = [round(p - pts[0], 6) for p in pts]
    if any(not math.isfinite(p) for p in t) or any(x > y for x, y in zip(t, t[1:])):
        raise ValueError("视频时间戳异常")
    last = frames[-1]
    step = float(last.get("duration_time") or last.get("pkt_duration_time") or 0)
    if step <= 0:
        step = t[-1] - t[-2] if len(t) > 1 else float(v.get("duration", 0))
    if not math.isfinite(step) or step <= 0:
        raise ValueError("无法核实最后一帧的时长")
    length = round(t[-1] + step, 6)
    container = info["format"].get("duration")
    container = seconds(container) if container not in (None, "N/A") else None
    tolerance = round(length / len(t) + 0.001, 6)
    report.update(decoded_frames=len(t), video_duration=length, container_duration=container,
                  duration_tolerance=tolerance, first_pts=pts[0])
    errors = report["errors"]
    if expect is not None and expect != aspect:
        errors.append("显示画幅与指定比例不符")
    if v.get("nb_frames") not in (None, "N/A") and int(v["nb_frames"]) != len(t):
        errors.append("声明帧数与解码帧数不符")
    if duration is not None:
        if abs(length - duration) > tolerance:
            errors.append("视频帧时间线与指定时长不符")
        if container is not None and abs(container - duration) > tolerance:
            errors.append("封装总时长与指定时长不符")
    if targets is None:
        targets = [0, length / 2, t[-1]]
    groups = []
    for at in targets:
        if at >= length:
            errors.append(f"抽帧时间 {at} 秒超出有效区间 [0, {length})")
            continue
        center = bisect.bisect_right(t, at) - 1
        groups.append((at, center, range(max(0, center - 1), min(len(t), center + 2))))
    indices = sorted({i for _, _, group in groups for i in group})
    # 全程解码所有视频与音频流。另一路只按帧序号选择目标帧，保持原分辨率。
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n", "-protocol_whitelist", "file",
           "-i", src, "-map", "0:V", "-map", "0:a?", "-f", "null", "-"]
    if indices:
        select = "+".join(f"eq(n\\,{i})" for i in indices)
        cmd += ["-map", f"0:{v['index']}", "-vf", "select=" + select,
                "-fps_mode", "passthrough", "-c:v", "png", "frame-%04d.png"]
    run(cmd, a.out)
    report["full_decode"] = True
    files = {i: f"frame-{num:04d}.png" for num, i in enumerate(indices, 1)}
    if any(not (a.out / name).stat().st_size for name in files.values()):
        raise ValueError("抽帧文件为空")
    report["samples"] = [
        {"at": at, "frames": [{"file": files[i], "index": i, "time": t[i], "offset": i - c}
                             for i in group]} for at, c, group in groups]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("video", type=Path)
    p.add_argument("--out", required=True, type=Path, help="新目录，已存在则拒绝写入")
    p.add_argument("--at", help="相对首帧的秒数，逗号分隔。默认首、中、尾，边界取可用相邻帧")
    p.add_argument("--duration", help="预期秒数，允许一帧平均时长加 1 毫秒误差")
    p.add_argument("--aspect", help="预期显示画幅，例如 9:16")
    a = p.parse_args()
    try:
        a.out.mkdir(parents=True, exist_ok=False)
    except OSError as e:
        p.error(f"请提供可创建的新输出目录。{e}")
    report = {"video": a.video.name, "full_decode": False, "errors": [],
              "scope": "仅复核技术参数和解码。医学准确性、审美、运动连续性、音画同步及声音内容须人工审看。"}
    try:
        review(a, report)
    except (OSError, ValueError, KeyError, ArithmeticError, subprocess.TimeoutExpired) as e:
        report["errors"].append(str(e))
    report["ok"] = report["full_decode"] and not report["errors"]
    path = a.out / "report.json"
    with path.open("x", encoding="utf8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")
    print(path)
    for err in report["errors"]:
        print(err, file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
