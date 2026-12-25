"""Offline checks exercise the same authenticated HTTP paths as the installed UI."""
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT/"赛博打工崽/workbench"
sys.path[:0] = [str(WORK), str(ROOT/"templates/medical-tablet")]
import server
import updates

MAC = "macOS-arm64.dmg"
WIN = "Windows-x64-Setup.exe"
FAKE = b"not executable"
SHA = hashlib.sha256(FAKE).hexdigest()


def release(version="1.10.0", suffix=MAC, **props):
    name = f"SaiboStudio-{version}-{suffix}"
    assets = []
    for tail, content in (("",FAKE),(".sha256",f"{SHA}  {name}\r\n".encode())):
        assets.append(dict(state="uploaded",name=name+tail,size=len(content),
                           browser_download_url=f"{updates.BASE}/v{version}/{name}{tail}",
                           digest="sha256:"+hashlib.sha256(content).hexdigest()))
    return dict(dict(tag_name="v"+version, draft=False, prerelease=False, assets=assets), **props)


class Updates(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.catalog = json.loads((WORK/"catalog.json").read_bytes())
        self.store = server.Store(self.home/"jobs",self.home/"exports",self.catalog)
        self.progress = {}
        self.srv = SimpleNamespace(store=self.store,portal=SimpleNamespace(
            status=lambda:dict(progress=self.progress)),shutdown=threading.Event().set)
        self.apply = []
        self.data = FAKE
        self.versions = [release()]
        for obj in [patch.dict(os.environ,SAIBO_HOME=str(self.home)),
                    patch.object(updates,"fetch",self.fetch),
                    patch.object(updates,"handoff",lambda p,m:self.apply.append((p.read_bytes(),m))),
                    patch.object(updates,"target",return_value=(MAC,"Mac","1.9.0"))]:
            obj.start()
            self.addCleanup(obj.stop)
        self.u = updates.Updater(self.srv)

    def fetch(self,url):
        if url.startswith(updates.API+"?"):
            return io.BytesIO(json.dumps(self.versions).encode())
        if url.endswith(".sha256"):
            return io.BytesIO(f"{SHA}  {url.split('/')[-1][:-7]}\r\n".encode())
        return io.BytesIO(self.data)

    def await_state(self, *phases):
        for _ in range(300):
            if self.u.status()["phase"] in phases:
                return
            time.sleep(.01)
        self.fail(self.u.status())

    def check(self):
        self.u.run(dict(action="check"))
        self.await_state("available")

    def install(self):
        self.u.run(dict(action="install",version="1.10.0"))

    def test_platforms(self):
        versions = [release("1.9.3"),release("3.0.0",draft=True),release("5.0.0",prerelease=True),
                    release("2.0.0",WIN),release("1.11.0","macOS-x86_64.dmg"),release()]
        for suffix, version in [(WIN,"2.0.0"),(MAC,"1.10.0"),("macOS-x86_64.dmg","1.11.0")]:
            self.assertEqual(updates.select(versions,suffix).version,version)
        for url in ("http://github.com/x","https://github.com.evil.test","file:///tmp/x"):
            with self.assertRaises(updates.UpdateError):
                updates.validate_url(url)
        for key,value in (("browser_download_url","https://example.com"),("digest",None),("state","pending")):
            bad = release()
            bad["assets"][0][key] = value
            with self.assertRaises(updates.UpdateError):
                updates.select([release("1.9.3"),bad],MAC)
        bad = release()
        bad["assets"].pop()
        with self.assertRaises(updates.UpdateError):
            updates.select([bad],MAC)

    def test_version_and_network(self):
        for v in ("1.8.9","1.9.0"):
            self.versions = [release(v)]
            self.u.run({"action":"check"})
            self.await_state("current")
            with self.assertRaises(ValueError): self.install()
        with patch.object(updates,"fetch",side_effect=TimeoutError):
            self.u.run({"action":"check"})
            self.await_state("error")
        self.assertFalse(self.apply)

    def test_preserve(self):
        key = "a"*32
        current = self.store.jobsdir/key/"state.json"
        current.parent.mkdir()
        current.write_text(json.dumps(dict(id=key,title="既有任务",updated="2026-12-24",created="2026-12-24",
                status="review",parts={},editMode="mixed",styles=["web-media"],mode="fine",
                custom=dict(model="auto",note="保留"))),encoding="utf-8")
        config = self.home/"审片沉淀.md"
        config.write_text("配置保留",encoding="utf-8")
        before = current.read_bytes(),config.read_bytes()
        self.srv.store = server.Store(self.home/"jobs",self.home/"exports",self.catalog)
        self.check()
        self.install()
        for _ in range(200):
            if self.u.exiting: break
            time.sleep(.01)
        self.assertTrue(self.u.exiting)
        with self.assertRaises(ValueError),self.u.writing(): pass
        self.assertEqual(self.apply[0][0],FAKE)
        again = server.Store(self.home/"jobs",self.home/"exports",self.catalog)
        self.assertEqual(again.get(key)["custom"]["note"],"保留")
        self.assertEqual(again.library()[0]["title"],"既有任务")
        self.assertEqual(before,(current.read_bytes(),config.read_bytes()))

    def test_protect_writes(self):
        self.check()
        with self.u.writing(),self.assertRaises(ValueError): self.install()
        for table in (self.store.active,self.store.doctor_runs,self.progress):
            table["test"]="busy"
            with self.assertRaises(ValueError): self.install()
            table.clear()
        for item in (dict(status="processing"),dict(status="saving"),dict(cleanupPending=True),
                     dict(parts={"video":{"status":"reconnecting"}})):
            self.store.rows["x"]=item
            with self.assertRaises(ValueError): self.install()
        self.assertFalse(self.apply)

    def test_races(self):
        for mode in ("cancel","busy"):
            self.check()
            ready = threading.Event()
            resume = threading.Event()
            def delayed(url):
                ready.set()
                resume.wait(3)
                return self.fetch(url)
            with patch.object(updates,"fetch",delayed):
                self.install()
                self.assertTrue(ready.wait(1))
                with self.assertRaises(ValueError): self.install()
                if mode=="cancel": self.u.run({"action":"cancel"})
                else: self.store.doctor_runs["x"]="busy"
                resume.set()
                self.await_state("cancelled" if mode=="cancel" else "error")
            self.assertFalse(self.apply)
            self.assertFalse(list((self.home/"updates").iterdir()))

    def test_integrity(self):
        for self.data in (FAKE[:-1],b"x"*len(FAKE),FAKE+b"!"):
            self.check()
            self.install()
            self.await_state("error")
            self.assertFalse(self.apply)
            self.assertFalse(list((self.home/"updates").iterdir()))
        self.data=FAKE
        self.check()
        with patch.object(updates,"handoff",side_effect=ValueError("只读卷")):
            self.install()
            self.await_state("error")
        with self.u.writing(): self.assertFalse(self.u.frozen)

    def test_http(self):
        srv=server.ThreadingHTTPServer(("127.0.0.1",0),server.API)
        srv.portal=self.srv.portal
        srv.store=self.store
        srv.updater=self.u
        srv.token=secrets.token_hex(32)
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        url="http://127.0.0.1:%d/api/update"%srv.server_port
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        def request(payload=None, token=srv.token):
            data=None if payload is None else json.dumps(payload).encode()
            req=urllib.request.Request(url,data,{"X-Studio-Token":token})
            with http.open(req,timeout=3) as response: return json.load(response)
        self.assertEqual(request()["phase"],"idle")
        with self.assertRaises(HTTPError) as exc: request({"action":"check"},"")
        self.assertEqual(exc.exception.code,403)
        request({"action":"check"})
        self.await_state("available")
        self.assertEqual(request()["version"],"1.10.0")
        for extra in ({"version":"1.8.0"},{"version":"1.10.0","url":"https://example.com"}):
            with self.assertRaises(HTTPError) as exc: request(dict(action="install",**extra))
            self.assertEqual(exc.exception.code,400)
        self.assertFalse(self.apply)


if __name__ == "__main__":
    unittest.main(verbosity=2)
