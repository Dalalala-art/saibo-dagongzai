"""Local doctor SFX. Work in original stream samples, with edits on video PTS boundaries."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess

from doctor_cues import POLICY, SOUNDS, schedule, beat_mode, mixed_revision, reordered_audio

BANK = Path(os.environ.get("CYBERSTUDIO_MEDIA_DIR") or Path(__file__).resolve().parent) / "doctor_sfx"
CODECS = {"aac", "pcm_s16le", "pcm_s24le", "alac", "mp3", "ac3"}



MUSIC = BANK.with_name('doctor_bgm')

def _catalog(root, extension):
    """Only use indexed local media. Missing libraries are optional, malformed ones fail."""
    index=root/'index.json'
    if root.is_symlink() or index.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError(f'请检查 {root.name}，素材库和索引不能使用软链接')
    if not index.exists():return {}
    if not index.is_file():raise ValueError(f'请检查 {root.name}/index.json')
    try:
        rows=json.loads(index.read_bytes())
    except (ValueError,OSError) as exc:
        raise ValueError(f'{root.name}/index.json 无法读取，请检查编码和 JSON 格式') from exc
    if not isinstance(rows,dict):raise ValueError(f'{root.name}/index.json 应为对象')
    present={}
    for key,spec in rows.items():
        if (not key.strip() or key in ('.','..','__no_music__') or Path(key).name!=key
                or any(ord(c)<32 or c==chr(92) for c in key) or not isinstance(spec,dict)
                or spec.get('file')!=key+extension or (extension=='.wav' and key not in SOUNDS)):
            raise ValueError(f'请核对 {root.name}/index.json 的键与文件名')
        file=root/spec['file']
        if file.is_symlink():raise ValueError(f'{root.name} 不支持软链接')
        if not file.is_file() or not file.stat().st_size:continue
        if (not isinstance(spec.get('source'),str) or not spec['source'].strip()
                or not isinstance(spec.get('sha256'),str) or not re.fullmatch('[a-f0-9]{64}',spec['sha256'])):
            raise ValueError(f'请在 {root.name}/index.json 核准 {key} 的来源与 SHA256')
        if extension=='.wav':
            offset=spec.get('offset')
            if (type(spec.get('review'))!=bool or not isinstance(spec.get('name'),str)
                    or not spec['name'].strip() or type(offset) not in (int,float)
                    or not math.isfinite(offset) or offset<0):
                raise ValueError(f'请核对 {key} 音效的 name、review 和 offset')
        present[key]=spec
    return present

def music_catalog():
    return _catalog(MUSIC,'.mp3')

def effect_catalog():
    return _catalog(BANK,'.wav')

def music_file(name):
    record=music_catalog().get(name) if isinstance(name,str) else None
    if not record or record.get('file')!=name+'.mp3' or Path(name).name!=name:
        raise ValueError('未找到指定配乐，请核对 doctor_bgm 文件与 index.json')
    path=MUSIC/record['file']
    if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=record['sha256']:
        raise ValueError('配乐与本机收录版本不符，请恢复原曲')
    return path,record

def _music_start(src, hz):
    """Skip only the silent encoder/track leader. Keep quiet musical attacks."""
    import numpy as np
    peaks = np.max(np.abs(src[:3*hz]),axis=1)
    active = np.flatnonzero(peaks > .002)
    if not len(active):
        return 0
    return max(0,int(active[0])-round(.0015*hz))


def _spoken_priorities(plan, spans, hz, start, end):
    """Protect actions and limits. Caption times are source seconds, not mix seconds."""
    from doctor_beats import ADVICE
    priorities=[]
    for line in plan.get('captions',()):
        text=line['text']
        if not (ADVICE.search(text) or re.search(
                r'不一定|不代表|未经|不能|切忌|千万别|不要|并不|禁止|并非|务必|急救|避免|慎用|毫克|毫升|[0-9]分钟',text)):
            continue
        for low,high,origin,left,right in spans:
            if line['start']>=high or line['end']<=low:
                continue
            a=max(start,left,origin+round((line['start']-low)*hz))
            b=min(end,right,origin+round((line['end']-low)*hz))
            if a<b:
                priorities.append(((a-start)/hz,(b-start)/hz))
    return priorities


def _balance(voice, grid, hz, music, effects):
    """Use the dry voice for level decisions. Accents must not turn the bed up."""
    import numpy as np
    t = grid/hz
    # Estimate the usual speech level without counting breaths or peaks.
    floor = max(-53,float(np.percentile(voice,80))-13)
    spoken = voice[voice>floor]
    reference = float(np.median(spoken)) if len(spoken) else -37.
    target = np.full(len(t), np.clip(reference-16,-50,-33))
    if music.get('first',0)==0:
        # A modest opening lift, never bringing a whisper up to normal speech.
        target += np.interp(t,[0,.65,2.2,4.5],[3.5,3,1.6,0])
    target = np.minimum(target+music['gain'], np.clip(voice-11,-51,-28))
    # Only the newly added music moves. Keep the voice intact through pauses.
    dip = np.clip((voice-reference-1)*.55,0,2.2)
    for a,b in music.get('speechWindows',()):
        lo,hi=np.searchsorted(t,[a-.16,b+.36])
        cue=np.interp(t[lo:hi],[a-.16,a,b,b+.36],[0,2,2,0])
        np.maximum(dip[lo:hi],cue,out=dip[lo:hi])
    hits = 0
    start = music.get('first',0)
    for left,right,fx in effects:
        if right<=start or left>=start+music['sampleCount']:
            continue
        peak = (left-start+int(np.argmax(np.max(np.abs(fx),axis=1))))/hz
        lo,hi = np.searchsorted(t,[peak-.09,peak+.35])
        if hi<=lo:
            continue
        hits += 1
        envelope = np.interp(t[lo:hi]-peak,[-.09,-.01,.075,.35],[0,2.4,2.4,0])
        np.maximum(dip[lo:hi],envelope,out=dip[lo:hi])
    music.update(duckEvents=hits,voiceReferenceDb=round(reference,2))
    return target - dip


def music_mix(track, original, hz, channels, level, *, edges=(.095,1.22),
              adaptive=None, effects=()):
    import numpy as np
    src=_decode(music_file(track)[0],0,hz,channels)
    # Void: loop the light intro on a phrase boundary, before the kick.
    end=round(28.1*hz) if track=='void' else len(src)
    if adaptive is not None:
        lead=_music_start(src,hz)
        src=src[lead:]
        end-=lead
        adaptive.update(songIn=round(lead/hz,6),sampleCount=len(original))
    loop=round(854582*hz/44100) if track=='void' else end-round(1.4*hz)
    if not 2*hz<loop<=end<=len(src):raise ValueError('配乐有效片段过短')
    size=len(original)
    bed=np.empty_like(original)
    n=min(size,end)
    bed[:n]=src[:n]
    cross=min(round(.55*hz),end-loop)
    ramp=.5-.5*np.cos(np.linspace(0,np.pi,cross))[:,None]
    while n<size:
        q=end-loop
        bed[n-cross:n]=bed[n-cross:n]*(1-ramp)+src[q-cross:q]*ramp
        count=min(size-n,loop)
        bed[n:n+count]=src[q:q+count]
        n+=count
    # Follow phrases, keeping quiet breaths below the spoken level.
    hop=max(1,round(.02*hz))
    grid=np.arange(0,size,hop)
    span=np.diff(np.r_[grid,size])
    def loudness(samples):
        energy=np.add.reduceat(np.mean(samples*samples,axis=1),grid)/span
        win=np.hanning(131);win/=win.sum()
        return 10*np.log10(1e-10+np.convolve(np.pad(energy,65,mode='edge'),win,'valid'))
    if adaptive is None:
        target=np.clip(loudness(original)-18,-43,-35)+level
    else:
        start=adaptive.get('first',0)
        dry=original.copy()
        for a,b,fx in effects:
            lo,hi=max(start,a),min(start+size,b)
            if hi>lo:
                dry[lo-start:hi-start]-=fx[lo-a:hi-a]
        target=_balance(loudness(dry),grid,hz,adaptive,effects)
        del dry
    gain=np.clip(target-loudness(bed),-48,0)
    bed*=np.power(10,np.interp(np.arange(size),grid,gain)/20)[:,None]
    for tail,seconds in [(False,edges[0]),(True,edges[1])]:
        length=min(round(hz*seconds),size//2)
        if length:
            fade=.5-.5*np.cos(np.linspace(0,np.pi,length))[:,None]
            if tail:bed[-length:]*=fade[::-1]
            else:bed[:length]*=fade
    _level(original,bed,hz)
    if not np.isfinite(bed).all() or np.max(abs(bed))<1e-5:raise ValueError('配乐为空，请检查曲库')
    if adaptive is not None:
        # Report measurements from the processed stem, not the nominal fade.
        first=np.flatnonzero(np.max(np.abs(bed[:hz]),axis=1)>.001)
        adaptive.update(firstSignalMs=round(1000*int(first[0])/hz,2) if len(first) else None,
                        firstHalfSecondDb=round(10*math.log10(float(np.mean(bed[:hz//2]**2))+1e-10),2))
    return bed

def fingerprint():
    """Bind the local, private bank to this review. No filenames from a job."""
    bank=effect_catalog()
    if not bank:return {}
    files=[BANK/'index.json', *(BANK/bank[key]['file'] for key in sorted(bank))]
    if any(f.is_symlink() or not f.is_file() for f in files):
        raise ValueError("医生音效库有缺失或异常链接")
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def _music_window(plan, clock):
    """Map the one approved range to the audio track after frame-accurate edits."""
    requested=plan['musicRange']
    reordered=reordered_audio(plan)
    if (not isinstance(requested,list) or len(requested)!=2 or
            not all(type(v) in (float,int) and 0<=v<=float(clock.source_span)+.001
                    for v in requested) or (not reordered and requested[0]>=requested[1])):
        raise ValueError('musicRange 请按成片先后填写两个有效原片时码' if reordered else
                         'musicRange 请填原片范围内递增的两个秒数 [开始,结束]')
    if reordered:
        # Two source anchors, not a source-time mask. A middle clip outside
        # both anchors still has a continuous bed at its new position.
        lefts=[i for i,(a,b) in enumerate(plan['ranges']) if a<=requested[0]<b]
        rights=[i for i,(a,b) in enumerate(plan['ranges']) if a<requested[1]<=b]
        if len(lefts)!=1 or len(rights)!=1 or lefts[0]>rights[0]:
            raise ValueError('musicRange 的入点和出点须按成片先后落在保留原声内')
        first,last=lefts[0],rights[0]
    a=clock.audio[0]
    hz=int(a['sample_rate'])
    delay=round((float(a.get('start_time',0))-float(clock.video.get('start_time',0)))*hz) if clock.whole else 0
    size=round(float(a['duration'])*hz) if clock.whole and a.get('duration') else round(clock.duration*clock.tick*hz)
    kept=[]
    elapsed=0
    for i,(lo,hi) in enumerate(clock.cuts):
        begin,end=(clock.points[j]*clock.tick for j in (lo,hi))
        sa,sb=round(begin*hz),round(end*hz)
        if reordered and not first<=i<=last:
            elapsed+=sb-sa
            continue
        left=max(sa,round(requested[0]*hz)) if not reordered or i==first else sa
        right=min(sb,round(requested[1]*hz)) if not reordered or i==last else sb
        if reordered and i==last and requested[1]==plan['ranges'][last][1]:
            right=sb  # The requested cut was rounded to a video frame boundary.
        if reordered and left>=right:
            raise ValueError('musicRange 锚点未覆盖实际保留帧，请重新核准配乐时段')
        offset=elapsed-sa-delay
        start=max(0,left+offset)
        stop=min(size,right+offset)
        if stop>start:
            kept.append((start,stop,[(start-offset)/hz,(stop-offset)/hz]))
        elapsed+=sb-sa
    if not kept or kept[-1][1]-kept[0][0]<round(.10*hz):
        raise ValueError('配乐区间未覆盖足够的有效原声，请复核精剪后的保留段及淡入淡出位置')
    start,stop=kept[0][0],kept[-1][1]
    length=(stop-start)/hz
    return dict(sourceRange=list(requested),retainedRanges=[p[2] for p in kept],
                **({'editOrder':True} if reordered else {}),
                outputRange=[(start+delay)/hz,(stop+delay)/hz], first=start,end=stop,
                fadeIn=min(.45,length*.25),fadeOut=min(1.22,length*.35))


def inspect(plan, clock):
    if mixed_revision(plan):
        import doctor_beats
        plan=doctor_beats.resolved(plan)
    if (beat_mode(plan) or mixed_revision(plan)) and 'musicRange' in plan and (not plan.get('backgroundMusic') or not plan.get('soundPolicy')):
        raise ValueError('未选曲不能混入配乐，请将建议保留在建议栏，移除 musicRange')
    if not plan.get("soundPolicy"):
        return None
    if plan["soundPolicy"] != POLICY or "soundCues" not in plan:
        raise ValueError("请保留本期医生音效版本和 soundCues，取消音效请填写空列表")
    auto=plan["soundCues"] is None
    bank=effect_catalog() if plan["soundCues"]!=[] else {}
    rows=schedule(dict(plan,soundCues=[]) if auto and not bank else plan, clock)
    report = dict(policy=POLICY, events=[], extraMusic=False,
                  mode="auto" if plan["soundCues"] is None else "specified" if rows else "off")
    if auto:
        if not bank:
            report.update(mode="unavailable",effectNote="本地音效库为空，本片未新增音效")
        else:
            skipped=sorted({r['sound'] for r in rows if r['sound'] not in bank})
            if skipped:
                report['effectNote']='未收录，已跳过音效 '+'、'.join(skipped)
                rows=[r for r in rows if r['sound'] in bank]
    elif any(r['sound'] not in bank for r in rows):
        raise ValueError('指定音效缺失，请核对 doctor_sfx 文件与 index.json，取消音效请填 soundCues=[]')
    track=plan.get('backgroundMusic')
    if track:
        if mixed_revision(plan) and (plan.get('audioReview') or {}).get('bed')!='none':
            raise ValueError('请先复听并确认原片无配乐。已有底乐或未能辨别时不另混入背景音乐')
        _,record=music_file(track)
        level=plan.get('musicGainDb',0)
        if type(level) not in (int,float) or not -12<=level<=4:raise ValueError('配乐微调应在 -12 至 +4 dB')
        report.update(extraMusic=True,music=dict(name=track,sha256=record['sha256'],source=record['source'],
                      gain=level,review=True))
        if (beat_mode(plan) or mixed_revision(plan)) and 'musicRange' in plan:
            report['music'].update(_music_window(plan,clock))
        if mixed_revision(plan):
            m=report['music']
            m['fadeIn']=.004 if m.get('first',0)==0 else m.get('fadeIn',.45)
            m.setdefault('fadeOut',min(1.22,float(clock.duration*clock.tick)*.35))
            m['automatic']=plan.get('musicMode','auto')=='auto'
            if m['automatic']:
                m['decision']=plan['autoMusicReason']
    if not rows and not track:
        return report
    a = clock.audio[0]
    if a['codec_name'] not in CODECS or a['channels'] not in (1, 2):
        raise ValueError("本片主轨编码或声道不适合叠加音效，保留声轨请将 soundCues 设为 []")
    hashes=fingerprint() if rows else {}
    for row in rows:
        key = row['sound']
        spec = bank.get(key, {})
        if (spec.get('file') != key+'.wav' or not hashes.get(key+'.wav')
                or spec.get('sha256') != hashes[key+'.wav'] or not spec.get("source")
                or type(spec.get('review')) != bool):
            raise ValueError("本机音效或来源与核对记录不符，请恢复 "+key)
        t = 0
        for lo,hi in clock.cuts:
            start,end = (float(clock.points[i]*clock.tick) for i in (lo,hi))
            if start <= row['at'] < end:
                report['events'].append(dict(row, name=spec['name'], source=spec['source'],
                    review=spec['review'], sha256=spec['sha256'], offset=spec['offset'],
                    time=round(t+row['at']-start,6)))
                break
            t += end-start
        else:
            raise ValueError('音效在已剪去的区间，请按原片时码重新定位')
    return report


def _decode(path, stream, hz, channels):
    import numpy as np
    proc = subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(path),
        '-map',f'0:{stream}','-vn','-ar',str(hz),'-ac',str(channels),'-f','f32le','-'],
        stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if proc.returncode or not proc.stdout:
        raise ValueError("无法读取声音，请检查源文件。"+proc.stderr.decode(errors='replace')[-300:])
    return np.frombuffer(proc.stdout, dtype='<f4').reshape(-1,channels)


def _retained(clock, raw, hz):
    """Same rounding, delay, cut and pad as the dry audio branch of doctor_export._mux."""
    import numpy as np
    a=clock.audio[0]
    delay=round((float(a.get('start_time',0))-float(clock.video.get('start_time',0)))*hz)
    if clock.whole:
        # Drop only codec padding, never truncate an audio tail to video length.
        count=round(float(a['duration'])*hz) if a.get('duration') else len(raw)
        return raw[:count].copy(), [(0,float(clock.source_span),-delay,0,min(count,len(raw)))]
    result=np.zeros((round(clock.duration*clock.tick*hz),raw.shape[1]),dtype='<f4')
    cursor=0
    spans=[]
    for lo,hi in clock.cuts:
        begin,end=(clock.points[i]*clock.tick for i in (lo,hi))
        start,stop=round(begin*hz),round(end*hz)
        length=min(stop-start,len(result)-cursor)
        left=max(0,delay-start)
        right=min(length,len(raw)+delay-start)
        if right>left:
            result[cursor+left:cursor+right]=raw[start-delay+left:start-delay+right]
        spans.append((float(begin),float(end),cursor,cursor,cursor+length))
        cursor+=length
    return result,spans


def _level(original, effect, hz):
    """Only turn down the added sound. Leave voice and baked-in music at unity."""
    import numpy as np
    # A single clipped transient must not mute a whole word. Protect only its
    # immediate neighbourhood with a short continuous taper on the effect.
    ceiling=0.965
    hot=np.flatnonzero(np.any((np.abs(original+effect)>ceiling) &
                              (np.signbit(original)==np.signbit(effect)),axis=1))
    if len(hot):
        bound=np.where(original*effect>0, np.maximum(0,ceiling-np.abs(original))
                       /np.maximum(1e-12,np.abs(effect)),1)
        target=np.minimum(1,bound.min(axis=1))
        # Interpolate minimum gain over 5 ms windows, guarding both neighbours.
        win=max(1,round(hz*.005))
        bins=np.minimum.reduceat(target,np.arange(0,len(target),win))
        padded=np.pad(bins,(1,1),mode='edge')
        gain=np.minimum(np.minimum(padded[:-2],padded[2:]),bins)
        effect*=np.interp(np.arange(len(target)),np.arange(len(bins))*win,gain)[:,None]


def prepare(source, clock, plan):
    """Return mixed PCM and a small set of reference deltas for independent verification."""
    if mixed_revision(plan):
        import doctor_beats
        plan=doctor_beats.resolved(plan)
    report=inspect(plan,clock)
    if not report or not (report['events'] or report.get('music')):
        return report,None,[]
    import numpy as np
    a=clock.audio[0]
    hz=int(a['sample_rate'])
    channels=a['channels']
    raw=_decode(source,a['index'],hz,channels)
    mixed,spans=_retained(clock,raw,hz)
    sounds={}
    references=[]
    for row in report['events']:
        key=row['sound']
        if key not in sounds:
            sounds[key]=_decode(BANK/(key+'.wav'),0,hz,channels)
        cue=sounds[key]
        begin,_,cursor,lo,hi=next(s for s in spans if s[0]<=row['at']<s[1])
        origin=cursor+round((row['at']-begin-row['offset'])*hz)
        start=max(lo,origin)
        end=min(hi,origin+len(cue))
        if end-start<round(.025*hz) or not start<=cursor+round((row['at']-begin)*hz)<end:
            raise ValueError(f"{row['at']} 秒的音效超出有效原声或太贴近切点，请调整或取消")
        fx=cue[start-origin:end-origin].copy()
        n=min(round(.005*hz),len(fx)//2)
        fade=np.linspace(0,1,n,dtype=np.float32)[:,None]
        if start>origin:fx[:n]*=fade
        if end<origin+len(cue):fx[-n:]*=fade[::-1]
        # Quiet recordings need a quieter cue. Use only surrounding original audio.
        raw_at=round((row['at']+float(clock.video.get('start_time',0))
                      -float(a.get('start_time',0)))*hz)
        voice=raw[max(0,raw_at-hz):min(len(raw),raw_at+hz)]
        if not 0<=raw_at<len(raw) or not voice.size:
            raise ValueError("请将音效放在真实原声范围内")
        rms=float(np.sqrt(np.mean(voice*voice)))
        attenuation=min(0,20*math.log10(max(rms,1e-6))+23)
        db=row.get('gain',0)+max(-24,attenuation)
        fx*=10**(db/20)
        _level(mixed[start:end],fx,hz)
        if not np.isfinite(fx).all() or np.max(np.abs(fx))<.0001:
            raise ValueError("该位置音效无法完整呈现，请调整落点或取消")
        mixed[start:end]+=fx
        references.append((start,end,fx))
        row.update(appliedDb=round(db,3),first=start,end=end)
    if report.get('music'):
        music=report['music']
        # Keep the music continuous across removed takes and preserve the
        # original gain outside a selected interval. Duck only the added bed.
        start,end=music.get('first',0),music.get('end',len(mixed))
        if end>len(mixed):raise ValueError('配乐终点超出实际解码原声，请核实末段时码')
        if mixed_revision(plan):
            music['speechWindows']=[list(pair) for pair in _spoken_priorities(plan,spans,hz,start,end)]
        bed=music_mix(music['name'],mixed[start:end],hz,channels,music['gain'],
                      edges=(music.get('fadeIn',.095),music.get('fadeOut',1.22)),
                      adaptive=music if mixed_revision(plan) else None,effects=references)
        music['rmsDb']=round(10*math.log10(float(np.mean(bed*bed))),2)
        mixed[start:end]+=bed
        references.append((start,end,bed))
        # Allow for intersample peaks and AAC overshoot without peak pumping.
        trim=1. if "sourceRange" in music or mixed_revision(plan) else min(1.,.80/max(float(np.max(abs(mixed))),1e-9))
        if trim<1:
            mixed*=trim
            references=[(a,b,fx*trim) for a,b,fx in references]
        music['masterTrimDb']=round(20*math.log10(trim),2)
    report.update(samples=len(mixed),sampleRate=hz,channels=channels)
    return report,mixed,references


def encode_options(a):
    codec=a['codec_name']
    opts=['-c:a:0',codec,'-ar:a:0',int(a['sample_rate'])]
    if codec=='aac':
        opts+=['-b:a:0', max(int(a.get('bit_rate',0)),200000*a['channels']),
               '-aac_coder:a:0','fast','-aac_pns:a:0','0']
    elif codec in ('mp3','ac3'):
        opts+=['-b:a:0',max(int(a.get('bit_rate',0)),320000 if codec=='mp3' else 384000)]
    return opts


def verify(dest, clock, stream, prepared):
    import numpy as np
    report,mixed,references=prepared
    hz=report['sampleRate']
    expected_start=float(clock.audio[0].get('start_time',0)) if clock.whole else 0
    actual_start=float(stream.get('start_time',0))
    if abs(actual_start-expected_start)*hz>1.1 or abs(float(stream['duration'])*hz-len(mixed))>max(2,.025*hz):
        raise ValueError("医生混音导出时起点或时长变化")
    post=_decode(dest,stream['index'],hz,report['channels'])
    if len(post)<len(mixed)-2 or len(post)>len(mixed)+2048:
        raise ValueError("医生混音解码后的样本数量异常")
    # Check the whole track against the expected mix, then test each cue's
    # contribution independently. A dry audio substitution must fail.
    size=min(len(mixed),len(post))
    power=error=0.
    for i in range(0,size,hz):
        exp=mixed[i:min(size,i+hz)]
        delta=post[i:i+len(exp)]-exp
        power+=float(np.sum(exp*exp))
        error+=float(np.sum(delta*delta))
    if not math.isfinite(error) or error>max(1e-10,power*.015):
        raise ValueError("实际声轨和本期原声、音效合成结果不符，请复核声音和切点")
    for row,(start,end,fx) in zip(report['events']+([{'at':0,'name':'配乐'}] if report.get('music') else []),references):
        end=min(end,size)
        wave=fx[:end-start]
        residual=post[start:end]-mixed[start:end]
        match=1+float(np.sum(wave*residual))/max(1e-15,float(np.sum(wave*wave)))
        if not .52<=match<=1.48:
            raise ValueError(f"{row['at']} 秒的{row['name']}未在成片中准确检出，请检查音效和声轨")
    report.update(verified=True,relativeError=round(math.sqrt(error/max(1e-15,power)),7))


def receipt_hash(output_hash, report):
    data=json.dumps([output_hash,report],sort_keys=True,allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()


def delivery_note(report):
    if not report.get("events") and not report.get("music"):
        return ''
    pending=any(row['review'] for row in report["events"])
    lines=["医生口播声音使用记录"]
    if report.get('music'):
        music=report['music']
        lines.append(f"背景音乐《{music['name']}》 · {music['source']} · 许可待核，仅供本地审片。")
        if music.get('automatic'):lines.append("按本期口播自动选择。"+music['decision'])
        if 'sourceRange' in music:
            a,b=music['sourceRange']; x,y=music['outputRange']
            anchor=(f"原片入点 {a:.3f} 秒、出点 {b:.3f} 秒" if music.get('editOrder') else
                    f"原片 {a:.3f}–{b:.3f} 秒")
            lines.append(f"{anchor}，成片 {x:.3f}–{y:.3f} 秒。"
                         f"淡入 {music['fadeIn']:.3f} 秒，淡出 {music['fadeOut']:.3f} 秒。"
                         f"按原声调整配乐，保留段内连续播放。")
        if 'songIn' in music:
            lines.append(f"跳过曲目前导 {music['songIn']:.3f} 秒，配乐前半秒平均电平 {music['firstHalfSecondDb']:.1f} dBFS。"
                         f"随口播控制新增音乐，在 {music['duckEvents']} 处音效附近轻降配乐。")
    else:lines.append("本片未另加背景音乐。")
    if pending:
        lines.append("含许可待核音效，仅供本地审片。公开发布前请核实相应平台、账号及用途的使用许可，或替换、撤下相关声音。")
    for row in report['events']:
        state='许可待核' if row['review'] else '按来源许可使用'
        lines.append(f"成片 {row['time']:.3f} 秒 · 原片 {row['at']:.3f} 秒  {row['name']}  {row['source']}  {state}")
    return '\n'.join(lines)+'\n'
