"""Offline install tests for locks, copied render kits and built-in mesh files."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "赛博打工崽/workbench"
sys.path[:0] = [str(WORK), str(ROOT / "templates/medical-tablet")]
import atlas_assets
import doctor_session
import recovery
import render_slot
import start


class FileOperations(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve() / "中文 目录"
        self.folder.mkdir()

    def test_init_lock(self):
        with start.directory_lock(self.folder):
            with self.assertRaises(BlockingIOError):
                with start.directory_lock(self.folder):
                    self.fail("Second writer entered a locked project")
        with start.directory_lock(self.folder):
            start.save_json(self.folder / "test.json", {"test": "测"})
        self.assertEqual(json.loads((self.folder / "test.json").read_bytes())["test"], "测")

    def test_render_queue(self):
        # A second interpreter must be able to import the module under lock,
        # but must never enter a batch before the owner closes its descriptor.
        cmd = [sys.executable, "-B", str(Path(__file__).resolve()), "--probe"]
        with render_slot.heavy_slot():
            self.assertEqual(subprocess.run(cmd, cwd=self.folder, timeout=30).returncode, 42)
        self.assertEqual(subprocess.run(cmd, cwd=self.folder, timeout=30).returncode, 0)

    def test_batch(self):
        video = self.folder / "video"
        video.mkdir()
        kit = video / "atlas_kit"
        shutil.copytree(WORK / "atlas_kit", kit)
        sys.path.insert(0, str(kit))
        try:
            from doctor_batch import doctor_batch
        finally:
            sys.path.pop(0)
        with doctor_session.ReviewChannel(video, lambda _: None, True) as channel:
            with doctor_batch(2) as batch:
                self.assertTrue(recovery.rendering(video))
                batch.frame(reused=True)
                batch.frame()
            self.assertFalse(recovery.rendering(video))
            summary = channel.work_stages()["atlas"]
            self.assertEqual((summary["batches"], summary["rendered"], summary["reused"]), (1, 1, 1))

    def test_mesh_files(self):
        a = atlas_assets
        ids = ["FMA16033", "FMA23467"]
        with a.directory(a.DATA) as cache, a.directory(self.folder) as folder:
            parts, docs = a.catalogue(cache)
            for _ in range(2):
                a.prepare(folder, cache, parts, docs, ids, offline=True)
            dest = self.folder / (ids[0] + ".stl")
            dest.write_bytes(b"local")
            with self.assertRaises(ValueError):
                a.prepare(folder, cache, parts, docs, ids, offline=True)
            self.assertEqual(dest.read_bytes(), b"local")

    def test_cache(self):
        key = doctor_session.cache_key(self.folder)
        self.assertEqual(key, doctor_session.cache_key(self.folder))
        path = self.folder / ".doctor-cache.key"
        data = b"\r\n\x1a\0" * 8
        path.write_bytes(data)
        self.assertEqual(doctor_session.cache_key(self.folder), data)
        path.write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            doctor_session.cache_key(self.folder)


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        fcntl = render_slot.fcntl
        with render_slot.SLOT.open("rb") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                sys.exit(42)
        sys.exit(0)
    unittest.main(verbosity=2)
