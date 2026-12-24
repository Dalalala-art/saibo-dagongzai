"""Source-anchored decisions and display order for new mixed fine edits."""
import json
import math
import re

VERSION = 'doctor-structure-20261224'

def active(p):
    return p.get('structureVersion') == VERSION and p.get('editMode') == 'mixed'

def descending(ranges):
    return any(a[0] > b[0] for a,b in zip(ranges,ranges[1:]))

def reordered(p):
    return (active(p) and not p.get('packagingOnly') and not p.get('keepSourceTiming')
            and descending(p['ranges']))

CHOICES = {'keep':'保留原序','local':'局部调整','rebuild':'重构主线'}
# Signals direct the editor to source audio, never to automatic deletion.
SCENE = re.compile(r'我有[个一位]*朋友|门诊.{0,7}(遇|来)|有[一位个名]+(病人|患者|朋友)|有一次|我接诊|我遇到')
PIVOT = re.compile(r'后来|最后|没想到|直到|结果|才发现|反而|才反应|其实|原来|问他|问我')
QUOTE = re.compile(r'我再|我.{0,2}等[几两一0-9]|再等等|再等|我不敢|我以为|我怕|我想问|怎么办|为啥|为什么|[?？]')
SIDE = re.compile(r'还有就是|顺便|另外一个|另外再|再说一个|说到这里|说完.{1,8}再')
DETOUR = re.compile(r'点[个下]?赞|收藏|关注我|转发给|先来聊聊|先给大家|自我介绍|我是.{1,10}(医生|主任)')
SEQUENCE = re.compile(r'第[一二三四五六七八九十1-9]|首先|然后|最后一步|先.{1,8}再.{1,10}')
CONTEXT = re.compile(r'不一定|可能|如果|对于|部分|某些|除非|未必|不建议|不代表|不要|不能|并非|禁忌|慎用|务必|立即|急救|适用|毫克|就医|前提|仅限|一旦')
DEPENDENT = re.compile(r'^(?:所以|第二|第三|然后|但是|不过|这种|这个结果|他才|它就|上述|那么|才会|否则|因此)')
def _compact(x):
    return re.sub(r'[\W_]+','',x)

def source_rows(folder):
    path=folder/'transcript.json'
    if not path.is_file() or path.is_symlink():
        raise ValueError('结构判断需要本期原片转写')
    lines=[]
    for s in json.loads(path.read_bytes()).get('segments',[]):
        if s['text'].strip() and s['end']>s['start']:
            lines.append((s['start'],s['end'],s['text'].strip()))
    if not lines:raise ValueError('没有可用原话，请先复听原声校准转写')
    return lines

def compare(rows,locked=False):
    """Propose a comparison, not an EDL. Read combinations, not visit counts."""
    def hits(rx):
        return [i for i,(_,_,s) in enumerate(rows) if rx.search(s)]
    scenes,turns,quotes,branches,pads,steps=map(hits,(SCENE,PIVOT,QUOTE,SIDE,DETOUR,SEQUENCE))
    first=scenes[0] if scenes else None
    story=first is not None and any(i>first for i in turns)
    independent=[i for i in quotes if not DEPENDENT.match(rows[i][2]) and not CONTEXT.search(rows[i][2])]
    # A proposed question must be intelligible out of context. Alone, a generic
    # interjection or a deictic follow-up is not an alternative opening.
    independent=[i for i in independent if len(_compact(rows[i][2]))>3]
    if locked:
        choice,why='keep','遵守本期保序或锁时要求，优先保留完整语境。'
    elif story and any(i>first for i in branches) and any(i>first for i in independent):
        choice,why='rebuild','故事已有转折，后面又换话题。试将能独立听懂的原话引到这件事，比较保留和移出旁支后是否更完整。'
    elif pads and any(i>pads[0] for i in steps+turns+scenes):
        choice,why='local','具体信息前有互动或介绍。试缩短这一段，保护前提、步骤和问答次序。'
    elif story and first>0 and (any(i<first for i in branches) or DETOUR.search(rows[0][2])):
        choice,why='local','试从具体经历切入，核对前面是否交代了不能省的身份或条件。'
    elif steps:
        choice,why='keep','逐项说明优先保留依赖次序，核对数量与每一项，避免把后果移到条件之前。'
    else:
        choice,why='keep','未发现必须改动的结构证据。比较开头承诺与后文兑现，先听原序。'
    if locked:
        trial='只在获准修改的部分做处理。'
    elif story:
        trial='试听人物的原话与原开场，比较谁更快交代困境。按当事人、变化、实际结果和医生回应核对因果。'
    elif steps:
        trial='对照原声复核每项的对象、适用条件和动作顺序。只移出不影响理解的重复铺垫。'
    elif turns and quotes:
        trial='先听问题和它的直接回应，若中间绕远，试把解释放回对应问题之后。'
    else:
        trial='听完开场能否明确问题，结尾给出什么回应。没有更自然的方案就保留原结构。'
    def refs(indices):
        return [dict(line=i+1,at=rows[i][0],text=rows[i][2][:46]) for i in indices[:4]]
    return dict(suggested=choice,why=why,trial=trial,candidates={label:refs(indices) for label,indices in (
        ('人物和处境',scenes),('原话或疑问',independent),('转折和结果',turns),
        ('可能的旁支',branches),('需核对的铺垫',pads),('条件和风险',hits(CONTEXT))) if indices})

def reading(folder,p):
    rows=source_rows(folder)
    obj=compare(rows,p.get('keepSourceTiming'))
    lines=['【结构初读 · 全部原声，S 为原稿行，不能代替听原声】',
           '先比较「'+CHOICES[obj['suggested']]+'」。'+obj['why'],obj['trial']]
    for label,items in obj['candidates'].items():
        lines.append(label+'　'+' / '.join(f"S{x['line']} {x['at']:.2f}秒 {x['text']}" for x in items))
    if p.get('structureReview'):
        lines.append('本次剪辑顺序（原片秒） '+str(p['ranges']))
    lines.append('下方行号只对应当前保留段。按本期结构取舍复听后再填 visualReview。')
    return '\n'.join(lines)+'\n'

def locked(owner,p):
    v=owner.get('structureVersion')
    if p.get('structureVersion')!=v or (v is not None and (
        not active(p) or p.get('packagingOnly') is not False or
        p.get('mixedRevision')!='doctor-mixed-20261224-r2' or
        owner.get('mode','fine')!='fine' or owner.get('packagingOnly'))):
        raise ValueError('请保留本期结构判断版本。只有新建混合精剪可重构')
    if v is None and p.get('structureReview') is not None:
        raise ValueError('本期没有启用结构重剪，请沿用原工程')

def _span(p,start,stop):
    return next((i for i,(a,b) in enumerate(p['ranges']) if a-1e-6<=start<stop<=b+1e-6),None)

def ordered(p,seq,label):
    prior=(-1,0)
    for a,b in seq:
        if any(type(t) not in (float,int) or not math.isfinite(t) for t in (a,b)):
            raise ValueError(label+'须用原片秒数')
        i=_span(p,a,b)
        if i is None or (i,a)<prior:
            raise ValueError(label+'请按成片顺序填原片时码，每项在同一保留段内，不跨剪点、不重叠')
        prior=i,b

def decision(p):
    if not active(p):return
    review=p.get('structureReview')
    if not isinstance(review,dict) or not isinstance(review.get('choice'),str) or review.get('choice') not in CHOICES:
        raise ValueError('请先听全片，填写 structureReview 的主线、结构取舍与原话依据')
    for k in ('main','why','opening','payoff','safety'):
        value=review.get(k)
        if not isinstance(value,str) or not _compact(value) or len(value)>500 or value.strip() in ('略','同上','无','待定','待填'):
            raise ValueError('请根据本片具体内容填写 structureReview.'+k)
    mode=review['choice']
    if p.get('keepSourceTiming') and mode!='keep':
        raise ValueError('本期锁定时间线，只能保留原序')
    if descending(p['ranges']) and mode=='keep':
        raise ValueError('选择保留原序时不能前移或重排原声')
    if mode!='keep':
        reason=review.get('changes')
        if not isinstance(reason,str) or len(reason)>600 or not _compact(reason) or reason.strip() in ('无','略','同上','待填'):
            raise ValueError('请写明 structureReview.changes 实际移走或调整的内容与衔接')
    captions=p.get('captions') or []
    if not captions:raise ValueError('结构核对需要本期口播字幕')
    opening=_compact(review['opening'])
    script=''.join(_compact(c['text']) for c in captions)
    if not script.startswith(opening):
        raise ValueError('structureReview.opening 须从成片第一句实际字幕开头摘录')
    if _compact(review['payoff']) not in script:
        raise ValueError('structureReview.payoff 须取自保留的实际回应或落点字幕')
    if reordered(p):
        for key,label in (('captions','口播字幕'),('shots','素材'),('sourceNotes','出处')):
            ordered(p,((c['start'],c['end']) for c in p.get(key,[])),label)
        for i,(a,b) in enumerate(p['ranges']):
            if not any(_span(p,c['start'],c['end'])==i for c in captions):
                raise ValueError(f'原片 {a:.3f}–{b:.3f} 秒缺少同步口播，请确认没有孤立残帧')

def preserve_order(job):
    # Honor explicit sequencing notes. Other directions are interpreted in context.
    messages=[job.get('materialNote','')]+[x.get('text','') for x in
        job.get('parts',{}).get('video',{}).get('history',[]) if x.get('role')=='user']
    for text in reversed(messages):
        if re.search(r'(?:不再要求|取消)(?:保留原序|保留原顺序|原序限制)|(?:改为|允许|可以|这次请)(?:重新)?(?:重构|重排)',text):
            return False
        if re.search(r'(?:按|沿用|保持|保留)(?:照)?原(?:片|来|有)?(?:的)?顺序|(?:不要|不需要|不用|禁止|不允许|不做)(?:再)?(?:重构|重排|调换顺序|改变顺序)|保留原序|按原序|保持原序',text):
            return True
    return False

def verify_order(job,p):
    if active(p) and preserve_order(job) and (descending(p['ranges']) or
            (p.get('structureReview') or {}).get('choice')=='rebuild'):
        raise ValueError('本期备注要求保留原顺序，请沿原序处理，勿重构')

def audit(folder,p,clock):
    decision(p)
    rev=p['structureReview']
    rows=source_rows(folder)
    evidence=compare(rows,p.get('keepSourceTiming'))
    order=[]
    start=0
    offset=0
    for lo,hi in clock.cuts:
        dur=clock.points[hi]-clock.points[lo]
        order.append(dict(source=[round(float(clock.points[n]*clock.tick),6) for n in (lo,hi)],
            frames=[offset,offset+hi-lo],output=[round(float(n*clock.tick),6) for n in (start,start+dur)]))
        start+=dur
        offset+=hi-lo
    if rev['choice']!='keep' and clock.cuts==[(0,len(clock.points)-1)]:
        raise ValueError('当前仍完整保留原片。若判断无需改动，请写 keep，否则请落实实际剪辑区间')
    if offset!=len(clock.pts) or start!=clock.duration:raise ValueError('请核对结构与输出帧序')
    # Surface clipped conditions and dependent speech at new joins for a human listen.
    attention=[]
    for a,b,text in rows:
        if CONTEXT.search(text) and any(a+.001<t<b-.001 for pair in p['ranges'] for t in pair):
            attention.append(dict(at=a,reason='剪点落在可能含限定或条件的转写句内，复听原声「'+text[:55]+'」'))
    # Look at both sides of a cut even if an entire qualifier was removed.
    for i,entry in enumerate(order):
        a,b=p['ranges'][i]
        prior=next(((x,y,word) for x,y,word in reversed(rows) if y<=a+.001 and CONTEXT.search(word)),None)
        if prior and a-prior[1]<1.5 and not any(x<prior[1] and y>prior[0] for x,y in p['ranges']):
            attention.append(dict(at=prior[0],reason='剪点前有可能被省去的适用条件，复核「'+prior[2][:55]+'」与下一句关系'))
        if not i or p['ranges'][i-1][1]>a:
            head=next((c['text'] for c in p['captions'] if a<=c['start']<b),'')
            if DEPENDENT.search(head):
                attention.append(dict(at=a,reason='新段起句「'+head[:32]+'」可能依赖前文，核实指代、身份和前提'))
    if (p.get('audioReview') or {}).get('bed') in ('present','unclear') and len(order)>1:
        attention.append(dict(at=p['ranges'][0][0],reason='原片可能有配乐，逐处核对音乐接缝。会跳拍时保留连贯原段'))
    return dict(version=VERSION,choice=rev['choice'],label=CHOICES[rev['choice']],
        main=rev['main'],why=rev['why'],opening=rev['opening'],payoff=rev['payoff'],
        changes=rev.get('changes',''),safety=rev['safety'],suggested=evidence['suggested'],
        reordered=reordered(p),ranges=order,attention=attention,frames=offset,
        duration=round(float(clock.duration*clock.tick),6),originalSeconds=round(float(clock.points[-1]*clock.tick),6))
