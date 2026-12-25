"""Doctor video work. One advisory lock across independent local processes.
All counters describe work reported by the worker, never a percentage of the job.
"""
from contextlib import contextmanager
try:
    import fcntl
except ModuleNotFoundError:  # Windows
    from atlas_kit import win_io as fcntl
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time

SLOT=Path(__file__).resolve()
LABELS={
    'waiting':'等待其他渲染完成', 'waiting-atlas':'三维渲染排队中', 'waiting-asr':'等待本机转写资源',
    'check':'核对原片、口播和构图', 'atlas':'三维动画渲染', 'media':'提取素材画面',
    'layers':'绘制字幕和画面图层', 'balance':'校准视频码率', 'mux':'封装画面和声音',
    'verify':'核对帧时刻、色彩和声轨', 'commit':'核对并登记审片结果',
    'handoff':'复核已审片文件', 'review':'原速审片文件已就绪',
}
for n in range(1,6):
    LABELS['encode'+str(n)]=f'第 {n} 遍编码'


def atomic_json(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent,mode='w',encoding='utf8',delete=False) as f:
        tmp=Path(f.name)
        try:
            json.dump(data,f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
            f.close()
            if os.name == "nt":
                fcntl.publish_status(tmp, path)
            else:
                tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


@contextmanager
def heavy_slot(waiting=None):
    # A read-only, stable workbench file can be flocked from all doctor sandboxes.
    # No other project, user preference or background process is touched.
    with SLOT.open('rb') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            if waiting:waiting()
            fcntl.flock(lock,fcntl.LOCK_EX)
        yield


def worker_frames(args, report, *, cwd=None, marker='frame=', total=None, on_frame=None):
    """Keep stderr off the progress pipe. Child failure propagates to the original guards."""
    with tempfile.TemporaryFile(mode='w+b',dir=cwd) as err:
        with subprocess.Popen(list(map(str,args)),cwd=cwd,stdout=subprocess.PIPE,
                              stderr=err,text=True,errors='replace') as proc:
            try:
                for line in proc.stdout:
                    if line.startswith(marker):
                        value=line[len(marker):].strip()
                        if value.isdecimal():
                            n=int(value)
                            if on_frame:on_frame(n)
                            else:report.advance(n)
                            continue
                    if marker!='frame=':print(line.rstrip(),flush=True)
                if proc.wait():
                    err.seek(max(0,err.tell()-1300))
                    detail=err.read().decode('utf8','replace').strip()
                    raise ValueError(f'{args[0]} 处理失败，已保留前一版。{detail[-1000:]}')
                if total is not None:report.advance(total)
            except BaseException:
                if proc.poll() is None:proc.terminate()
                raise


class Report:
    def __init__(self, cache, run):
        self.run=run
        self.dest=cache/'doctor-progress.json'
        self.created=time.monotonic()
        self.steps=[]
        self.stage=None
        self.extra={}
        self.passes=0

    def begin(self, stage, total=None, unit='帧', reused=0):
        self.close()
        self.started=time.monotonic()
        self.stage=stage
        self.total=total or None
        self.done=reused
        self.unit=unit
        self.reused=reused
        self.last=None
        if stage.startswith('encode'):self.passes+=1
        self.emit()

    def advance(self, n, reused=None):
        if self.stage is None:return
        self.done=max(self.done,min(n,self.total) if self.total else n)
        if reused is not None:self.reused=reused
        self.emit()

    def emit(self, status='running'):
        if not self.run:return
        now=time.monotonic()
        if self.last and status=='running' and now-self.last<.45 and self.done!=self.total:return
        self.last=now
        elapsed=now-self.started
        completed=self.done-self.reused
        eta=None
        if self.stage.startswith('encode') and self.total and completed>=8 and elapsed>=3:
            eta=round(elapsed*(self.total-self.done)/completed)
        atomic_json(self.dest,dict(run=self.run,stage=self.stage,done=self.done if self.total else None,
                  total=self.total,unit=self.unit,reused=self.reused,seconds=round(elapsed,3),
                  etaSeconds=eta,status=status,at=time.time()))

    def close(self):
        if self.stage is None:return
        self.steps.append(dict(stage=self.stage,label=LABELS[self.stage],seconds=round(time.monotonic()-self.started,3)))
        self.stage=None

    def finish(self):
        if self.stage:self.emit('done')
        self.close()
        return dict(renderSeconds=round(time.monotonic()-self.created,3),passes=self.passes,
                    steps=self.steps,**self.extra)


def live_step(cache, run):
    """Sanitise tiny status files from the current session. Discard stale project events."""
    if not run or cache.is_symlink() or cache.parent.is_symlink():return None
    latest=None
    for name in ('doctor-progress.json','atlas-progress.json'):
        path=cache/name
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size>4096:continue
            data=json.loads(path.read_bytes())
            if not isinstance(data,dict) or data.get('run')!=run:continue
            stage=data['stage']
            if stage not in LABELS or (name.startswith('atlas') and stage not in ('atlas','waiting-atlas')):continue
            if data.get('status')!='running':continue
            def number(key,default=0):
                v=data.get(key,default)
                if v is None:return None
                if type(v) not in (int,float) or not 0<=v<1e11 or not math.isfinite(v):raise ValueError
                return v
            at=number('at')
            if not at or (latest and at<=latest[0]) or at>time.time()+5:continue
            total=number('total',None)
            done=number('done',None)
            reused=number('reused')
            if total and (not isinstance(total,int) or type(done)!=int or done>total or not 0<=reused<=done):continue
            waiting=stage.startswith('waiting')
            eta=number('etaSeconds',None)
            latest=(at,dict(stage=stage,label=LABELS[stage],waiting=waiting,
                 done=done if total and not waiting else None,total=total if not waiting else None,
                 unit='项' if data.get('unit')=='项' else '帧',reused=int(reused),
                 seconds=round(number('seconds')+max(0,time.time()-at)),etaSeconds=round(eta) if eta and not waiting else None))
        except (OSError,ValueError,KeyError,TypeError,OverflowError,RecursionError):continue
    return latest[1] if latest else None
