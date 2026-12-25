"""Per-source portrait measurements, only for newly versioned mixed projects.

Source geometry uses upright 1920-high coordinates. Measurements are immutable
with the rest of camera-observations.json. They never contain a filter graph.
"""
from statistics import median
from .mixed import MIXED_VERSION

REVISION='doctor-mixed-20261224-r2'

def active(plan):
    return plan.get('editMode')=='mixed' and plan.get('mixedRevision')==REVISION


def capture(folder, transfer):
    project=folder/'project.json'
    if not project.is_file() or transfer not in (None,'unknown','bt709','smpte170m','iec61966-2-1'):
        return False
    import json
    meta=json.loads(project.read_text(encoding="utf-8"))
    return meta.get('mixedRevision')==REVISION and meta.get('mixedVersion')==MIXED_VERSION


def sample(frames, stream, width, height, step):
    """Use the original decoder's second, small, upright greyscale output.

    A crown is accepted only when a dark connected area separates from
    a substantially lighter background. Never infer it on a dark backdrop.
    """
    import numpy as np
    stream.seek(0)
    unit=height/1920
    previous=None
    for i in range(0,len(frames),step):
        data=stream.read(width*height)
        if len(data)!=width*height:raise ValueError('医生亮度测量与原片帧号不一致，请重新准备原片。')
        row=frames[i]
        f=row.get('face')
        if not f or row.get('people')!=1 or f[8]<.65:continue
        x,y,w=[round(v*unit) for v in f[:3]]
        if w<20 or x<.41*w or x+.41*w>=width or y<.45*w or y+.44*w>=height:continue
        lum=np.frombuffer(data,dtype=np.uint8).reshape(height,width)
        # A hand can cause large motion near one edge. Only trust two
        # textured, stationary corners on consecutive source frames.
        margin=max(1,width//8)
        strips=np.stack([lum[:height//3:3,:margin],lum[:height//3:3,-margin:]]).astype('i2')
        if (step==1 and previous is not None and previous[0]==i-1
                and strips.std(axis=(1,2)).min()>4
                and np.abs(strips-previous[1]).mean(axis=(1,2)).max()<1.6):
            row['fixedCorners']=True
        previous=i,strips
        face=lum[round(y+.06*w):round(y+.44*w),round(x-.32*w):round(x+.32*w)]
        if not face.size:continue
        # Include the darker cheek as well as the midtones. Check the whole
        # frame separately so a lit wall cannot drive the face reading.
        level,bright=np.percentile(face,[50,90])
        highlights=np.percentile(lum[::3,::3],98)
        area=lum[:y,round(x-.4*w):round(x+.4*w)]
        dark=(area<65).mean(axis=1)
        dense=np.flatnonzero(dark>.115)
        crown=None
        if len(dense):
            top=int(dense[0])
            before=area[max(0,top-round(w*.11)):top]
            behind=dark[top:top+max(4,round(w*.14))]
            if (.43*w<y-top<1.14*w and top>3 and before.size and np.median(before)>88
                    and (behind>.1).mean()>=.8 and behind.max()>.25):
                crown=round(top/unit,1)
        row['portrait']=[crown,round(float(level),1),round(float(bright),1),round(float(highlights),1)]
    if stream.read(1):raise ValueError('亮度测量比原片多帧，请核实原片。')


def assess(frames,plan,video):
    """One restrained adjustment per source. No per-frame exposure pumping."""
    mode=plan.get('cameraLight','auto')
    if mode not in ('auto','original'):raise ValueError('cameraLight 应为 auto 或 original')
    eligible=[row for row in frames if row.get('people')==1 and row.get('face')]
    readings=[row['portrait'] for row in eligible if row.get('portrait')]
    hair=[r[0] for r in readings if r[0] is not None]
    report=dict(revision=REVISION,mode=mode,samples=len(readings),hairFrames=len(hair),
                hairMedian=median(hair) if hair else None,lift=0)
    if readings:
        levels=sorted(q[1] for q in readings)
        report.update(faceMedian=median(levels),faceHighlights=median(q[2] for q in readings),
                      frameHighlights=median(q[3] for q in readings))
    if mode=='original':
        reason='保留原片光线'
    elif (video.get('color_transfer') not in (None,'unknown','bt709','smpte170m','iec61966-2-1')
          or video.get('color_primaries')=='bt2020' or video.get('pix_fmt')!='yuv420p'
          or video.get('color_range')=='pc'):
        reason='高动态范围、高位深或非常规色域，保留原色'
    elif len(readings)<8 or len(eligible)<.7*len(frames):
        reason='可靠单人读数不足，保留原光线'
    elif report['faceMedian']<62 or levels[int(len(levels)*.9)]-levels[int(len(levels)*.1)]>38:
        reason='明暗跨度大或过暗，请逐镜检查'
    elif report['faceMedian']>=145 or report['faceHighlights']>=211 or report['frameHighlights']>=237:
        reason='亮度已足或高光余量有限'
    else:
        # All readings use 0..255. The output peak lift is in 8-bit TV-range
        # codes. A smooth shoulder anchors black, white and out-of-range pixels.
        gain=min(24,.86*(151-report['faceMedian']),.8*(211-report['faceHighlights']),
                 .84*(237-report['frameHighlights']))
        if gain>=5:report['lift']=round(gain,1)
        reason='适度提亮真人中间调，保留原色度' if report['lift'] else '高光余量有限'
    report['reason']=reason
    if plan['framing']['mode']!='original':
        for row in eligible:
            sample=row.get('portrait')
            if not sample or sample[0] is None:continue
            # Don't substitute the scalp rectangle for a distant dark object.
            # Maintain a buffer above the first visible row for wisps of hair.
            if abs(sample[0]-row['face'][6])<=.42*row['face'][2]:
                row['measuredCrown']=sample[0]
                row['face'][6]=max(0,sample[0]-18)
    return report
