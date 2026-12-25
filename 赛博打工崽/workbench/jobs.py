"""Durable local job state, isolated revisions, and approved publication packages."""
import copy
import datetime
import json
import materials
import math
import os
from pathlib import Path
import filecmp
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from zipfile import ZipFile, ZIP_STORED

import script_video
import standards
import doctor_edit
import doctor_sound
from doctor_inserts import delivery_note
import doctor_session
import render_slot
import recovery
from production_time import ProductionTime
from runner import HERE, STUDIO, PROJECT, DEFAULT_EFFORT, MODELS, EFFORTS, PARTS, NAMES, FIRST_PUBLISH_TAG, Session, brief, memory, default_settings

VIDEO_EXT={".mp4",".mov",".m4v",".mkv",".avi",".webm",".mts",".m2ts",".mpeg",".mpg"}
UUID_RE=re.compile(r"[0-9a-f]{32}")

def check_material(job,directory):
    if directory.is_symlink() or (directory/"plan.json").is_symlink():
        raise ValueError("请使用本期工程内的文件")
    plan=read(directory/"plan.json")
    if job.get("editMode"):
        doctor_edit.locked(job,plan)
    if job["mode"]=="script":
        if any(plan.get(k)!=job.get(k) for k in ("mode","seconds","referenceVersion")):
            raise ValueError("制作计划与本次时长、模式或参照版本不一致")
        frame=script_video.frame_spec(job)
        if (("aspectRatio" in job and "aspectRatio" not in plan)
                or script_video.frame_spec(plan)!=frame
                or any(plan.get(k)!=frame[k] for k in ("width","height"))):
            raise ValueError(f"制作计划的画幅或尺寸与本次选择的 {frame['label']} 不一致")
        raw=directory/"input.txt"
        if raw.is_symlink() or raw.read_bytes()!=job["script"].encode("utf-8"):
            raise ValueError("本期主题或脚本原文已改变，请核对工程")
    if plan.get("materialStyle")!=job["styles"][0]:
        raise ValueError("本次视频工程未保留所选素材风格")
    if job.get("materialStyleVersion") and plan.get("materialStyleVersion")!=job["materialStyleVersion"]:
        raise ValueError("画风版本与任务不符，请在 plan.json 保留本次的 materialStyleVersion")

def next_settings(part,item,args=None,*,job=None):
    # Old state files record the last model used, not an explicit preference.
    defaults=default_settings(part,(job or {}).get("styles"))
    model,effort=(item["model"],item["effort"]) if item.get("modelOverride") else defaults
    if args:
        model=args.get("model") or model
        if args.get("effort"):
            effort=args["effort"]
        elif model!=defaults[0] and effort=="persistent":
            effort=DEFAULT_EFFORT
        if model not in MODELS or effort not in EFFORTS:raise ValueError("模型或强度无效")
        if effort=="persistent" and (model,effort)!=defaults:
            raise ValueError("Persistent 由工作台仅在新做五种画风素材时自动调用")
    return model,effort

def now():return datetime.datetime.now().astimezone().isoformat(timespec="seconds")

def read(p):return json.loads(p.read_text())

def write(p,data):
    p.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent,encoding="utf8",mode="w",delete=False) as file:
        tmp=Path(file.name)
        try:
            json.dump(data,file,ensure_ascii=False,indent=2)
            file.flush()
            os.fsync(file.fileno())
        except Exception:
            tmp.unlink(missing_ok=True);raise
    tmp.replace(p)

def launch(fn,*args):
    threading.Thread(target=fn,args=args,daemon=True).start()

def publication(file, *, apply_tag_rule=False, legacy_snapshot=False,profile=None):
    """New drafts are strict. A pre-upgrade preview can be read without editing its files."""
    d=read(file)
    if not isinstance(d,dict):
        raise ValueError("发布文本应为一个标题和五个标签")
    if profile:return standards.publication(d,profile)
    title=d.get("title")
    tags=d.get("tags")
    if (not isinstance(title,str) or not 1<=len(title.strip())<=20 or
            re.search(r'[/\\:#＃\x00-\x1f\x7f-\x9f\u2028\u2029]',title) or title.strip() in (".","..")):
        raise ValueError("发布标题须为 1–20 字的单行文字，可作文件名，不含标签")
    title=title.strip()
    if os.name=="nt" and (Path(title).is_reserved() or any(c in title for c in '<>"|?*') or title.endswith('.')):
        raise ValueError("请用中文标点并避开系统保留文件名")
    # Only archived snapshots may contain the previous body and ten tags.
    old=(legacy_snapshot and not apply_tag_rule and isinstance(d.get("body"),str)
         and isinstance(tags,list) and len(tags)==10)
    if not old and set(d)!={"title","tags"}:
        raise ValueError("仅保留 title 和 tags，不写正文或附加说明")
    if not isinstance(tags,list) or (not old and len(tags)!=5) or not all(isinstance(t,str) for t in tags):
        raise ValueError("请提供 5 个不同的发布标签")
    clean=[t.strip().removeprefix("#").strip() for t in tags]
    if len(set(clean))!=len(clean) or any(not t or re.search(r'[#＃\s\x00-\x1f\x7f]',t) for t in clean):
        raise ValueError("标签不能重复、留空或在一项里写多个话题")
    ordered=[FIRST_PUBLISH_TAG]+[t for t in clean if t!=FIRST_PUBLISH_TAG][:4]
    normalized={"title":title,"tags":ordered}
    if apply_tag_rule and d!=normalized:
        write(file,normalized)
    return title,title+"\n\n"+" ".join("#"+tag for tag in ordered)+"\n"

def checked(path,part,profile=None):
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:raise ValueError(f"缺少可用的 {NAMES[part]}")
    if part=="text":return publication(path,apply_tag_rule=True,profile=profile)
    if part=="cover":
        with path.open("rb") as f:data=f.read(24)
        if not (data.startswith(b"\x89PNG\r\n\x1a\n") and len(data)==24 and int.from_bytes(data[16:20],"big")==1080 and int.from_bytes(data[20:24],"big")==1440):raise ValueError("封面须为 1080×1440 PNG")
    if part=="video":
        run=subprocess.run(["ffprobe","-v","error","-show_entries","stream=codec_type:format=duration","-of","json",str(path)],check=True,capture_output=True,text=True)
        info=json.loads(run.stdout)
        if not {"audio","video"}<={s["codec_type"] for s in info["streams"]} or float(info["format"]["duration"])<=0:raise ValueError("视频成片缺少有效的音画轨道")

class Store:
    def __init__(self,root,export,catalog):
        self.root=Path(root).resolve(); self.export=Path(export).resolve()
        self.jobsdir=self.root/"jobs"; self.uploads=self.root/"uploads"
        self.jobsdir.mkdir(parents=True,exist_ok=True); self.uploads.mkdir(parents=True,exist_ok=True)
        self.catalog=catalog; self.lock=threading.RLock(); self.active={}; self.rows={}
        self.changed=threading.Condition(self.lock)
        self.versions={}
        self.clocks={}
        # Only runtime status lives here. Never persist an in-flight counter as a result.
        self.doctor_runs={}
        self.steps={}
        waiting=[]
        for path in self.jobsdir.glob("*/state.json"):
            job=read(path);self.rows[job["id"]]=job
            self.clocks[job["id"]]=ProductionTime(job,path.parent)
            if job["status"] in ("processing","saving"):
                # Only explicit, persisted disconnections can outlive the server.
                # A crash during turn/start or saving leaves the outcome unknown.
                queued=[]
                if (job["status"]=="processing" and job.get("prepared") and not job.get("hidden")
                        and not job.get("historical") and not job.get("cleanupPending")
                        and job.get("mode") in ("script","packaging","fine","rough")
                        and UUID_RE.fullmatch(job["id"]) and path.parent==self.dir(job)
                        and not path.parent.is_symlink() and not path.is_symlink()):
                    queued=[k for k,p in job["parts"].items() if k in PARTS and recovery.valid(p)]
                for k,p in job["parts"].items():
                    if k in queued:
                        waiting.append((job,k,p["reconnect"]))
                    elif p["status"] in ("running","question","reconnecting"):
                        p.pop("reconnect",None)
                        p.pop("cancelRequested",None)
                        if p["status"]=="question" and p.get("question"):continue
                        p.update(status="failed",message="会话中断，可重试")
                if queued or any(p["status"]=="question" for p in job["parts"].values()):
                    self.settle(job)
                else:
                    job.update(status="failed",stage="任务中断",error="工作台已重启。可恢复当前任务，已完成的项目会保留。")
                    self.persist(job)
            if job.get("cleanupPending"):launch(self.background_finish,job)
        for args in waiting:launch(self.resume_when_ready,*args)

    def dir(self,job):return self.jobsdir/job["id"]
    def persist(self,job):
        with self.changed:
            self.clocks[job["id"]].checkpoint(job)
            job["updated"]=now()
            write(self.dir(job)/"state.json",job)
            self.versions[job["id"]]=uuid.uuid4().hex
            self.changed.notify_all()
    def get(self,key):
        if key not in self.rows:raise KeyError("任务不存在")
        return self.rows[key]
    def refresh_step(self,job):
        key=job["id"]
        run=self.doctor_runs.get(key)
        state=job.get("parts",{}).get("video",{}).get("status")
        step=None
        if run and state=="running":
            step=render_slot.live_step(self.dir(job)/"video/cache",run)
        if self.steps.get(key)!=step:
            if step:self.steps[key]=step
            else:self.steps.pop(key,None)
            self.versions[key]=uuid.uuid4().hex
        return step
    def public(self,job):
        with self.lock:
            out=copy.deepcopy(job)
            step=self.refresh_step(job)
            if step:out["parts"]["video"]["processStep"]=step
            out.pop("workTime",None)
            out["productionTime"]=self.clocks[job["id"]].snapshot()
            out["stateVersion"]=self.versions.setdefault(job["id"],uuid.uuid4().hex)
            out.pop("source",None);out.pop("requestId",None)
            out.pop("openingMaterials",None);out.pop("openingFiles",None)
            if out.get("mode")=="script":
                out.setdefault("aspectRatio",script_video.DEFAULT_ASPECT_RATIO)
            for part,p in out["parts"].items():
                if part=="text" and p.get("revision"):
                    # Present legacy revisions in the current format, leaving saved archives untouched.
                    try:
                        _,p["text"]=publication(self.preview(job,part,p["revision"]),legacy_snapshot=True,profile=job.get("standards"))
                    except (OSError,ValueError,KeyError):
                        p.update(text="",url=None,status="failed",message="无法读取发布标题和标签，请重试文本分项")
                p.pop("threadId",None)
                rec=p.pop("reconnect",None)
                if isinstance(rec,dict) and rec.get("id"):p["reconnectId"]=rec["id"]
                p["nextModel"],p["nextEffort"]=next_settings(part,p,job=job)
            return out
    def snapshot(self,key,seen=None):
        with self.changed:
            job=self.get(key)
            self.refresh_step(job)
            if seen and self.versions.get(key)==seen:
                # The page polls every 1.4 s. Wake immediately on progress without
                # copying/transmitting the whole script and its revisions when idle.
                if job["status"] not in ("processing","saving") or not self.changed.wait_for(
                        lambda:self.versions.get(key)!=seen,timeout=1.2):
                    self.refresh_step(job)
                    if self.versions.get(key)==seen:return None
            return self.public(job)
    def all(self):
        with self.lock:return [self.public(j) for j in sorted(self.rows.values(),key=lambda j:j["updated"],reverse=True) if not j.get("hidden")]
    def library(self):
        # The library refreshes active clocks. Do not transmit scripts, histories or media paths.
        fields=("id","title","mode","editMode","priorityOpening","styles","seconds","aspectRatio","created","updated",
                "completed","status","historical")
        with self.lock:
            rows=[]
            for job in sorted(self.rows.values(),key=lambda j:j["updated"],reverse=True):
                if job.get("hidden"):continue
                row={k:job[k] for k in fields if k in job}
                if job.get("mode")=="script":row.setdefault("aspectRatio",script_video.DEFAULT_ASPECT_RATIO)
                row["productionTime"]=self.clocks[job["id"]].snapshot()
                row["waiting"]=any(p["status"]=="question" for p in job["parts"].values())
                if any(p["status"]=="reconnecting" for p in job["parts"].values()):
                    row["reconnecting"]=True
                rows.append(row)
            return rows
    def create(self,data):
        with self.lock:
            mode=data.get("mode")
            standalone=mode=="script"
            rough=mode=="rough"
            if rough:
                # Only the original clip is an input, even for stale clients.
                data={key:data[key] for key in ("mode","source","requestId") if key in data}
                data["styles"]=[]
            priority=data.get("priorityOpening",False)
            if type(priority) is not bool or (standalone and priority):
                raise ValueError("重点素材前置仅用于医生素材，请核对勾选状态")
            opening_ids=materials.opening_ids(data,priority)
            note="" if standalone else data.get("materialNote","")
            if not isinstance(note,str) or len(note)>32000 or "\x00" in note:
                raise ValueError("素材备注请填写不超过 32000 字的文字")
            note=note.strip()
            track=data.get('backgroundMusic')
            if track is not None:
                if standalone or not isinstance(track,str):raise ValueError('背景音乐仅用于医生素材')
                doctor_sound.music_file(track)
            edit=None if standalone or rough else data.get("editMode", self.catalog.get("defaultEditMode","inset"))
            if not standalone and not rough and (not isinstance(edit,str) or edit not in doctor_edit.MODES):
                raise ValueError("请选择字幕下嵌入、硬切素材、医生小窗或混合风格")
            skip_music=data.get("noExtraMusic",False)
            if type(skip_music) is not bool or (skip_music and (edit!="mixed" or track)):
                raise ValueError("仅混合风格可选不另加配乐，不能同时指定曲目")
            styles=data.get("styles",[script_video.DEFAULT_STYLE if standalone else self.catalog["defaultStyle"]])
            if standalone:script,seconds,ratio=script_video.validate(data)
            request_id=data.get("requestId")
            if request_id:
                existing=next((j for j in self.rows.values() if j.get("requestId")==request_id),None)
                if existing:
                    if opening_ids!=existing.get("openingMaterials",[]):
                        raise ValueError("该请求已使用不同的前置素材，请重新提交")
                    if priority!=existing.get("priorityOpening",False):
                        raise ValueError("本次请求的重点素材前置选择不同，请重新提交")
                    if skip_music!=existing.get("noExtraMusic",False):raise ValueError("本次请求的自动配乐选择不同，请重新提交")
                    if track!=existing.get('backgroundMusic'):raise ValueError('本次请求选择的音乐不同，请重新提交')
                    if not standalone and existing.get("editMode") and (edit!=existing["editMode"] or styles!=existing.get("styles")):
                        raise ValueError("该请求已按不同包装或画风提交，请重新发起制作")
                    if not standalone and note!=existing.get("materialNote",""):
                        raise ValueError("同一请求已提交不同的素材备注，请重新发起制作")
                    if mode!=existing.get("mode") or (standalone and
                            (script,seconds,styles,ratio)!=(existing["script"],existing["seconds"],existing["styles"],script_video.frame_spec(existing)["id"])):
                        raise ValueError("同一请求已提交不同内容，请重新发起制作")
                    return self.public(existing)
            if mode not in ("fine","packaging","script","rough"):raise ValueError("请选择制作模式")
            if not rough and (not isinstance(styles,list) or len(styles)!=1 or styles[0] not in [s["id"] for s in self.catalog["styles"]]):raise ValueError("请选择一种已确认的素材风格")
            if standalone and any(s["id"]==styles[0] and s.get("doctorOnly") for s in self.catalog["styles"]):
                raise ValueError("纯网络素材仅用于医生素材，请为主题或脚本选择画风")
            uploaded=False
            if standalone:
                title=script_video.file_title(script)
            else:
                source=data.get("source","")
                if not isinstance(source,str):raise ValueError("请选择一个视频文件")
                uploaded=source.startswith("upload:")
                if uploaded:
                    uid=source[len("upload:"):]
                    if not UUID_RE.fullmatch(uid):raise ValueError("上传标识无效")
                    location=self.uploads/uid
                    files=list(location.glob("*"));source=files[0] if len(files)==1 else ""
                file=Path(source).expanduser()
                if not file.is_absolute() or not file.is_file() or file.suffix.lower() not in VIDEO_EXT:raise ValueError("原片路径无效，请重新导入")
                file=file.resolve()
                title=file.stem
            job={"id":uuid.uuid4().hex,"requestId":request_id,"mode":mode,"styles":styles,"title":title,"created":now(),"updated":now(),
                 "completed":None,"status":"processing","stage":"正在核对原片并提取音轨","progress":None,"error":"","archive":None,"prepared":False,
                 "parts":{name:{"status":"pending","model":model,"effort":effort,"message":"",
                    "question":"","url":None,"history":[],"revision":0} for name in (("video",) if standalone or rough else PARTS)
                    for model,effort in (default_settings(name,styles),)}}
            style={} if rough else next(s for s in self.catalog["styles"] if s["id"]==styles[0])
            if standalone:
                job.update(script=script,seconds=seconds,aspectRatio=ratio,progress=None,stage="正在准备素材")
                if style.get("referenceVersion"):job["referenceVersion"]=style["referenceVersion"]
            elif rough:
                job.update(source=str(file),prepareStage="source")
            else:
                if note:job["materialNote"]=note
                if track:job['backgroundMusic']=track
                if edit=="mixed":
                    job["mixedVersion"]=doctor_edit.MIXED_VERSION
                    job["beatVersion"]=doctor_edit.doctor_beats.VERSION
                    job["mixedRevision"]=doctor_edit.doctor_beats.REVISION
                    if mode=="fine":
                        job["structureVersion"]=doctor_edit.structure.VERSION
                    if skip_music:job["noExtraMusic"]=True
                job.update(source=str(file),editMode=edit,priorityOpening=priority,layoutVersion=doctor_edit.LAYOUT,
                           footagePolicy=doctor_edit.FOOTAGE,soundPolicy=doctor_sound.POLICY,prepareStage="source")
                if style.get("referenceVersion"):job["referenceVersion"]=style["referenceVersion"]
            if style.get("version"):
                job["materialStyleVersion"]=style["version"]
            folder=self.dir(job);folder.mkdir()
            standards.snapshot(self,job,folder)
            with materials.reserve_opening(self,job,opening_ids):
                try:
                    if uploaded:
                        inputdir=folder/"input";inputdir.mkdir()
                        dest=inputdir/file.name;file.rename(dest);job["source"]=str(dest)
                    self.rows[job["id"]]=job
                    self.clocks[job["id"]]=ProductionTime(job,folder,new=True)
                    self.persist(job)
                except BaseException:
                    self.rows.pop(job["id"],None)
                    self.clocks.pop(job["id"],None)
                    if uploaded and job["source"]!=str(file) and not file.exists():dest.rename(file)
                    raise
            if uploaded:
                try:file.parent.rmdir()
                except OSError:pass
            if standalone:self.prepare(job)
            else:launch(self.prepare,job)
            return self.public(job)

    def prepare_audio(self,job,cmd):
        # Parse only our worker's envelope. Keep a bounded diagnostic tail and
        # drain both streams even if ffmpeg or the ASR child emits warnings.
        labels={"load":"正在加载本地转写模型","listen":"正在本地转写口播","timeline":"正在核对时间线"}
        env={**os.environ,"MEDICAL_WORKBENCH":"1","MEDICAL_PROGRESS":"1","MEDICAL_EDIT_MODE":job.get("editMode",""),
             "MEDICAL_MIXED_REVISION":job.get("mixedRevision","")}
        tail=""
        last_position=0
        last_update=0
        with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              text=True,errors="replace",env=env) as process:
            for line in process.stdout:
                if not line.startswith("STUDIO_ASR "):
                    tail=(tail+line)[-1500:]
                    continue
                try:
                    event=json.loads(line.split(" ",1)[1])
                    phase=event["phase"]
                    label=labels[phase]
                    if phase=="listen":
                        duration=float(event["duration"])
                        position=float(event["position"])
                        if not (math.isfinite(duration) and duration>0 and math.isfinite(position)):continue
                        position=min(duration,max(last_position,position))
                except (KeyError,ValueError,TypeError,OverflowError):
                    continue
                moment=time.monotonic()
                if phase=="listen" and last_position and moment-last_update<1:continue
                with self.lock:
                    job.update(prepareStage=phase,stage=label)
                    if phase=="listen":
                        # Audio is one of four milestones. Keep the last point
                        # for successful transcript persistence and timeline checks.
                        job["transcription"]={"duration":duration,"position":position}
                        job["progress"]=min(24,int(25*position/duration)) or None
                        last_position=position
                        last_update=moment
                    elif phase=="timeline":
                        job.pop("transcription",None)
                        job["progress"]=24
                    self.persist(job)
            if process.wait():raise RuntimeError(tail.strip() or "本地转写失败")

    def prepare(self,job):
        began=time.monotonic()
        try:
            target=self.dir(job)/"video"
            if job["mode"]=="script":
                target.mkdir(exist_ok=True)
                if target.is_symlink():raise ValueError("素材目录不能是符号链接")
                write(target/"plan.json",script_video.prepare_input(job,target))
                job.update(prepared=True,prepareSeconds=round(time.monotonic()-began,3))
                self.start(job,"video","")
                return
            if job["mode"]!="rough":memory()
            cmd=[sys.executable,str(PROJECT/"templates/medical-tablet/start.py"),job["source"],str(target),"--doctor","医生","--disclaimer"]
            if job["mode"]=="rough":
                cmd=cmd[:4]+["--rough-only"]
            if job["mode"]=="packaging":cmd+=["--packaging-only"]
            if job.get("editMode") or job["mode"]=="rough":
                def queued():
                    with self.lock:
                        job.update(prepareStage="waiting-asr",stage="等待本机转写资源",progress=None)
                        self.persist(job)
                with render_slot.heavy_slot(queued):
                    if job.get("prepareStage")=="waiting-asr":
                        with self.lock:
                            job.update(prepareStage="starting",stage="正在核对原片并提取音轨")
                            self.persist(job)
                    self.prepare_audio(job,cmd)
            else:self.prepare_audio(job,cmd)
            if job["mode"]=="rough":
                meta=read(target/"project.json")
                if not meta.get("roughOnly") or meta["source"]!=job["source"]:
                    raise ValueError("原片与粗剪工程不符")
                with self.lock:
                    job.pop("prepareStage",None)
                    job.pop("transcription",None)
                    job.update(prepared=True,sourceHash=meta["sourceSha256"],progress=25,
                               prepareSeconds=round(time.monotonic()-began,3))
                    self.start(job,"video","")
                return
            plan=read(target/"plan.json")
            if job.get("editMode"):
                from doctor_export import timeline
                doctor_edit.setup(target,job,plan)
                timeline(job["source"],plan)
            with self.lock:
                plan["materialStyle"]=job["styles"][0]
                version=job.get("materialStyleVersion")
                if version:
                    plan["materialStyleVersion"]=version
                    if version=="cream-knit-20261217" and (PROJECT/"templates/medical-macro/cream-knit/cloth/f0063.jpg").is_file():
                        cloth=PROJECT/"templates/medical-macro/cream-knit/cloth/f0063.jpg"
                        destination=target/"cream-knit.jpg"
                        if not cloth.is_file() or destination.is_symlink():
                            raise ValueError("请检查浅奶黄针织底图和本期工程路径")
                        if not destination.exists():
                            shutil.copy2(cloth,destination)
                write(target/"plan.json",plan)
                job.pop("prepareStage",None)
                job.pop("transcription",None)
                job.update(prepared=True,prepareSeconds=round(time.monotonic()-began,3),
                           progress=25,stage="正在制作视频、封面和发布文本")
                for part in PARTS:self.start(job,part,"")
        except Exception as e:self.fail(job,e)

    def fail(self,job,e):
        with self.lock:job.update(status="failed",stage="处理需要继续",error=str(e));self.persist(job)

    def resume_when_ready(self,job,part,rec):
        # Never hold the store lock while probing the OS, files or an external disk.
        item=job["parts"][part]
        def update(message):
            with self.lock:
                if (item.get("reconnect") is not rec or not recovery.valid(item)
                        or job["status"]!="processing" or job.get("hidden") or job.get("cleanupPending")
                        or self.rows.get(job["id"]) is not job or (job["id"],part) in self.active):
                    return False
                if message and message!=item["message"]:
                    item["message"]=message
                    self.persist(job)
                return True
        try:
            generation=recovery.wait_until_ready(rec,self.dir(job)/part,job.get("source"),update)
            if not generation:return
            with self.lock:
                if not update(None):return
                settings=(item["model"],item["effort"])
                if settings[0] not in MODELS or settings[1] not in EFFORTS:
                    raise ValueError("原模型或强度不可用，已停止自动重连。")
                last=next((h["text"] for h in reversed(item["history"]) if h["role"]=="user"),"")
                # Source and wake generation only live on this worker, never in the public ticket.
                claim=dict(rec,generation=generation,source=job.get("source"))
                self.start(job,part,last,settings,reconnect=claim)
        except Exception as exc:
            with self.lock:
                if update(None):
                    item.pop("reconnect",None)
                    item.update(status="failed",message=str(exc)[:1800])
                    self.settle(job)

    def start(self,job,part,message,settings=None,*,reconnect=None):
        item=job["parts"][part]
        directory=self.dir(job)/part
        if reconnect:
            if directory.is_symlink() or not directory.is_dir():
                raise ValueError("原工程目录不可用，已停止自动重连。")
        else:
            directory.mkdir(exist_ok=True)
            item.pop("timing",None)
            item.pop("modelStage",None)
        previous=(item.copy(),{k:job.get(k) for k in ("status","stage","progress","error")}) if reconnect else None
        item.pop("cancelRequested",None)
        item.pop("reconnect",None)
        model,effort=settings or next_settings(part,item,job=job)
        item.update(model=model,effort=effort,modelOverride=(model,effort)!=default_settings(part,job["styles"]))
        def update(field,value):
            with self.lock:
                if item.get("cancelRequested"):return
                item[field]=value
                if field=="question":item.update(status="question",message="等待你的回复")
                if job["mode"]=="script":job["stage"]=item["message"]
                self.persist(job)
        session=Session(directory,update)
        if reconnect:session.reconnect=reconnect
        self.active[(job["id"],part)]=session
        item.update(status="running",message="正在接回原会话，核对上次进度" if reconnect else "正在连接本机 Codex",question="")
        job.update(status="processing",stage="制作中",error="")
        if job["mode"]=="script":job.update(stage=item["message"],progress=None)
        if job["mode"]=="rough":job.update(stage="正在按原声核对粗剪切点")
        try:
            # Commit the claim before starting a new turn. A failed write must not
            # leave a phantom active worker or issue any model request.
            self.persist(job)
            launch(self.run,job,part,session,message)
        except Exception:
            self.active.pop((job["id"],part),None)
            if previous:
                item.clear();item.update(previous[0]);job.update(previous[1])
            raise

    def settle(self,job):
        states=[p["status"] for p in job["parts"].values()]
        job["progress"]=round((int(job["prepared"])+sum(x=="ready" for x in states))/(1+len(states))*100)
        if job["mode"]=="script" and states!=["ready"]:job["progress"]=None
        if all(s=="ready" for s in states):job.update(status="review",stage="素材可预览" if job["mode"]=="script" else "粗剪视频可预览" if job["mode"]=="rough" else "三项成果可审阅",error="")
        elif any(s=="running" or s=="pending" for s in states):job.update(status="processing",stage="制作中")
        elif "reconnecting" in states:job.update(status="processing",stage="等待自动重连",error="")
        elif "question" in states:job.update(status="review",stage="需要你的确认")
        elif job["parts"]["video"]["status"]=="preview" and all(s in ("ready","preview") for s in states):
            # A first-pass preview can be reviewed alongside revised copy or artwork.
            # Keep it separate from source-verified output eligible for packaging.
            job.update(status="review",stage="首遍预览，未校准码率",progress=None,error="")
        else:job.update(status="failed",stage="请重试未完成的项目",error="；".join(p["message"] for p in job["parts"].values() if p["status"]=="failed"))
        self.persist(job)

    def render_video(self,job,session,operation="final"):
        directory=self.dir(job)/"video"
        if directory.is_symlink():
            raise ValueError("视频工程目录不能是符号链接")
        modern=bool(job.get("editMode"))
        for name in ("project.json","plan.json","speech.woff" if modern else "index.html"):
            file=directory/name
            if file.is_symlink() or not file.is_file():
                raise ValueError(f"视频工程缺少可直接读取的 {name}")
        metadata=read(directory/"project.json")
        if Path(metadata["source"]).resolve(strict=True)!=Path(job["source"]).resolve(strict=True):
            raise ValueError("工程使用的原片与本次导入的文件不一致")
        check_material(job,directory)
        cache=directory/"cache"
        if cache.is_symlink() or (directory/"output.mp4").is_symlink():
            raise ValueError("请将渲染缓存和成片保存在本次视频工程内")
        cache.mkdir(exist_ok=True)
        log=directory/("render.log" if operation=="final" else "review-render.log")
        if log.is_symlink():
            raise ValueError("渲染日志不能是符号链接")
        with self.lock:
            if operation=="final":self.active.pop((job["id"],"video"),None)
            run=self.doctor_runs.get(job["id"])
        label="正在合成"+doctor_edit.MODES[job["editMode"]]+"，按原片参数导出" if modern else "正在渲染视频"
        if operation!="final":label="正在准备本期审片画面"
        session.update("message",label)
        template=PROJECT/"templates/medical-tablet"
        home=Path.home()
        source=Path(job["source"]).resolve()
        read_dirs=[
            directory,template,Path(os.environ.get("LEMO_ROOT",home/"lemo-opuscar")),home/"Library/Caches/ms-playwright",
            home/".cache/ms-playwright",Path(sys.prefix),
            home/".local/bin",home/"Library/Fonts",Path(sys.base_prefix),
        ]
        runtime=Path(os.environ.get("CYBERSTUDIO_NODE_MODULES",PROJECT/"node_modules"))
        if os.environ.get("PLAYWRIGHT_BROWSERS_PATH") not in (None,"","0"):
            read_dirs.append(Path(os.environ["PLAYWRIGHT_BROWSERS_PATH"]))
        if modern:
            read_dirs.extend([HERE/"doctor_cues.py", HERE/"doctor_sound.py", HERE/"doctor_beats.py", HERE/"doctor_mixed_editorial.py", HERE/"doctor_structure.py"])
            if job.get("soundPolicy"):
                media=Path(os.getenv("CYBERSTUDIO_MEDIA_DIR") or HERE)
                read_dirs.extend([media/"doctor_sfx",media/"doctor_bgm"])
            read_dirs.extend([runtime,*(HERE/n for n in ("doctor_render.py","doctor_export.py","doctor_edit.py",
                                                          "doctor_layers.cjs","doctor_caption.js","doctor_inserts.py",
                                                          "render_slot.py","doctor_cache.py","doctor_flash.py"))])
        for executable in ("node","ffmpeg","ffprobe"):
            path=shutil.which(executable)
            if not path:
                raise FileNotFoundError(f"本机渲染缺少 {executable}")
            read_dirs.append(Path(path).resolve().parent)
        quoted=json.dumps
        readable=" ".join(f"(subpath {quoted(str(path.resolve()),ensure_ascii=False)})" for path in read_dirs)
        if modern:readable+=f" (literal {quoted(str(HERE),ensure_ascii=False)})"
        profile=f"""(version 1)
            (allow default)
            (deny file-read-data (subpath {quoted(str(home),ensure_ascii=False)}))
            (allow file-read-data {readable} (literal {quoted(str(source),ensure_ascii=False)}))
            (deny file-write*)
            (allow file-write* (subpath {quoted(str(directory),ensure_ascii=False)}) (literal "/dev/null"))
            (deny network*)
            (allow network-bind (local ip "localhost:*"))
            (allow network-inbound (local ip "localhost:*"))
            (allow network-outbound (remote ip "localhost:*"))
        """
        if os.name=="nt":
            if not modern:raise ValueError("Windows 不运行旧工程中的外部画页脚本")
            # Only dispatch the installed data-driven renderer. Ignore modules in the working directory.
            if any(p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in directory.rglob("*")):
                raise ValueError("工程不支持目录联接或符号链接")
            command=[sys.executable,"-P"]
        else:
            command=["/usr/bin/sandbox-exec","-p",profile,sys.executable]
        envelope=None
        if modern:
            command+=["-B",str(HERE/"doctor_render.py"),"--worker",str(directory)]
            secret=doctor_session.cache_key(self.dir(job))
            envelope=json.dumps(dict(operation=operation,secret=secret.hex(),run=run)).encode()
        else:command+=[str(template/"render.py"),str(directory),"--workers","4"]
        with tempfile.TemporaryDirectory(prefix="runtime-",dir=cache) as temp, log.open("w") as output:
            env={**os.environ,"TMPDIR":temp,"PYTHONDONTWRITEBYTECODE":"1","MEDICAL_PENCIL_DATA_ONLY":"1","MEDICAL_WORKBENCH":"1"}
            if modern:env["NODE_PATH"]=str(runtime)
            if os.name=="nt":
                env={key:env[key] for key in ("SystemRoot","SYSTEMROOT","WINDIR","USERPROFILE","APPDATA","LOCALAPPDATA",
                    "PATH","PATHEXT","COMSPEC","NODE_PATH","PLAYWRIGHT_BROWSERS_PATH","MEDICAL_PENCIL_DATA_ONLY",
                    "MEDICAL_WORKBENCH","CYBERSTUDIO_MEDIA_DIR","CYBERSTUDIO_NODE_MODULES","PYTHONUTF8",
                    "PYTHONIOENCODING","PYTHONDONTWRITEBYTECODE","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS") if key in env}
                env.update(TEMP=temp,TMP=temp,TMPDIR=temp,PYTHONNOUSERSITE="1",PYTHONPATH=os.pathsep.join([str(HERE),str(template)]))
            child=subprocess.run(command,cwd=directory,env=env,input=envelope,stdout=output,stderr=subprocess.STDOUT)
        if child.returncode:
            with log.open("rb") as output:
                output.seek(max(0,log.stat().st_size-1500))
                detail=output.read().decode(errors="replace").strip()
            raise RuntimeError("视频渲染失败："+(detail or f"退出码 {child.returncode}"))
        if operation!="final":session.update("message","审片文件已就绪，正在核对画面和原声")

    def run(self,job,part,session,message):
        item=job["parts"][part];directory=self.dir(job)/part
        standalone=job["mode"]=="script"
        began=time.monotonic()
        timing={}
        interrupted=None
        failure=None
        rec=getattr(session,"reconnect",None)
        channel=None
        try:
            rough=job["mode"]=="rough"
            if standalone:check_material(job,directory)
            if part=="video" and not rough and job["styles"][0]=="medical-atlas":
                kit=directory/"atlas_kit"
                if directory.is_symlink() or kit.is_symlink():
                    raise ValueError("请将本期三维工具保留在实际工程目录内")
                if not kit.exists():
                    # Copy source only, never executable build products or previous project data.
                    with tempfile.TemporaryDirectory(dir=directory) as tmp:
                        staged=Path(tmp)/"kit"
                        shutil.copytree(HERE/"atlas_kit",staged,ignore=shutil.ignore_patterns("__pycache__","*.pyc",".DS_Store"))
                        staged.rename(kit)
            prompt=brief(job,part,directory,self.catalog,message)
            if rec:prompt+=recovery.continuation(part)
            def execute():
                args=(prompt,item["model"],item["effort"],item.get("threadId"))
                if rough or part!="video":return session.run(*args)
                return session.run_video(*args,style=job["styles"][0],script=standalone,
                                         prior=item.get("modelStage") if rec else None)
            if part=="video" and job.get("editMode"):
                channel=doctor_session.ReviewChannel(directory,lambda op:self.render_video(job,session,operation=op),
                                                     job["styles"][0]=="medical-atlas")
                with self.lock:self.doctor_runs[job["id"]]=channel.run
                with channel:
                    result=execute()
                timing["reviewRenderSeconds"]=round(channel.reviewSeconds,3)
                timing["reviewRequests"]=channel.requested
            else:result=execute()
            if part=="video":
                with self.lock:item.pop("modelStage",None)
            timing["sessionSeconds"]=round(time.monotonic()-began,3)
            if item.get("cancelRequested"):return
            answer=result.lstrip("* ")
            modern=part=="video" and job.get("editMode")
            pending=answer.startswith(("制作失败：","制作失败:","待确认：","待确认:"))
            if modern and not pending:
                check_material(job,directory)
            if rough and not pending:
                import rough_export
                with self.lock:
                    self.active.pop((job["id"],part),None)
                    job.update(stage="正在按原片时间线导出粗剪视频")
                session.update("message",job["stage"])
                render_start=time.monotonic()
                with render_slot.heavy_slot(lambda:session.update("message","等待本机导出资源")):
                    source=Path(job["source"])
                    if not source.is_file() or source.is_symlink() or doctor_edit.digest(source)!=job["sourceHash"]:
                        raise ValueError("原片已改变，无法按原转写安全剪切")
                    item["sourceCheck"]=rough_export.render(source,directory)
                timing["renderSeconds"]=round(time.monotonic()-render_start,3)
            if not rough and part=="video" and (answer.startswith(("待渲染：","待渲染:")) or
                                  (modern and not pending and (not item["revision"] or doctor_edit.needs_render(directory)))):
                if standalone:raise ValueError("文字任务须完成素材渲染，请继续制作 output.mp4")
                render_start=time.monotonic()
                self.render_video(job,session)
                timing["renderSeconds"]=round(time.monotonic()-render_start,3)
            if modern and not pending:
                from doctor_export import verify_export
                check_material(job,directory)
                proof=read(directory/"render-proof.json")
                report=proof.get("inserts",{})
                if job.get("insertPolicy") and report.get("policy")!=job["insertPolicy"]:
                    raise ValueError("请先核对医生素材的逐项时长及全片选材后重新合成")
                if (doctor_edit.needs_render(directory)
                    or proof["sourceHash"]!=doctor_edit.digest(Path(job["source"]))
                    or proof["outputHash"]!=doctor_edit.digest(directory/NAMES[part])
                    or proof["editMode"]!=job["editMode"]):
                    raise ValueError("本期素材或计划已变化，请按当前包装重新渲染")
                session.update("message","正在核对分辨率、帧率、色彩、声轨和平均码率")
                check=verify_export(job["source"],read(directory/"plan.json"),directory/NAMES[part])
                if job.get("soundPolicy") and (not check.get('sound')
                        or proof['export'].get('sound')!=check['sound']):
                    raise ValueError('音效审片记录与实际声轨不匹配，请重新合成')
                if report:
                    spans=report["spans"]
                    check["inserts"]=dict(count=len(spans),lines=report["lines"],gaps=report["gaps"],
                                          shortest=min((s["seconds"] for s in spans),default=None))
                if job.get('editMode')=='mixed':
                    mix=report.get('mixed',{})
                    if mix.get('version')!=job.get('mixedVersion') or not mix.get('segments'):
                        raise ValueError('未核到本期逐镜版式，请检查混合风格预检记录')
                    check['inserts']['mixed']=mix
                    if job.get('beatVersion'):
                        beats=report.get('beats',{})
                        if beats.get('version')!=job['beatVersion']:raise ValueError('请核对本期节奏检查与配乐建议')
                        if job.get('mixedRevision') and beats.get('editorial',{}).get('version')!=job['mixedRevision']:
                            raise ValueError('请核对本期口头语与选材复查版本')
                        if job.get('structureVersion'):
                            record=beats.get('structure') or {}
                            if record.get('version')!=job['structureVersion'] or record.get('frames')!=proof['frames']:
                                raise ValueError('请按本期实际剪辑顺序复核结构和成片帧数')
                        check['beats']=beats
                if job.get('footagePolicy'):
                    selection=report.get('selection',{})
                    if selection.get('policy')!=job['footagePolicy'] or not isinstance(selection.get('network'),list):
                        raise ValueError('未核到本期选材和闪切检查结果，请重新预检')
                    check['inserts']['selection']=selection
                if job.get("priorityOpening"):
                    opening=proof.get("opening") or {}
                    if opening.get("first")!=0 or not 0<opening.get("stop",0)<proof["frames"]:
                        raise ValueError("未核到首帧全屏重点素材及切回，请检查首镜并重新合成")
                    check["opening"]=opening
                if proof.get("performance"):
                    check["performance"]=proof["performance"]
                    if channel and "renderSeconds" in timing:
                        check["workStages"]=channel.work_stages()
                    elif item.get("sourceCheck",{}).get("workStages"):
                        check["workStages"]=item["sourceCheck"]["workStages"]
                previous_sources=item.get('sourceCheck',{}).get('inserts',{}).get('selection',{}).get('network',[])
                previous_sound=item.get("sourceCheck",{}).get("sound")
                item["sourceCheck"]=check
            if standalone and not result.lstrip("* ").startswith(("制作失败：","制作失败:","待确认：","待确认:")):
                session.update("message","正在检查画面尺寸、时长和音轨")
                check_material(job,directory)
                clip=directory/NAMES[part]
                script_video.checked_clip(clip,job["seconds"],frame=script_video.frame_spec(job))
                references={HERE/s["reference"] for s in self.catalog["styles"] if s.get("reference")}
                for ref in references.union((HERE/"public/samples").glob("*.mp4")):
                    if ref.is_file() and filecmp.cmp(ref,clip,shallow=False):
                        raise ValueError("输出与工作台样片完全相同，请按本次主题重新制作")
            with self.lock:
                if item.get("cancelRequested"):return
                if result:item["history"].append({"role":"assistant","text":result})
                if result.lstrip("* ").startswith(("制作失败：","制作失败:")):raise ValueError(result)
                if result.lstrip("* ").startswith(("待确认：","待确认:")):
                    item.update(status="question",question=result,message="等待你的确认")
                else:
                    file=directory/NAMES[part]
                    if part=="video" and not standalone and not rough:check_material(job,directory)
                    if (part=="text" and item["revision"] and file.is_file() and not file.is_symlink()
                            and filecmp.cmp(file,self.preview(job,part,item["revision"]),shallow=False)):
                        # A reply with no edits may still reference an archived ten-tag draft.
                        out=publication(file,legacy_snapshot=True,profile=job.get("standards"))
                    else:
                        out=None if standalone else checked(file,part,job.get("standards"))
                    if part=="text":
                        # Keep any local text copy in sync with the same revision used by ZIP.
                        with tempfile.NamedTemporaryFile(dir=directory,mode="w",encoding="utf8",delete=False) as tmp:
                            tmp.write(out[1])
                        Path(tmp.name).replace(directory/"发布文案.txt")
                    # The same film can now have different rights evidence. Archive new
                    # source records separately and never overwrite an earlier package.
                    new_credits=False
                    if part=="video" and job.get("footagePolicy"):
                        sources=item['sourceCheck']['inserts']['selection']['network']
                        new_credits=previous_sources!=sources
                        item['selectionHash']=proof['outputHash']
                        if job.get('soundPolicy'):
                            new_credits=new_credits or previous_sound!=check['sound']
                            item['soundHash']=doctor_sound.receipt_hash(item['selectionHash'],check['sound'])
                    if item["revision"] and not new_credits and filecmp.cmp(file,self.preview(job,part,item["revision"]),shallow=False):
                        item.update(status="ready",message="沿用当前版本，回复已写入对话",question="")
                        return
                    rev=item["revision"]+1
                    snap=self.dir(job)/"previews"/part/str(rev);snap.mkdir(parents=True,exist_ok=True)
                    # Copies remain independent when a subsequent turn edits its live file in place.
                    shutil.copy2(file,snap/file.name)
                    if part=="text":
                        job["title"],item["text"]=out
                    item.update(status="ready",message="可预览",revision=rev,url=f"/media/job/{job['id']}/{part}/{rev}")
        except (recovery.Disconnected,recovery.Busy) as e:
            interrupted=e
        except Exception as e:
            failure=str(e)[:1800]
        finally:
            with self.lock:
                key=(job["id"],part)
                owner=self.active.get(key)
                if channel and self.doctor_runs.get(job["id"])==channel.run:
                    self.doctor_runs.pop(job["id"],None)
                    self.steps.pop(job["id"],None)
                prior=item.get("timing",{}).get("totalSeconds",0) if rec else 0
                previous_stages=item.get("timing",{}).get("modelStages",[]) if rec else []
                if previous_stages:
                    session.metrics["modelStages"]=previous_stages+session.metrics.get("modelStages",[])
                if not interrupted:item.pop("modelStage",None)
                item["timing"]={**getattr(session,"metrics",{}),**timing,"totalSeconds":round(prior+time.monotonic()-began,3)}
                if item.pop("cancelRequested",False):
                    item.update(status="failed",question="",message="已取消制作，可重试")
                elif failure is not None and (item["status"]!="question" or not item.get("question")):
                    item.update(status="failed",message=failure,question="")
                elif interrupted and owner is session and item["status"]=="running" and not job.get("hidden"):
                    recovery.queue_interruption(item,interrupted,session,rec)
                if owner is session:self.active.pop(key)
                self.settle(job)
                if interrupted and owner is session and recovery.valid(item):
                    launch(self.resume_when_ready,job,part,item["reconnect"])

    def act(self,key,action,args):
        with self.lock:
            job=self.get(key)
            # Imported archives predate mode. Library actions do not need a production mode.
            if action=="delete":
                if job["status"] not in ("saved","finished","failed"):
                    raise ValueError("制作中的任务不能删除记录")
                if not job.get("hidden"):
                    # Publish the change to readers only after the atomic write succeeds.
                    updated={**job,"hidden":True}
                    self.persist(updated)
                    job.update(updated)
                return self.public(job)
            standalone=job.get("mode")=="script"
            if not job.get("mode") and action!="open-folder":
                raise ValueError("历史导入项目仅支持查看、打开本地文件夹和删除记录")
            if action=="stop-reconnect":
                part=args.get("part")
                if part not in job["parts"]:raise ValueError("无效项目")
                item=job["parts"][part]
                if not recovery.valid(item) or args.get("reconnectId")!=item["reconnect"]["id"]:
                    raise ValueError("重连状态已更新，请查看最新进度")
                original=item.copy()
                previous={k:job[k] for k in ("status","stage","progress","error")}
                try:
                    item.pop("reconnect")
                    item.update(status="failed",message=recovery.STOPPED)
                    self.settle(job)
                except Exception:
                    item.update(original);job.update(previous)
                    raise
            elif action=="cancel":
                if not standalone:raise ValueError("此操作只适用于文字制片")
                item=job["parts"]["video"]
                session=self.active.get((key,"video"))
                if session and item["status"] in ("running","question"):
                    item.update(status="running",question="",cancelRequested=True,message="正在取消制作")
                    job.update(status="processing",stage=item["message"])
                    self.persist(job)
                    session.cancel()
                elif item["status"] in ("question","reconnecting"):
                    item.pop("reconnect",None)
                    item.update(status="failed",question="",message="已取消制作，可重试")
                    self.settle(job)
                else:raise ValueError("当前没有正在制作的素材")
            elif action=="revise":
                if job["mode"]=="rough" and args.get("materials"):raise ValueError("仅粗剪不能补充素材")
                part=args.get("part");message=args.get("message")
                if part not in job["parts"] or not isinstance(message,str) or (not message.strip() and not args.get("materials")) or len(message)>32000:raise ValueError("请填写有效分项的修改意见")
                p=job["parts"][part]
                if p["status"]=="reconnecting":raise ValueError("正在等待自动重连，可在接回后补充修改意见")
                if p.get("cancelRequested"):raise ValueError("正在取消，请稍后重试")
                if job.get("cleanupPending"):raise ValueError("正在整理刚保存的工程，请稍后继续修改")
                if job["status"]=="saving" or not job["prepared"]:raise ValueError("当前阶段暂不能修改")
                settings=next_settings(part,p,args,job=job)
                with materials.bind(self,job,part,args,message) as message:
                    if p["status"]=="question" and (key,part) in self.active:
                        self.active[(key,part)].respond(message)
                        p.update(status="running",question="",message="已回复，制作继续")
                        if standalone:job.update(stage=p["message"])
                        p["history"].append({"role":"user","text":message});self.persist(job)
                    elif p["status"]=="running":
                        session=self.active.get((key,part))
                        if session is None:
                            raise ValueError("视频正在渲染，请在预览就绪后修改")
                        session.steer(message)
                        p["history"].append({"role":"user","text":message});self.persist(job)
                    else:
                        p["history"].append({"role":"user","text":message})
                        self.start(job,part,message,settings)
            elif action=="retry":
                if job["status"] in ("saved","saving","finished"):raise ValueError("任务已进入保存阶段")
                wanted=args.get("part")
                if wanted is not None and wanted not in job["parts"]:raise ValueError("无效项目")
                if not job["prepared"]:
                    if job["status"]!="failed":raise ValueError("任务已在运行")
                    job.update(status="processing",stage="重新准备素材" if standalone else "重新核对原片和音轨",
                               error="",progress=None,runStarted=now())
                    job.pop("transcription",None)
                    if not standalone:job["prepareStage"]="source"
                    self.persist(job)
                    if standalone:self.prepare(job)
                    else:launch(self.prepare,job)
                else:
                    todo=[k for k,p in job["parts"].items() if p["status"] in ("failed","pending") and (not wanted or wanted==k)]
                    for k in todo:
                        last=next((h["text"] for h in reversed(job["parts"][k]["history"]) if h["role"]=="user"),"")
                        self.start(job,k,last,next_settings(k,job["parts"][k],args if wanted else None,job=job))
                    if not todo and all(p["status"]=="ready" for p in job["parts"].values()): self.settle(job)
            elif action=="save":
                if job["status"] not in ("saving","saved","finished"):
                    if job["status"]!="review" or any(p["status"]!="ready" for p in job["parts"].values()):raise ValueError("素材就绪后才能保存" if standalone else "粗剪视频就绪后才能保存" if job["mode"]=="rough" else "三项成果就绪后才能保存")
                    job.update(status="saving",stage="正在保存素材" if standalone else "正在保存粗剪视频" if job["mode"]=="rough" else "正在打包",progress=0,error="");self.persist(job);launch(self.save,job)
            elif action=="open-folder":
                if job["status"] not in ("saved","finished") or not job.get("archive"):raise ValueError("请先保存")
                if os.name=="nt":os.startfile(str(Path(job["archive"]).parent))
                else:subprocess.run(["/usr/bin/open",str(Path(job["archive"]).parent)],check=True)
            elif action=="finish":
                if job["status"]=="saved" or (job["status"]=="finished" and job.get("cleanupError")):
                    if not Path(job["archive"]).is_file():raise ValueError("已保存文件不在原位置，请先找回文件")
                    job.update(status="finished",stage="已完成",cleanupPending=True,cleanupError="")
                    self.persist(job);launch(self.background_finish,job)
                elif job["status"]!="finished":raise ValueError("请先保存")
            else:raise ValueError("未知操作")
            return self.public(job)

    def preview(self,job,part,rev):
        if part not in job["parts"] or not re.fullmatch(r"[1-9][0-9]{0,6}",str(rev)):raise KeyError("预览不存在")
        return self.dir(job)/"previews"/part/str(rev)/NAMES[part]

    def save(self,job):
        began=time.monotonic()
        try:
            if job["mode"] in ("script","rough"):
                rev=job["parts"]["video"]["revision"]
                src=self.preview(job,"video",rev)
                title=script_video.file_title(job["script"]) if job["mode"]=="script" else script_video.file_title(job["title"])+" · 粗剪"
                target=self.export/(title+" · "+job["id"][:8]+" · "+str(rev))
                target.mkdir(parents=True,exist_ok=True)
                if target.is_symlink() or src.is_symlink():raise ValueError("请使用本期实际文件和目录")
                archive=target/(title+".mp4")
                with tempfile.NamedTemporaryFile(dir=target,suffix=".partial",delete=False) as f:tmp=Path(f.name)
                try:
                    shutil.copyfile(src,tmp)
                    if job["mode"]=="rough":checked(tmp,"video")
                    else:script_video.checked_clip(tmp,job["seconds"],frame=script_video.frame_spec(job))
                    if not filecmp.cmp(src,tmp,shallow=False):raise ValueError("保存内容和预览不一致")
                    os.replace(tmp,archive)
                finally:tmp.unlink(missing_ok=True)
                with self.lock:
                    job.update(status="saved",stage="保存成功",completed=now(),progress=100,archive=str(archive),error="",
                               saveSeconds=round(time.monotonic()-began,3))
                    self.persist(job)
                return
            paths={p:self.preview(job,p,job["parts"][p]["revision"]) for p in PARTS}
            title,content=publication(paths["text"],legacy_snapshot=True,profile=job.get("standards"))
            # Keep the complete title in the text and ZIP, even on short path filesystems.
            stem=title if len(title.encode("utf-8"))<=180 and len(title)<=64 else title[:52].rstrip(" .")+"…"
            note=''
            sound_note=''
            if job.get("footagePolicy"):
                video=job['parts']['video']
                selection=video.get('sourceCheck',{}).get('inserts',{}).get('selection',{})
                if (selection.get('policy')!=job['footagePolicy'] or not isinstance(selection.get('network'),list)
                        or video.get('selectionHash')!=doctor_edit.digest(paths['video'])):
                    raise ValueError('该版画面与选材记录不对应，请核对后再保存')
                note=delivery_note(selection)
                if job.get('soundPolicy'):
                    report=video['sourceCheck'].get('sound',{})
                    if (report.get('policy')!=job['soundPolicy'] or not isinstance(report.get('events'),list)
                        or (report['events'] and report.get('verified') is not True)
                        or video.get('soundHash')!=doctor_sound.receipt_hash(video['selectionHash'],report)):
                        raise ValueError('本版视频与音效来源记录不匹配，请重新核对')
                    sound_note=doctor_sound.delivery_note(report)
            self.export.mkdir(parents=True,exist_ok=True)
            # Each job owns one output directory; identical release titles can coexist.
            revkey="-".join(str(job["parts"][part]["revision"]) for part in PARTS)
            target=self.export/(stem+" · "+job["id"][:8]+" · "+revkey)
            if (target/(stem+".zip")).exists() and not job.get("standards") and "body" in read(paths["text"]):
                target=target.with_name(target.name+" · 五标签")
            target.mkdir(exist_ok=True)
            archive=target/(stem+".zip")
            with tempfile.NamedTemporaryFile(dir=target,suffix=".partial",delete=False) as f:tmp=Path(f.name)
            try:
                with ZipFile(tmp,"w",ZIP_STORED,allowZip64=True) as z:
                    z.write(paths["video"],title+".mp4")
                    z.write(paths["cover"],title+".png")
                    z.writestr("发布文案.txt",content)
                    if note:z.writestr("网络素材来源与许可.txt",note)
                    if sound_note:z.writestr("音效来源与许可.txt",sound_note)
                with ZipFile(tmp) as z:
                    if z.testzip() is not None:raise ValueError("压缩包校验失败")
                os.replace(tmp,archive)
            finally:tmp.unlink(missing_ok=True)
            with self.lock:
                job.update(status="saved",stage="保存成功",completed=now(),progress=100,archive=str(archive),error="",
                           saveSeconds=round(time.monotonic()-began,3))
                self.persist(job)
        except Exception as e:
            with self.lock:job.update(status="review",stage="保存失败，可以重试",error=str(e));self.persist(job)

    def background_finish(self,job):
        try:
            self.finish(job)
        except Exception as exc:
            with self.lock:job["cleanupError"]=str(exc)
        finally:
            with self.lock:job["cleanupPending"]=False;self.persist(job)

    def finish(self,job):
        folder=self.dir(job)
        if not Path(job["archive"]).is_file():raise ValueError("已保存文件不在原位置，请先找回文件")
        # Only discard workbench-managed superseded snapshots. Model-produced project dependencies stay editable.
        for part,p in job["parts"].items():
            branch=folder/"previews"/part
            for old in branch.iterdir():
                if old.is_dir() and not old.is_symlink() and old.name.isdigit() and old.name!=str(p["revision"]):shutil.rmtree(old)
        if job["mode"] in ("script","rough"):
            write(folder/"修改记录.json",[{"part":"video","feedback":msg["text"]}
                  for msg in job["parts"]["video"]["history"] if msg["role"]=="user"])
            return
        cache=folder/"video"/"cache"
        # These specific names are recreated by the stock renderer; arbitrary user assets are retained.
        if cache.is_dir() and not cache.is_symlink():
            for name in ["camera",*(f.name for f in cache.glob("render-*") if f.is_dir())]:
                path=cache/name
                if path.is_symlink():continue
                if path.is_dir():shutil.rmtree(path)
                elif path.is_file():path.unlink()
        for old in (folder/"video").glob("output-v*.mp4"):
            if re.fullmatch(r"output-v[0-9]+\.mp4",old.name) and old.is_file() and not old.is_symlink():
                old.unlink()
        prior=[]
        for part,p in job["parts"].items():
            for msg in p["history"]:
                if msg["role"]=="user":prior.append({"part":part,"feedback":msg["text"]})
        write(folder/"修改记录.json",prior)
        stable=[r for r in prior if re.search(r"以后|今后|默认|记住|后续每",r["feedback"])
                and not re.search(r"不确定|再考虑|要不要|是否|[？?]",r["feedback"])]
        if stable:
            with self.lock:
                dest=Path(os.getenv("SAIBO_HOME") or STUDIO)/"审片沉淀.md";mark=f"<!-- archive {Path(job['archive']).parent.name} -->"
                old=dest.read_text() if dest.exists() else "# 医生项目长期审片规则\n"
                if mark not in old:
                    new=old+"\n"+mark+"\n"+f"## {now()[:10]} · {job['title']}\n\n"
                    new+="\n".join(f"- {r['part']} · {r['feedback']}" for r in stable)+"\n"
                    with tempfile.NamedTemporaryFile(dir=dest.parent,mode="w",encoding="utf-8",delete=False) as f:
                        f.write(new); path=Path(f.name)
                    path.replace(dest)
