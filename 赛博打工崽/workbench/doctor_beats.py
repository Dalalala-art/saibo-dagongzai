"""Editorial aids for new mixed doctor jobs. Cue times are on the source clock."""
import bisect
import math
import re

VERSION='doctor-beats-20261224'

REVISION='doctor-mixed-20261224-r2'

def revised(p):
    return p.get('editMode')=='mixed' and p.get('mixedRevision')==REVISION

_NO_MUSIC=re.compile(r'(?:不要|无需|不用|不(?:用再|再|用|要|需|必)?(?:加|配|混入|放)|不另加|关掉|取消|撤掉|去掉|关闭|移除|别加|不需要|不放|不配|禁止)(?:再|新增|添加|增加|加|任何|背景|这首|新的|额外|的|\s)*(?:配乐|音乐|BGM)|只(?:用|留|保留)原声',re.I)

def music_mode(job):
    """The server, not the editor's plan, determines the music permission."""
    mode='off' if job.get('noExtraMusic') or _NO_MUSIC.search(job.get('materialNote','')) else (
        'manual' if job.get('backgroundMusic') else 'auto')
    for event in job.get('parts',{}).get('video',{}).get('history',[]):
        if event.get('role')!='user':continue
        for line in event.get('text','').splitlines():
            line=line.strip()
            if _NO_MUSIC.search(line):mode='off'
            elif re.fullmatch(r'(?:采用推荐配乐|选用配乐|配乐换成)《[^《》\n]+》[。！]?',line):mode='manual'
            elif re.fullmatch(r'(?:恢复|使用|开启)?自动(?:配乐|选曲)[。！]?',line):mode='auto'
    return mode

def score_music(p):
    """The listener can specify a track and dramatic arc. Otherwise use the retained speech."""
    note=p.get('audioReview') or {}
    mood=note.get('mood','')
    if not isinstance(mood,str):raise ValueError('请用文字记录本期情绪')
    text=' '.join(str(c.get('text','')) for c in p.get('captions',[]))
    if note.get('track'):
        if not _line(mood) or not _line(note.get('musicWhy')):
            raise ValueError('自选本地曲请记录 audioReview.mood 与 musicWhy')
        return note['track'],note['musicWhy']
    from doctor_sound import music_catalog
    library=music_catalog()
    if not library:return None,'本地曲库为空，保留原声。'
    def pick(category,reason):
        # Only opt-in tracks are eligible. Keep manual and reviewed selections available.
        for name,record in library.items():
            if record.get('mood')==category:return name,reason
        return None,'本地曲库中没有匹配本期情绪的曲目，保留原声。'
    def matches(pattern):return bool(re.search(pattern,mood or text))
    if matches('亲情|家人|父亲|母亲|儿子|爸妈|担心|不敢|陪伴|温暖|回忆|犹豫|安慰|共情|害怕'):
        return pick('warm','给人物故事与迟疑留空间，转到具体提醒时降低音乐。')
    if matches('紧迫|紧张|悬念|警示|危急|突然倒|急救|危险信号|立即拨打'):
        return pick('urgent','托住开头的紧迫感，具体处置步骤优先听清人声。')
    if re.search('轻松活泼|快节奏|高能量|欢快',mood) and not re.search('急救|死亡|危重|昏迷|自杀|丧失意识',text):
        return pick('lively','口播明确轻快，保留动作节奏，重点词让位。')
    if matches('舒缓|鼓励|慢慢|坚持|康复|好转|希望|恢复|生活习惯'):
        return pick('gentle','配合舒缓叙述和行动鼓励，保留句尾停顿。')
    return pick('neutral','以简洁底乐衬托解释和并列项，避免抢过口播。')

def resolved(p):
    """Pure resolution shared by review, cache, sound render and verification."""
    if not revised(p):return p
    listen=p.get('audioReview') or {}
    if not isinstance(listen,dict):raise ValueError('请填写原声复听记录')
    mode=p.get('musicMode','auto')
    if mode not in ('off','manual','auto'):raise ValueError('请核对本期配乐选择')
    if p.get('musicSuggestion'):raise ValueError('新版混合风格不使用待选建议，按本期音乐开关和复听结论执行')
    if mode=='off' or listen.get('bed')!='none':
        if p.get('backgroundMusic') or 'musicRange' in p or listen.get('track'):
            raise ValueError('未确认干净原声或已关闭配乐，不能再叠加，请移除曲名和时段')
        return p
    if mode=='manual':
        if not p.get('backgroundMusic'):raise ValueError('请保留本期手选配乐')
        return p
    name,reason=score_music(p)
    if not name:
        if p.get('backgroundMusic') or 'musicRange' in p:
            raise ValueError('本地没有匹配的曲目，请核对本期配乐、音乐时段与曲库索引')
        return dict(p,autoMusicReason=reason)
    if p.get('backgroundMusic') and p['backgroundMusic']!=name:
        raise ValueError('自动选曲请填 audioReview.track、mood、musicWhy，勿改写手选栏')
    from doctor_sound import music_file
    music_file(name)
    return dict(p,backgroundMusic=name,autoMusicReason=reason)


def active(p):
    return p.get('editMode')=='mixed' and p.get('beatVersion')==VERSION

QUALIFIER=re.compile('只是|如果|只有|只要|某些|部分|不一定|原因不明|有可能|可能|一般|并非|并不|未必|不能说明|未见')
TURN=re.compile('却|反而|其实|并不|但是|不过|恰恰|事实上|压根|相反|问题在|关键在|不是说|不代表|不等于|不要以为|并非')
ACTION=re.compile('演示|拿起|走路|走两步|走到|端起|伸手|按住|上楼|下楼|喷入|喷药|接着切|夹起|夹住|蘸|放下|扶栏|冲洗|冲一下|抬起|拧开|清洗|倒进|弯腰|起身|举起|咂嘴|发呆|倒地|按压|出现了|症状|没劲|酸痛')
ADVICE=re.compile('赶紧|及时|别自行|不要自己|尽快|去医院|就诊|怎么做|建议你|第一时间|打120|拨打|记住|记好|一定要|最好不|应该做|处理办法')
REPORT=re.compile('有人说|有人问|还有人说|还说呢|我以为|患者说|你可能会想|朋友问|就吃一口')
PERSON=re.compile('我在|我见过|我遇到|见过不少|我想说|实在话|我觉得|身边的|亲人|转告|告诉他|提醒家|总结|最后|收藏|分享给|转发')
LIST=re.compile('第[一二三四五六七八九十1-9][类点个种条步项招]|例如|比如|分别|一是|二是|、')
QUESTION=re.compile('为什么|怎么回事|是什么|哪[些个]|为啥|怎么办|能不能|吗[啊呀呢，。？！?！]*$|[？?]')
METAPHOR=re.compile('就像|比方说|好比|像.{1,9}一样|相当于|似的')
ROLE={
 '判断':'先稳住医生和前提，反差落在后半句。提示音、推近和强调词只取有用的，转入下一层就收。',
 '处置':'让医生当面说完下一步。操作才演示，勿拿就诊后的摆拍顶替指令。提示一次或安静。',
 '举例':'先听类别再辨对象。密集短项同框、一组一声，分开的编号用同音。末项看够后回人。',
 '引用':'先留说话身份，语气转入模仿时再区隔景别。别提前亮出反驳。',
 '提问':'原声提问留悬念。让回答成为下一个变化，先不抢答。',
 '口述':'本人见闻、关心和收束先看医生。若实拍不能多讲一层就留白。',
 '比喻':'先看比喻指向颜色、形态还是过程。别把比喻物当成新对象。',
 '动作':'先找动作起势、接触和结果，圆窗连跨短句。关键细节被挡才全屏，结果说完就退。',
 '条件':'先讲清适用范围，保留限定，不能提前把后果剪成定论。',
 '讲解':'先听完整句意。上下句仍在说同一对象可延续画面，没新增信息则留人。'}
def role(text):
    for name,rx in [('引用',REPORT),('提问',QUESTION),('判断',TURN),('处置',ADVICE),('比喻',METAPHOR),
                    ('口述',PERSON),('举例',LIST),('动作',ACTION),('条件',QUALIFIER)]:
        if rx.search(text):return name
    return '讲解'

def annotated(rows,base):
    result=[]
    for ix,(line,(a,b,text)) in enumerate(zip(base.splitlines(),rows)):
        kind=role(text)
        next_kind=role(rows[ix+1][2]) if ix+1<len(rows) else ''
        note=ROLE[kind]
        if next_kind in ('判断','处置') and kind not in ('判断','处置'):
            note+=' 下一句可能转意，先看当前画面应在哪里结束。'
        if QUALIFIER.search(text) and kind!='条件':note+=' 重点别漏限定。'
        if kind=='动作' and next_kind=='动作':note+=' 和下句试听能否连成一个动作。'
        result.append(line+'  试排 · '+kind+'  '+note)
    return '\n'.join(result)

def selection(job):
    """Only an actual form selection or a deliberate user revision authorizes a bed."""
    track=job.get('backgroundMusic');suggested=False
    for x in job.get('parts',{}).get('video',{}).get('history',[]):
        if x.get('role')!='user':continue
        msg=x.get('text','').strip()
        for line in msg.splitlines():
            line=line.strip()
            m=re.fullmatch(r'(?:采用推荐配乐|选用配乐|配乐换成)《([^《》\n]+)》[。！]?',line)
            if m:track=m[1];suggested=line.startswith('采用推荐配乐')
            elif re.match('^(?:去掉|取消|撤掉|移除|不加|关闭)(?:新增的?|已选的?)?(?:配乐|背景音乐|BGM)',line,re.I):
                track=None;suggested=False
    return track,suggested

def approved(job):
    return selection(job)[0]

def proposal_range(job):
    name,suggested=selection(job)
    if not suggested:return None
    video=job.get('parts',{}).get('video',{})
    check=video.get('sourceCheck',{})
    m=check.get('beats',{}).get('music',{})
    rec=m.get('proposal') or {}
    if rec.get('track')==name:return [rec['start'],rec['end']]
    if m.get('selected')==name:
        return (check.get('sound',{}).get('music') or {}).get('sourceRange')
    return None

def locked(job,p):
    if job.get('beatVersion')!=p.get('beatVersion'):
        raise ValueError('请保留本次新建任务的节奏判断版本')
    if job.get('mixedRevision')!=p.get('mixedRevision') or (job.get('mixedRevision') and not revised(job)):
        raise ValueError('请恢复本期混合判断版本')
    if not active(job):return
    if revised(job):
        if p.get('musicMode')!=music_mode(job):raise ValueError('请恢复本期自动、手选或不另加配乐的选择')
        resolved(p)
        if p['musicMode']!='manual':return
    if p.get('backgroundMusic') and p.get('backgroundMusic')!=approved(job):
        raise ValueError('未选定该配乐。请先给出建议，用户在选曲框选择或单独发送“采用推荐配乐《曲名》”后才能混入。')

    chosen,suggested=selection(job)
    if chosen and (p.get('audioReview') or {}).get('bed')=='none' and p.get('backgroundMusic')!=chosen:
        raise ValueError('请按本期用户选曲混入。如用户取消请移除配乐')
    if suggested and p.get('backgroundMusic'):
        expected=proposal_range(job)
        if not expected or expected!=p.get('musicRange'):
            raise ValueError('采用推荐配乐时请使用审片卡原片时段，不得改成整片或其他区间')

def _sec(n):return type(n) in (float,int) and math.isfinite(n)
def _line(x):return isinstance(x,str) and 3<=len(x.strip())<=420

def music(p,clock):
    p=resolved(p)
    listen=p.get('audioReview') or {}
    if not isinstance(listen,dict) or listen.get('bed') not in ('none','present','unclear') or not _line(listen.get('why')):
        raise ValueError('请先复听原片，填写 audioReview.bed（none、present、unclear）和 why。无法辨别时标 unclear，保留原混音')
    result=dict(bed=listen['bed'],why=listen['why'])
    chosen=p.get('backgroundMusic')
    if listen['bed']!='none':
        if chosen or p.get('musicSuggestion'):
            raise ValueError('原片已有或无法分辨背景乐，勿叠加或推荐第二首。保留原声，必要时核准干声')
        return result
    if revised(p):
        if p.get('musicMode')=='off':return dict(result,silenceReason='本期选择不另加配乐')
        if p.get('musicMode','auto')=='auto':
            if not chosen:return dict(result,silenceReason=p['autoMusicReason'])
            return dict(result,selected=chosen,automatic=True,decision=p['autoMusicReason'],mood=listen.get('mood',''))
    if chosen:
        if p.get('musicSuggestion'):raise ValueError('选曲后请移除建议，核对实际时段')
        return dict(result,selected=chosen)
    if 'musicRange' in p:raise ValueError('建议时段请写入 musicSuggestion，未选曲不能混入')
    rec=p.get('musicSuggestion')
    if not rec and _line(listen.get('silenceReason')):
        return dict(result,silenceReason=listen['silenceReason'])
    if not rec:
        from doctor_sound import music_catalog
        if not music_catalog():return dict(result,silenceReason='本地曲库为空，保留原声。')
    if not isinstance(rec,dict):
        raise ValueError('无原配乐时请给出本片曲名、情绪、原片进出点和理由。若留白更好请填 audioReview.silenceReason')
    from doctor_sound import music_file
    name=rec.get('track');music_file(name)
    a,b=rec.get('start'),rec.get('end')
    if not (_sec(a) and _sec(b) and 0<=a<b<=p['ranges'][-1][1]+.000001 and
            any(lo<=a<hi for lo,hi in p['ranges']) and any(lo<b<=hi+.000001 for lo,hi in p['ranges'])
            and _line(rec.get('why')) and _line(rec.get('mood'))):
        raise ValueError('配乐建议需填写有效的情绪、理由和保留原片内的进出点。不能落在删剪段内')
    tt=[float(clock.points[k]*clock.tick) for k in clock.selected]
    edges=clock.pts+[clock.duration]
    out=[round(float(edges[bisect.bisect_left(tt,t-1e-6)]*clock.tick),3) for t in (a,b)]
    if out[1]-out[0]<2:raise ValueError('推荐段太短，无法容纳淡入淡出，请选完整乐句或留白')
    return dict(result,proposal=dict(track=name,start=a,end=b,preview=out,mood=rec['mood'],why=rec['why']))

def review(p,clock,mix):
    """Point at clashes in the actual cut, keeping editorial discretion over pauses and holds."""
    times=[float(clock.points[i]*clock.tick) for i in clock.selected]
    warn=[];segments=mix['segments'];shots=p['shots']
    def flag(at,why):warn.append(dict(at=round(at,3),reason=why))
    for n,s in enumerate(segments):
        view=s['layout']
        if view=='doctor':
            if 0<n<len(segments)-1 and .5<=s['seconds']<1.2 and segments[n-1]['layout'] in ('pip','hardcut'):
                flag(times[s['first']],'短暂回人后又换素材，核对这一眼有没有完成反应或一句话')
            continue
        if view=='opening':continue
        row=shots[s['shot']-1];a,b=row['start'],row['end']
        if s.get('cropReview'):flag(a,s['cropReview'])
        for c in p['captions']:
            if not a-.000001<=c['start']<b-.000001:continue
            kind=role(c['text'])
            if kind in ('处置','判断') and a+.12<c['start'] and c['start']+.12<b:
                flag(c['start'],'镜头压到新的'+kind+'，确认前一动作是否已经完成，需不需要把判断交回医生')
            if kind in ('口述','比喻') and view in ('pip','hardcut','inset'):
                flag(c['start'],'核对素材是否增加信息，别用普通氛围空镜或把比喻当作实物')
        if view=='hardcut' and row.get('purpose')=='detail' and sum(a<=c['start']<b for c in p['captions'])>=3:
            flag(a,'特写跨过多句，核对细节看清之后是否还在变化')
    for c in p['captions']:
        text=c['text'];word=c.get('highlight')
        if word and QUALIFIER.search(text) and not QUALIFIER.search(word):
            flag(c['start'],'强调词未含限定，检查突出显示会不会把可能、部分或否定剪成定论')
    return dict(version=VERSION,attention=warn,music=music(p,clock))
