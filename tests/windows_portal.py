"""Check the real installed HTTP service without an account or paid API."""
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import urllib.request
import urllib.error

with tempfile.TemporaryDirectory(prefix="工作台 ") as folder:
    child = subprocess.Popen([sys.executable,"-u","windows/start.py","--port","0"],
                             stdout=subprocess.PIPE,encoding="utf-8",env=dict(os.environ,SAIBO_HOME=folder))
    try:
        url=child.stdout.readline().strip().split()[-1]
        assert url.startswith("http://127.0.0.1:")
        http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def read(path):
            with http.open(url+path,timeout=8) as r:
                return json.load(r)
        config=read("/api/config")
        assert len(config["editModes"])==4 and len(config["styles"])==6 and "windows" in config
        assert not config["autoApprovals"] and not read("/api/jobs")["jobs"]
        assert read("/api/health")["windowsVersion"]=="1.3.0"
        update = read("/api/update")
        assert update == config["update"] and update["current"] == "1.3.0"
        assert update["phase"] == "idle" and "Windows" in update["platform"]
        # A stale page or an unoffered version must never initiate a download.
        for token,code in [("",403),(config["token"],400)]:
            payload=json.dumps({"action":"install","version":"1.3.1"}).encode()
            try:
                http.open(urllib.request.Request(url+"/api/update",payload,{"X-Studio-Token":token}),timeout=8)
            except urllib.error.HTTPError as e:
                assert e.code==code,e
            else:
                raise AssertionError("Unconfirmed update allowed")
        assert read("/api/update") == update
        for token,code in [("",403),(config["token"],400)]:
            payload=json.dumps({"action":"unsupported"}).encode()
            try:
                http.open(urllib.request.Request(url+"/api/windows",payload,{"X-Studio-Token":token}),timeout=8)
            except urllib.error.HTTPError as e:
                assert e.code==code,e
            else:
                raise AssertionError("Invalid operation allowed")
        subprocess.run(["node","-e",r"""
const {chromium}=require("playwright"),assert=require("node:assert/strict");
(async()=>{
 const browser=await chromium.launch();
 try{
 const page=await browser.newPage(),errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.goto(process.argv[1]);
 await page.waitForSelector('#edit-options label',{timeout:10000});
 assert.equal(await page.locator('#edit-options label').count(),4);
 await page.locator('#edit-options label').filter({hasText:'混合风格'}).click();
 await page.click('#tab-script');
 assert.equal(await page.locator('#styles label').count(),5);
 await page.click('#tab-doctor');
 assert.equal(await page.locator('#styles label').count(),6);
 assert.equal(await page.locator('#win-setup').isVisible(),true);
 assert.equal(await page.locator('#check-update').isVisible(),true);
 assert.deepEqual(errors,[]);
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
""",url],timeout=60,check=True)
        print("Windows browser, config, input modes and confirmation gates OK")
    finally:
        child.terminate()
        child.wait(timeout=10)
