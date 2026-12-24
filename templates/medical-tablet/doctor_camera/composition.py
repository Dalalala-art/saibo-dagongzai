"""Frame geometry in upright, 1920-high source space. No inference during encoding."""
import bisect
from hashlib import sha256
import json
from math import hypot,isfinite,ceil
from statistics import median

from . import VERSION, OBSERVATIONS, STANDARD
from . import packaging
from .mixed import shot_layout

def clamp(x,a,b):
    return min(b,max(a,x))

def numeric(x):
    return type(x) in (float,int) and isfinite(x)

class CutTimes(list):
    """Source seconds in presentation order. Never bisect across an edit."""
    def __init__(self, times, selected):
        super().__init__(times)
        joins=[0]+[i for i in range(1,len(self)) if selected[i]!=selected[i-1]+1]+[len(self)]
        self.sections=list(zip(joins,joins[1:]))
        self.automatic_bands={}

    def spans(self,a,b):
        for lo,hi in self.sections:
            if self[hi-1]<a-1e-6 or self[lo]>=b-1e-6:continue
            first=bisect.bisect_left(self,a-1e-6,lo,hi)
            end=bisect.bisect_left(self,b-1e-6,first,hi)
            if first<end:yield range(first,end)


def bounds(ts,a,b):
    if isinstance(ts,CutTimes):
        hits=list(ts.spans(a,b))
        if not hits:return range(0)
        if any(x.stop!=y.start for x,y in zip(hits,hits[1:])):
            raise ValueError('重排后的字幕或素材不连贯，请按本次保留段分开标注。')
        return range(hits[0].start,hits[-1].stop)
    return range(bisect.bisect_left(ts,a-1e-6),bisect.bisect_left(ts,b-1e-6))


def protected_frames(ts,a,b):
    # A source warning or gesture can cover multiple disjoint output runs.
    if isinstance(ts,CutTimes):
        return (i for span in ts.spans(a,b) for i in span)
    return bounds(ts,a,b)


def checked_ranges(rows,n,duration):
    if not isinstance(rows,list):
        raise ValueError('取景保护时间段须使用数组')
    for row in rows:
        if (not isinstance(row,list) or len(row)!=n or not all(map(numeric,row))
                or not 0<=row[0]<row[1]<=duration+.001
                or (n==4 and not 0<=row[2]<row[3]<=1920)):
            raise ValueError('取景保护请用原片的起止秒数，已有字位按 1920 高度填写上下沿。')
    return rows

def inputs(folder,plan,meta,clock):
    if plan.get('framingVersion')!=VERSION or meta.get('framingVersion')!=VERSION:
        raise ValueError('请保留当前工程的 framingVersion')
    if plan.get('pushIns')!=[]:
        raise ValueError('本期自动取景。保留 pushIns=[]，指定重音请用 framing.emphasis，勿重复叠加缩放。')
    profile=packaging.check_profile(plan,meta)
    aspects=('group','1:1','4:3','3:2') if profile else ('1:1','4:3','3:2')
    cfg=plan.get('framing')
    if (not isinstance(cfg,dict) or cfg.get('mode') not in ('auto','hold','original')
            or cfg.get('insetAspect') not in aspects
            or set(cfg)-{'mode','insetAspect','protect','textBands','emphasis','reviewedText'}):
        raise ValueError('请核对本期 framing 取景模式、单幅比例和保护范围')
    checked_ranges(cfg.get('protect'),2,meta['duration'])
    checked_ranges(cfg.get('textBands'),4,meta['duration'])
    if type(cfg.get('reviewedText',False)) is not bool:
        raise ValueError('reviewedText 须按是否复查过真实原字填写布尔值')
    path=folder/OBSERVATIONS
    if path.is_symlink() or not path.is_file():
        raise ValueError('缺少原片构图数据，请恢复本期 camera-observations.json。')
    data=path.read_bytes()
    stamp=sha256(data).hexdigest()
    if stamp!=meta.get('cameraHash') or stamp!=plan.get('cameraHash'):
        raise ValueError('构图数据与本期工程不一致，未更新成片，请核对 cameraHash。')
    raw=json.loads(data)
    if (raw['version']!=VERSION or raw['sourceSha256']!=meta['sourceSha256']
            or raw['display']!=[clock.width,clock.height] or len(raw['frames'])!=len(clock.points)-1
            or raw['voiceStep']!=.01 or not raw['voiceDb']):
        raise ValueError('画幅、时码或原片与构图数据不符。')
    return cfg,raw

def burned(frames,width,stride,fps):
    """Strong strokes on the actual frames, with text-box evidence in the same band.
    A face, a white coat and a thin discontinuous edge alone are not captions."""
    tracks=[]
    for i,row in enumerate(frames):
        for x,t,r,b,peak in row.get('strokes',()):
            if not (900<=t<=1750 and 20<=b-t<=136 and
                    r-x>=.14*width and abs(x+r-width)<=.32*width and peak>=10):
                continue
            track=next((tr for tr in reversed(tracks)
                        if tr[-1][0]+1==i and abs(tr[-1][1]-t)<24
                        and abs(tr[-1][2]-b)<26),None)
            if track is None:
                track=[];tracks.append(track)
            aligned=any(abs(y-t)<=26 and abs(bottom-b)<=28 and
                        min(right,r)-max(left,x)>.055*width
                        for left,y,right,bottom in row.get('text',()))
            track.append((i,t,b,aligned))
    result={}
    # Each line needs independent evidence. A second line extends the protected
    # band rather than overwriting the first. Do not bridge actual blank frames.
    for track in tracks:
        if len(track)<max(3,round(fps*.085)):continue
        if sum(1 for _,_,_,hit in track if hit)<max(1,len(track)//(stride*9)):continue
        for i,a,b,_ in track:
            old=result.get(i,[1920,0])
            result[i]=[max(0,min(a-11,old[0])),min(1920,max(b+11,old[1]))]
    return result


def source_text(frames,times,width,plan,cfg,stride):
    if isinstance(times,CutTimes):
        measured=times.automatic_bands.copy()
    else:
        measured=burned(frames,width,stride,plan['fps']) if not cfg.get('reviewedText') else {}
    overrides=set()
    for a,b,t,bot in list(plan.get('sourceCaptionRanges',[]))+cfg['textBands']:
        for i in protected_frames(times,a,b):
            if i in overrides:
                t0,b0=measured[i]; measured[i]=[min(t0,t),max(b0,bot)]
            else:
                measured[i]=[t,bot]
            overrides.add(i)
    return measured,overrides

def cut_points(frames,selected):
    """Cuts require an isolated motion discontinuity, not a blink or repeated camera movement."""
    cuts={0:'start',len(frames):'end'}
    for i in range(1,len(frames)):
        if selected[i]!=selected[i-1]+1:
            cuts[i]='edit'
            continue
        d,edge,share=frames[i]['delta']
        if d<10 or share<.10 or (edge<3.8 and d<18):continue
        before=frames[max(0,i-7):i];after=frames[i+1:i+8]
        noise=median([v['delta'][0] for v in before+after])
        adjacent=max(before[-1]['delta'][0],after[0]['delta'][0] if after else 0)
        if d>=max(2.55*noise,1.65*adjacent) and (edge>=4 or share>=.19):
            cuts[i]='source'
    return cuts

def scene_lock(rows,first,stop,mode,protect,bands,mixed_stride=0):
    if mode=='original' or any(i in protect for i in range(first,stop)):return '保留原构图'
    if any(i in bands for i in range(first,stop)):return '已有主字幕'
    if any(q.get('people',0)>1 for q in rows):return '同框多人'
    if any('face' not in q or q['face'][8]<.4 for q in rows):return '人脸检测不完整'
    # Consecutive edge and centre movement plus scale change: an existing zoom or pan.
    moving=0
    for i,q in enumerate(rows):
        d,outer,_=q['delta']
        moving=moving+1 if i and outer>=4.6 and d>4.2 else 0
        if moving>=4:
            # A short hand movement on an otherwise fixed camera shouldn't
            # pin an entire long take. Keep the existing motion lock for a
            # pan, a close-up, or any ambiguity about the two corners.
            if mixed_stride and moving<=2*mixed_stride:
                burst=rows[i-moving+1:i+1]
                vicinity=rows[max(0,i-moving+1-mixed_stride):i+1+mixed_stride]
                sizes=sorted(r['face'][2] for r in vicinity)
                if len(sizes)>=10:sizes=sizes[1:-1]  # a one-frame landmark wobble
                if (all(r.get('fixedCorners') and r['delta'][2]<.18 for r in burst)
                        and max(sizes)<1.13*min(sizes)
                        and any('hand' in r for r in vicinity)):
                    continue
            return '原片已有运镜或大幅动作'
    # Persistent text at a screen edge, distinct from the cue-timed main lettering.
    boxes={}
    for q in rows:
        for x,y,r,b in q.get('text',()):
            if y<185 or b>1760:
                key=round(x/40),round(y/30),round(r/40)
                boxes[key]=boxes.get(key,0)+1
    if max(boxes.values(),default=0)>=max(3,len(rows)*.055):return '边缘固定字样'
    return ''

def geometry(rows,width):
    # Reserve a little more than the landmark rectangle for hair, glasses and ears.
    faces=[r['face'] for r in rows if r.get('face')]
    hands=[r['hand'] for r in rows if 'hand' in r]
    if not faces:return None
    cx=median(f[0] for f in faces)
    top=max(0,min(f[6] for f in faces)-10)
    chin=max(max(f[5] for f in faces),max(r.get('lowest',0) for r in rows))
    left=min(f[0]-.60*f[2] for f in faces)
    right=max(f[0]+.60*f[2] for f in faces)
    low=chin
    for x,y,r,b in hands:
        left=min(left,x-12);right=max(right,r+12)
        top=min(top,max(0,y-12))
        # Hands at the bottom of a desk that are already partly outside the frame
        # should not pull the face off-centre. Protect them by anchoring low.
        low=max(low,min(1920,b+12))
    return dict(x=cx,eye=median(f[1] for f in faces),top=top,chin=chin,
                left=left,right=right,bottom=low,faceWidth=median(f[2] for f in faces))

def safe(g,s,x,y,width,margin,ceiling=None):
    # A single affine transform in display coordinates, no nonuniform stretch.
    if (s*(g['top']-y)+y < margin or s*(g['left']-x)+x < 12
            or s*(g['right']-x)+x>width-12 or s*(g['bottom']-y)+y>1920.01):
        return False
    return ceiling is None or s*(g['chin']-y)+y <= ceiling

def base_scene(first,stop,rows,reason,width):
    g=geometry(rows,width)
    scale=1.
    x=width*.5
    if g:x=clamp(g['x'],.32*width,.68*width)
    y=1920.
    if g and not reason:
        if g['faceWidth']>width*.655 or g['top']<86:reason='近脸或头顶空间不足'
        elif g['chin']>1084:
            # Split the work between retaining the original field of view and
            # lifting the face. Round down if head or hand clearance is tighter.
            preferred=clamp(.50*(g['chin']-1070)/max(100,1920-g['chin']),0,.103)
            for step in range(round(preferred*1000),11,-1):
                if safe(g,1+step*.001,x,y,width,100):
                    scale=1+step*.001;break
            if scale==1 and preferred>.015:reason='手势或主体靠边'
    return dict(first=first,stop=stop,scale=round(scale,4),anchor=[round(x/width,6),1.],
                chin=round(g['chin'],2) if g else None,
                crown=round(g['top'],2) if g else None,lock=reason)

def plan_layout(frames,times,width,plan,cfg,stride,selected):
    bands,manual=source_text(frames,times,width,plan,cfg,stride)
    protected={i for a,b in cfg['protect'] for i in protected_frames(times,a,b)}
    cuts=cut_points(frames,selected)
    breaks=sorted(cuts)
    scenes=[]
    low=0
    chins={}
    gestures={}
    captions={i:c['text'] for c in plan['captions'] for i in bounds(times,c['start'],c['end'])}
    show=[True]*len(frames)
    mode=plan['editMode']
    mixed=mode=='mixed'
    layouts=[shot_layout(mode,s) for s in plan['shots']]
    for s,view in zip(plan['shots'],layouts):
        if view!='inset':
            for i in bounds(times,s['start'],s['end']):show[i]=False
    profile=plan.get('packagingStandard')==STANDARD
    from .mixed_camera import active
    mixed_stride=stride if active(plan) else 0
    segments=[(a,b,scene_lock(frames[a:b],a,b,cfg['mode'],protected,bands,mixed_stride))
              for a,b in zip(breaks,breaks[1:])]
    if profile:
        hands=protected
        if isinstance(times,CutTimes):
            # An abrupt jump in source seconds cannot shorten a hand motion.
            # Preserve hand evidence next to either side of the cut.
            hands=protected | {i for a,b in times.sections[1:]
                             for i in range(max(0,a-stride),min(len(times),a+stride))}
        frames,review=packaging.gesture_rows(frames,width,stride,times,hands)
        scenes=list(packaging.stable_scenes(segments,frames,width,geometry,stride))
    else:
        scenes=[base_scene(a,b,frames[a:b],reason,width) for a,b,reason in segments]
    fit=min(1,width/1080)
    reserve=(74+.44*1080 if 'pip' in layouts else 72+432)*fit
    for scene in scenes:
        a,b=scene['first'],scene['stop']
        scene['exit']=cuts[b]
        # A low chin on a different take can make the shared caption and
        # fixed card impossible. Shift that take only at an existing cut,
        # keeping its zoom and protecting the hair / highest speaking hand.
        if (mixed and profile and not scene['lock'] and scene['scale']>1
                and scene['chin'] and scene['crown'] and times[b-1]-times[a]>=.75
                and any(v in ('pip','inset') for v in layouts) and any(show[a:b])):
            scale=scene['scale']
            travel=(scale-1)*1920
            needed=scale*scene['chin']-(1794-reserve-88*fit)
            shift=min(travel,scale*scene['crown']-96,needed)
            if shift>travel*scene['anchor'][1]:
                scene['anchor']=[scene['anchor'][0],round(shift/travel,8)]
        ay=1920*scene['anchor'][1]
        for n in range(a,b):
            if not show[n]:continue
            row=frames[n]
            f=row.get('face')
            s=scene['scale']
            chin=max(f[5] if f else 0,row.get('lowest',0))
            chins[n]=max(0,ay+(chin-ay)*s)
            if n not in bands:low=max(low,chins[n])
            # Treat a speaking gesture differently from hands resting at the
            # bottom of the desk. Include time between adjacent measurements.
            if row.get('hand') and row['hand'][1]<1615:
                l,t,r,bot=row['hand']
                ax=width*scene['anchor'][0]
                box=[ax+(l-ax)*s,ay+(t-ay)*s,ax+(r-ax)*s,ay+(bot-ay)*s]
                for j in range(max(a,n-stride//2),min(b,n+stride//2+1)):
                    if show[j]:gestures[j]=box
    # Stay close to the approved baseline unless a speaking hand crosses it.
    floor=4*ceil((low+88*fit)/4)
    preferred=max(1168,floor)
    conflicts=set()
    for j,(l,t,r,b) in gestures.items():
        if j in bands or j not in captions:continue
        half=(len(captions[j])*35+20)*fit
        if l<width/2+half and r>width/2-half:
            conflicts.add((t-60*fit,b+60*fit))
    # In a narrow gap between chin and hands, retain at least 34 logical
    # pixels beyond the ink and shadow instead of pushing the title under the hand.
    minimum=4*ceil((low+78*fit)/4)
    options=sorted(range(max(1024,minimum),int(1800-60*fit)+1,4),
                   key=lambda v:(abs(v-preferred),v))
    # First separate the full-screen opener and circular rows from actual
    # single insets. A hand cannot force the caption below a fixed-size card.
    inset=mode in ('inset','mixed')
    rectangles=[];circles=[];windows=[];groups=[]
    inset_ids=[]
    for j,s in enumerate(plan['shots']):
        ids=bounds(times,s['start'],s['end'])
        view=layouts[j]
        if view=='opening' and mode!='inset':continue
        if view in ('hardcut','pip'):
            if view=='pip':windows.append((ids,j))
            continue
        item=s['items'][0]
        if len(s['items'])>1 or item.get('mask','circle' if s['kind']=='food' else 'auto')=='circle':
            circles.extend(ids)
        else:
            if inset and not s.get('openingCard'):
                inset_ids.extend(ids)
            if not profile:
                rectangles.extend(ids)
            elif ids:
                if groups and groups[-1][1]==ids.start:
                    groups[-1][1]=ids.stop
                else:
                    groups.append([ids.start,ids.stop,item.get('mask','auto')])
    box=None
    if inset_ids:
        original={tuple(bands[i]) for i in inset_ids if i in bands}
        chin=max(chins.get(i,0) for i in inset_ids)
        # At the highest safe subtitle position, find the latest possible
        # card top (just above the footer or a protected line). Restrict the
        # caption to that space *before* considering incidental hand movement.
        h=432*fit
        last=int(1794-h)
        for top,bottom in sorted(original,reverse=True):
            if last>=bottom+28*fit:break
            last=min(last,int(top-28*fit-h))
        options=[v for v in options if ceil(v+72*fit)<=last]
    elif inset and circles:
        # Keep enough room for a row even when the only hand-free caption
        # position would be down in the footer.
        full=[v for v in options if ceil(v+74*fit)+374*fit<=1794]
        options=full or [v for v in options if ceil(v+74*fit)+224*fit<=1794]
    if mixed and windows:
        # Keep one caption baseline through all cuts, leaving space below it
        # for the circle even if a gesture would suggest moving the line down.
        options=[v for v in options if v+74*fit+ceil(225*fit/2)*2<=1794]
    center=next((v for v in options if not any(t<v<b for t,b in conflicts)),None)
    if inset and center is None and options:
        center=options[0]
    if center is None:
        if inset:
            raise ValueError('人脸、原字幕或底部提示与统一布局冲突，请核实原片和素材时段。')
        raise ValueError('人物下巴或手势与字幕区冲突，无法安全自动取景，请核实原片及相关时段。')
    layout=dict(captionY=center,card=None,roundRow=None,window=None)
    if profile:layout['gestureReview']=review
    if inset_ids:
        box=packaging.uniform_box(width,center,chin,original)
    def room(ids,avoid_hands=True):
        # Reserve the same band for every shot, including burned-in captions.
        start=ceil(max(center+fit*(72 if profile else 74),max((chins.get(i,0) for i in ids),default=0)+42*fit))
        obstacles=set()
        for i in ids:
            if i in bands:
                a,b=bands[i];obstacles.add((a-28*fit,b+28*fit))
            if avoid_hands and i in gestures:
                l,t,r,b=gestures[i]
                if l<.92*width and r>.08*width:obstacles.add((t-28*fit,b+28*fit))
        intervals=[]
        for a,b in sorted(obstacles):
            if a>start:intervals.append((start,min(a,1794)))
            start=max(start,ceil(b))
        intervals.append((start,1794))
        free=[(a,b) for a,b in intervals if b-a>=224*fit]
        if not free:
            raise ValueError(f'{times[ids[0]]:.3f} 秒起素材区域过窄，须同时避开原字、人脸和手势。请核对时码并调整选段。')
        return max(free,key=lambda p:(min(p[1]-p[0],488*fit),p[0]))
    if inset and (groups or rectangles):
        # The renderer draws openingCard separately. Its placeholder box
        # does not constrain the space available for subsequent insets.
        if box is None:
            box=packaging.uniform_box(width,1168,0,())
        if groups:
            layout['cards']=[dict(first=a,stop=b,aspect='4:3',box=box.copy())
                             for a,b,_ in groups]
        else:
            layout['card']=box
    elif groups:
        layout['cards']=packaging.boxes(groups,cfg['insetAspect'],width,fit,room)
    elif rectangles:
        y,end=room(rectangles)
        aspect={'1:1':1.,'4:3':4/3,'3:2':1.5}[cfg['insetAspect']]
        multiple={'1:1':2,'4:3':6,'3:2':4}[cfg['insetAspect']]
        h=multiple*int(min(488*fit,end-y,width*.84/aspect)/multiple)
        w=round(h*aspect)
        layout['card']=[round((width-w)/2,3),y,w,h]
    if circles:
        y,end=room(circles,avoid_hands=not inset)
        k=min(fit,(end-y)/374)
        layout['roundRow']=[round(clamp(1450+(center-1168),y+187*k,end-187*k),2),round(k,6)]
    if windows:
        y=center+74*fit
        # The reference measures 44–48% across; prefer its midpoint when
        # the face, original text, shared caption and footer leave room.
        target=.46*min(width,1080) if mixed else 448*fit
        d=2*int(min(target,1794-y)/2)
        if d<225*fit:raise ValueError('字幕下方不足以容纳医生圆窗，请复核构图。')
        layout['window']=[width/2,round((y+1794)/2),d]
    if mixed:
        # A measured hand rectangle can include the space BETWEEN hands.
        # Keep the frame stable and show possible conflicts at actual times.
        concerns={i for i in protected if not show[i] and frames[i].get('hand')}
        fixed=set(inset_ids)
        row=set(circles)
        for i,(l,t,r,b) in gestures.items():
            if i in captions and i not in bands:
                half=(len(captions[i])*35+20)*fit
                if l<width/2+half and r>width/2-half and t-60*fit<center<b+60*fit:
                    concerns.add(i)
            if i in fixed:
                x,y,w,h=box
                if l<x+w and r>x and t<y+h and b>y:concerns.add(i)
            if i in row:
                y,k=layout['roundRow']
                if t<y+187*k and b>y-187*k:concerns.add(i)
        runs=[]
        for i in sorted(concerns):
            if runs and i==runs[-1][1]+1:runs[-1][1]=i
            else:runs.append([i,i])
        if runs:
            layout['handReview']=sorted({i for a,b in runs for i in (a,(a+b)//2,b)})
    return scenes,layout,bands,manual,windows

def solve_windows(windows,width,frames,bands,plan,times):
    groups=[]
    for ids,j in windows:
        if groups and ids.start==groups[-1][1]:
            groups[-1][1]=ids.stop
        else:groups.append([ids.start,ids.stop])
    result=[]
    for a,b in groups:
        rows=frames[a:b]
        faces=[q['face'] for q in rows if q.get('face')]
        top=min([bands[i][0] for i in range(a,b) if i in bands]+[1920])
        crop=plan.get('crop') or {}
        if not isinstance(crop,dict) or any(not numeric(crop[k]) for k in
                ('sourceSize','sourceX','sourceY') if k in crop):
            raise ValueError('请用有效的源画面坐标填写圆窗 crop')
        manual=all(k in crop for k in ('sourceX','sourceY','sourceSize'))
        if not manual and (len(faces)<.90*len(rows) or
                any(q.get('people',0)>1 for q in rows) or
                sum(f[8]>=.48 for f in faces)<.85*len(rows)):
            raise ValueError(f'{times[a]:.3f} 秒医生小窗缺少稳定单人画面，请复查本段并明确 crop.sourceX、sourceY、sourceSize 或调整选段。')
        side=min(width,1920)
        if crop.get('sourceSize') is not None:
            side=crop['sourceSize']
        elif faces:
            side=min(side,max(2.14*median(f[2] for f in faces),
                             max(f[5] for f in faces)-min(f[6] for f in faces)+155,.64*min(width,1080)))
        side=min(side,top)
        if side<=0 or side>min(width,1920):
            raise ValueError(f'{times[a]:.3f} 秒小窗没有足够取景范围')
        cx=median(f[0] for f in faces) if faces else width/2
        cy=(min(f[6] for f in faces)+max(f[5] for f in faces))/2 if faces else 1920*.4
        x=crop.get('sourceX',clamp(cx-side/2,0,width-side)*1080/width)*width/1080
        y=crop.get('sourceY',clamp(cy-side/2,0,top-side))
        if x<-.001 or y<-.001 or x+side>width+.001 or y+side>top+.001:
            raise ValueError(f'{times[a]:.3f} 秒医生小窗取景越界或带入原字幕，请核对 crop。')
        # Recheck circle, not its enclosing square, including both temples and chin.
        limits=[]
        for f in faces:
            for px,py in ((f[4],f[5]),(f[0],f[6]),(f[0]-.53*f[2],f[1]),(f[0]+.53*f[2],f[1])):
                limits.append(side/2-hypot(px-x-side/2,py-y-side/2))
        margin=min(limits) if limits else None
        if margin is not None and margin<1:
            raise ValueError(f'{times[a]:.3f} 秒医生圆窗可能裁到发顶、眼镜或下巴，请按实际画面调 crop 或选段。')
        result.append(dict(first=a,stop=b,sourceX=round(x*1080/width,5),sourceY=round(y,5),
            sourceSize=round(side,5),clearance=round(margin,2) if margin is not None else None,
            measured=len(faces)))
    return result
