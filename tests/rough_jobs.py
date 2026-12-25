"""Exercise the isolated job pipeline without login or model downloads."""
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import time
from unittest.mock import patch
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "赛博打工崽/workbench"
sys.path[:0] = [str(WORK),str(ROOT / "templates/medical-tablet")]
import jobs
import materials


def wait(store, key, expected):
    end = time.monotonic()+60
    while time.monotonic()<end:
        row=store.snapshot(key)
        if row["status"] not in ("saving","processing") and not row.get("cleanupPending"):
            assert row["status"]==expected, row
            return row
        time.sleep(.04)
    raise TimeoutError(key)


class TestRough(unittest.TestCase):
    def test_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve()
            def reopen():
                return jobs.Store(base,base/"exports",json.loads((WORK/"catalog.json").read_bytes()))
            store=reopen()
            uid="a"*32
            src=store.uploads/uid/"原片.mp4"
            src.parent.mkdir()
            subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","testsrc2=size=320x480:rate=30:duration=4",
                            "-f","lavfi","-i","sine=d=4","-c:v","libx264","-threads","2","-c:a","aac",str(src)],check=True)
            def transcribe(job,cmd):
                assert cmd[-1]=="--rough-only"
                directory=Path(cmd[3])
                directory.mkdir()
                jobs.write(directory/"project.json",dict(source=job["source"],roughOnly=True,
                           sourceSha256=jobs.doctor_edit.digest(Path(job["source"]))))
                jobs.write(directory/"plan.json",{"keep":[]})
            cuts=[[],[[0,1],[2,3]],[[0,4]]]
            def decide(session,prompt,*args):
                assert "仅粗剪" in prompt
                jobs.write(session.directory/"plan.json",dict(keep=cuts.pop(0),captions=["ignored"],shots=[1]))
                return "待渲染：测试"
            with patch.object(store,"prepare_audio",transcribe),patch.object(jobs.Session,"run",decide):
                request=dict(source="upload:"+uid,requestId="a1",mode="rough",priorityOpening=True,openingMaterials=["bad"],
                             materialNote="ignored",styles=["medical-atlas"],editMode="mixed",backgroundMusic="blocked")
                job=store.create(request)
                key=job["id"]
                self.assertEqual(store.create(request)["id"],key)
                self.assertEqual(set(job["parts"]),{"video"})
                self.assertFalse(job["styles"])
                for k in ("backgroundMusic","soundPolicy","editMode","materialNote","footagePolicy","priorityOpening"):
                    self.assertNotIn(k,job)
                wait(store,key,"failed")
                store.act(key,"retry",{})
                row=wait(store,key,"review")
                self.assertEqual(row["parts"]["video"]["sourceCheck"]["frames"],60)
                with self.assertRaises(ValueError):materials.stage(store,key,"video","x.png",0,None)
                with self.assertRaises(ValueError):store.act(key,"revise",dict(part="video",message="test",materials=["a"]))
                store.act(key,"revise",dict(part="video",message="保留全部"))
                row=wait(store,key,"review")
                self.assertEqual(row["parts"]["video"]["revision"],2)
                store.act(key,"save",{})
                row=wait(store,key,"saved")
                self.assertEqual(list((base/"exports").glob("*/*")),[Path(row["archive"])])
                self.assertEqual(Path(row["archive"]).suffix,".mp4")
                store.act(key,"finish",{})
                wait(store,key,"finished")
            self.assertEqual(reopen().snapshot(key)["archive"],row["archive"])
            self.assertEqual(cuts,[])


if __name__=="__main__":
    unittest.main()
