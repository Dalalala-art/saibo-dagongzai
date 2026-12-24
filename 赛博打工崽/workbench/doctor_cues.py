"""Speech anchors for the approved local doctor mix. All public times are source seconds.

The fallback only sees corrected captions. A reviewed list can also describe
visible actions or omit an accent already present in the recording.
"""
from bisect import bisect_right
import math
import re

POLICY = 'doctor-sfx-v5-20261223'
SOUNDS = frozenset(('pop', 'group', 'example', 'tip', 'turn', 'swipe',
                    'error', 'drop', 'snap', 'alert', 'cloth', 'ambulance'))


def disabled(note):
    """Recognize a whole-clip opt-out without treating a music-only note as one."""
    text = re.sub(r'\s+', '', str(note or '').lower())
    for part in re.split(r'[，,。；;！!]', text):
        if re.search(r'(?:这里|这段|这一段|开头|片头|片尾|结尾|前半|后半|第.+?段|\d+(?:秒|分|:|：))', part):
            continue  # local edits still need the editor's full list
        if re.search(r'(?:别|不[要用]?)(?:把)?(?:音效|sfx)?(?:关闭|关掉|移除|去掉|取消)', part):
            continue
        if re.search(r'(?:只|仅)(?:留|保留|用)原声$|^纯原声$|^(?:全片)?无音效$|'
                     r'(?:已经|已)(?:有|加|做|配)(?:好|过|了)?(?:了)?(?:完整的?|全片的?)?音效$|'
                     r'音效(?:都|全片|全部)?(?:已经|已)(?:加|做|配)(?:好|过|完)(?:了)?$|'
                     r'(?:不需要|无需|不用|不要|不必|别|禁止|不|取消|去掉|关闭|关掉|撤掉|移除)'
                     r'(?:再|新|额外|另|重复)*(?:添加|增加|加|放|配|使用)?(?:任何|所有)?(?:额外的?|新的?)?'
                     r'(?:(?:bgm|配乐|音乐|背景音乐)[和及、与或])?(?:音效|sfx)(?:了|即可|就行|[和及、与或](?:bgm|配乐|音乐|背景音乐))?$|'
                     r'(?:音效|sfx)(?:也|都|全部)?(?:关掉|去掉|取消|关闭|(?:不要|不用|不必|无需|别|不)(?:再|新|另|重复)*(?:加|放|添加)?)(?:了)?$', part):
            return True
    return False


def _windows(plan, clock):
    # Check both requested ranges and actual retained frame boundaries. A cut may
    # advance by a fraction of a frame. Measure cue spacing on the *output*.
    elapsed = 0
    windows = []
    for i, (lo, hi) in enumerate(clock.cuts):
        first, end = clock.points[lo], clock.points[hi]
        a, b = float(first*clock.tick), float(end*clock.tick)
        start, stop = plan['ranges'][i] if plan.get('ranges') else (a, b)
        windows.append((max(a, start), min(b, stop), float((elapsed-first)*clock.tick), start))
        elapsed += end-first
    return windows


def _number(value, what):
    if type(value) not in (int, float) or abs(value) > 1e12 or not math.isfinite(value):
        raise ValueError(what + '须为有限数字')
    return float(value)


def reordered_audio(plan):
    if plan.get('editMode')!='mixed' or plan.get('structureVersion')!='doctor-structure-20261224':
        return False
    ranges=plan.get('ranges', ())
    return any(a[0]>b[0] for a,b in zip(ranges,ranges[1:]))


def _manual(rows, captions, windows, *, reordered=False):
    starts = [w[0] for w in windows]
    out = []
    for n, row in enumerate(rows, 1):
        label = f'第 {n} 个音效'
        if not isinstance(row, dict) or set(row) - {'sound', 'at', 'cue', 'reason', 'gain'}:
            raise ValueError(label + '只接受 sound、at、cue、reason 和可选的 gain')
        key = row.get('sound')
        if not isinstance(key, str) or key not in SOUNDS:
            raise ValueError(label + '须使用本期内置音效名，不能传入文件名或路径')
        at = _number(row.get('at'), label + '原片秒数')
        gain = _number(row.get('gain', 0), label + '相对增益')
        if not -12 <= gain <= 3:
            raise ValueError(label + '相对增益应在 -12 至 +3 dB 之间')
        i = bisect_right(starts, at)-1
        if i < 0 or at >= windows[i][1]:
            raise ValueError(f'{label}在 {at} 秒不属于实际保留画面，请按原片时码调整')
        start, end, shift, _ = windows[i]
        cue, reason = row.get('cue'), row.get('reason')
        for value, field in ((cue, '附近的字幕原词'), (reason, '选声或动作理由')):
            if (not isinstance(value, str) or not value.isprintable()
                    or not any(c.isalnum() for c in value) or len(value) > 200):
                raise ValueError(label + '请填写' + field)
        # In the accepted edit the fingertip contact follows the subtitle by
        # 0.274 s. Only a visible gesture gets the additional allowance.
        margin = .35 if key in ('swipe', 'snap', 'cloth') else .25
        near = ''.join(c['text'] for c in captions if c['start'] < end and c['end'] > start
                       and c['start']-margin <= at < c['end']+margin)
        if cue.strip() not in near:
            raise ValueError(f'{label}在 {at} 秒附近没有字幕「{cue}」，请核对原话及动作')
        when = at + shift
        if out:
            gap = 1.05 if out[-1]['sound'] in ('group', 'example', 'ambulance', key) else .55
            if when - previous < gap - 1e-6:
                if reordered:
                    raise ValueError(label + '与前一声顺序不符或剪后过密，请按成片顺序排列各原片落点并合并同一重音')
                raise ValueError(label + '与前一声顺序不符或剪后过密，请按原片时码排序并合并同一重音')
        previous = when
        out.append(dict(sound=key, at=at, cue=cue.strip(), reason=reason.strip(), gain=gain))
    return out


# Only mark the beginning of an utterance. Never invent word timing by dividing
# the caption's duration by the number of characters.
_ORDINAL = re.compile(r'(?:第([一二三四五六七八九十1-9])'
                      r'(?!个?(?:[0-9一二三四五六七八九十次天日年月周岁分秒代片粒瓶针盒剂毫克期级轮批名位]|小时|阶段|疗程|星期|礼拜|季度|钟头))'
                      r'(?:个|点|种|条|步|项)?|([一二三四五六七八九十1-9])(?=[、，,]|是|[.．](?![0-9])))')
_CALL = re.compile(r'(?:(?:一定要|请|要|得)?(?:立即|立刻|赶紧|赶快|马上|尽快|及时)?'
                   r'(?:叫(?:一辆)?救护车|呼叫救护车|(?:拨打|打|呼叫)(?:急救电话)?[1１][2２][0０](?![0-9０-９])))')
_NEGATIVE = re.compile(r'(?:不要|别|不必|不用|无需|不需要|不一定|没有必要|没必要|不建议|不该|不应|'
                       r'不能|不可以|千万别|并非|并不是|不是|避免|要不要|需不需要|是否|该不该)'
                       r'(?:再|去|直接|立刻|立即|马上|赶紧|着急|急着)?[，,：: ]*$')
_MARKS = (
    ('error', r'(?:当然不是|当然不对|这是误区|这(?:个说法|种说法)是错的|这种做法是错误的)', '明确纠错'),
    ('error', r'(?:就)?像(?:突然)?断网了', '断网的比喻'),
    ('alert', r'(?:这是紧急情况|出现这些危险信号|以下情况要警惕|一定要警惕)', '紧急提醒'),
    ('tip', r'(?:还有(?:一个|个)?小窍门|有(?:一个|个)小技巧|记住这(?:一点|句话)|重点来了|特别提醒)', '实用提醒'),
    ('drop', r'(?:最奇怪的是|更奇怪的是|意想不到的是|没想到的是|最容易忽略的是)', '意外之处'),
    ('turn', r'(?:你敢相信|但是?接下来|可接下来|但问题来了|那问题来了|但是?还有一个问题|但反过来)', '转入新的问题'),
    ('example', r'(?:举(?:一个|个)(?:简单的)?例子|比如说|比如|例如)', '举例起句'),
)


def _marker(text, prior, following):
    m = _CALL.match(text)
    if (m and not _NEGATIVE.search(prior)
            and not re.match(r'(?:吗|么|呢|是不是|对不对|还是|合适吗|有必要吗|[?？])', following)
            and re.fullmatch(r'(?:(?:急救)?电话|求助|送医|去医院|啊|啦|吧)*[。！!]*', text[m.end():])):
        return 'ambulance', m[0], '明确呼叫急救'
    for sound, pattern, reason in _MARKS:
        m = re.match(pattern, text)
        if m and not _NEGATIVE.search(prior) and not re.search(r'[?？]$', text):
            return sound, m[0], reason
    # One short string of parallel examples, one entrance. Exclude doses,
    # dates and quantities, whose numbers alone are not list markers.
    if (re.fullmatch(r'[\u4e00-\u9fff]{2,5}(?:、[\u4e00-\u9fff]{2,5})+[。！]?', text)
            and not re.search(r'毫克|毫升|[一二三四五六七八九十两][粒片次天周倍针]', text)):
        return 'group', text.split('、')[0], '并列短项整组起声'
    return None


def beat_mode(plan):
    return plan.get('editMode')=='mixed' and plan.get('beatVersion')=='doctor-beats-20261224'


def mixed_revision(plan):
    return plan.get('editMode')=='mixed' and plan.get('mixedRevision')=='doctor-mixed-20261224-r2'


def _opening(plan, windows, clock, rows):
    """One light accent for an actual first-shot reveal, not a stock intro sting.

    Item entry and the spoken onset are known. Later contacts inside a clip
    are not; those must be timed by the editor in an explicit cue list.
    """
    shots = plan.get('shots') or []
    review = plan.get('audioReview')
    if not shots or not windows or not isinstance(review,dict) or review.get('bed') != 'none':
        return rows
    a,b,shift,_ = windows[0]
    shot = shots[0]
    if shot['start'] + shift > .35 or shot['end'] <= a:
        return rows
    items = shot.get('items') or []
    if not items:
        return rows
    item = items[0]
    cue, shown = item.get('cue',''), item.get('shows','')
    entry = max(a, shot['start'], item.get('at',shot['start']))
    limit = min(b, shot['end'], 2.0-shift)
    if not cue or not shown or entry >= limit or re.search('没有|不可见|未出现|看不到|不展示|并未',shown):
        return rows
    c = next((c for c in plan['captions'] if cue in c['text'] and
              c['start'] < limit and c['end'] > entry and abs(c['start']-entry) < .40), None)
    if not c:
        return rows
    text = c['text']
    if re.search('不要|不必|并非|未必|不一定|可能|如果|假如|是否|去世|离世|丧失|急救|死亡|抢救|病危|昏迷|昏倒|倒地|抽搐|窒息', text+shown):
        return rows
    if re.search('翻开|掀开|撕开|抽出|翻出|展开',shown):
        key,why = 'cloth','首镜展开物件，轻带出原句的对象'
    elif re.search('散架|散开|掉落|弹出|跳出|溢出|断开|碎裂|冲出|甩开|突然|猛地|按下|掷下|卡住',shown):
        key,why = 'snap','首镜的反常动作引出话题，只标起势，不模拟撞击'
    elif re.search('你有没有发现|你敢相信|有没有想过|猜猜|怎么回事|明明.+却',text):
        key,why = 'turn','带着首镜可见对象提问，留给后一句揭晓'
    else:
        return rows
    delay = float(clock.audio[0].get('start_time',0))-float(clock.video.get('start_time',0))
    at = max(entry,c['start'],delay)
    limit = min(limit,c['end'])
    if limit-at < .25:
        return rows
    onset = _speech_starts(clock,[(at+shift,at,key,cue,why,limit,b)],until=limit).get(at,at)
    # Leave enough of the attack before the peak when the first word and
    # first retained frame coincide. Do not move an editor's explicit cue.
    onset = max(onset,max(a,delay)+{'snap':.066,'cloth':.19,'turn':.292}[key])
    if limit-onset < .18:
        return rows
    for row in rows:
        other = next(row['at']+s for lo,hi,s,_ in windows if lo <= row['at'] < hi)
        if other < 1.65+onset+shift or (row['sound']==key and other-onset-shift < 4.5):
            return rows
    return [dict(sound=key, at=onset, cue=cue, reason=why, gain=-5.), *rows]


# At most one suggested accent per spoken thought. Prefer the reveal over the
# set-up. Source timestamps are never guessed from a fraction of a sentence.
_BEATS = (
    ('error',r'(?:压根[儿就]*不|根本就?不(?:是|能|对|管用)|并没有用|别抱[着有]?(?:这个)?侥幸)', '先听完疑问，再强调明确纠正'),
    ('tip',r'(?:你|大家|这点|这个)?(?:一定|务必)要?(?:记好|记住|留意|注意)', '把提示留给提醒本身'),
    ('tip',r'(?:就要|请|要)?(?:赶紧|立即|及时|尽快|马上)(?:去|到|前往)?(?:医院|就医|就诊|急诊|看医生)', '从描述转到具体行动，不把就诊做成警报'),
    ('turn',r'(?:却(?:有可能|可能|反而|会)|反而(?:会|有可能|可能|更)|但真正|真正(?:要|需要)注意的是|现在不一样|是完全两回事)', '反差在这里揭示，铺垫不提前响'),
    ('turn',r'(?:总结一下|总结一句话|说到底|最后提醒大家)', '收束前招回注意，末句留给本人'),
    ('turn',r'(?:有人会问|有人就问|有朋友问|你可能会问|有人问我)', '切换提问者身份'),
)


def _speech_starts(clock, marks, *, until=None):
    """Follow sustained local rises near a caption. Silence or a transient
    alone never creates a cue. The path is the trusted input, never plan data."""
    if not marks or not getattr(clock,'speechSource',None):return {}
    import subprocess
    import numpy as np
    a=clock.audio[0]
    delay=float(a.get('start_time',0))-float(clock.video.get('start_time',0))
    span=[] if until is None else ['-t',str(max(.5,until-delay+.5))]
    raw=subprocess.run(['ffmpeg','-v','error','-nostdin','-xerror','-i',str(clock.speechSource),*span,
                        '-map',f"0:{a['index']}",'-vn','-ac','1','-ar','8000',
                        '-af','highpass=f=100,lowpass=f=3400','-f','f32le','-'],
                       capture_output=True,check=True).stdout
    data=np.frombuffer(raw,dtype='<f4')
    db=10*np.log10(1e-10+np.mean(data[:len(data)//80*80].reshape(-1,80)**2,axis=1))
    starts={}
    for _,at,_,_,_,limit,_ in marks:
        center=round((at-delay)*100)
        end=min(len(db)-7,center+21,round((limit-delay)*100)-6)
        if center<0 or center>=end:continue
        floor=max(-55,float(np.percentile(db[max(0,center-65):end+40],80))-15)
        if (center and np.median(db[max(0,center-4):center])>=floor and
                np.median(db[center:center+4])>=floor):continue
        for i in range(max(5,center),end):
            before=np.median(db[i-5:i])
            after=db[i:i+7]
            if db[i]>floor and np.count_nonzero(after>max(floor,before+4))>=5:
                starts[at]=max(at,i/100+delay)
                break
    return starts


def _auto(captions, windows, clock=None, *, reordered=False):
    starts = [w[0] for w in windows]
    numbered, marks, limits = [], [], {}
    prior, prior_end = '', -10
    for n, c in enumerate(captions):
        raw = c['start']
        i = bisect_right(starts, raw)-1
        # A requested cut can occur between frames. Only follow the first
        # retained frame when it is still the very beginning of this phrase.
        if i+1 < len(starts) and windows[i+1][3] <= raw < starts[i+1] < c['end']:
            i += 1
        if i < 0:
            continue
        a, b, shift, _ = windows[i]
        at = max(raw, a)
        if at >= b:
            continue
        text = c['text'].strip()
        if clock is not None:
            limits[at]=(min(c['end'],b),b)
            if min(c['end'],b)-at<.15:continue
        when = at + shift
        m = _ORDINAL.match(text)
        if m:
            rank = m[1] or m[2]
            number = int(rank) if rank.isdigit() else '一二三四五六七八九十'.index(rank)+1
            numbered.append((when, at, number, m[0]))
        else:
            following = ''
            if n+1 < len(captions):
                after = captions[n+1]
                if reordered:
                    # Check the next utterance on the cut, even when its
                    # source timestamp is *earlier* than this one.
                    if any(lo<=after['start']<hi and
                           0 <= after['start']+delta-when < min(c['end'],b)+shift-when+1.25
                           for _,hi,delta,lo in windows):
                        following = after['text'].strip()
                elif after['start'] < min(b, c['end']+1.25):
                    following = after['text'].strip()
            marker = _marker(text, prior if when-prior_end < 1.25 else '', following)
            if clock is not None:
                # Words of exclusion and uncertainty should not sound like a
                # confirmation. Read neighbours on the retained timeline.
                following = next((q['text'].strip() for q in captions[n+1:]
                                  if any(x<=q['start']<z and q['start']+delta-when<3
                                         for x,z,delta,_ in windows)), '')
                context = prior if when-prior_end<1.25 else ''
                if not marker and re.fullmatch(r'[一-鿿]{1,5}(?:、[一-鿿]{1,5}){2,}[。！!]?',text):
                    marker=('group',text.split('、')[0],'并列短项用一个起音')
                if ((_NEGATIVE.search(context) and not text.startswith('而是')) or re.search(r'(?:吗|么|是不是|对不对)[呢啊呀]?[？?。！!]*$|[？?]$',text)
                        or re.match(r'(?:吗|是不是|对不对|是否|[？?])',following)):
                    marker=None
                elif marker and marker[0]=='group' and (
                        re.search(r'(?:如果|假如|或者|还是|可能|无需|没有|不用|除外|一般|毫克|毫升|[一二三四五六七八九十两][粒片次天周倍针])',text)
                        or re.search('如果|假如|只要|要是',context)):
                    marker=None
                elif not marker:
                    for key,pattern,reason in _BEATS:
                        m=re.match(pattern,text)
                        if m:
                            marker=(key,m[0],reason)
                            break
                    if not marker and text.startswith('而是') and re.search('并非|不是',context):
                        marker=('drop' if '居然' in context else 'turn','而是','前一句排除，答案在这一句揭示')
                    if not marker and re.match('(?:那|这)才是',text) and re.search('为什么|什么|怎么',context):
                        marker=('tip',text[:3],'问题刚说完，留给答案一个提示')
                    if (not marker and re.match('(?:却|反而)',text)
                            and re.search('明明|只吃|原以为|以为|可能',context)):
                        marker=('turn',text[:1],'与上句形成反差，先交代再落声')
                # One short list can span several captions. A continuing
                # demonstration or a note of personal feeling needs no whoosh.
                if marker and marker[0] in ('example','group') and marks and marks[-1][2] in ('example','group') and when-marks[-1][0]<3.2:
                    marker=None
            if marker:
                marks.append((when, at, *marker))
        prior, prior_end = text, min(c['end'], b)+shift

    # Confirm consecutive numbering before using the repeatable pop. When
    # several items follow each other rapidly only accent the group's start.
    for i, (when, at, rank, cue) in enumerate(numbered):
        before = i > 0 and rank == numbered[i-1][2]+1
        after = i+1 < len(numbered) and rank+1 == numbered[i+1][2]
        if not (before or after) or (before and when-numbered[i-1][0] < 1.25):
            continue
        if after and numbered[i+1][0]-when < 1.25:
            marks.append((when, at, 'group', cue, '快速编号整组起声'))
        else:
            marks.append((when, at, 'pop', cue, '同组编号统一提示'))

    if clock is not None:
        guesses=_speech_starts(clock,[(*m,*limits[m[1]]) for m in marks])
        aligned=[]
        for when,at,key,cue,why in marks:
            onset=guesses.get(at,at)
            if limits[at][1]-onset<.10:continue
            if onset-at>.025:why+='，保留起音前的停顿'
            aligned.append((when+onset-at,onset,key,cue,why))
        marks=aligned

    out, last = [], {}
    # Prefer a specific event or numbered point over nearby filler phrases.
    priority = {'ambulance': 0, 'pop': 1, 'group': 1, 'alert': 2, 'error': 2}
    if clock is not None:priority.update(group=2,tip=2,turn=3,example=4)
    chosen = []
    for when, at, key, cue, reason in sorted(marks, key=lambda x: (priority.get(x[2], 3), x[0])):
        separation = 2.0 if key == 'example' else 1.25
        if clock is not None:
            if key=='example' and any(0<when-t<3.2 and k=='pop' for t,_,k,_,_ in marks):continue
            if key=='group' and any(abs(when-t)<2.5 and k=='pop' for t,_,k,_,_ in marks):continue
            if key not in ('group','pop','ambulance'):separation=max(1.65,separation)
        if any(abs(when-t) < separation for t in chosen):
            continue
        if key != 'pop' and when-last.get(key, -100) < 4.5:
            continue
        chosen.append(when)
        last[key] = when
        out.append(dict(sound=key, at=at, cue=cue, reason=reason, gain=0.0))
    if reordered:
        return [row for _,row in sorted(zip(chosen,out), key=lambda pair:pair[0])]
    return sorted(out, key=lambda row: row['at'])


def schedule(plan, clock):
    """Return checked source anchors. None = suggest from speech, [] = dry."""
    policy = plan.get('soundPolicy')
    rows = plan.get('soundCues')
    if policy is None and rows in (None, []):
        return []
    if policy != POLICY or plan.get('editMode') not in ('inset', 'hardcut', 'pip', 'mixed'):
        raise ValueError('仅本期医生素材的四种包装可用第五版音效，请核对 soundPolicy 与 editMode')
    if rows is not None and not isinstance(rows, list):
        raise ValueError('soundCues 请用 null 自动选点，或填写完整音效数组，[] 表示不加音效')
    if rows == []:
        return []
    captions = plan.get('captions')
    if not isinstance(captions, list) or not captions:
        raise ValueError('请先按原声校对字幕，再安排音效')
    windows = _windows(plan, clock)
    # Keep the actual opening and accumulated offsets in edit order. Only
    # the index used for locating source seconds needs to be source ordered.
    reordered = reordered_audio(plan)
    lookup = sorted(windows, key=lambda w:w[0]) if reordered else windows
    if rows is None:
        auto = _auto(captions, lookup, clock if beat_mode(plan) else None, reordered=reordered)
        return _opening(plan, windows, clock, auto) if mixed_revision(plan) else auto
    return _manual(rows, captions, lookup, reordered=reordered)
