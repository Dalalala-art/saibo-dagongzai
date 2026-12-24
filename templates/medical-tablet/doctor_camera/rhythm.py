"""Candidate accents must survive speech, visual and editorial gates.
All joins and measurements use the source clock. Strength is not medical advice."""
from bisect import bisect_left
import math
import re
from statistics import median
from .composition import bounds,clamp,numeric,geometry,safe,CutTimes
from .mixed import shot_layout

# Fallbacks for ordinary corrected Mandarin captions. Other ideas can be marked
# by the editor using framing.emphasis; a phrase alone cannot trigger movement.
CUES=re.compile(r'特别要注意|尤其要注意|一定要记[好住]|千万(?:不[要能]|别)|千万要|一定要留意|一定要注意|'
                r'别忽略|切记|记住这|划重点|最重要的|关键在于|真正要|问题在于|并不代表|不等于|'
                r'反而|恰恰相反|其实并不|完全相反|也不能|尤其是|要当心|一定要|千万|千万別|反而會|一定要記[好住]')
POSITIVE=re.compile(r'轻推|推近|靠近|转折|纠正|抬眼|抬头|重音|强调|当面提醒')
NEGATIVE=re.compile(r'(?:不宜|不要|不用|不做|不必|不需要|无需|取消|不能|不再|避免|禁止|别|不)(?:再|额外|做|使用|进行|任何|轻微|轻轻|继续|叠加|给|加|做一次|人物|画面){0,3}(?:轻推|推近|靠近|放大|推镜|缩放)|原片已|(?:保留|保持|维持)(?:原景|原镜|原构图|原画面|原比例)')

def norm(s):
    return re.sub(r'[\W_]+','',s)

def word_index(transcript):
    chars=[];word_times=[]
    for segment in transcript['segments']:
        for w in segment.get('words',()):
            t=norm(w['text'])
            if not t:continue
            a,b=w['start'],w['end']
            for p,ch in enumerate(t):
                chars.append(ch)
                word_times.append((a+(b-a)*p/len(t),w.get('probability',.8)))
    return ''.join(chars),word_times

def semantic(captions,transcript,decisions,config):
    chars,anchors=word_index(transcript)
    given=config.get('emphasis')
    if 'emphasis' in config and not isinstance(given,list):
        raise ValueError('framing.emphasis 使用含 at、cue 和 reason 的数组，留空数组即不推近。')
    if given is not None:
        for e in given:
            if (not isinstance(e,dict) or not numeric(e.get('at')) or not isinstance(e.get('cue'),str)
                    or not norm(e['cue']) or not isinstance(e.get('reason'),str) or not e['reason'].strip()):
                raise ValueError('指定重音需给出原声秒数 at、原词 cue 和具体语义 reason')
            hit=next((j for j,c in enumerate(captions) if c['start']-.06<=e['at']<c['end']+.06
                      and e['cue'] in c['text']),None)
            if hit is None:raise ValueError(f'{e["at"]:.3f} 秒附近找不到指定的字幕词，请复听再校正。')
            yield hit,e['cue'],e['at'],4.0,e['reason']
        return
    for j,c in enumerate(captions):
        a,b=c['start'],c['end']
        for match in CUES.finditer(c['text']):
            cue=match.group()
            # Match word instances by proximity within the corrected subtitle,
            # never by zipping transcript rows with their resegmented captions.
            pos=a+(b-a)*len(norm(c['text'][:match.start()]))/max(1,len(norm(c['text'])))
            # Lead-in particles (e.g. 也 in 也不能) are not the stressed syllable.
            head=1 if cue.startswith(('也','并')) else 0
            hits=[anchors[z.start()+head] for z in re.finditer(re.escape(cue),chars)
                  if a-.38<=anchors[z.start()+head][0]<b+.15]
            if not hits:continue
            at,prob=min(hits,key=lambda h:abs(h[0]-pos))
            if abs(at-pos)>.58:continue
            if prob<.48:at=(at+2*pos)/3
            nearby=[why for lo,hi,why in decisions if lo-.08<=at<hi+.08]
            if not nearby or any(NEGATIVE.search(s) for s in nearby):continue
            key=any(POSITIVE.search(s) for s in nearby)
            if cue in ('尤其是','一定要','千万') and not key:continue
            strength=1.25 if cue in ('反而','恰恰相反','并不代表','不等于') or '记' in cue else 1
            why='语义转折' if cue in ('反而','恰恰相反','也不能','并不代表','不等于') else '当面提醒'
            yield j,cue,at,strength+(.62 if key else 0),why

def onset(voice,t,caption):
    """Find a local rise sustained across several speech-band windows.
    Relative levels preserve speech with a music bed and reject isolated clicks."""
    a=max(8,round(max(caption['start']-.075,t-.19)*100))
    b=min(len(voice)-11,math.floor(caption['end']*100)-11,round((t+.305)*100))
    if b<=a:return None
    neighbourhood=sorted(voice[max(a-95,0):b+95])
    typical=neighbourhood[round(.65*(len(neighbourhood)-1))]
    scores=[]
    for i in range(a,b+1):
        before=median(voice[i-7:i-1])
        after=median(voice[i+1:i+8])
        jump=after-before
        if after<max(-62,typical-10) or jump<4.3 or max(voice[i:i+9])<typical-4:continue
        if sum(x>before+3 for x in voice[i:i+10])<5:continue
        scores.append((min(jump,31)-abs(i-100*t)*.37+min(0,after-typical)*.38,i,jump))
    if not scores:return None
    _,i,gain=max(scores)
    return i/100,round(gain,2)

def _accent(frame,stop,times,rows,width,sc,layout,cue,at,entry,boost,why,line,exit_kind):
    """One optical move and a static hold. Reframe and accent are combined in export."""
    base=sc['scale']
    points=rows[frame:stop]
    g=geometry(points,width)
    if not g or g['faceWidth']*base>width*.615:return '已是近景'
    if any(q['face'][8]<.50 for q in points):return '面部位置不确定'
    if any('hand' in q and q['hand'][1]<1615 for q in points):
        return '优先保留原有手势'
    end=bisect_left(times,times[frame]+.30,frame,stop)
    eyes=[q['face'][7] for q in rows[frame:end]]
    if not eyes or median(eyes)<.127:return '表情未展开'
    # Favor a change of gaze or head movement, not a second camera recoil.
    track=[q['face'][1] for q in rows[max(sc['first'],frame-3):end]]
    travel=max(track)-min(track)
    if travel>g['faceWidth']*.17:return '医生正在大幅移动'
    first=rows[frame]['face']
    anchorX=clamp(first[0],width*.27,width*.73)
    anchorY=clamp(first[1],380,1210)
    if g['bottom']>1840:anchorY=1920
    elif g['bottom']>1740:anchorY=max(anchorY,1530)
    strength=clamp(.049+.0006*min(24,boost)+.010*(.51-g['faceWidth']/width)
                   -.00032*min(travel,37),.034,.07)
    # Solve for the largest safe union, including the resting pose. Additional
    # headroom is paid for by reducing the move, not letting text chase the chin.
    bx,by=sc['anchor'][0]*width,sc['anchor'][1]*1920
    x=base*anchorX+(1-base)*bx
    y=base*anchorY+(1-base)*by
    cap=layout['captionY']-78*min(1,width/1080)
    for m in range(round(strength*1000),24,-1):
        gain=m*.001
        scale=base*(1+gain)
        if scale>1.17:continue
        ax=((base-1)*bx*(1+gain)+x*gain)/(scale-1)
        ay=((base-1)*by*(1+gain)+y*gain)/(scale-1)
        if safe(g,scale,ax,ay,width,62,cap):break
    else:return '发顶、手势或下巴余量不足'
    pace=len(norm(cue))/max(.28,abs(entry-at)+.4)
    duration=clamp(.221-.00148*min(28,boost)+.00084*min(26,travel)
                   +min(.033,.0032*pace),.17,.285)
    settle=bisect_left(times,times[frame]+duration-1e-6,frame,stop)
    if settle>frame+2 and settle<stop and times[settle]-times[frame]-duration>duration-(times[settle-1]-times[frame]):settle-=1
    if settle>=stop or settle-frame<3 or times[stop-1]-times[settle]<.42:return '无足够停留'
    return dict(first=frame,settle=settle,stop=stop,sourceStart=round(times[frame],6),
        sourceSettle=round(times[settle],6),lastSourceFrame=round(times[stop-1],6),
        cue=cue,line=line,reason=why,wordTime=round(at,3),onset=entry,contrastDb=boost,
        headTravel=round(travel,2),scale=round(1+gain,5),anchor=[round(x/width,7),round(y/1920,7)],
        attack=round(clamp(.45+boost*.014-travel*.006,.31,.91),5),
        rise=round(times[settle]-times[frame],6),fall=0,exit=exit_kind)


# A deliberate move must end on a *visible* cut. A clause boundary can veto
# a move, never manufacture a new cut, crop reset or reverse zoom.
_INTRO=re.compile(r'^(?:大家好|朋友们好|我是(?:一名|一位|来自|你们的|.{0,10}(?:医生|大夫|主任|医师)|.{2,4}$)|'
                  r'我叫|这里是|作为一名|今天(?:我|我们)?(?:想|来|要)?(?:和大家|给大家|跟大家)?(?:分享|聊|讲)|'
                  r'(?:请|欢迎|不妨|可以|记得|一定要|别忘了)?(?:先)?(?:点个赞|点赞|关注我|收藏|转发|分享给))')
_BRIDGE=re.compile(r'^(?:不过|但是|然而|然后|那么|所以|其实|如果|还有|接下来|首先|其次|最后|'
                   r'第[一二三四五六七八九十0-9]+(?:个|点|种|类|条|步)?|另外|再说|比如|比如说|也就是说|我是|医生|朋友们|我们|大家好)$')
_TOPIC=re.compile(r'^(?:不过|但是|然而|接下来|反过来|另一方面|(?:我们|我)?再(?:来)?(?:说|看)|换句话说|'
                  r'首先|其次|最后|另外|还有(?:一|个)|第[一二三四五六七八九十0-9]+(?:个|点|种|条|类|步|方面|呢|是|$)|'
                  r'总之|说到这里|至于|比如(?:说)?|举个例子|你想吧|我(?:还是|也)?(?:希望|觉得|想说|挺希望)|'
                  r'不妨|(?:大家|很多人|有人|有朋友|有些人)(?:可能|会|都)?(?:问|觉得|认为)|'
                  r'有些.{1,8}(?:患者|朋友)|家里有|那(?:你|我们)?(?:该|应该|怎么))')
_CONDITION=re.compile(r'^(?:如果|假如|倘若|当你|只要|一旦|对于|尤其是|要是)')
_FORWARD=re.compile(r'(?:注意|当心|提醒|留意|记[住好]|记牢|别忽略|切记|划重点|关键在于|问题在于)[啊呀哦呢了吧]*$')


def _beat_gate(plan,speech,line,cue,at,stop,exit_kind,times,until):
    """Reject an emphasis whose natural exit would carry it into another idea.

    Prefer approved caption words for cue placement. Also check the original
    speech across line breaks, since captions may omit connective phrases.
    Compare in retained frames; a deleted take cannot prolong an emphasis.
    """
    rows=plan['captions']
    here=rows[line]
    text=norm(here['text'])
    if _INTRO.match(text) or _BRIDGE.fullmatch(norm(cue)) or (
            _CONDITION.match(text) and re.search(r'(?:家人|家里人|人群|患者|老人|朋友|孩子|孕妇|的人)$',text)):
        return '身份介绍、互动或过渡词，保留原景'
    if exit_kind not in ('source','edit','end','pip','hardcut'):
        return '没有可自然交回原景的剪点'
    if until is not None and times[stop-1]>=until-1e-6:
        return '指定重音已结束，下一自然剪点太晚，保留原景'
    # A forward-looking warning may carry across its own condition into a
    # demonstration. "一定要记好 / 如果… / [演示]" forms one thought.
    forward=bool(_FORWARD.search(text)) and exit_kind in ('pip','hardcut')
    def changed(next_text,first):
        part=norm(next_text)
        if not part:return False
        if _INTRO.match(part) or _TOPIC.match(part):return True
        if _CONDITION.match(part):return not (first and forward)
        return False
    # Only classify new clauses actually visible before the cut. An adjacent
    # title leading a pip by a frame is not a separate spoken thought.
    next_rows=[]
    for c in rows[line+1:]:
        if isinstance(times,CutTimes):
            visible=bounds(times,c['start'],c['end'])
            if not visible:continue
            first=visible.start
        else:
            first=bisect_left(times,c['start']-1e-6)
        if first>=stop-1:break
        if times[first]>=c['end']-1e-6:continue
        if changed(c['text'],not next_rows):
            return f'接下来转入「{c["text"][:12]}」，此前没有自然退点，保留原景'
        next_rows.append(c)
    if not next_rows:return None
    # Use the corrected words to time a boundary when ASR leads the picture.
    # Unknown ASR splits inside a corrected sentence must not create a cut.
    for a,b,spoken in speech:
        if a<=at or a>=times[stop-1]:continue
        c=min(next_rows,key=lambda row:abs(row['start']-a))
        if a>=c['end'] or b<=c['start']:continue
        if abs(c['start']-a)>.45:continue
        if changed(spoken,c is next_rows[0]):
            return f'原声转入「{spoken[:12]}」，此前没有自然退点，保留原景'
    return None


def moves(plan,raw,transcript,speech,times,pts,frames,width,scenes,layout):
    cfg=plan['framing']
    if cfg['mode']!='auto':return [],['按本期要求不推近']
    beats=(plan.get('beatVersion')=='doctor-beats-20261224' and plan.get('editMode')=='mixed')
    untils={}
    if beats and isinstance(cfg.get('emphasis'),list):
        for e in cfg['emphasis']:
            if not isinstance(e,dict) or 'until' not in e:continue
            limit=e['until']
            if (not numeric(limit) or not numeric(e.get('at')) or
                    not any(lo<=e['at']<limit<=hi+1e-6 for lo,hi in plan['ranges'])):
                raise ValueError('framing.emphasis 的 until 应为同一保留段中晚于 at 的原片结束秒数')
            if isinstance(e.get('cue'),str):untils[e['at'],e['cue']]=limit
    reasons=[];candidates=[];decisions=[]
    for row in plan['visualReview']:
        if 'doctor' in row:
            i,j=row['lines']
            if isinstance(times,CutTimes):
                decisions.extend((a,b,row['doctor']) for a,b,_ in speech[i-1:j])
            else:
                decisions.append((speech[i-1][0],speech[j-1][1],row['doctor']))
    placed=[]
    if isinstance(times,CutTimes):
        for shot in plan['shots']:
            ids=bounds(times,shot['start'],shot['end'])
            if ids:placed.append((ids,shot_layout(plan['editMode'],shot)))
    for line,cue,at,priority,why in semantic(plan['captions'],transcript,decisions,cfg):
        c=plan['captions'][line]
        beat=onset(raw['voiceDb'],at,c)
        if not beat:
            reasons.append(f'{at:.2f}s「{cue}」缺少清楚起音');continue
        enter,gain=beat
        start=max(c['start']-.04,enter-clamp(.038+.0006*gain,.035,.06))
        lo,hi=0,len(times)
        if isinstance(times,CutTimes):
            visible=bounds(times,c['start'],c['end'])
            if not visible:continue
            lo,hi=next((a,b) for a,b in times.sections if a<=visible.start<b)
        i=bisect_left(times,start,lo,hi)
        if i>lo and (i==hi or abs(times[i-1]-start)<abs(times[i]-start)):i-=1
        if not 0<=i<len(times) or abs(times[i]-start)>.08:continue
        sc=next(x for x in scenes if x['first']<=i<x['stop'])
        reason=sc['lock']
        if times[i]-times[sc['first']]<.40:reason='刚开始或紧接剪点'
        stop=sc['stop'];exit_kind=sc['exit']
        # Test adjacency on the retained clock, including after a backward cut.
        for ids,view in placed:
            if pts[ids.start]<pts[i]+.76 and (ids.stop==len(pts) or pts[ids.stop]>pts[i]-.24):
                reason='留给素材或动作';break
            if view in ('hardcut','pip') and i<ids.start<stop:
                stop=ids.start
                exit_kind=view
                break
        for s in (() if isinstance(times,CutTimes) else plan['shots']):
            if s['start']<times[i]+.76 and s['end']>times[i]-.24:
                reason='留给素材或动作';break
            view=shot_layout(plan['editMode'],s)
            if (view in ('hardcut','pip') and s['start']>times[i]
                    and s['start']<times[stop-1]):
                stop=bounds(times,s['start'],s['end']).start
                exit_kind=view
                break
        if beats and not reason:
            reason=_beat_gate(plan,speech,line,cue,at,stop,exit_kind,times,untils.get((at,cue)))
            if not reason and 'emphasis' not in cfg and cue in ('反而','尤其是','也不能','一定要','千万'):
                support=[note for lo,hi,note in decisions if lo-.08<=at<hi+.08]
                if not any(POSITIVE.search(x) for x in support):
                    reason='单凭连接词或引导词无法确认重音，保留原景'
        if not reason and times[stop-1]-times[i]>14:
            reason='缺少自然的近景结束点'
        hit=reason or _accent(i,stop,times,frames,width,sc,layout,cue,at,enter,gain,why,line,exit_kind)
        if isinstance(hit,str):
            reasons.append(f'{at:.2f}s「{cue}」{hit}');continue
        score=priority+.36*min(1,gain/24)+.10*min(1,hit['headTravel']/18)
        candidates.append((score,hit))
    chosen=[]
    # Keep emphases sparse. Compare across cuts using retained time, especially
    # after long discarded sections, and never force the presence of a move.
    for _,hit in sorted(candidates,key=lambda x:-x[0]):
        if any(abs(pts[hit['first']]-pts[e['first']])<9.5 or
               abs(hit['line']-e['line'])<=1 or
               (hit['first']<e['stop'] and hit['stop']>e['first']) or
               (hit['cue']==e['cue'] and abs(pts[hit['first']]-pts[e['first']])<42)
               for e in chosen) or len(chosen)>=max(1,math.ceil(pts[-1]/33)):
            reasons.append(f'{hit["sourceStart"]:.2f}s「{hit["cue"]}」保留更强的重音')
            continue
        chosen.append(hit)
    chosen.sort(key=lambda x:x['first'])
    return chosen,reasons
