"""Offline handoff matrix and small, real, silent draw/encode checks."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "赛博打工崽/workbench"
sys.path[:0] = [str(WORK), str(ROOT / "templates/medical-tablet")]
import doctor_edit
import material_skills
import runner

CATALOG = json.loads((WORK / "catalog.json").read_bytes())


class MaterialTests(unittest.TestCase):
    def test_entry_points(self):
        with tempfile.TemporaryDirectory() as folder:
            for style in CATALOG["styles"]:
                key = style["id"]
                job = dict(styles=[key], referenceVersion=style.get("referenceVersion"),
                           mode="script", seconds=5, script="测试")
                if not style.get("doctorOnly"):
                    text = runner.brief(job, "video", Path(folder), CATALOG, "")
                    self.assertIn("medical-atlas-3d" if key=="medical-atlas" else "saibo-"+key, text)
                    self.assertNotIn("saibo-mixed", text)
                    self.assertNotIn("saibo-web-media", text)
                for mode in ("fine", "packaging"):
                    for edit in CATALOG["editModes"]:
                        job.update(mode=mode, source="source.mp4", editMode=edit["id"],
                                   footagePolicy=doctor_edit.FOOTAGE, insertPolicy=doctor_edit.POLICY)
                        text = runner.brief(job, "video", Path(folder), CATALOG, "")
                        self.assertIn("medical-atlas-3d" if key=="medical-atlas" else "saibo-"+key, text)
                        self.assertIn("saibo-web-media", text)
                        self.assertEqual("saibo-mixed" in text, edit["id"]=="mixed")
                        self.assertEqual("render.cjs" in text, key in material_skills.DRAW)
                        self.assertNotIn("lemo-opuscar", text)
                self.assertEqual(material_skills.brief({"mode":"rough"}, style), "")

    def test_draw(self):
        with tempfile.TemporaryDirectory() as folder:
            for key in material_skills.DRAW:
                with self.subTest(style=key):
                    curve = "M-150 140 L-135 -90 Q0 -210 135 -90 L150 140 Z"
                    layer = dict(d=curve,color="#508e80",pivot=[0,140],
                                 keys=[[0,0,0,0,0],[.8,0,0,0,90] if key=="paper-popup" else [.8,60,0,13,0]])
                    scene = dict(at=0,layers=[layer]) if key!="tablet" else dict(at=0,marks=[
                        dict(kind="line", d="M245 325 L300 510 L430 510 L475 325 Z", t=0, dur=.8)])
                    shot = dict(style=key,width=320,height=240,fps=24,frames=24,scenes=[scene])
                    (Path(folder) / "shot.json").write_text(json.dumps(shot), encoding="utf-8")
                    output = key + ".mp4"
                    subprocess.run(["node", str(WORK / "skills/render.cjs"), "shot.json", output],
                                   cwd=folder, check=True, timeout=60)
                    video, = json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams",
                        "-of","json",output], cwd=folder))["streams"]
                    self.assertEqual((video["codec_name"], video["width"], video["height"], video["nb_frames"]),
                                     ("h264",320,240,"24"))
                    pixels = subprocess.check_output(["ffmpeg","-nostdin","-v","error","-xerror",
                        "-i",output,"-f","rawvideo","-pix_fmt","rgb24","pipe:1"], cwd=folder)
                    size = 320*240*3
                    self.assertEqual(len(pixels), size*24)
                    self.assertGreater(sum(abs(a-b)>20 for a,b in zip(pixels[:size],pixels[-size:])),100)


if __name__=="__main__":
    unittest.main(verbosity=2)
