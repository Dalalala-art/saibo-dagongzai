"""Single planning path for preview, check and render. Keep the editable plan intact."""
import json
from . import VERSION, STANDARD
from .packaging import MAX_SCALE, subtitle_accents
from .composition import inputs,plan_layout,solve_windows,bounds,CutTimes,burned
from .rhythm import moves
from .mixed import shot_layout
from . import mixed_camera

def transform(scene,event,time,times):
    base=scene['scale']
    x,y=scene['anchor']
    gain=0.; ax=ay=0.
    if event:
        start=times[event['first']]
        u=max(0.,min(1.,(time-start)/(times[event['settle']]-start)))
        a=event['attack']
        weight=u*(a+u*((3-2*a)+(a-2)*u))
        gain=weight*(event['scale']-1)
        ax,ay=event['anchor']
    return (base*(1+gain),(base-1)*x*(1+gain)+gain*ax,(base-1)*y*(1+gain)+gain*ay)

def resolve(folder,meta,plan,clock,speech):
    cfg,raw=inputs(folder,plan,meta,clock)
    profile=meta.get('packagingStandard')==STANDARD
    limit=MAX_SCALE if profile else 1.171
    frames=[raw['frames'][i] for i in clock.selected]
    camera=mixed_camera.assess(frames,plan,clock.video) if mixed_camera.active(plan) else None
    times=[float(clock.points[i]*clock.tick) for i in clock.selected]
    pts=[float(p*clock.tick) for p in clock.pts]
    width=1920*clock.width/clock.height
    if (plan.get('structureVersion')=='doctor-structure-20261224' and plan.get('editMode')=='mixed'
            and any(a>b for a,b in zip(clock.selected,clock.selected[1:]))):
        times=CutTimes(times,clock.selected)
        if not cfg.get('reviewedText'):
            # Identify letters in their original neighbours, even for a short excerpt.
            measured=burned(raw['frames'],width,raw['stride'],plan['fps'])
            times.automatic_bands={i:measured[k] for i,k in enumerate(clock.selected) if k in measured}
    scenes,layout,bands,manual,windows=plan_layout(frames,times,width,plan,cfg,raw['stride'],clock.selected)
    if camera and bands:
        camera.update(lift=0,reason='原片已有字幕，保留原光线')
    crops=solve_windows(windows,width,frames,bands,plan,times)
    transcript=json.loads((folder/'transcript.json').read_text(encoding="utf-8"))
    if transcript.get('sourceSha256')!=meta['sourceSha256']:
        raise ValueError('原片与本工程逐词转写不符，请先检查换源或重新转写。')
    accents,notes=moves(plan,raw,transcript,speech,times,pts,frames,width,scenes,layout)
    if raw.get('detector')=='opencv-haar':
        notes.append('本期由本地 OpenCV 估计人脸、手势范围和原字。侧脸、遮挡、手部演示和小字需复看，必要时用 framing.protect 或 textBands 保护。')
    if any(s['lock'] for s in scenes):
        notes.extend(f'{times[s["first"]]:.2f}s 原景 · {s["lock"]}' for s in scenes if s['lock'])
    cover=set()
    joins=set()
    if isinstance(times,CutTimes):
        joins.update(i for a,b in times.sections[1:] for i in (a-1,a))
    for shot in plan['shots']:
        ids=bounds(times,shot['start'],shot['end'])
        if shot_layout(plan['editMode'],shot)!='inset':
            cover.update(ids)
        if plan['editMode']=='mixed' and ids:
            joins.update(n for n in (ids.start-1,ids.start,ids.stop-1,ids.stop) if 0<=n<len(frames))
    letters={i for c in plan['captions'] for i in bounds(times,c['start'],c['end'])}
    keys=[]
    gap=top=None
    for s in scenes:
        active=[e for e in accents if s['first']<=e['first']<s['stop']]
        for i in range(s['first'],s['stop']):
            e=next((e for e in active if e['first']<=i<e['stop']),None)
            scale,dx,dy=transform(s,e,pts[i],pts)
            if not (1<=scale<=limit and 0<=dx<=scale-1+1e-6 and 0<=dy<=scale-1+1e-6):
                raise ValueError(f'{times[i]:.3f} 秒取景越出原画面。')
            val=[round(x,10) for x in (scale,dx,dy)]
            if not keys or keys[-1][1:]!=val:keys.append([i,*val])
            if i in cover:continue
            if i in bands and scale>1:raise ValueError('原有字幕段不可改变人物取景')
            f=frames[i].get('face')
            if f:
                pos=f[6]*scale-dy*1920
                if top is None or pos<top[0]:top=[round(pos,2),i]
                if i in letters and i not in bands:
                    clearance=layout['captionY']-44*min(1,width/1080)-(f[5]*scale-dy*1920)
                    if gap is None or clearance<gap[0]:gap=[round(clearance,2),i]
                    if clearance<26*min(1,width/1080):
                        raise ValueError(f'{times[i]:.3f} 秒字幕与面部间距不足，请核实取景。')
    ranges=[]
    for i in sorted(bands):
        if (not ranges or ranges[-1][1]!=i or clock.selected[i-1]+1!=clock.selected[i]
                or ranges[-1][2:]!=bands[i]):
            ranges.append([i,i+1,*bands[i]])
        else:
            r=ranges[-1];r[1]=i+1;r[2]=min(r[2],bands[i][0]);r[3]=max(r[3],bands[i][1])
    if len(bands)>len(manual):notes.append('自动检测到疑似已有字幕，已保护原字。请核对字位和起止。')
    review=layout.get('gestureReview',[])
    if review:notes.append('短暂双手合框，请检查 gestureReview 各帧和前后动作，关键示范须用 framing.protect 保护。')
    hands=layout.get('handReview',[])
    if hands:
        notes.append('手势可能被遮挡，请检查 layout.handReview 的连续动作。如需露出手势，调整选段或保留医生，勿缩小下嵌外框。')
        joins.update(hands)
    packet=dict(version=VERSION,mode=cfg['mode'],cameraHash=meta['cameraHash'],
          frameCount=len(frames),landmarks=sum(bool(r.get('face')) for r in frames),
          canvasWidth=width,sourceText=ranges,manualTextFrames=len(manual),
          scenes=scenes,layout=layout,windows=crops,keys=keys,pushIns=accents,rhythmNotes=notes,
          projectedGap=gap,projectedCrown=top,reviewFrames=sorted(set(
              review+list(joins)+[0,len(frames)-1]+[x[1] for x in (gap,top) if x]
              +[e['settle'] for e in accents]
              +[n for e in accents+crops for n in (e['first']-1,e['first'],e['stop']-1,e['stop']) if 0<=n<len(frames)])))

    if profile:
        packet.update(packagingStandard=STANDARD,medicineAccents=subtitle_accents(plan,times,bounds))
    if camera:
        packet['mixedCamera']=camera
        notes.append(camera['reason'])
    return packet


def on_frames(frames,packet,edit):
    """All elements share the same layout. A photo's aspect never selects a new outer box."""
    layout=packet['layout']
    def view(f):
        if edit=='mixed':
            return f['layout']
        return edit if f['medical'] else 'inset'
    for a,b,name in packet.get('medicineAccents',()):
        for f in frames[a:b]:
            if f['caption']:f['highlight']=name
    for card in layout.get('cards',()):
        for f in frames[card['first']:card['stop']]:
            if not f.get('openingCard'):f['insetBox']=card['box']
    for a,b,top,bottom in packet['sourceText']:
        for f in frames[a:b]:
            if f.get('openingCard'):continue
            current=view(f)
            if current in ('doctor','inset'):
                f['caption']=''
                if packet.get('packagingStandard'):f.pop('highlight',None)
            if f['items'] and current in ('inset','pip'):
                f['sourceBand']=[top,bottom]
    for area in packet['windows']:
        for f in frames[area['first']:area['stop']]:
            f['windowCrop']={k:area[k] for k in ('sourceX','sourceY','sourceSize')}
    for f in frames:
        f['captionY']=layout['captionY']
        if f.get('openingCard') or not f['items']:continue
        current=view(f)
        if current in ('pip','hardcut'):
            if current=='pip':f['windowBox']=layout['window']
            continue
        if f['rowCount']>1 or f['items'][0]['mask']=='circle':
            f['roundRow']=layout['roundRow']
        else:
            if 'insetBox' not in f:
                if not layout['card']:raise ValueError('素材时段与同组外框不符，请检查帧时间。')
                f['insetBox']=layout['card']
            f['items'][0]['progress']=1
