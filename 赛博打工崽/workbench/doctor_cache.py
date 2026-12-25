"""Content-addressed PNGs for one doctor's project, never executable input.

The controller keeps the signing key outside the editable video directory. Only
data published by a trusted render child is eligible for a hit. Paths are rebuilt
from the current frame plan, never taken from an old manifest or ffconcat file.
"""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import sys

from doctor_edit import HERE, IMAGE, digest, media_path
from render_slot import atomic_json, worker_frames


def packed(data):
    return json.dumps(data,ensure_ascii=False,sort_keys=True,allow_nan=False,
                      separators=(',',':')).encode('utf8')


def identity(data):
    return hashlib.sha256(packed(data)).hexdigest()


def signed_write(path, data, secret):
    if not secret:raise ValueError('缺少本期本机渲染凭据')
    atomic_json(path,dict(data=data,seal=hmac.digest(secret,packed(data),'sha256').hex()))


def signed_read(path, secret):
    try:
        if not secret or path.is_symlink() or not path.is_file() or path.stat().st_size>64*1024*1024:return {}
        obj=json.loads(path.read_bytes())
        data=obj['data']
        if isinstance(data,dict) and hmac.compare_digest(
                hmac.digest(secret,packed(data),'sha256').hex(),obj['seal']):
            return data
    except (OSError,KeyError,TypeError,ValueError,RecursionError,OverflowError):
        pass
    return {}


def inside(parent, name):
    p=parent/name
    if p.is_symlink():raise ValueError('缓存目录不能是符号链接')
    p.mkdir(exist_ok=True)
    if p.resolve()!=p or not p.is_dir():raise ValueError('请恢复独立的本期缓存目录')
    return p


def runtime():
    """Invalidate on a renderer, browser, system font or codec update."""
    def file_id(path):
        p=Path(path).resolve(strict=True)
        s=p.stat()
        return [str(p),s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]
    code=[HERE/name for name in ('doctor_render.py','doctor_cache.py','doctor_export.py','doctor_edit.py',
                                 'doctor_layers.cjs','doctor_caption.js','doctor_beats.py','doctor_mixed_editorial.py','doctor_structure.py','doctor_inserts.py','doctor_flash.py','render_slot.py')]
    code+=sorted((HERE.parents[1]/'templates/medical-tablet/doctor_camera').glob('*.py'))
    host=[file_id(shutil.which(x)) for x in ('ffmpeg','ffprobe','node')]
    # The controller pins NODE_PATH. Fingerprint the installed Playwright and
    # the real shell binaries without booting an extra Node process per check.
    hosts=[]
    prefix=Path(os.environ.get('CYBERSTUDIO_NODE_MODULES', HERE.parents[1]/'node_modules'))
    for root in (HERE/'node_modules',prefix):
        for rel in ('playwright/package.json','playwright-core/browsers.json','playwright/index.js'):
            p=root/rel
            if p.is_file():hosts.append([file_id(p),digest(p)])
    if os.name=='nt':
        local=Path(os.getenv('LOCALAPPDATA',Path.home()/'AppData/Local'))
        browser_roots=[local/'ms-playwright']
        folders=[Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts',
                 local/'Microsoft/Windows/Fonts']
        fonts=[]
        system=str(sys.getwindowsversion())
    else:
        browser_roots=[Path.home()/'Library/Caches/ms-playwright',Path.home()/'.cache/ms-playwright']
        folders=[Path.home()/'Library/Fonts',Path('/Library/Fonts')]
        fonts=[Path('/System/Library/Fonts/Supplemental/Songti.ttc'),
               Path('/System/Library/Fonts/PingFang.ttc')]
        fonts+=sorted(Path('/System/Library/AssetsV2').glob('com_apple_MobileAsset_Font*/*/AssetData/PingFang.ttc'))
        system=os.uname().version
    custom=os.environ.get('PLAYWRIGHT_BROWSERS_PATH')
    if custom:
        browser_roots.append(prefix/'playwright-core/.local-browsers' if custom=='0' else Path(custom))
    for root in browser_roots:
        for pattern in ('chromium_headless_shell-*/*/chrome-headless-shell*',
                        'chromium_headless_shell-*/*/headless_shell*','chromium-*/*/chrome.exe'):
            for binary in sorted(root.glob(pattern)):
                if binary.is_file():hosts.append(file_id(binary))
    hosts.append(custom)
    # Font registration and fallback can change without a browser or code update.
    for where in folders:
        try:fonts.extend(sorted(f for f in where.iterdir() if f.is_file()))
        except OSError:pass
    return identity([system,sys.version,host,hosts,
                     [[p.name,digest(p)] for p in code],[file_id(f) for f in fonts if f.is_file()]])


def inputs(folder, plan, meta, assets, version):
    originals=['project.json','plan.json','speech.woff']
    if plan.get('insertPolicy'):originals.append('transcript.json')
    if plan.get('framingVersion'):originals.append('camera-observations.json')
    for n in plan.get('sourceNotes',[]):
        p=media_path(folder,n)
        if p.suffix.lower() not in IMAGE or digest(p)!=n.get('sha256'):
            raise ValueError('出处截图与校对时不一致，请检查原件')
        originals.append(str(p.relative_to(folder.resolve())))
    if plan.get('soundPolicy'):
        import doctor_sound,doctor_beats
        plan=doctor_beats.resolved(plan)
        if plan.get('backgroundMusic'):
            path,row=doctor_sound.music_file(plan['backgroundMusic'])
            version=identity([version,row])
        version=identity([version, digest(HERE/'doctor_sound.py'), digest(HERE/'doctor_cues.py'),
                          doctor_sound.fingerprint() if plan.get('soundCues')!=[] else {}])
    hashes={}
    for n in originals:
        f=folder/n
        if f.is_symlink() or not f.is_file():raise ValueError('请恢复本期 '+n)
        hashes[n]=digest(f)
    return dict(files=hashes,assets=assets,source=meta['sourceSha256'],renderer=version)


class FrameStore:
    def __init__(self, root, work, binding, secret, report):
        self.root=root
        self.folder=root.parent.parent
        self.work=work
        self.report=report
        self.secret=secret
        self.binding=binding
        self.index=self.root/'index.json'
        self.previous=signed_read(self.index,secret).get('frames',{})
        self.current={}
        self.groups=[]
        self.media=set()
        self.version=binding['renderer']

    def request(self,file,target,offset,crop,limit,fps,count,camera=False,source_ids=None):
        picture=file.suffix.lower() in IMAGE and not camera
        n=1 if picture else count
        if source_ids is not None and (not camera or offset or len(source_ids)!=n or not n):
            raise ValueError('医生小窗帧与实际原片时钟不一致')
        src=self.binding['source'] if camera else self.binding['assets'][str(file.relative_to(self.folder))]
        group=identity([self.version,src,file.suffix.lower(),offset,crop,limit,fps,camera,source_ids is not None])
        names=['m-'+identity([group,i])+'.png' for i in (source_ids if source_ids is not None else range(n))]
        self.groups.append((names,(file,target,offset,crop,limit,fps,count,camera,source_ids)))
        self.media.update(names)
        return [str(self.root/x) for x in names]

    def hit(self,name):
        if name in self.current:return True
        old=self.previous.get(name)
        p=self.root/name
        if p.is_symlink():
            # A matching file name does not grant access to any link target.
            raise ValueError('发现无效的缓存链接，已保留原有预览')
        if not old or not p.is_file() or p.stat().st_nlink!=1:return False
        if digest(p)!=old:return False
        self.current[name]=old
        return True

    def add(self,name,path):
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink!=1:
            raise ValueError('本次生成的缓存文件缺失或被替换')
        self.current[name]=digest(path)
        path.replace(self.root/name)

    def extract(self,decoder):
        n=len(self.media)
        self.report.begin('media',n)
        reused=done=0
        for names,args in self.groups:
            missing=[]
            for i,name in enumerate(names):
                if name in self.current:continue
                if self.hit(name):
                    reused+=1
                    done+=1
                else:missing.append(i)
            self.report.advance(done,reused)
            if not missing:continue
            files=decoder(*args,wanted=missing,report=self.report,base=done)
            if len(files)!=len(missing):raise ValueError('素材拆帧不完整')
            for i,path in zip(missing,files):self.add(names[i],Path(path))
            done+=len(files)
            self.report.advance(done,reused)
        if done!=n:raise ValueError('素材帧数和本次计划不一致')
        self.report.extra['media']=dict(total=n,reused=reused)

    def layers(self, frames, manifest):
        attrs={k:v for k,v in manifest.items() if k!='font'}
        common=identity([self.version,self.binding['files']['speech.woff'],attrs])
        keys={}
        order=[]
        def frame_hash(path):return self.current[Path(path).name]
        for frame in frames:
            f=dict(frame,items=[dict(item,image=frame_hash(item['image'])) for item in frame['items']])
            if 'camera' in f:f['camera']=frame_hash(f['camera'])
            name='l-'+identity([common,f])+'.png'
            keys.setdefault(name,frame)
            order.append(name)
        total=len(keys)
        self.report.begin('layers',total)
        fresh={}
        reused=0
        for name,frame in keys.items():
            if self.hit(name):
                reused+=1
                self.report.advance(reused,reused)
            else:
                fresh[name]=dict(frame,out=str(self.work/name))
        if fresh:
            control=self.work/'layers.json'
            atomic_json(control,dict(manifest,frames=list(fresh.values()),progress=True))
            worker_frames(['node',HERE/'doctor_layers.cjs',control],self.report,cwd=self.work,
                          marker='DOCTOR_LAYER ',on_frame=lambda i:self.report.advance(reused+i))
            for name,frame in fresh.items():self.add(name,Path(frame['out']))
        self.report.advance(total,reused)
        self.report.extra['layers']=dict(total=total,reused=reused)
        self.report.extra['timelineHash']=identity(order)
        return [self.root/name for name in order]

    def verify(self):
        for name,sha in self.current.items():
            p=self.root/name
            if p.is_symlink() or not p.is_file() or p.stat().st_nlink!=1 or digest(p)!=sha:
                raise ValueError('合成中缓存画面发生变化，已停止交付，请重试')

    def save(self):
        if not self.secret:return
        signed_write(self.index,dict(frames=self.current),self.secret)
        # Only obsolete content-addressed PNGs maintained here. Never touch the
        # original assets, proof, prior preview, diagnostics or a user path.
        for file in self.root.iterdir():
            if (file.name not in self.current and re.fullmatch(r'[ml]-[a-f0-9]{64}\.png',file.name)
                    and not file.is_symlink() and file.is_file()):
                try:file.unlink()
                except OSError:pass
