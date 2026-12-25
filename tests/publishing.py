"""No external services. Verify profile changes cannot mutate old tasks."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
WORK=ROOT/"赛博打工崽/workbench"
sys.path[:0]=[str(WORK),str(ROOT/"templates/medical-tablet")]
import jobs
import runner
import standards
import cover_reference


class TestPublishing(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve()
        self.catalog=json.loads((WORK/"catalog.json").read_bytes())
        self.store=jobs.Store(self.base,self.base/"exports",self.catalog)

    def test_profile(self):
        def create(mode):
            source=self.base/"source.mp4"
            source.write_bytes(b"fixture")
            with patch.object(jobs,"launch"):
                return self.store.get(self.store.create(dict(source=str(source),mode=mode))["id"])
        old=create("fine")
        self.assertNotIn("standards",old)
        ref=standards.upload(self.store,(WORK/"public/studio.png").read_bytes())
        with patch.object(cover_reference,"analyze",return_value="重点字居左") as model:
            data=dict(requestId="manualclick1",reference=ref)
            self.assertEqual(standards.analyze(self.store,data),"重点字居左")
            self.assertEqual(standards.analyze(self.store,data),"重点字居左")
            model.assert_called_once()
            self.assertFalse(standards.load(self.store)["configured"])
        current=standards.save(self.store,dict(reference=ref,cover="重点字居左",titleLimit=50,
                  tagCount=2,bodyEnabled=True,body="从故事开始",fixedTags=["公开课"]))
        with self.assertRaises(ValueError):standards.save(self.store,{})
        row=create("packaging")
        self.assertNotIn("standards",create("rough"))
        path=self.store.dir(row)
        standards.save(self.store,dict(revision=current["revision"],fixedTags=[],tagCount=0))
        self.assertEqual(standards.load(self.store)["tagCount"],0)
        self.assertEqual(row["standards"]["tagCount"],2)
        self.assertTrue((path/"cover/reference.png").is_file())
        for part,token in [("cover","重点字居左"),("text","从故事开始")]:
            self.assertIn(token,runner.brief(row,part,path/part,self.catalog,""))
        for key,item in row["parts"].items():
            item.update(status="ready",revision=1)
            file=self.store.preview(row,key,1)
            file.parent.mkdir(parents=True)
            file.write_bytes(b"fixture")
        file=self.store.preview(row,"text",1)
        document={"title":"医生聊健康"*6,"body":"保留两行\n原文","tags":["公开课","日常"]}
        jobs.write(file,document)
        self.assertIn("保留两行",self.store.public(row)["parts"]["text"]["text"])
        film=row["parts"]["video"]
        digest=jobs.doctor_edit.digest(self.store.preview(row,"video",1))
        sound=dict(policy=row["soundPolicy"],events=[])
        selection=dict(policy=row["footagePolicy"],network=[])
        film.update(sourceCheck=dict(sound=sound,inserts=dict(selection=selection)),
                    selectionHash=digest,soundHash=jobs.doctor_sound.receipt_hash(digest,sound))
        self.store.save(row)
        self.assertEqual(row["status"],"saved",row["error"])
        with ZipFile(row["archive"]) as z:
            self.assertEqual(z.read("发布文案.txt").decode(),document["title"]+"\n\n保留两行\n原文\n\n#公开课 #日常\n")
        reopened=jobs.Store(self.base,self.base/"exports",self.catalog)
        self.assertIn("#公开课",reopened.snapshot(row["id"])["parts"]["text"]["text"])
        self.assertNotIn("standards",reopened.snapshot(old["id"]))

    def test_invalid(self):
        for d in [dict(tagCount=0),dict(tagCount=3,fixedTags=["一","一"]),dict(titleLimit=0),
                  dict(reference="../jobs"),dict(bodyEnabled="true")]:
            with self.assertRaises(ValueError):standards.save(self.store,d)
        with self.assertRaises(ValueError):standards.upload(self.store,b"bad")
        s=standards.normalize(dict(tagCount=0,fixedTags=[]))
        self.assertEqual(standards.publication(dict(title="标题",tags=[]),s),("标题","标题\n"))
        for d in [dict(title="标题",tags=["多余"]),dict(title="标题",tags=[],body="多余"),dict(title="长"*21,tags=[])]:
            with self.assertRaises(ValueError):standards.publication(d,s)


if __name__=="__main__":
    unittest.main()
