"""Offline packaging regression with local test patterns and silent AAC only."""
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import uuid

import numpy as np
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "赛博打工崽/workbench"
TABLET = ROOT / "templates/medical-tablet"
sys.path[:0] = [str(WORK), str(TABLET)]
import doctor_edit
import doctor_export


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-xerror",
                    *map(str, args)], check=True, timeout=60)


def run(folder):
    source = folder / "医生 原片.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=3",
           "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=3",
           "-c:v", "libx264", "-threads", 2, "-preset", "veryfast", "-b:v", "1800k",
           "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-c:a", "aac", source)
    original = doctor_edit.digest(source)
    if sys.platform == "win32" or os.getenv("SAIBO_MAC_VERSION"):
        from doctor_camera import OBSERVATIONS, measure, mixed, mixed_camera
        # Exercise the packaged Vision or OpenCV worker and FFmpeg's simultaneous
        # display and lightness streams without needing faces or any network.
        camera = folder / "取景 测试"
        camera.mkdir()
        (camera / "project.json").write_text(json.dumps({
            "mixedVersion": mixed.MIXED_VERSION,
            "mixedRevision": mixed_camera.REVISION,
        }), encoding="utf-8")
        stamp = measure.prepare(camera, source, original, 30, 3)
        observations = camera / OBSERVATIONS
        assert stamp == doctor_edit.digest(observations)
        data = json.loads(observations.read_bytes())
        if sys.platform == "win32":
            assert data["detector"] == "opencv-haar"
        assert data["sourceSha256"] == original and data["display"] == [540, 960]
        assert [r["n"] for r in data["frames"]] == list(range(90))
        assert data["voiceDb"] and any(r["delta"][0] > 0 for r in data["frames"])
        assert measure.prepare(camera, source, original, 30, 3) == stamp
        print("Verified the native camera worker, 90 frame observations and cache reuse.")
    project = folder / "video"
    assets = project / "assets"
    assets.mkdir(parents=True)
    shutil.copyfile(TABLET / "visual/speech.woff", project / "speech.woff")
    Image.new("RGB", (320, 240), (55, 126, 188)).save(assets / "蓝色 方块.png")
    plan = dict(editMode="inset", layoutVersion=doctor_edit.LAYOUT, packagingOnly=True,
                fps=30, speed=1, tail=0, ranges=[[0, 3]], disclaimer=True,
                captions=[dict(start=0, end=1.5, text="字幕合成测试", highlight="字幕"),
                          dict(start=1.5, end=3, text="蓝色方块")],
                shots=[dict(start=1.5, end=3, kind="object",
                            items=[dict(file="assets/蓝色 方块.png", cue="方块",
                                        source="测试图", shows="蓝色方块")])])
    meta = dict(source=str(source), sourceSha256=original, duration=3)
    for name, data in (("project", meta), ("plan", plan)):
        (project / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False),
                                               encoding="utf-8")
    # Follow the same preview -> approved artifact handoff as the controller.
    request = dict(run=uuid.uuid4().hex, secret=secrets.token_hex(32))
    for operation in ("review", "final"):
        message = json.dumps(dict(request, operation=operation)).encode("utf-8")
        subprocess.run([sys.executable, "-B", str(WORK / "doctor_render.py"),
                        "--worker", str(project)], cwd=project, input=message,
                       check=True, timeout=150)
    video = project / "output.mp4"
    proof = json.loads((project / "render-proof.json").read_bytes())
    assert proof["performance"]["reusedOutput"]
    assert proof["outputHash"] == doctor_edit.digest(video)
    assert original == doctor_edit.digest(source)
    assert not doctor_edit.needs_render(project)
    result = doctor_export.verify_export(source, plan, video)
    assert result["timestampsVerified"] and result["audioCopied"]
    assert (result["frames"], result["duration"]) == (90, 3)
    # An unchanged transcode could pass the packet checks. Check actual pixels.
    def image(path, second):
        out = folder / f"{path.stem}-{second}.png"
        ffmpeg("-ss", second, "-i", path, "-frames:v", 1, out)
        with Image.open(out) as still:
            return still.convert("RGB")
    diff = ImageChops.difference(image(source, 1), image(video, 1))
    caption = np.asarray(diff.crop((110, 545, 430, 625)))
    assert np.count_nonzero(caption.max(axis=2) > 75) > 350
    region = np.asarray(image(video, 2).crop((245, 735, 295, 785)), dtype=np.int16)
    red, green, blue = region.transpose(2, 0, 1)
    assert np.count_nonzero((blue > 145) & (blue - red > 80) & (green > 80)) > 2200
    print("Verified 90 frames, subtitle and inset pixels, audio, source integrity and preview reuse.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="视频 O'Neil ") as tmp:
        run(Path(tmp).resolve())
