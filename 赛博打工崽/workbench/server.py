#!/usr/bin/env python3
"""Loopback HTTP interface for 赛博打工崽."""
import argparse
try:
    import fcntl
except ModuleNotFoundError:  # Windows
    from atlas_kit import win_io as fcntl
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import materials
import mimetypes
import os
from pathlib import Path
import re
import secrets
import sys
from urllib.parse import urlsplit, unquote, parse_qs
import uuid
import updates

from doctor_inserts import FOOTAGE
from doctor_cues import POLICY as SOUND_POLICY
from script_video import CONFIG as SCRIPT_CONFIG, local_media
import doctor_sound
import doctor_structure
from doctor_beats import REVISION as MIXED_REVISION
from jobs import Store, VIDEO_EXT, PARTS, UUID_RE
from runner import HERE, STUDIO, DEFAULT_MODEL, DEFAULT_MODELS, DEFAULT_EFFORT, DEFAULT_EFFORTS, VIDEO_DEFAULTS, MODELS, EFFORTS, AUTO_APPROVALS, memory

APP="赛博打工崽"

def public_assets(config):
    """Hide optional media only in the UI. Store.catalog retains the complete manifest."""
    config["waits"]=[{**w,"url":"/media/wait/"+w["id"]} for w in config.get("waits",[])
                     if local_media(HERE,w["file"])]
    config["styles"]=[dict(style) for style in config["styles"]]
    for style in config["styles"]:
        if not local_media(HERE/"public",style.get("thumb","").lstrip("/")):
            style.pop("thumb",None)
        if not local_media(HERE,style.get("reference")):
            style.pop("reference",None)
            style.pop("previewLabel",None)
    config["musicTracks"]=list(doctor_sound.music_catalog())
    config["soundEffects"]=list(doctor_sound.effect_catalog())
    return config

class API(BaseHTTPRequestHandler):
    server_version="SaiboStudio/1.5.0"
    def log_message(self,*args):pass
    def send_bytes(self,status,data,mime,extra=()):
        self.send_response(status);self.send_header("Content-Type",mime);self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
        for k,v in extra:self.send_header(k,v)
        self.end_headers()
        if self.command!="HEAD":self.wfile.write(data)
    def reply(self,data,status=200):
        self.send_bytes(status,json.dumps(data,ensure_ascii=False).encode(),"application/json; charset=utf-8")
    def host_ok(self):
        port=self.server.server_port
        return self.headers.get("Host") in (f"127.0.0.1:{port}",f"localhost:{port}")
    def check(self,write=False):
        if not self.host_ok():raise PermissionError("本服务仅限本机访问")
        origin=self.headers.get("Origin")
        if origin and origin!="http://"+self.headers["Host"]:raise PermissionError("请求来源无效")
        if write and not hmac.compare_digest(self.headers.get("X-Studio-Token",""),self.server.token):
            raise PermissionError("页面会话已变更，请刷新")
    def file(self,path,cache=False):
        if not path.is_file():raise KeyError("文件不存在")
        size=path.stat().st_size;start=0;end=size-1
        header=self.headers.get("Range");status=200
        if header:
            match=re.fullmatch(r"bytes=(\d*)-(\d*)",header)
            if not match or not any(match.groups()):
                return self.send_bytes(416,b"","text/plain",[("Content-Range",f"bytes */{size}")])
            a,b=match.groups()
            if a:
                start=int(a);end=min(int(b),end) if b else end
            else:start=max(0,size-int(b))
            if not 0<=start<=end:
                return self.send_bytes(416,b"","text/plain",[("Content-Range",f"bytes */{size}")])
            status=206
        mime = {".js":"text/javascript", ".css":"text/css", ".mp4":"video/mp4"}.get(path.suffix.lower())
        self.send_response(status);self.send_header("Content-Type",mime or mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length",str(max(0,end-start+1)));self.send_header("Accept-Ranges","bytes")
        self.send_header("Cache-Control","private, max-age=86400" if cache else "no-cache")
        self.send_header("X-Content-Type-Options","nosniff");self.send_header("Referrer-Policy","same-origin")
        game = path == HERE/"public"/"cat-snake.html"
        self.send_header("X-Frame-Options","SAMEORIGIN" if game else "DENY")
        if status==206:self.send_header("Content-Range",f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command=="HEAD":return
        with path.open("rb") as f:
            f.seek(start);remaining=end-start+1
            while remaining>0:
                buf=f.read(min(512*1024,remaining))
                if not buf:break
                self.wfile.write(buf);remaining-=len(buf)
    def route(self,write=False):
        self.check(write)
        url=urlsplit(self.path);path=unquote(url.path)
        store=self.server.store;catalog=store.catalog
        parts=path.strip("/").split("/")
        portal=getattr(self.server,"portal",None)
        updater=getattr(self.server,"updater",None)
        if updater and path=="/api/update":
            if not write:
                return self.reply(updater.status())
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=256:raise ValueError("无效的更新请求")
            payload=json.loads(self.rfile.read(n))
            if not isinstance(payload,dict):raise ValueError("无效的更新请求")
            return self.reply(updater.run(payload))
        if write and updater:
            with updater.writing():
                return self.dispatch(write,url,path,parts,portal,store,catalog)
        return self.dispatch(write,url,path,parts,portal,store,catalog)

    def dispatch(self,write,url,path,parts,portal,store,catalog):
        if path=="/api/standards" or path.startswith("/api/standards/"):
            import standards
            return standards.route(self,store,path,write)
        if portal and path=="/api/windows":
            if write:
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=256:raise ValueError("请求无效")
                portal.run(json.loads(self.rfile.read(n))["action"])
            return self.reply(portal.status())
        if not write:
            if path=="/api/health":
                return self.reply({"app":APP,"version":1,"windowsVersion":os.getenv("SAIBO_WIN_VERSION"),"macVersion":os.getenv("SAIBO_MAC_VERSION"),"pid":os.getpid()})
            if path=="/api/config":
                memory()
                config={**catalog,"script":SCRIPT_CONFIG,"models":MODELS,"efforts":EFFORTS,"defaultModel":DEFAULT_MODEL,"defaultModels":DEFAULT_MODELS,
                        "defaultEffort":DEFAULT_EFFORT,"defaultEfforts":DEFAULT_EFFORTS,"videoDefaults":VIDEO_DEFAULTS,
                        "doctorProcessing":"verified-render-20261222","doctorFootage":FOOTAGE,"doctorSound":SOUND_POLICY,"materialNoteMax":32000,"autoReconnect":True,"autoApprovals":AUTO_APPROVALS,"token":self.server.token}
                public_assets(config)
                if portal:config["windows"]=portal.status()
                if getattr(self.server,"updater",None):config["update"]=self.server.updater.status()
                config["mixedRevision"]=MIXED_REVISION
                config["structureVersion"]=doctor_structure.VERSION
                return self.reply(config)
            if parts[:2]==["media","bgm"] and len(parts)==3:
                file,_=doctor_sound.music_file(parts[2])
                return self.file(file)
            if path=="/api/jobs":
                if parse_qs(url.query).get("view")==["library"]:
                    return self.reply({"jobs":store.library(),"libraryVersion":1})
                return self.reply({"jobs":store.all()})
            if parts[:2]==["api","jobs"] and len(parts)==3:
                seen=parse_qs(url.query).get("seen",[None])[0]
                return self.reply(store.snapshot(parts[2],seen))
            if parts[:2]==["media","wait"] and len(parts)==3:
                w=next((w for w in catalog["waits"] if w["id"]==parts[2]),None)
                file=local_media(HERE,w["file"]) if w else None
                if not file:raise KeyError("等待动画不存在")
                return self.file(file,True)
            if parts[:2]==["media","job"] and len(parts)==5:
                return self.file(store.preview(store.get(parts[2]),parts[3],parts[4]),True)
            public=(HERE/"public").resolve();target=(public/(path.lstrip("/") or "index.html")).resolve()
            if not target.is_relative_to(public):raise PermissionError("无效文件路径")
            return self.file(target)
        if parts[:2]==["api","jobs"] and len(parts)==4 and parts[3]=="material":
            query=parse_qs(url.query)
            return self.reply(materials.stage(store,parts[2],query.get("part",[""])[0],
                query.get("name",[""])[0],int(self.headers.get("Content-Length","0")),self.rfile),201)
        if path=="/api/opening-material":
            return self.reply(materials.stage_opening(store,parse_qs(url.query).get("name",[""])[0],
                int(self.headers.get("Content-Length","0")),self.rfile),201)
        if path=="/api/upload":
            name=Path(parse_qs(url.query).get("name",[""])[0]).name
            if not name or name.startswith(".") or Path(name).suffix.lower() not in VIDEO_EXT:raise ValueError("请选择视频文件")
            if os.name=="nt" and (Path(name).is_reserved() or any(c in name for c in ':<>?"*|') or len(name)>110):
                name="原片"+Path(name).suffix.lower()
            size=int(self.headers.get("Content-Length","0"))
            if size<=0:raise ValueError("视频文件为空")
            uid=uuid.uuid4().hex;folder=store.uploads/uid;folder.mkdir(mode=0o700);target=folder/name
            try:
                with target.open("xb") as f:
                    remain=size
                    while remain:
                        chunk=self.rfile.read(min(remain,1024*1024))
                        if not chunk:raise ValueError("上传中断")
                        f.write(chunk);remain-=len(chunk)
                return self.reply({"source":"upload:"+uid})
            except BaseException:
                target.unlink(missing_ok=True);folder.rmdir();raise
        n=int(self.headers.get("Content-Length","0"))
        if n<0 or n>400000:raise ValueError("请求太大")
        payload=json.loads(self.rfile.read(n) or b"{}")
        if not isinstance(payload,dict):raise ValueError("请求格式无效")
        if path=="/api/jobs":
            if portal:portal.require({"mode":"rough"} if payload.get("mode")=="rough" else payload)
            return self.reply(store.create(payload),201)
        if parts[:2]==["api","jobs"] and len(parts)==4:return self.reply(store.act(parts[2],parts[3],payload))
        raise KeyError("无此接口")
    def handle_req(self,write):
        try:self.route(write)
        except (BrokenPipeError,ConnectionResetError):pass
        except PermissionError as e:self.reply({"error":str(e)},403)
        except KeyError as e:self.reply({"error":str(e).strip("'")},404)
        except (TypeError,ValueError) as e:self.reply({"error":str(e)},400)
        except Exception as e:self.reply({"error":"本机操作失败："+str(e)},500)
    def do_GET(self):self.handle_req(False)
    def do_HEAD(self):self.handle_req(False)
    def do_POST(self):self.handle_req(True)

def main(portal=None):
    p=argparse.ArgumentParser()
    p.add_argument("--port",type=int,default=4899)
    p.add_argument("--data",type=Path,default=STUDIO/"任务数据")
    p.add_argument("--export",type=Path,default=STUDIO/"发布包")
    a=p.parse_args()
    if sys.platform=="darwin" and not os.getenv("SAIBO_MAC_VERSION"):os.environ["PATH"]=os.pathsep.join([str(Path.home()/".local/bin"),"/opt/homebrew/bin","/usr/local/bin",os.environ.get("PATH","")])
    os.umask(0o077);a.data.mkdir(parents=True,exist_ok=True)
    with (a.data/"server.lock").open("a+") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with ThreadingHTTPServer(("127.0.0.1",a.port),API) as srv:
            memory()
            srv.portal=portal
            if portal:portal.run("check")
            srv.token=secrets.token_urlsafe(32)
            srv.store=Store(a.data,a.export,json.loads((HERE/"catalog.json").read_text()))
            srv.updater=updates.Updater(srv) if portal else None
            print(f"{APP} http://127.0.0.1:{srv.server_port}",flush=True)
            srv.serve_forever()
            if srv.updater and srv.updater.exiting:
                raise SystemExit(77)
if __name__=="__main__":main()
