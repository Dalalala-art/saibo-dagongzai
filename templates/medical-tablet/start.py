#!/usr/bin/env python3
"""Create a medical talking-head project and transcribe its original audio locally."""
from contextlib import contextmanager
from fractions import Fraction
from concurrent.futures import ThreadPoolExecutor
import argparse
try:
    import fcntl
except ModuleNotFoundError:  # Windows
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "赛博打工崽" / "workbench"))
    try:
        from atlas_kit import win_io as fcntl
    finally:
        sys.path.pop(0)
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

TEMPLATE = Path(__file__).resolve().parent


def report_progress(phase, **measurements):
    # The workbench reader opts in. Progress never contains transcript text.
    if os.getenv("MEDICAL_PROGRESS") == "1":
        print("STUDIO_ASR " + json.dumps({"phase": phase, **measurements}), flush=True)


def save_json(path, value):
    # Windows will not rename an open draft file.
    draft = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                        prefix=".draft-", delete=False)
    pending = Path(draft.name)
    try:
        with draft:
            json.dump(value, draft, ensure_ascii=False, indent=2, allow_nan=False)
            draft.write("\n")
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def source_info(source, packaging_only=False):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(source)],
        check=True, capture_output=True, encoding="utf-8")
    media = json.loads(result.stdout)
    video = next((s for s in media["streams"] if s["codec_type"] == "video" and
                  not s.get("disposition", {}).get("attached_pic")), None)
    if not video or not any(s["codec_type"] == "audio" for s in media["streams"]):
        raise ValueError("原片需包含人物视频和原声音轨，请核对文件。")
    video_duration = video.get("duration")
    duration = float(media["format"]["duration"] if video_duration in (None, "N/A") else video_duration)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("无法读取原片时长。")
    signature = hashlib.sha256()
    with source.open("rb") as handle:
        for block in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            signature.update(block)
    fps = 30
    if os.getenv("MEDICAL_EDIT_MODE") in ("inset","hardcut","pip","mixed"):
        fps = float(Fraction(video["avg_frame_rate"]))
    elif packaging_only:
        from render import packaging_timing
        _, fps, duration = packaging_timing(video, source)
    return duration, signature.hexdigest(), fps


def whisper_model():
    override = os.environ.get("MEDICAL_ASR_MODEL")
    if override:
        candidates = [Path(override).expanduser()]
    else:
        home = Path(os.getenv("HF_HOME", Path.home() / ".cache/huggingface"))
        hub = Path(os.getenv("HF_HUB_CACHE", home / "hub"))
        candidates = []
        for size in ("large-v3", "small"):
            candidates.extend(sorted((hub / f"models--Systran--faster-whisper-{size}" / "snapshots").glob("*")))
    for folder in candidates:
        if all((folder / name).is_file() for name in ("model.bin", "config.json", "tokenizer.json")):
            return folder.resolve()
    raise FileNotFoundError("本机未找到完整的 Whisper 模型。用 MEDICAL_ASR_MODEL 指向已有模型目录。")


def whisper_python():
    override = os.environ.get("MEDICAL_ASR_PYTHON")
    if override:
        candidates = [Path(override).expanduser()]
    else:
        candidates = [Path(sys.executable)]
        uv_cache = Path(os.environ.get("UV_CACHE_DIR", Path.home() / ".cache/uv"))
        for package in uv_cache.glob("archive-v*/*/lib/python*/site-packages/faster_whisper/__init__.py"):
            candidates.append(package.parents[4] / "bin/python")
    for python in dict.fromkeys(candidates):
        if python.is_file() and subprocess.run(
            [str(python), "-c", "import faster_whisper,numpy"], capture_output=True
        ).returncode == 0:
            return python
    raise FileNotFoundError("找不到本机 faster-whisper 环境。用 MEDICAL_ASR_PYTHON 指向其 Python。")


def transcribe_pcm(pcm_path, model_dir, out_path):
    report_progress("load")
    import numpy as np
    from faster_whisper import WhisperModel
    samples = np.fromfile(pcm_path, dtype="<f4")
    if not samples.size:
        raise ValueError("原声音轨为空。")
    model = WhisperModel(model_dir, device="cpu", compute_type="int8",
                         local_files_only=True, cpu_threads=min(os.cpu_count() or 1, 6))
    duration = samples.size / 16000
    report_progress("listen", position=0, duration=duration)
    segments, _ = model.transcribe(samples, language="zh", beam_size=5, word_timestamps=True,
                                   condition_on_previous_text=False, vad_filter=True)
    rows = []
    for seg in segments:
        words = [{"start": round(w.start, 3), "end": round(w.end, 3),
                  "text": w.word, "probability": round(w.probability, 3)} for w in seg.words or []]
        if seg.text.strip() and seg.end > seg.start:
            rows.append({"start": round(seg.start, 3), "end": round(seg.end, 3),
                         "text": seg.text.strip(), "words": words})
            report_progress("listen", position=rows[-1]["end"], duration=duration)
    if not rows:
        raise ValueError("未识别到可用中文口播，请核对原声音轨。")
    save_json(Path(out_path), rows)


def extract_voice(source, pcm):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(source),
                    "-map", "0:a:0", "-af", "aresample=16000:async=1:first_pts=0",
                    "-ac", "1", "-ar", "16000", "-f", "f32le", str(pcm)], check=True)


@contextmanager
def prepare_source(project, source, packaging):
    # Each project owns its PCM. Never run ASR on an unverified or changing source.
    if os.environ.get("MEDICAL_WORKBENCH") != "1" or (project / "transcript.json").exists():
        yield source_info(source, packaging), None
        return
    with tempfile.TemporaryDirectory(prefix="medical-input-") as temp:
        pcm = Path(temp) / "voice.f32"
        before = source.stat()
        with ThreadPoolExecutor(max_workers=2) as pool:
            extracted = pool.submit(extract_voice, source, pcm)
            interpreter = pool.submit(whisper_python)
            info = source_info(source, packaging)
            extracted.result()
            python = interpreter.result()
        after = source.stat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError("准备期间原片已变化，请核对文件后重试。")
        yield info, (pcm, python)


def transcript_for(project_dir, source, signature, prepared=None):
    target = project_dir / "transcript.json"
    if target.is_file():
        saved = json.loads(target.read_text(encoding="utf-8"))
        if saved.get("sourceSha256") != signature or not saved.get("segments"):
            raise ValueError("已有转写的来源或内容不匹配，请使用新工程目录。")
        return saved["segments"]
    model = whisper_model()
    print("正在本地转写原片第一条音轨，保留句、词两级原始时间码。", flush=True)
    with tempfile.TemporaryDirectory(prefix="medical-asr-") as temp:
        if prepared is None:
            python = whisper_python()
            pcm = Path(temp) / "voice.f32"
            extract_voice(source, pcm)
        else:
            pcm, python = prepared
        result = Path(temp) / "segments.json"
        subprocess.run([str(python), str(Path(__file__).resolve()), "--asr-worker",
                        str(pcm), str(model), str(result)], check=True,
                       env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
        rows = json.loads(result.read_text(encoding="utf-8"))
    save_json(target, {"sourceSha256": signature, "timebase": "source_seconds",
                       "audioStream": "0:a:0", "model": str(model), "segments": rows})
    return rows


def setup(args):
    source = args.source.expanduser().resolve(strict=True)
    project = args.project.expanduser().resolve()
    modern = os.getenv("MEDICAL_EDIT_MODE") in ("inset", "hardcut", "pip", "mixed")
    if not source.is_file():
        raise ValueError("请提供原片文件。")
    project.mkdir(parents=True, exist_ok=True)
    with directory_lock(project):
        meta_path = project / "project.json"
        if not meta_path.exists() and any(f.name not in {".DS_Store", ".setup.lock"} for f in project.iterdir()):
            raise ValueError("目标已有其他文件，请使用独立的新工程目录。")
        rough = getattr(args, "rough_only", False)
        if rough and (modern or args.packaging_only or args.disclaimer or args.doctor):
            raise ValueError("仅粗剪不使用包装参数")
        packaging = args.packaging_only
        if meta_path.exists():
            packaging = packaging or json.loads(meta_path.read_text(encoding="utf-8")).get('packagingOnly', False)
        with prepare_source(project, source, packaging) as (info, prepared):
            duration, signature, fps = info
            if meta_path.exists():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if meta.get("source") != str(source) or meta.get("sourceSha256") != signature:
                    raise ValueError("此工程绑定了另一份原片，请为当前原片使用独立目录。")
            else:
                meta = {"source": str(source), "sourceSha256": signature, "duration": duration,
                        "title": args.title or source.stem, "doctor": args.doctor,
                        "disclaimer": bool(args.disclaimer)}
                if rough:
                    meta["roughOnly"] = True
                if packaging:
                    meta["packagingOnly"] = True
                if modern:
                    # Only newly created doctor projects may animate the source.
                    meta["rhythmVersion"] = "doctor-rhythm-20261222"
                    from doctor_camera import VERSION, STANDARD
                    meta["framingVersion"] = VERSION
                    meta["packagingStandard"] = STANDARD
                    meta["sourceNoteVersion"] = "doctor-sources-20261222"
                    if os.getenv("MEDICAL_EDIT_MODE") == "mixed":
                        from doctor_camera.mixed import MIXED_VERSION
                        meta["mixedVersion"] = MIXED_VERSION
                        if os.getenv("MEDICAL_MIXED_REVISION") == "doctor-mixed-20261224-r2":
                            meta["mixedRevision"] = os.environ["MEDICAL_MIXED_REVISION"]
                save_json(meta_path, meta)
            if rough != bool(meta.get("roughOnly")):
                raise ValueError("工程处理方式已改变，请新建任务")
            if modern and meta.get("framingVersion"):
                from doctor_camera import VERSION
                from doctor_camera.measure import prepare as measure_source
                if meta["framingVersion"] != VERSION:
                    raise ValueError("请使用本工程对应的取景程序。")
                # Each job owns both operations. No blocking of another job's input.
                with ThreadPoolExecutor(max_workers=1) as pool:
                    task = pool.submit(measure_source, project, source, signature, fps, duration)
                    rows = transcript_for(project, source, signature, prepared)
                    report_progress("timeline")
                    camera_hash = task.result()
                if meta.get("cameraHash", camera_hash) != camera_hash:
                    raise ValueError("构图测量文件已更改，请恢复本工程原始测量。")
                meta["cameraHash"] = camera_hash
                save_json(meta_path, meta)
            else:
                rows = transcript_for(project, source, signature, prepared)
        report_progress("timeline")
        if rough:
            # No default interval. Missing editorial decisions must not produce a false success.
            if not (project / "plan.json").exists():
                save_json(project / "plan.json", {"keep": []})
            return
        if modern and meta.get("packagingStandard"):
            from doctor_camera import STANDARD
            if meta["packagingStandard"] != STANDARD:
                raise ValueError("请使用本工程对应的包装标准。")
            guide = project / "包装标准.md"
            if not guide.exists():
                with tempfile.NamedTemporaryFile(dir=project, delete=False) as handle:
                    pending = Path(handle.name)
                    from doctor_camera.mixed import project_guide
                    master = (TEMPLATE / "doctor_camera" / "包装标准.md").read_text(encoding="utf-8")
                    guide_text=project_guide(master,meta.get("mixedVersion"))
                    before,sep,rest=guide_text.partition("<!-- mixed-r2 -->")
                    if sep:
                        section,tail=rest.split("<!-- /mixed-r2 -->",1)
                        guide_text=before+(section if meta.get("mixedRevision") else "")+tail
                    if meta.get("mixedRevision"):
                        guide_text=guide_text.replace("无底乐且未选曲先给本地建议和进出点，确认后才混入","无底乐时依本期混合配乐设置执行").replace("插入素材静音，不加音乐","插入素材静音，配乐按混合设置处理")
                    handle.write(guide_text.encode())
                os.replace(pending, guide)
        visual = TEMPLATE / "visual"
        required = ("speech.woff",) if modern else ("index.html", "film.js", "tablet.js", "captions.js", "speech.woff")
        missing = [name for name in required if not (visual / name).is_file()]
        if missing:
            raise ValueError(f"缺少模板资源 {missing}。恢复后原命令可复用已保存的转写。")
        for item in sorted(visual.rglob("*")):
            if modern and item != visual / "speech.woff":
                continue
            if item.is_file() and not item.name.startswith("."):
                dest = project / item.relative_to(visual)
                if not dest.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as handle:
                        pending = Path(handle.name)
                    try:
                        shutil.copy2(item, pending)
                        os.replace(pending, dest)
                    finally:
                        pending.unlink(missing_ok=True)
        if not modern and not (project / "pages.js").exists():
            with tempfile.NamedTemporaryFile(mode="w", dir=project, delete=False) as handle:
                handle.write("window.pages = [];\n")
            os.replace(handle.name, project / "pages.js")
        if not (project / "plan.json").exists():
            captions = [{"start": max(0, seg["start"]), "end": min(duration, seg["end"]),
                         "text": seg["text"]} for seg in rows
                        if min(seg["end"], duration) > max(seg["start"], 0)]
            plan = {"ranges": [[0, duration]], "captions": captions,
                    "shots": [], "speed": 1 if packaging or modern else 1.2, "fps": fps,
                    "tail": 0 if packaging or modern else .5, "disclaimer": meta["disclaimer"]}
            if packaging:
                plan["packagingOnly"] = True
            if modern and meta.get("rhythmVersion"):
                plan.update(rhythmVersion=meta["rhythmVersion"], pushIns=[])
                if meta.get("framingVersion"):
                    plan.update(framingVersion=meta["framingVersion"], cameraHash=meta["cameraHash"],
                                framing={"mode":"auto", "protect":[], "textBands":[], "insetAspect":"1:1"})
                    if meta.get("packagingStandard"):
                        plan.update(packagingStandard=meta["packagingStandard"],medicineNames=[])
                        plan["framing"]["insetAspect"] = "4:3" if os.getenv("MEDICAL_EDIT_MODE") in ("inset","mixed") else "group"
                        if meta.get("mixedVersion"):
                            plan["mixedVersion"] = meta["mixedVersion"]
                            if meta.get("mixedRevision"):
                                plan["mixedRevision"] = meta["mixedRevision"]
                        if meta.get("sourceNoteVersion"):
                            plan.update(sourceNoteVersion=meta["sourceNoteVersion"],sourceNotes=[])
            save_json(project / "plan.json", plan)
        elif args.packaging_only and not json.loads((project / "plan.json").read_text(encoding="utf-8")).get("packagingOnly"):
            raise ValueError("现有工程已经有剪辑计划。请在其副本中指定完整保留区间、原速和原片尾，再启用 packagingOnly。")
    if modern:
        print(f"工程：{project}\n原片转写已就绪，请按原声在 plan.json 中核对字幕、素材和时码。")
    elif packaging:
        print(f"工程：{project}\n只包装模式已就绪。请按原粗剪时间编排字幕、速写和轻笔声。")
    else:
        print(f"工程：{project}\n转写已就绪。请复核口播和原声，在 plan.json 编辑粗剪与镜头，在 pages.js 编排速写。")




@contextmanager
def directory_lock(path):
    if os.name == "nt":
        fd = fcntl.open_read(Path(path) / ".setup.lock", create=True)
    else:
        fd = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--asr-worker":
        transcribe_pcm(*sys.argv[2:])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("source", type=Path)
        parser.add_argument("project", type=Path)
        parser.add_argument("--title")
        parser.add_argument("--packaging-only", action="store_true", help="已粗剪素材，保留原速、切点、画面长度和完整原声")
        parser.add_argument("--rough-only", action="store_true")
        parser.add_argument("--doctor", default="")
        parser.add_argument("--disclaimer", action="store_true")
        try:
            setup(parser.parse_args())
        except BlockingIOError:
            sys.exit("该工程正在初始化，请等待本次转写结束。")
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            sys.exit(f"初始化未完成：{exc}")
