"""Measure upright source frames once at import, concurrently with the existing ASR.
The offline compositor later consumes only the source-bound measurements."""
import array
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile

from . import VERSION, OBSERVATIONS


def _shape(source):
    raw = sp.check_output(['ffprobe','-v','error','-select_streams','V:0','-show_streams',
                           '-of','json',str(source)])
    s = json.loads(raw)['streams'][0]
    w,h = s['width'],s['height']
    rotation = next((m.get('rotation',0) for m in s.get('side_data_list',[])
                     if m.get('side_data_type')=='Display Matrix'),0)
    if rotation%180: w,h = h,w
    factor = min(768/h,960/w,1.)
    return w,h,round(w*factor),round(h*factor),s.get('nb_frames'),s.get('color_transfer')


def _audio(source):
    # Relative speech-band envelope in dB. Never touched by the final mix.
    cmd=['ffmpeg','-nostdin','-v','error','-threads','2','-i',str(source),'-map','0:a:0','-vn',
         '-af','aresample=16000:async=1:first_pts=0,highpass=f=280,lowpass=f=3400',
         '-ac','1','-ar','16000','-f','s16le','-']
    levels = []
    audio = array.array('h',sp.check_output(cmd))
    if sys.byteorder!='little':audio.byteswap()
    windows=[sum(v*v for v in audio[j:j+160]) for j in range(0,len(audio),160)]
    for i,p in enumerate(windows):
        q=windows[min(i+1,len(windows)-1)]
        levels.append(round(10*math.log10(max(1,(p+q)/320)/1073741824),1))
    return levels


def _check_face_tracks(frames, stride):
    """A blink need not cancel a full shot if the face itself stays visible.

    Only corroborate continuously detected, stable rectangles between two
    eye-pair detections. Never fill missing detections, estimate eyelid detail,
    or enable brightness adjustment using an uncertain eye position.
    """
    anchor = None
    for i, row in enumerate(frames):
        if row['people'] != 1 or 'face' not in row or row['delta'][0] > 10:
            anchor = None
            continue
        face = row['face']
        if face[8] < .65:
            continue
        if anchor is not None and 1 < i-anchor <= max(2, 2*stride):
            span = frames[anchor:i+1]
            def close(other):
                return (abs(other[2]-face[2]) < .12*face[2] and
                        abs(other[0]-face[0]) < .12*face[2] and
                        abs(other[5]-face[5]) < .12*face[2])
            if all(close(r['face']) for r in span):
                for middle in span[1:-1]:
                    middle['face'][8] = .54
        anchor = i


def _frames(source,width,height,stride,hdr,duration,luma=None):
    windows=sys.platform=='win32'
    native=Path(__file__).resolve().with_name('observe_cv.py' if windows else 'observe')
    if native.is_symlink() or not native.is_file() or (not windows and not os.access(native,os.X_OK)):
        raise ValueError('缺少工作台本机取景分析器，请恢复对应平台的 doctor_camera 程序后重试。')
    filters=[]
    if hdr in ('arib-std-b67','smpte2084'):
        filters.extend(['zscale=t=linear:npl=100','format=gbrpf32le','zscale=p=bt709',
                        'tonemap=tonemap=mobius:desat=0','zscale=t=bt709:m=bt709:r=tv'])
    filters.append(f'scale={width}:{height}:flags=area')
    cmd=['ffmpeg','-nostdin','-v','error','-xerror','-threads','3','-i',str(source),'-map','0:V:0','-an',
         '-vf',','.join(filters),'-fps_mode','passthrough','-threads','2','-pix_fmt','rgba','-f','rawvideo','-']
    fds=()
    if luma:
        stream,w,h,step=luma
        if windows:
            # Windows subprocesses cannot inherit arbitrary POSIX fds.
            # A private per-run path keeps both FFmpeg outputs on the same decode.
            plane_file=str(stream)
        else:
            fds=(stream.fileno(),)
            plane_file=f'pipe:{stream.fileno()}'
        # A second output on the same decoder avoids a second source read.
        cmd.extend(['-map','0:V:0','-an','-vf',
                    f"select='not(mod(n,{step}))',scale={w}:{h}:flags=area:out_range=pc",
                    '-fps_mode','passthrough','-threads','1','-pix_fmt','gray',
                    '-f','rawvideo',plane_file])
    observer=([sys.executable] if windows else [])+[str(native),str(width),str(height),str(stride)]
    with sp.Popen(cmd,stdout=sp.PIPE,pass_fds=fds) as decoder:
        try:
            result=sp.run(observer,stdin=decoder.stdout,
                          stdout=sp.PIPE,stderr=sp.PIPE,timeout=max(300,duration*12))
            decoder.stdout.close()
            if result.returncode:
                engine='OpenCV' if windows else 'macOS Vision'
                raise ValueError(f'本机人脸与画面检测未完成，请检查 {engine} 后重试。'+
                                 result.stderr.decode('utf8','replace')[-400:])
            if decoder.wait(timeout=30):
                raise ValueError('未完整解码原片用于取景，请检查媒体。')
        except sp.TimeoutExpired:
            raise ValueError('本地构图分析超时，原片和已存的转写保留，可重试。') from None
        finally:
            if decoder.poll() is None: decoder.kill()
    frames=[json.loads(line) for line in result.stdout.splitlines()]
    if not frames or any(v.get('n')!=i for i,v in enumerate(frames)):
        raise ValueError('本机取景分析帧不完整，请重新准备原片。')
    if windows:_check_face_tracks(frames,stride)
    return frames


def prepare(folder,source,sha,fps,duration):
    path=folder/OBSERVATIONS
    if path.is_symlink():raise ValueError('取景数据必须位于当前工程内。')
    if path.is_file():
        raw=path.read_bytes()
        old=json.loads(raw)
        if (old.get('version')==VERSION and old.get('sourceSha256')==sha and
                old.get('frames') and old.get('voiceDb')):
            return hashlib.sha256(raw).hexdigest()
        raise ValueError('取景数据与本次原片不符，请核对原工程。')
    before=source.stat()
    w,h,x,y,count,hdr=_shape(source)
    stride=max(1,min(120,round(fps/6)))
    from . import mixed_camera
    if mixed_camera.capture(folder,hdr):
        # Bound temporary space on long recordings. Sampling is by original
        # display index, not an average frame rate or post-cut timestamp.
        n=int(count) if count not in (None,'N/A') else round(fps*duration)
        budget=300*1024*1024
        # Prefer every display frame for gesture and head safety. Only
        # subsample if even the smallest useful face grid exceeds budget.
        small_h=min(y,320,max(160,int(math.sqrt(.99*budget*h/(max(1,n)*w)))))
        small_w=max(1,round(small_h*w/h))
        step=max(1,math.ceil(n*small_w*small_h/budget))
        if sys.platform=='win32':
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                target=Path(temp)/'plane.gray'
                luma=(target,small_w,small_h,step)
                frames=_frames(source,x,y,stride,hdr,duration,luma)
                with target.open('rb') as plane:
                    mixed_camera.sample(frames,plane,small_w,small_h,step)
        else:
            with tempfile.TemporaryFile(dir=folder) as plane:
                luma=(plane,small_w,small_h,step)
                frames=_frames(source,x,y,stride,hdr,duration,luma)
                mixed_camera.sample(frames,*luma)
    else:
        frames=_frames(source,x,y,stride,hdr,duration)
    if count not in (None,'N/A') and len(frames)!=int(count):
        raise ValueError(f'原片声明 {count} 帧，实际用于取景 {len(frames)} 帧，请检查剪辑预卷。')
    voice=_audio(source)
    after=source.stat()
    if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
        raise ValueError('分析时原片已变化，请核对文件后重试。')
    if not voice:raise ValueError('缺少可用于节奏分析的原声。')
    data=dict(version=VERSION,sourceSha256=sha,display=[w,h],analysisSize=[x,y],stride=stride,
              voiceStep=.01,voiceDb=voice,frames=frames)
    if sys.platform=='win32':data['detector']='opencv-haar'
    raw=json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    with tempfile.NamedTemporaryFile(dir=folder,prefix='.camera-',delete=False) as f:
        tmp=Path(f.name)
        f.write(raw)
    os.replace(tmp,path)
    return hashlib.sha256(raw).hexdigest()
