"""No account, user projects or external network required."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "赛博打工崽/workbench"
sys.path[:0] = [str(WORK), str(ROOT / "templates/medical-tablet")]
import atlas_assets
import doctor_edit
import doctor_structure
import runner
import script_video


class ReleaseTest(unittest.TestCase):
    def test_manual_approval(self):
        self.assertFalse(runner.AUTO_APPROVALS)
        for method in runner.APPROVAL_REQUESTS:
            for answer in ("取消", "同意本次"):
                with self.subTest(method=method, answer=answer):
                    out = []
                    s = runner.Session(ROOT, lambda *_: None)
                    s.write = out.append
                    s.event({"id": 7, "method": method,
                             "params": {"permissions": {"network": {"enabled": True}}}})
                    self.assertFalse(out)
                    s.respond(answer)
                    self.assertIsNone(s.interaction)
                    result = out[0]["result"]
                    ok = bool(result.get("permissions")) or result.get("decision") == "accept"
                    self.assertEqual(ok, answer == "同意本次")

    def test_editor(self):
        catalog = json.loads((WORK/"catalog.json").read_text())
        self.assertEqual(set(doctor_edit.MODES), {v["id"] for v in catalog["editModes"]})
        self.assertEqual(len(catalog["styles"]), 6)
        self.assertTrue(runner.memory())
        self.assertTrue(runner.atlas_brief())
        for item in catalog["styles"]:
            self.assertTrue((WORK/item["guide"]).read_text().strip())
            if item.get("doctorOnly"):
                continue
            data = dict(mode="script", styles=[item["id"]], script="测试", seconds=10,
                        referenceVersion=item.get("referenceVersion"))
            self.assertTrue(script_video.instruction(data, ROOT, catalog, ""))
        plan = dict(structureVersion=doctor_structure.VERSION, editMode="mixed", ranges=[[5,7],[1,4]])
        self.assertTrue(doctor_structure.reordered(plan))
        for field in (dict(keepSourceTiming=True), dict(packagingOnly=True), dict(editMode="pip")):
            self.assertFalse(doctor_structure.reordered({**plan, **field}))

    def test_data(self):
        with atlas_assets.directory(atlas_assets.DATA) as folder:
            catalog, _ = atlas_assets.catalogue(folder)
        for item in atlas_assets.DATA.glob("*.stl"):
            atlas_assets.verify(item.stem, item.read_bytes(), catalog[item.stem])


if __name__ == "__main__":
    unittest.main(verbosity=2)
