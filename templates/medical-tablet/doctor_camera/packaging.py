"""Composition and subtitle rules for the approved doctor packaging profile.
All coordinates refer to the upright source, scaled to 1920 high.
"""
from math import ceil
from statistics import median
from . import STANDARD

MAX_SCALE = 1.25


def check_profile(plan, meta):
    version = meta.get('packagingStandard')
    if version not in (None, STANDARD) or plan.get('packagingStandard') != version:
        raise ValueError('请保留本期 project.json 与 plan.json 的包装标准版本')
    return version == STANDARD


def gesture_rows(frames, width, stride, times, protected):
    # Vision supplies one rectangle for BOTH hands. Brief, very wide detections
    # are not reliable occlusion masks. Flag the exact frames for human review.
    rows = list(frames)
    groups = []
    for i, row in enumerate(frames):
        if 'hand' not in row or i in protected:
            continue
        l, t, r, b = row['hand']
        if t >= 1615:
            # Desk-level resting hands should not anchor the entire shot.
            rows[i] = {k:v for k,v in row.items() if k!='hand'}
            rows[i]['desk'] = True
        elif r-l > .68*width:
            if not groups or i-groups[-1][-1] > stride:
                groups.append([])
            groups[-1].append(i)
    review = []
    for ids in groups:
        a, b = max(0,ids[0]-stride//2), min(len(times)-1,ids[-1]+stride//2)
        if times[b]-times[a] >= .35 or any(i in protected for i in range(a,b+1)):
            continue
        for i in ids:
            rows[i] = {k:v for k,v in rows[i].items() if k!='hand'}
            review.append(i)
    return rows, review


def portrait(g, width):
    """Find a crop that improves the shot inside all four protected edges."""
    if not g:
        return 1., [.5,.5], '无可靠单人位置'
    if g['top'] < 86 or g['faceWidth'] >= .56*min(width,1080):
        return 1., [.5,.5], '近脸或头顶空间不足'
    span = min(width,1080)
    size = g['faceWidth']/span
    drift = abs(g['x']/width - .5)
    # A close and well-balanced shot has no reason to move. Smaller faces
    # need a tighter crop. Offset faces need extra margin on just one side.
    fill = .455/max(size,.01) if size < .43 else 1.
    centering = .485/max(.1,.5-drift) if drift > .035 else 1.
    lift = 1+min(.103,max(0,.5*(g['chin']-1070)/max(100,1920-g['chin'])))
    # Recentring alone should not turn an already full portrait into a close-up.
    cap = .49 if g.get('desk') else .505
    goal = min(MAX_SCALE,.54/max(size,.01),max(fill,min(centering,cap/max(size,.01)),lift))
    # Only new mixed projects supply a measured hairline, with a separate
    # minimum for clearance. Balance the *typical* pose, never chase a nod.
    hair = g.get('headroom')
    active = hair is not None and hair>220 and g['eye']>.334*1920
    if active:
        target = 1920*(.098+.08*max(0,.42-size))
        lift = max(0,(hair-target)/max(480,1920-hair))
        goal = max(goal,min(1.16,.515/max(size,.01),1+lift))
        # A standard medium close-up should leave room for the existing
        # semantic push, whose combined limit is 1.17. Distant shots can
        # still use the original larger crop when needed for legibility.
        if size>=.40:goal=min(goal,1.17/1.035)
    if goal < 1.018:
        return 1., [.5,.5], ''
    for step in range(round((goal-1)*1000),17,-1):
        gain = step/1000
        s = 1+gain
        # dx and dy are the pixels to take off the left and top after scaling.
        left = max(0,s*g['right']-width+12)
        right = min(gain*width,s*g['left']-12)
        # When a hand already touches a side, anchor that exact source
        # border instead of cropping into the gesture or asking for pixels
        # outside the recording. Two edge hands force the original shot.
        if active and g.get('keepRight'):left = gain*width
        if active and g.get('keepLeft'):right = 0
        top = max(0,s*g['bottom']-1920)
        bottom = min(gain*1920,s*g['top']-96)
        if left > right or top > bottom:
            continue
        dx = min(right,max(left,s*g['x']-width/2))
        dy = min(bottom,max(top,s*g['eye']-.305*1920))
        if g.get('desk'):
            dy = min(bottom,max(dy,gain*1920*.85))
        if active:
            dy = min(bottom,max(dy,s*hair-target))
        if abs(s*g['x']-dx-width/2) > max(drift*width+2,.05*width if active else 0):
            continue
        if s*g['chin']-dy > max(1084,g['chin']+1):
            continue
        return round(s,4),[round(dx/(gain*width),8),round(dy/(gain*1920),8)],''
    return 1., [.5,.5], '保留发顶、脸和手势'


def same_angle(g, ref, width):
    return (g and ref and abs(g['x']-ref['x']) <= .055*width
            and abs(g['eye']-ref['eye']) <= 72
            and abs(g['faceWidth']-ref['faceWidth']) <= .10*ref['faceWidth'])


def stable_scenes(segments, frames, width, geometry, stride):
    # Keep the real cut list for rhythm decisions. Matching shots share one
    # base crop, so a hand passing the camera cannot cause a two-frame jump.
    groups = []
    for a,b,lock in segments:
        g = geometry(frames[a:b],width)
        if (not lock and groups and not groups[-1][0][2]
                and same_angle(g,groups[-1][0][3],width)):
            groups[-1].append((a,b,lock,g))
        else:
            groups.append([(a,b,lock,g)])
    for group in groups:
        rows = frames[group[0][0]:group[-1][1]]
        g = geometry(rows,width)
        hair = [r['measuredCrown'] for r in rows if 'measuredCrown' in r]
        if g and len(hair)>=max(5,.7*len(rows)):
            g['headroom']=median(hair)
            g['keepRight']=any('hand' in r and r['hand'][2]>=width-28 for r in rows)
            g['keepLeft']=any('hand' in r and r['hand'][0]<=28 for r in rows)
        if g and sum(bool(row.get('desk')) for row in rows)*stride >= .15*len(rows):
            g['desk'] = True
        locked = group[0][2]
        scale, anchor, reason = (1.,[.5,.5],locked) if locked else portrait(g,width)
        for a,b,_,local in group:
            yield dict(first=a,stop=b,scale=scale,anchor=anchor,lock=reason,
                       chin=round(local['chin'],2) if local else None,
                       crown=round(local['top'],2) if local else None,
                       faceX=round(local['x']/width,4) if local else None,
                       faceWidth=round(local['faceWidth']/width,4) if local else None)


def uniform_box(width, caption_y, chin, bands):
    """Single rectangular doctor insets share a 4:3 frame across the timeline.

    Coordinates are normalized to 1920 high. Only the display aspect affects
    size. Hand detections inform review and never alter this rectangle.
    """
    fit = min(1., width/1080)
    w,h = 576*fit,432*fit
    y = ceil(max(caption_y + 72*fit, chin + 42*fit))
    for top,bottom in sorted(bands):
        if y+h <= top-28*fit:
            break
        y = max(y, ceil(bottom+28*fit))
    if y+h > 1794:
        raise ValueError('统一嵌图与人脸、原字幕或底部提示冲突，须核对原字位置或调整素材时段。')
    return [round((width-w)/2,3),y,w,h]


def boxes(groups, aspect, width, fit, room):
    result = []
    for a,b,mask in groups:
        # Use the first shot's intended composition throughout a continuous run.
        shape = aspect
        if shape == 'group':
            shape = {'square':'1:1','portrait':'1:1','landscape':'3:2'}.get(mask,'4:3')
        ratio,unit,height = {'1:1':(1.,2,488),'4:3':(4/3,6,432),'3:2':(1.5,4,432)}[shape]
        y,end = room(range(a,b))
        h = unit*int(min(height*fit,end-y,width*.84/ratio)/unit)
        w = round(h*ratio)
        result.append(dict(first=a,stop=b,aspect=shape,box=[round((width-w)/2,3),y,w,h]))
    return result


def subtitle_accents(plan, times, bounds):
    """Only accent exact, editor-verified words. Never rewrite speech."""
    names = plan.get('medicineNames',[])
    if not isinstance(names,list) or not all(isinstance(n,str) and n.strip()==n and n for n in names):
        raise ValueError('medicineNames 请逐项填写本期原声中核准的完整药名')
    names = set(names)
    for n in names:
        if not any(n in c['text'] for c in plan['captions']):
            raise ValueError(f'「{n}」未完整出现在本期字幕中。请核实原声和断句。')
    accents = []
    for c in plan['captions']:
        hits = {n for n in names if n in c['text']}
        hits = [n for n in hits if not any(n!=other and n in other for other in hits)]
        if not hits:
            continue
        word = hits[0]
        if len(hits)>1 or c['text'].count(word)!=1:
            raise ValueError(f'{c["start"]} 秒有多个药名，按原声拆成短句，保留每个完整药名。')
        if c.get('highlight',word)!=word:
            raise ValueError(f'{c["start"]} 秒请只在主字幕中突出「{word}」。')
        ids = bounds(times,c['start'],c['end'])
        if ids:
            accents.append([ids.start,ids.stop,word])
    for shot in plan['shots']:
        for item in shot['items']:
            if any(n in (item.get('caption') or '') for n in names):
                raise ValueError('药名只在口播主字幕中强调，请去掉素材上的重复药名。')
    return accents
