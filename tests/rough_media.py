"""Run with python tests/rough_media.py. Requires only FFmpeg and FFprobe."""
from array import array
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "赛博打工崽/workbench"))
import rough_export


def ffmpeg(*args):
    return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-xerror",
                                    *map(str, args)], timeout=45)


def decode(path, audio):
    args = ("-vn", "-f", "s16le") if audio else ("-an", "-f", "rawvideo", "-pix_fmt", "gray")
    return ffmpeg("-i", path, *args, "pipe:1")


class RoughMediaTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "视频 粗剪"
        self.folder.mkdir()
        self.source = self.folder.parent / "源 片.mp4"
        self.plan = self.folder / "plan.json"
        self.dest = self.folder / "output.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=320x480:rate=30:duration=4",
               "-f", "lavfi", "-i", "aevalsrc=0.18*sin(2*PI*(200*t+75*t*t)):s=48000:d=4",
               "-c:v", "libx264", "-threads", 2, "-pix_fmt", "yuv420p", "-c:a", "aac",
               "-b:a", "160k", self.source)

    def cut(self, keep, **kwargs):
        self.plan.write_text(json.dumps(dict(keep=keep, **kwargs)), encoding="utf-8")
        return rough_export.render(self.source, self.folder)

    def test_whole_then_trim(self):
        original = self.source.read_bytes()
        full = self.cut([[0, 4]])
        self.assertTrue(full["videoCopied"] and full["audioCopied"])
        self.assertEqual(decode(self.source, False), decode(self.dest, False))
        self.assertEqual(decode(self.source, True), decode(self.dest, True))
        # Even stale data from an older task cannot switch on artwork or the mixer.
        with patch.object(rough_export.video.doctor_sound, "prepare", side_effect=AssertionError):
            done = self.cut([[0, 1], [2, 3]], ranges=[[0, 4]], speed=2, disclaimer=True,
                            shots=[{"file": "missing"}], captions=["text"], pushIns=[1],
                            fixedSourceCrop=[0, 0, 160, 240], backgroundMusic="missing")
        self.assertTrue(done["roughOnly"] and done["timestampsVerified"])
        self.assertEqual((done["duration"], done["frames"], done["cuts"]), (2, 60, 2))
        self.assertEqual((done["displayWidth"], done["displayHeight"]), (320, 480))
        self.assertEqual(original, self.source.read_bytes())
        # Compare decoded pixels and PCM on both sides of the join to the retained source.
        for audio, samples in ((False, 320 * 480 * 30), (True, 48000)):
            step = 2 if audio else 1
            kind = "h" if audio else "B"
            before = array(kind, decode(self.source, audio))
            after = array(kind, decode(self.dest, audio))
            for out, src in ((0, 0), (1, 2)):
                edge = 2048 if audio else 0
                a = before[src*samples+edge:(src+1)*samples-edge:step]
                b = after[out*samples+edge:(out+1)*samples-edge:step]
                self.assertEqual(len(a), len(b))
                error = sum(abs(x-y) for x, y in zip(a, b)) / len(a)
                self.assertLess(error, 160 if audio else 3)

    def test_invalid_and_redirected_output(self):
        self.dest.write_bytes(b"previous")
        for keep in ([], [[-1, 1]], [[0, 5]], [[1, 3], [2, 4]], [[2, 3], [0, 1]], [[False, 2]]):
            with self.subTest(keep=keep), self.assertRaises(ValueError):
                self.cut(keep)
            self.assertEqual(self.dest.read_bytes(), b"previous")
        self.dest.unlink()
        self.dest.hardlink_to(self.source)
        with self.assertRaises(ValueError):
            self.cut([[0, 1]])


if __name__ == "__main__":
    unittest.main()
