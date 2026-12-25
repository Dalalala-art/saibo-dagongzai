"""Doctor packaging. Keep the camera in source YUV and composite only the transparent artwork.

The four coordinates used here are display pixels, original frame PTS, retained
frame PTS and audio samples. Never rebuild them from a project-wide 30 fps clock.
"""
import bisect
from dataclasses import dataclass
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile

import doctor_sound
from doctor_inserts import shot_layout

RHYTHM = 'doctor-rhythm-20261222'


def _run(*args, cwd=None, capture=False):
    result = subprocess.run(list(map(str, args)), cwd=cwd, stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.PIPE, encoding='utf-8', errors='replace')
    if result.returncode:
        raise ValueError(f"{args[0]} 处理失败，未替换成片。{result.stderr.strip()[-1100:]}")
    return result.stdout


def _probe(path, *args):
    return json.loads(_run('ffprobe', '-v', 'error', *args, '-of', 'json', path, capture=True))


def _ff(work, *args):
    _run('ffmpeg', '-nostdin', '-y', '-v', 'error', '-xerror', *args, cwd=work)


def _side(v, name):
    return next((s for s in v.get('side_data_list', ()) if s['side_data_type'] == name), {})


def _rotation(v):
    return int(_side(v, 'Display Matrix').get('rotation', 0)) % 360


@dataclass
class _Timeline:
    video: dict
    audio: list
    tick: Fraction
    width: int
    height: int
    points: list
    cuts: list
    selected: list
    pts: list
    duration: int
    bps: int
    source_bytes: int
    source_span: Fraction
    omitted: list
    variable: bool
    pushes: tuple = ()
    framing: dict = None
    fixed_crop: tuple = ()
    camera_only: bool = False  # Set by rough_export only, never read from a plan.

    @property
    def whole(self):
        return self.cuts == [(0, len(self.points)-1)]

    @property
    def seconds(self):
        return float(self.duration*self.tick)


def _pushes(clock, plan):
    """Place editor-selected accents on retained frames. Never infer them from punctuation."""
    rows = plan.get('pushIns', [])
    if plan.get('rhythmVersion') not in (None, RHYTHM) or not isinstance(rows, list):
        raise ValueError('请保留本期 rhythmVersion，并使用 pushIns 数组')
    if not rows:
        return ()
    if plan.get('rhythmVersion') != RHYTHM or plan.get('editMode') not in ('inset', 'hardcut', 'pip', 'mixed'):
        raise ValueError('既有工程不追加人物推近，请保留原构图')
    times = [float(clock.points[i] * clock.tick) for i in clock.selected]
    # Source time is monotone inside a retained piece, not necessarily across a cut.
    reordered = any(b > c for (_,b),(c,_) in zip(clock.cuts,clock.cuts[1:]))
    events = []
    for index, row in enumerate(rows, 1):
        label = f'人物推近第 {index} 处'
        if not isinstance(row, dict):
            raise ValueError(label + '缺少镜头信息')

        def numeric(value):
            if type(value) not in (float, int) or not math.isfinite(value):
                raise ValueError(label + '需要有效的时间、比例和保护框坐标')
            return float(value)

        start, end = numeric(row.get('start')), numeric(row.get('end'))
        scale = numeric(row.get('scale', 1.055))
        rise = numeric(row.get('rise', .20))
        fall = numeric(row.get('fall', .23))
        cue, why = row.get('cue'), row.get('reason')
        if not (1 < scale <= 1.1 and .10 <= rise <= .45 and
                (.12 <= fall <= .50 or (fall == 0 and row.get('cutAfter') is True))):
            raise ValueError(label + '请检查倍率、进入和回落秒数，只有已核对的切点可直接还原')
        if not any(lo <= start < end <= hi+1e-6 for lo,hi in plan['ranges']):
            raise ValueError(label + '不可跨越删剪点或超出保留区间')
        left,right = 0,len(times)
        if reordered:
            for (lo,hi),(a,b) in zip(plan['ranges'],clock.cuts):
                if lo <= start < end <= hi+1e-6:
                    right = left+b-a
                    break
                left += b-a
        first, stop = (bisect.bisect_left(times, t-1e-6, left, right) for t in (start, end))
        if (stop-first < 4 or times[stop-1]-times[first] < rise+fall+.24-1e-6 or
                (events and first <= events[-1]['stop'])):
            raise ValueError(label + '需要留足到位后的停留和两次之间的原景，请合并或撤掉较弱的一次')
        lines = [i for i,c in enumerate(plan['captions'])
                 if isinstance(cue,str) and cue.strip() and cue in c['text']
                 and c['start']-1/plan['fps'] <= start < c['end']+1/plan['fps']]
        if not (isinstance(why,str) and why.strip() and lines):
            raise ValueError(label + '请对准起音附近的实际字幕词 cue，并说明本句为什么值得靠近')
        if events and lines[-1] <= events[-1]['line']:
            raise ValueError(label + '同句已有推近，保留一次重音即可')
        if row.get('textFree') is not True or any(lo < end and hi > start
                for lo,hi,_,_ in plan.get('sourceCaptionRanges', [])):
            raise ValueError(label + '原画面有字或未核对，请保留原构图')
        if any(s['start'] < end and s['end'] > start for s in plan['shots']):
            raise ValueError(label + '与演示或嵌图抢画面，请保留一种视觉重点')
        # Union of the face, hair, significant gestures and props across this passage,
        # in upright display coordinates. The anchor stays still throughout the shot.
        box = row.get('keep')
        if not isinstance(box,list) or len(box)!=4:
            raise ValueError(label + '请看原片并填入头部和重要手势的联合保护框 keep')
        l,t,r,b = map(numeric,box)
        if not (0 <= l < r <= 1 and 0 <= t < b <= 1):
            raise ValueError(label + '保护框请用原画面比例 [左,上,右,下]')
        x = max(.35, min(.65, (l+r)/2))
        y = max(.30, min(.60, (t+b)/2))
        inset = 1 - 1/scale
        if min(l-x*inset, t-y*inset, 1-r-(1-x)*inset, 1-b-(1-y)*inset) < .01:
            raise ValueError(label + '会切到保护框或使主体贴边，请减小倍率或撤下')
        events.append(dict(first=first,stop=stop,start=start,end=end,cue=cue,scale=scale,
                           line=lines[-1],rise=rise,fall=fall,anchor=[round(x,6),round(y,6)]))
    return tuple(events)


def rhythm_review(clock):
    """Flag density for editorial review. A long hold or a short answer can still be intentional."""
    pushes=list(clock.pushes)
    warnings=[]
    for left,right in zip(pushes,pushes[1:]):
        if right['line']<=left['line']+1:
            warnings.append(f'「{left["cue"]}」和「{right["cue"]}」相邻两句都有推近，请原速比较，只留必要的重音')
    return dict(pushIns=pushes,rhythmNotes=warnings)


def _framing_filters(clock):
    """Apply the composed shot transform only once. The exported source has not
    yet been rotated. Normalized crop offsets let either coded axis be upright."""
    keys=clock.framing['keys']
    if not keys or all(s==1 for _,s,_,_ in keys):return
    if clock.pushes or clock.framing['frameCount']!=len(clock.pts):
        raise ValueError('本期构图与导出时间线不符，请重新预检。')
    # Knots already use the original frame timestamps, so a VFR 8-bit stream
    # can use cubic per-frame perspective without evaluating geq on every pixel.
    timed=clock.video['pix_fmt'].endswith('10le')
    rotation=_rotation(clock.video)
    knots=[]
    for i,s,dx,dy in keys:
        extra=s-1
        x,y={0:(dx,dy),90:(extra-dy,dx),180:(extra-dx,extra-dy),270:(dy,extra-dx)}[rotation]
        knots.append((i,x/s,y/s,1/s))
    # A balanced conditional tree avoids long chains for a multi-take lecture.
    # perspective's 'in' begins at 1. geq uses seconds from retained PTS.
    def series(fn):
        rows=[]
        for i,x,y,k in knots:
            value=fn(x,y,k)
            if not rows or abs(value-rows[-1][1])>1e-10:
                rows.append((i,value))
        def tree(a,b):
            if b-a==1:return f'{rows[a][1]:.12f}'
            j=(a+b)//2
            i=rows[j][0]
            at=(f'T,{float((clock.pts[i]+clock.pts[i-1])*clock.tick/2):.12f}'
                if timed else f'in,{i+1}')
            return f'if(lt({at}),{tree(a,j)},{tree(j,b)})'
        return tree(0,len(rows))
    if timed:
        # Evaluate shift/ratio expressions once per output pixel and plane.
        # Never drop HDR bit depth or rebuild the stream on a constant clock.
        x=series(lambda x,y,k:x)
        y=series(lambda x,y,k:y)
        k=series(lambda x,y,k:k)
        expr=f'st(0,{k});'
        parts=[f"{ch}='{expr}{ch}(X*ld(0)+W*({x}),Y*ld(0)+H*({y}))'" for ch in ('lum','cb','cr')]
        spans=[]
        for j,(i,s,_,_) in enumerate(keys):
            if s==1:continue
            end=keys[j+1][0]-1 if j+1<len(keys) else len(clock.pts)-1
            if spans and i==spans[-1][1]+1:spans[-1][1]=end
            else:spans.append([i,end])
        active='+'.join(f'between(n,{a},{b})' for a,b in spans)
        yield 'geq='+':'.join(parts+[f"enable='{active}'"])
    else:
        corners=[]
        for j in range(4):
            x=series(lambda x,y,k:x+k*(j%2))
            y=series(lambda x,y,k:y+k*(j//2))
            corners.extend((f"x{j}='W*({x})'",f"y{j}='H*({y})'"))
        yield 'perspective='+':'.join(corners+['eval=frame','interpolation=cubic','sense=source'])


def _push_filters(clock):
    """One scale around a fixed point, before the lettering. Keep source timestamps and bit depth."""
    rotation = _rotation(clock.video)
    for e in clock.pushes:
        x,y = e['anchor']
        # The camera is still in its encoded orientation. Only the foreground is rotated below.
        x,y = {0:(x,y),90:(1-y,x),180:(1-x,1-y),270:(y,1-x)}[rotation]
        lo,hi = e['first'],e['stop']-1
        fall = e['fall']
        active = f"enable='between(n,{lo+1},{hi-int(bool(fall))})'"
        # perspective is 8-bit only. VFR needs actual times, not a frame counter.
        timed = clock.variable or clock.video['pix_fmt'].endswith('10le')
        if timed:
            t0,t1 = (float(clock.pts[i]*clock.tick) for i in (lo,hi))
            up = f'(T-{t0:.10f})/{e["rise"]:.9f}'
            down = f'({t1:.10f}-T)/{fall:.9f}' if fall else '1'
        else:
            dt = float(clock.points[1]*clock.tick)
            # FFmpeg perspective counts input frames from 1, enable uses n from 0.
            up = f'(in-{lo+1})*{dt/e["rise"]:.12f}'
            down = f'({hi+1}-in)*{dt/fall:.12f}' if fall else '1'
        u = f'clip(min({up},{down}),0,1)'
        p = f'st(0,{u});1-1/(1+{e["scale"]-1:.9f}*ld(0)*ld(0)*(3-2*ld(0)))'
        if timed:
            # geq samples each native plane directly, including 10-bit chroma.
            coords = f'(X+(W*{x:.6f}-X)*ld(1),Y+(H*{y:.6f}-Y)*ld(1))'
            parts = [f"{ch}='st(1,({p}));{ch}{coords}'" for ch in ('lum','cb','cr')]
            yield 'geq='+':'.join(parts+[active])
        else:
            corners = []
            for i in range(4):
                for axis,size,anchor,side in [('x','W',x,i%2),('y','H',y,i//2)]:
                    corners.append(f"{axis}{i}='{size}*({side}+({anchor:.6f}-{side})*({p}))'")
            yield 'perspective='+':'.join(corners+['eval=frame','interpolation=cubic',active])


def _timeline(source, plan):
    streams = _probe(source, '-show_streams')['streams']
    v = next((s for s in streams if s['codec_type'] == 'video' and not s['disposition'].get('attached_pic')), None)
    audio = [s for s in streams if s['codec_type'] == 'audio']
    if not v or not audio:
        raise ValueError('医生素材需要视频和原声音轨')
    if v['codec_name'] not in ('h264', 'hevc') or v.get('pix_fmt') not in ('yuv420p', 'yuvj420p', 'yuv420p10le'):
        raise ValueError('当前支持 H.264 和 HEVC 4:2:0 原规格导出。此片编码或采样不兼容，未自动转换')
    if _rotation(v) % 90 or v.get('field_order', 'unknown') not in ('progressive', 'unknown'):
        raise ValueError('暂不能保留该片的旋转角度或隔行扫描方式')
    if v.get('color_transfer') in ('smpte2084', 'arib-std-b67') and (
        v.get('color_primaries') != 'bt2020' or v.get('color_space') != 'bt2020nc' or v['pix_fmt'] != 'yuv420p10le'):
        raise ValueError('无法按源 HDR 色彩合成透明层，未转成普通 SDR 视频')
    dv = _side(v, 'DOVI configuration record')
    if dv and (dv['dv_profile'] != 8 or dv.get('dv_bl_signal_compatibility_id') not in (1,4)):
        raise ValueError('暂不支持此 Dolby Vision 配置，未移除 HDR 信息')
    if plan.get('speed', 1) != 1 or plan.get('tail', 0) != 0:
        raise ValueError('医生素材请保持原速和原片尾，不得变速或额外补帧')
    width, height = v['width'], v['height']
    if _rotation(v) in (90, 270):
        width, height = height, width
    tick = Fraction(v['time_base'])
    packets = _probe(source, '-select_streams', str(v['index']), '-show_packets',
                     '-show_entries', 'packet=pts,size,duration,flags')['packets']
    if not packets or any('pts' not in p or 'D' in p.get('flags','') for p in packets):
        raise ValueError('此片有不可显示的剪辑预卷或时间戳缺失，无法逐帧保留')
    packets.sort(key=lambda item: item['pts'])
    pts0 = int(packets[0]['pts'])
    pts = [int(p['pts'])-pts0 for p in packets]
    end = int(v.get('duration_ts') or (pts[-1]+int(packets[-1].get('duration', 0))))
    pts.append(end)
    if any(p >= q for p, q in zip(pts, pts[1:])):
        raise ValueError('原片显示时间戳重叠，无法无损保留时间线')
    span = end*tick
    source_bytes = sum(int(p["size"]) for p in packets)
    bps = int(source_bytes*8/span)
    if bps <= 0:
        raise ValueError('未获取原片视频平均码率')
    ranges = plan.get('ranges')
    if not isinstance(ranges, list) or not ranges:
        raise ValueError('请先确认原片保留区间')
    if any(not isinstance(r,(list,tuple)) or len(r)!=2 or
           any(type(t) not in (int,float) or not math.isfinite(t) for t in r) or
           not 0 <= r[0] < r[1] <= float(span)+.001 for r in ranges):
        raise ValueError('原片保留区间无效或超出视频长度')
    ordered = sorted(ranges,key=lambda r:r[0])
    if any(b>c for (_,b),(c,_) in zip(ordered,ordered[1:])):
        raise ValueError('原片保留区间重叠，同一段不能重复使用')
    if ordered != ranges:
        import doctor_structure as structure
        if (plan.get('editMode')!='mixed' or plan.get('packagingOnly') or
                plan.get('keepSourceTiming') or not structure.reordered(plan)):
            raise ValueError('仅已完成结构判断的新混合精剪可重排原片')
    cuts, selected, outpts = [], [], []
    duration = 0
    for a,b in ranges:
        i,j = (bisect.bisect_left(pts, t/float(tick)-1e-5) for t in (a,b))
        j = min(j, len(pts)-1)
        if i >= j:
            raise ValueError('保留区间没有完整画面')
        cuts.append((i,j))
        selected.extend(range(i,j))
        outpts.extend(duration+pts[k]-pts[i] for k in range(i,j))
        duration += pts[j]-pts[i]
    if plan.get('packagingOnly') and (cuts != [(0,len(packets))] or ranges[0][0] != 0 or abs(ranges[-1][1]-float(span)) > .001):
        raise ValueError('只包装模式须完整保留原片，不得剪短')
    variable = any(p != i*pts[1] for i,p in enumerate(pts))
    # Spatial Audio on iPhone is an auxiliary Apple-only APAC track. ffmpeg's
    # MP4 muxer cannot write APAC, but the primary AAC recording is independent.
    omitted = [s['codec_name'] for s in audio if s['codec_name']=='apple_apac']
    audio = [s for s in audio if s['codec_name']!='apple_apac']
    if not audio:
        raise ValueError('此片只有空间音轨，缺少可复制到 MP4 的原声')
    if cuts != [(0,len(packets))] and any(a['codec_name'] not in ('aac','mp3','alac','ac3','pcm_s16le','pcm_s24le') for a in audio):
        raise ValueError('精剪无法按原音频编码写入 MP4')
    clock = _Timeline(v, audio, tick, width, height, pts, cuts, selected, outpts, duration, bps, source_bytes, span, omitted, variable)
    if plan.get("beatVersion")=="doctor-beats-20261224" and plan.get("editMode")=="mixed":
        clock.speechSource=source
    clock.pushes = _pushes(clock,plan)
    if 'fixedSourceCrop' in plan:
        # A fixed, native-pixel crop on the clean, upright source. No
        # secondary camera transform or adjustment of the overlay coordinates.
        crop = plan['fixedSourceCrop']
        if (_rotation(v) or plan.get('framingVersion') or clock.pushes or
                plan.get('editMode')!='inset' or plan.get('sourceCaptionRanges')):
            raise ValueError('固定取景只适用于正向无字、无自动运镜的字幕下嵌入工程')
        if not isinstance(crop,list) or len(crop)!=4 or any(type(n) is not int or n<0 or n%2 for n in crop):
            raise ValueError('原片取景请使用偶数像素的左、上、宽、高')
        x,y,w,h=crop
        if not w or not h or w*height!=h*width or x+w>width or y+h>height:
            raise ValueError('原片取景须在画面内，并保留原宽高比')
        clock.fixed_crop=tuple(crop)
    return clock


def timeline(source, plan):
    """Seconds on the original picture clock per retained frame, display width, height."""
    t = _timeline(Path(source).resolve(), plan)
    return [float(t.points[i]*t.tick) for i in t.selected], t.width, t.height


def _layers(work, layers, t):
    if len(layers) != len(t.pts):
        raise ValueError(f'透明层帧数 {len(layers)} 与本次原片时间线 {len(t.pts)} 不一致')
    # PNGs only. Do not let a layer become an arbitrary ffconcat directive.
    lines = ['ffconcat version 1.0']
    checked = set()
    starts = [0] + [i for i in range(1, len(layers)) if layers[i] != layers[i-1]]
    starts.append(len(layers))
    pts = t.pts+[t.duration]
    for i,j in zip(starts,starts[1:]):
        p = Path(layers[i]).resolve(strict=True)
        if p not in checked:
            if not p.is_file() or any(c in str(p) for c in '\n\r\x00'):
                raise ValueError('无效的透明层文件路径')
            with p.open('rb') as fh:
                h = fh.read(26)
            if (h[:8] != b'\x89PNG\r\n\x1a\n' or len(h)<26 or h[25] not in (4,6)
                    or struct.unpack('>II',h[16:24]) != (t.width,t.height)):
                raise ValueError(f'第 {i+1} 帧需要 {t.width}×{t.height} 带透明通道的 PNG')
            checked.add(p)
        # ffconcat resolves relative names from the manifest directory. Keep
        # drive letters and Windows backslashes out of its URL parser.
        try:
            name = Path(os.path.relpath(p, work)).as_posix()
        except ValueError:  # A caller provided layers on another drive.
            name = 'file:' + p.as_posix()
        name = name.replace("'", "'\\''")
        us = round(pts[j]*t.tick*1000000) - round(pts[i]*t.tick*1000000)
        lines.extend([f"file '{name}'", f'option framerate {1/t.tick}', f'duration {us/1e6:.6f}'])
    (work/'layers.ffconcat').write_text('\n'.join(lines)+'\n',encoding='utf-8',newline='\n')


def _graph_args(work, name, graph):
    # Windows limits the *whole* process command line to 32767 UTF-16
    # characters. Put long edits on disk, for audio as well as for video.
    if os.name == 'nt' or len(graph) > 62000:
        path = work/(name+'.ffgraph')
        path.write_text(graph,encoding='utf-8')
        return ['-/filter_complex',path.name]
    return ['-filter_complex',graph]


def camera_filter(framing):
    """One neutral Y-only curve for the camera plane and the doctor window."""
    profile=(framing or {}).get('mixedCamera')
    if not profile:return None
    amount=profile.get('lift')
    if (profile.get('revision')!='doctor-mixed-20261224-r2'
            or type(amount) not in (int,float) or not 0<=amount<=24):
        raise ValueError('取景亮度数据不符，请重新预检')
    if amount:
        # Out-of-range values are not clipped back into the legal range.
        # The transform is neutral at both bounds and leaves U/V untouched.
        return f"lutyuv=y='if(between(val,16,235),round(val+{amount:.1f}*pow(max(0,sin(PI*(val-16)/219)),1.48)),val)'"


def _runs(cuts):
    # One decoder per increasing run. A split decoder would buffer full YUV
    # frames from the start of a long take while waiting for a late hook.
    runs=[]
    for a,b in cuts:
        if not runs or a<runs[-1][-1][1]:
            runs.append([])
        runs[-1].append((a,b))
    return runs


def _retained_pts(t):
    # concat uses microseconds and estimates the end of each run from earlier
    # frames. Reapply the exact retained integer clock after joining, including
    # VFR changes and one-frame runs. Consecutive equal deltas share one leaf.
    leaves=[]
    for n,at in enumerate(t.pts):
        step=(t.pts[n+1] if n+1<len(t.pts) else t.duration)-at
        if not leaves or step!=leaves[-1][2]:
            leaves.append((n,at,step))
    def build(i,j):
        if j-i==1:
            n,at,step=leaves[i]
            return f'{at}+(N-{n})*{step}'
        mid=(i+j)//2
        return f'if(lt(N,{leaves[mid][0]}),{build(i,mid)},{build(mid,j)})'
    return build(0,len(leaves))


def _graph(t):
    v=t.video
    runs=_runs(t.cuts)
    if len(runs)==1:
        prefix=f"[0:{v['index']}]"
        base=[f'settb={t.tick}']
        if not t.whole:
            base.append(f'trim=end_frame={t.cuts[-1][1]}')
            keep = '+'.join(f'between(n,{a},{b-1})' for a,b in t.cuts)
            base.append(f"select='{keep}'")
        expr='PTS-STARTPTS'
        count=0
        for (a,b),(c,d) in zip(t.cuts,t.cuts[1:]):
            count+=b-a
            expr+=f'-gte(N,{count})*{t.points[c]-t.points[b]}'
        base.append(f"setpts='{expr}'")
    else:
        chains=[]
        for i,run in enumerate(runs):
            keep='+'.join(f'between(n,{a},{b-1})' for a,b in run)
            chains.append(f"[{i}:{v['index']}]trim=end_frame={run[-1][1]},select='{keep}',setpts=PTS-STARTPTS[r{i}];")
        prefix=''.join(chains)+''.join(f'[r{i}]' for i in range(len(runs)))
        prefix+=f'concat=n={len(runs)}:v=1:a=0,'
        base=[f'settb={t.tick}',f"setpts='{_retained_pts(t)}'"]
    if t.camera_only:
        return f"{prefix}{','.join(base)}[v]"
    if t.fixed_crop:
        x,y,w,h=t.fixed_crop
        base.extend([f'crop={w}:{h}:{x}:{y}:exact=1',f'scale={t.width}:{t.height}:flags=lanczos,setsar=1'])
    base.extend(_framing_filters(t) if t.framing is not None else _push_filters(t))
    light=camera_filter(t.framing)
    if light:base.append(light)
    invert = {0:'',90:'transpose=clock,',180:'hflip,vflip,',270:'transpose=cclock,'}[_rotation(v)]
    depth = 'p10' if '10le' in v['pix_fmt'] else ''
    target = 'yuva420p10le' if depth else 'yuva420p'
    full = v.get('color_range')=='pc' or v['pix_fmt']=='yuvj420p'
    matrix = {'bt709':'bt709','bt2020nc':'bt2020','bt470bg':'bt601','smpte170m':'bt601','smpte240m':'smpte240m'}.get(
        v.get('color_space'), 'bt709' if max(t.width,t.height)>=1280 else 'bt601')
    if v.get('color_transfer') in ('smpte2084','arib-std-b67'):
        # Map SDR graphics to the HDR signal. The source never goes through zscale.
        fg = ('format=gbrap,zscale=primariesin=bt709:matrixin=gbr:transferin=iec61966-2-1:'
              f"rangein=full:primaries=bt2020:transfer={v['color_transfer']}:matrix=bt2020nc:"
              f"range={'full' if full else 'limited'}:npl=203")
    else:
        fg = f"format=rgba,scale=iw:ih:out_color_matrix={matrix}:out_range={'pc' if full else 'tv'}"
    return (f"{prefix}{','.join(base)}[base];[{len(runs)}:v]settb={t.tick},{invert}{fg},format={target}[fg];"
            f"[base][fg]overlay=repeatlast=1:format=yuv420{depth},format={v['pix_fmt']}[v]")


def _encode(work, source, t, bitrate, stage, name, progress=None):
    v=t.video
    hevc=v['codec_name']=='hevc'
    encoder='libx265' if hevc else 'libx264'
    tag=v.get('codec_tag_string')
    if tag not in ('hvc1','hev1','avc1','avc3'):
        tag='hvc1' if hevc else 'avc1'
    rate=Fraction(v['r_frame_rate']) if t.variable else 1/(t.points[1]*t.tick)
    gop=getattr(t,'web_gop',None) or max(8,round(3*float(rate)))
    opts=['-c:v',encoder,'-tag:v',tag,'-preset','veryfast','-b:v',bitrate,
          '-pix_fmt',v['pix_fmt'],'-fps_mode','passthrough','-enc_time_base',t.tick,
          '-video_track_timescale',t.tick.denominator,'-threads',4]
    for k,f in [('color_space','colorspace'),('color_transfer','color_trc'),('color_primaries','color_primaries'),
                ('color_range','color_range'),('chroma_location','chroma_sample_location')]:
        if v.get(k) not in (None,'unknown','unspecified'):
            opts.extend(['-'+f,v[k]])
    params=f'open-gop=0:keyint={gop}:scenecut=0:bframes={0 if t.variable else 3}:b-adapt=0:b-pyramid=0'
    if hevc:
        if _side(v,'DOVI configuration record'):
            cap=max(1000000,2*bitrate)
            opts.extend(['-maxrate',cap,'-bufsize',cap,'-dolbyvision',1,'-strict','unofficial'])
        opts.extend(['-x265-params',params+f':log-level=error:info=0:pools=5:frame-threads=3:pass={stage}:stats=rate.stat'])
    else:
        opts.extend(['-x264-params',params,'-pass',stage,'-passlogfile','rate','-fastfirstpass',0])
    path=work/name
    graph_args=_graph_args(work,'composite',_graph(t))
    runs=_runs(t.cuts)
    inputs=['-noautorotate','-threads',max(1,4//len(runs)),'-i',source]*len(runs)
    if not t.camera_only:
        inputs.extend(['-threads',2,'-f','concat','-safe',0,
                       '-protocol_whitelist','file','-i','layers.ffconcat'])
    args=[*inputs,'-filter_complex_threads',4,*graph_args,
          '-map','[v]','-an',*opts,path]
    if progress is None:
        _ff(work,*args)
    else:
        from render_slot import worker_frames
        progress.begin('encode'+str(progress.passes+1),len(t.pts))
        worker_frames(['ffmpeg','-nostdin','-y','-v','error','-xerror','-nostats',
                       '-progress','pipe:1',*args],progress,cwd=work,total=len(t.pts))
    return path


def _mux(work, source, picture, t, out, plan):
    hz = int(t.audio[0]['sample_rate'])
    inputs = ['-copyts']
    offset = float(t.video.get('start_time',0))
    if t.whole and offset:
        inputs.extend(['-itsoffset',offset])
    inputs.extend(['-i',picture,'-i',source])
    prepared=(None,None,()) if t.camera_only else doctor_sound.prepare(source,t,plan)
    if t.camera_only:
        inputs.extend(['-map_chapters','-1'])
    mixed=prepared[1]
    if mixed is not None:
        pcm=Path(work).resolve()/'primary.f32'
        with pcm.open('xb') as dest:
            mixed.tofile(dest)
        if t.whole:
            inputs.extend(['-itsoffset',float(t.audio[0].get('start_time',0))])
        inputs.extend(['-f','f32le','-ar',hz,'-ac',t.audio[0]['channels'],'-i',pcm])
    inputs.extend(['-map','0:v:0','-c:v','copy'])
    if t.variable:
        # The encoder estimates the final sample's duration. Its true length
        # is known from the next original PTS. VFR uses display order (no B).
        last=(t.duration-t.pts[-1])*t.tick.numerator
        inputs.extend(['-bsf:v',f"setts=duration='if(eq(N,{len(t.pts)-1}),{last},DURATION)'"])
    if t.whole:
        for j,a in enumerate(t.audio):
            if not j and mixed is not None:
                inputs.extend(['-map','2:a:0',*doctor_sound.encode_options(a)])
            else:
                inputs.extend(['-map',f"1:{a['index']}",f'-c:a:{j}','copy'])
    else:
        chains = []
        for j,a in enumerate(t.audio):
            if not j and mixed is not None:
                inputs.extend(['-map','2:a:0',*doctor_sound.encode_options(a)])
                continue
            rate=int(a['sample_rate'])
            relative=round((float(a.get('start_time',0))-offset)*rate)
            start=f'adelay={relative}S:all=1,' if relative>0 else f'atrim=start_sample={-relative},' if relative<0 else ''
            # All cuts reference the same frame endpoints so rounding never accumulates.
            chains.append(f"[1:{a['index']}]{start}asetpts=PTS-STARTPTS,apad=whole_len={round(t.points[-1]*t.tick*rate)},asplit={len(t.cuts)}"+''.join(f'[a{j}_{i}]' for i in range(len(t.cuts))))
            for i,(lo,hi) in enumerate(t.cuts):
                s,e = (round(t.points[n]*t.tick*rate) for n in (lo,hi))
                chains.append(f'[a{j}_{i}]atrim=start_sample={s}:end_sample={e},asetpts=PTS-STARTPTS[c{j}_{i}]')
            samples = round(t.duration*t.tick*rate)
            chains.append(''.join(f'[c{j}_{i}]' for i in range(len(t.cuts)))+f'concat=n={len(t.cuts)}:v=0:a=1,apad,atrim=end_sample={samples}[out{j}]')
            inputs.extend(['-map',f'[out{j}]', f'-c:a:{j}',a['codec_name'], f'-ar:a:{j}',rate])
            if a['codec_name'] in ('mp3','aac','ac3') and a.get('bit_rate'):
                inputs.extend([f'-b:a:{j}', int(a['bit_rate'])])
        if chains:inputs.extend(_graph_args(work,'audio',';'.join(chains)))
    inputs.extend(['-map_metadata','1','-video_track_timescale',t.tick.denominator,
                   '-movie_timescale',math.lcm(hz,t.tick.denominator) if math.lcm(hz,t.tick.denominator)<2**31 else hz,'-movflags','+faststart','-strict','unofficial'])
    if plan.get('credits'):
        inputs.extend(['-metadata','comment='+str(plan['credits'])[:16000]])
    _ff(work,*inputs,out)
    return prepared


def _audio_packets(file, stream):
    packets=_probe(file,'-select_streams',str(stream['index']),'-show_packets','-show_data_hash','sha256',
                   '-show_entries','packet=pts,dts,duration,data_hash')['packets']
    tick=Fraction(stream['time_base'])
    return [(int(p['pts'])*tick,int(p['dts'])*tick,int(p.get('duration',0))*tick,p['data_hash']) for p in packets]


def _verify(source, t, dest, prepared=(None,None,())):
    sound,mixed,_=prepared
    streams = _probe(dest,'-show_streams')['streams']
    video = [s for s in streams if s['codec_type']=='video']
    audio = [s for s in streams if s['codec_type']=='audio']
    if len(video)!=1 or len(audio)!=len(t.audio):
        raise ValueError('导出音视频轨道数量不符')
    v=video[0]
    fields=('codec_name','width','height','pix_fmt','color_space','color_range','color_transfer','color_primaries')
    diffs=[key for key in fields if t.video.get(key)!=v.get(key)]
    if _rotation(t.video)!=_rotation(v):
        diffs.append('rotation')
    dv='DOVI configuration record'
    if any(_side(t.video,dv).get(k)!=_side(v,dv).get(k) for k in ('dv_profile','dv_bl_signal_compatibility_id','rpu_present_flag')):
        diffs.append('Dolby Vision')
    if diffs:
        raise ValueError('无法保留以下原片参数：'+'、'.join(diffs))
    packets=_probe(dest,'-select_streams','v:0','-show_packets','-show_entries','packet=pts,size')['packets']
    tick=Fraction(v['time_base'])
    actual=sorted(int(p['pts'])*tick for p in packets)
    shift=t.video.get('start_pts',0)*t.tick if t.whole else Fraction(0)
    if len(actual)!=len(t.pts) or any(a!=f*t.tick+shift for a,f in zip(actual,t.pts)):
        raise ValueError('导出帧数或逐帧时间戳偏移，已停止交付')
    duration=int(v['duration_ts'])*tick
    if duration!=t.duration*t.tick:
        raise ValueError('导出视频时长与原片保留区间不一致')
    bps=int(8*sum(int(p['size']) for p in packets)/duration)
    if abs(bps-t.bps)>t.bps*_tolerance(t):
        raise ValueError(f'导出视频平均码率 {bps} bit/s 与原片 {t.bps} bit/s 差异过大，已停止交付')
    for j,(a,b) in enumerate(zip(t.audio,audio)):
        if any(a.get(k)!=b.get(k) for k in ('codec_name','sample_rate','channels')):
            raise ValueError('导出音频编码、采样率或声道变化')
        if not j and mixed is not None:
            doctor_sound.verify(dest,t,b,prepared)
        elif t.whole:
            if _audio_packets(source,a)!=_audio_packets(dest,b):
                raise ValueError('原声与背景音乐的数据或时间戳发生变化，已停止交付')
        elif abs(float(b.get('duration',0))-t.seconds)>0.025:
            raise ValueError('精剪音轨长度异常')
    return {'ok':True, 'sourceVideoBitRate':t.bps, 'videoBitRate':bps,
            'bitRateDelta':bps-t.bps, 'relativeError':round((bps/t.bps)-1,8),
            'sourceFPS':t.video.get('avg_frame_rate'), 'fps':v.get('avg_frame_rate'),
            'frames':len(actual), 'duration':float(duration),'timestampsVerified':True,
            **({'sound':sound} if sound else {}),
            'audioCopied':t.whole and mixed is None,'omittedAuxiliaryAudio':t.omitted, 'audioStreams':len(audio), 'rotation':_rotation(v),
            'displayWidth':t.width,'displayHeight':t.height,'dolbyVision':bool(_side(v,dv)),
            'video':{k:v.get(k) for k in fields}}


def verify_export(source, plan, dest):
    """Measure the delivered streams against the actual source, independently of any report."""
    source=Path(source).resolve(strict=True)
    dest=Path(dest).resolve(strict=True)
    if source.samefile(dest):
        raise ValueError('导出文件与原片不能是同一文件')
    t=_timeline(source,plan)
    return _verify(source,t,dest,doctor_sound.prepare(source,t,plan))


def _tolerance(t):
    return .01 if t.seconds<8 else .005


def _balance(work, t, first, second):
    """Match actual coded bytes for a long CFR clip, using closed GOPs only.

    Preserve the source timeline. Never patch rate metadata or add filler data.
    Skip this refinement when headers, time order or GOP boundaries differ.
    """
    def inspect(file):
        data = _probe(file, '-select_streams', 'v:0', '-show_packets', '-show_streams',
                      '-show_entries','packet=pts,dts,flags,size,data_hash:stream=extradata_hash',
                      '-show_data_hash','sha256')
        packets=data['packets']
        key=[i for i,p in enumerate(packets) if 'K' in p['flags']]
        pts=[(p['pts'],p['dts']) for p in packets]
        return ((data['streams'][0].get('extradata_hash'),key,pts),
                [int(p['size']) for p in packets],[p['data_hash'] for p in packets])
    (header,keys,pts),a,h1=inspect(first)
    other,b,h2=inspect(second)
    if not header or (header,keys,pts)!=other or len(keys)<2 or keys[0]!=0 or len(a)!=len(t.pts):
        return second
    # Limit search to 24 independent runs even for a long lecture.
    count=min(len(keys),24)
    starts=[keys[i*len(keys)//count] for i in range(count)]+[len(a)]
    groups=list(zip(starts, starts[1:]))
    gains=[sum(a[i:j])-sum(b[i:j]) for i,j in groups]
    def sums(indices):
        rows=[(0,())]
        for i in indices:
            rows += [(total+gains[i],pick+(i,)) for total,pick in rows]
        return sorted(rows)
    target=round(t.duration*t.tick*t.source_bytes/t.source_span)
    required=target-sum(b)
    left=sums(range(count//2))
    right=sums(range(count//2,count))
    vals=[n for n,_ in right]
    best=(abs(required),0,())
    for x,ids in left:
        mid=bisect.bisect_left(vals,required-x)
        for y,others in right[max(0,mid-1):mid+1]:
            best=min(best,(abs(x+y-required),len(ids)+len(others),ids+others))
    if not best[2]:
        return second
    # Split and join complete access units. No frame is re-encoded in this step.
    tag=t.video.get('codec_tag_string')
    if tag not in ('hvc1','hev1','avc1','avc3'):
        return second
    for i,part in enumerate((first,second)):
        _ff(work,'-i',part,'-map','0:v','-c:v','copy','-tag:v',tag,'-f','segment',
            '-segment_frames',','.join(map(str,starts[1:-1])),
            '-segment_format_options',f'video_track_timescale={t.tick.denominator}',
            '-reset_timestamps',1,f'v{i}-%02d.mp4')
    lines=['ffconcat version 1.0']
    indices=set(best[2])
    for i,(lo,hi) in enumerate(groups):
        pick=0 if i in indices else 1
        dt=float((hi-lo)*t.tick*t.points[1])
        lines.extend([f'file v{pick}-{i:02d}.mp4',f'duration {dt:.9f}'])
    (work/'groups.ffconcat').write_text('\n'.join(lines)+'\n')
    combined=work/'combined.mp4'
    _ff(work,'-f','concat','-auto_convert',0,'-i','groups.ffconcat','-map','0:v',
        '-c:v','copy','-tag:v',tag,'-video_track_timescale',t.tick.denominator,combined)
    stats,result,hashes=inspect(combined)
    expected=[h for i,(lo,hi) in enumerate(groups) for h in (h1 if i in indices else h2)[lo:hi]]
    if stats!=(header,keys,pts) or hashes!=expected or abs(sum(result)-target)!=best[0]:
        return second
    return combined


def _choose(work, source, t, progress=None):
    """Use the original two full-quality passes and the same stopping threshold.
    Attempt lossless packet selection before spending another entire encode.
    """
    def encode(rate,stage,name):
        args=(work,source,t,rate,stage,name)
        return _encode(*args,progress=progress) if progress else _encode(*args)

    def measured(path):
        # Video-only output. Use actual packet sizes and source ticks for early exit.
        data=_probe(path,'-select_streams','v:0','-show_packets','-show_streams',
                    '-show_entries','packet=pts,size:stream=time_base,duration_ts')
        stream=data['streams'][0]
        packets=data['packets']
        tick=Fraction(stream['time_base'])
        if (len(packets)!=len(t.pts) or int(stream['duration_ts'])*tick!=t.duration*t.tick
                or any(x*tick!=y*t.tick for x,y in zip(sorted(int(p['pts']) for p in packets),t.pts))):
            return None
        return int(8*sum(int(p['size']) for p in packets)/(t.duration*t.tick))

    p1=encode(t.bps,1,'first.mp4')
    target=t.bps
    refine=not (t.variable or t.seconds<5 or _side(t.video,'DOVI configuration record'))
    results=[]
    tried=None
    candidate=None
    errors=[]
    for i in range(4):
        picture=encode(target,2,f'pass-{i}.mp4')
        actual=int(_probe(picture,'-select_streams','v:0','-show_streams')['streams'][0]['bit_rate'])
        if actual<=0:raise ValueError('本次编码没有有效视频码率')
        delta=abs(actual-t.bps)
        results.append((delta,picture))
        if progress:
            progress.extra.setdefault('videoRates',[]).append(actual)
        if delta<=t.bps*.001:
            break
        if i==0 and refine:
            tried=picture
            if progress:progress.begin('balance')
            try:
                candidate=_balance(work,t,p1,picture)
                if candidate!=picture:
                    rate=measured(candidate)
                    if rate is not None and abs(rate-t.bps)<=t.bps*.001:
                        if progress:progress.extra['earlyBalance']=True
                        return candidate
                    if rate is None or abs(rate-t.bps)>=delta:candidate=None
            except (ValueError, KeyError, IndexError, OSError, TypeError, ZeroDivisionError) as exc:
                errors.append(type(exc).__name__)
                candidate=None
            if progress:progress.extra['earlyBalance']=False
        correction=round(target*(t.bps/actual-1))
        if abs(correction)<1000:
            correction=1000 if actual<t.bps else -1000
        target=max(1000,min(2*t.bps,target+correction))
        if min(results)[0] <= t.bps*_tolerance(t) and i>=1:break
    preferred=min(results)[1]
    if not refine:return preferred
    if preferred==tried and candidate is not None:return candidate
    if progress:progress.begin('balance')
    try:
        mixed=_balance(work,t,p1,preferred)
        if mixed!=preferred:
            rate=measured(mixed)
            if rate is None or abs(rate-t.bps)>min(results)[0]:
                errors.append('timingOrRateMismatch')
                return preferred
        return mixed
    except (ValueError, KeyError, IndexError, OSError, TypeError, ZeroDivisionError) as exc:
        # Only the optional byte refinement failed. Mandatory verification is unchanged.
        errors.append(type(exc).__name__)
        return preferred
    finally:
        if progress and errors:progress.extra['balanceFallback']=errors


def export_video(source, plan, layers, work, dest, framing=None, *, progress=None, clock=None):
    """Render, verify, then atomically replace dest. No old renderer fallback."""
    source=Path(source).resolve(strict=True)
    dest=Path(dest).absolute()
    if dest.is_symlink() or (dest.exists() and source.samefile(dest)):
        raise ValueError('导出路径不能覆盖原片或符号链接')
    t=clock if clock is not None else _timeline(source,plan)
    if (plan.get('framingVersion') or framing is not None) and (
            not framing or framing['version']!=plan.get('framingVersion')
            or framing['cameraHash']!=plan.get('cameraHash')):
        raise ValueError('本期取景结果缺失或已变动，拒绝套用旧导出逻辑。')
    upgraded=(plan.get('editMode')=='mixed' and plan.get('mixedRevision')=='doctor-mixed-20261224-r2')
    if upgraded!=bool((framing or {}).get('mixedCamera')):
        raise ValueError('请按本期混合风格重新测量取景与光线')
    t.framing=framing
    with tempfile.TemporaryDirectory(prefix='encode-',dir=Path(work).resolve()) as d:
        tmp=Path(d)
        _layers(tmp,layers,t)
        # Closed GOPs at shorter intervals let full-screen stills use the
        # source bitrate without padding, motion effects or extra frames.
        static_cut=(plan.get('materialStyle')=='web-media' and plan.get('editMode') in ('hardcut','mixed')
                    and any(shot_layout(plan['editMode'],shot)=='hardcut' and
                            any(Path(item.get('file','')).suffix.lower() in ('.png','.jpg','.jpeg','.webp')
                                for item in shot.get('items',[]))
                            for shot in plan.get('shots',[])))
        if static_cut:
            t.web_gop=max(2,min(12,round(len(t.pts)/t.seconds/5)))
        try:
            picture=_choose(tmp,source,t,progress)
        finally:
            if static_cut:del t.web_gop
        result=tmp/'result.mp4'
        if progress:progress.begin('mux')
        prepared=_mux(tmp,source,picture,t,result,plan)
        if progress:progress.begin('verify')
        report=_verify(source,t,result,prepared)
        if t.fixed_crop:
            report['fixedSourceCrop']=list(t.fixed_crop)
        if framing is not None:
            report.update(pushIns=framing['pushIns'],rhythmNotes=framing['rhythmNotes'],
                          framingVersion=framing['version'])
        elif plan.get('rhythmVersion') == RHYTHM:
            report.update(rhythm_review(t))
        os.replace(result,dest)
    return report
