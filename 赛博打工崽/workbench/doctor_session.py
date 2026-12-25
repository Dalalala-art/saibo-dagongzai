"""One fixed local review channel for an active editable doctor project.
No server endpoint, network access, arbitrary output name or command from a job.
"""
try:
    import fcntl
except ModuleNotFoundError:  # Windows
    from atlas_kit import win_io as fcntl
import json
import os
import re
import secrets
import shutil
import stat
import threading
import time
import uuid

from doctor_cache import inside
from doctor_edit import digest, HERE
from render_slot import atomic_json, SLOT


def cache_key(job_dir):
    # Stored outside video, which is the only job directory visible to the
    # render sandbox. Never emitted on the command line or in task JSON.
    path=job_dir/'.doctor-cache.key'
    try:
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os, "O_BINARY", 0),0o600)
    except FileExistsError:
        fd=(fcntl.open_read(path) if os.name == "nt" else
            os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW))
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size!=32:
                raise ValueError('本项目缓存凭据异常，请先核对文件。')
            return stream.read()
    value=secrets.token_bytes(32)
    with os.fdopen(fd,'wb') as stream:stream.write(value)
    return value


def _request(path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size>2048:return {}
        data=json.loads(path.read_bytes())
        if isinstance(data,dict):return data
    except (OSError, ValueError, RecursionError):pass
    return {}


class ReviewChannel:
    def __init__(self, directory, submit, atlas):
        self.folder=directory
        self.cache=inside(directory,'cache')
        self.submit=submit
        self.run=uuid.uuid4().hex
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.watch,daemon=True)
        self.reviewSeconds=0.
        self.layerSeconds=0.
        self.requested=0
        self.atlas=atlas

    def __enter__(self):
        if self.atlas:
            kit=self.folder/'atlas_kit'
            if kit.is_symlink() or not kit.is_dir():raise ValueError('本次三维工具目录不可用')
            # Retain older project helpers. Only supplement the missing slot adapter.
            batch=kit/'doctor_batch.py'
            if batch.is_symlink() or (kit/'doctor.json').is_symlink():
                raise ValueError('请恢复实际的本期三维工具与队列设置')
            if not batch.exists():shutil.copyfile(HERE/'atlas_kit/doctor_batch.py',batch)
            if os.name == 'nt':
                bridge=kit/'win_io.py'
                if bridge.is_symlink():raise ValueError('本期锁适配器不能使用链接')
                if not bridge.exists():shutil.copyfile(HERE/'atlas_kit/win_io.py',bridge)
            atomic_json(kit/'doctor.json',dict(slot=str(SLOT),run=self.run))
        path=self.cache/'doctor-session.lock'
        if path.is_symlink():raise ValueError('本次工作会话锁不能是符号链接')
        self.guard=path.open('a')
        try:
            fcntl.flock(self.guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
            atomic_json(self.cache/'doctor-session.json',dict(run=self.run,active=True))
            self.thread.start()
            return self
        except BaseException:
            self.guard.close()
            raise

    def __exit__(self,*exc):
        try:
            self.stop.set()
            self.thread.join()
            atomic_json(self.cache/'doctor-session.json',dict(run=self.run,active=False))
        finally:self.guard.close()

    def work_stages(self):
        # Only completed, same-turn batches qualify. These durations are never
        # added to the overall task clock, which also includes parallel work.
        result={}
        if self.layerSeconds:result["layerSeconds"]=round(self.layerSeconds,3)
        if self.atlas:
            data=_request(self.cache/'atlas-progress.json')
            stats=data.get('completed')
            if (data.get('run')==self.run and isinstance(stats,dict)
                    and all(type(stats.get(k))==int and 0<=stats[k]<1e9 for k in ('batches','rendered','reused'))
                    and all(type(stats.get(k)) in (int,float) and 0<=stats[k]<1e9 for k in ('seconds','waiting'))
                    and 0<stats['batches']<=stats['rendered']+stats['reused']):
                result['atlas']={k:stats[k] for k in ('batches','rendered','reused','seconds','waiting')}
        return result

    def watch(self):
        seen=set()
        req=self.cache/'doctor-request.json'
        dest=self.cache/'doctor-response.json'
        while not self.stop.wait(.25):
            data=_request(req)
            token=data.get('request')
            if (data.get('run')!=self.run or not isinstance(token,str)
                    or not re.fullmatch(r'[a-f0-9]{32}',token) or token in seen):continue
            seen.add(token)
            try:
                action=data.get('operation')
                if action not in ('review','layers') or data.get('plan')!=digest(self.folder/'plan.json'):
                    raise ValueError('计划已变化或请求无效，请先按最新计划核对')
                atomic_json(dest,dict(status='accepted',run=self.run,request=token))
                started=time.monotonic()
                try:
                    self.requested+=1
                    self.submit(action)
                    if action=='layers':self.layerSeconds+=time.monotonic()-started
                finally:self.reviewSeconds+=time.monotonic()-started
                atomic_json(dest,dict(status='ready',run=self.run,request=token))
            except Exception as exc:
                atomic_json(dest,dict(status='failed',run=self.run,request=token,error=str(exc)[-1200:]))
