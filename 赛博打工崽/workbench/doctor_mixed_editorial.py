"""Read-only source-clock checks. Neither ASR tokens nor text matches are edit points."""
import json
import math
import re
from pathlib import Path

import doctor_beats as beats

VERSION = 'doctor-mixed-20261224-r2'


def active(plan):
    return plan.get('editMode') == 'mixed' and plan.get('mixedRevision') == VERSION


# Assess the utterance before a cut, not the already shortened caption.
_SPEECH = re.compile(r'的话(?!题|术|费|筒|剧|语|音|本|柄)|(?P<echo>那个|这个|就是|然后|其实|所以|就是说|呃|嗯)(?P=echo)+')
_QUOTE = re.compile(r'(?:说|讲|问|写|听|传|交代|嘱咐|想说|没说|要说|告诉我)(?:过|完|出来|给我听)?$|'
                    r'(?:医生|大夫|专家|(?<!一)家人|父母|妈妈|爸爸|老公|老婆|朋友|患者|我|你|他|她)(?:们)?$')
_CONDITION = re.compile(r'如果|假如|万一|只要|只有|除非|倘若|要是|一旦|假设|(?:怀孕|孕期|哺乳|过敏|发作|'
                        r'症状|不适|不舒服|异常|严重|反复|持续|好转|加重|缓解|昏迷|出血|阳性|阴性|禁忌|'
                        r'服药|吃药|用药|停药|漏服|没吃|没做|不查|有病|不行|可以|方便|需要|高|低|疼|痛|晕|麻|'
                        r'早|晚|岁|分钟|小时|毫克|以上|以下|超过|不到|正常|这样|那样|不然|否则)(?:了|时)?$|'
                        r'(?:[零一两二三四五六七八九十百千半几多\d]+(?:天|年|周|次|月|片|粒|毫升|克)?|[%％])$|'
                        r'(?:不|没|有|无|在|正在|还在|需要)(?:服用|使用|怀孕|发作|复查|过敏|吃药|疼痛|慢病|基础病|[\w]{1,6}病)(?:了)?$')
_TOPIC = re.compile(r'(?:其实|后来|结果|本来|实际上|有时候|今年|去年|当天|现在|自己|家里|事情|问题|儿子|'
                    r'车子|一家人|血压|血糖|报告|情况|方面|这个|那个|朋友|公司|年底|时候|地方|人|车)$')
_WORD = re.compile(r'[\w%]+', re.UNICODE)


def _norm(text):
    return ''.join(_WORD.findall(text))


def _token_times(seg, text):
    """Only trust exact token alignment. Phrase timestamps stay visibly approximate."""
    chars, spans = [], []
    for word in seg.get('words') or ():
        a, b = word.get('start'), word.get('end')
        if not (all(type(t) in (float, int) and math.isfinite(t) for t in (a, b)) and
                seg['start']-.05 <= a < b <= seg['end']+.05):
            return None
        part = _norm(word.get('text', ''))
        chars.append(part)
        spans.extend([(a, b)] * len(part))
    return spans if ''.join(chars) == text else None


def _kind(left, right, token):
    if token != '的话':
        return 'echo'
    # Once a previous 的话 has closed the condition, classify this one afresh.
    left = left.rsplit('的话', 1)[-1]
    if _CONDITION.search(left) or re.match(r'就(?:要|得|应该|可以|不能|不要)|那么|请|得赶|应当|建议|必须|否则|就医', right):
        return 'condition'
    if _QUOTE.search(left) or re.match(r'我记|很重|还记得|让|提醒|说得|对不对|是对的|有道理', right):
        return 'quote'
    if _TOPIC.search(left):
        return 'topic'
    return 'uncertain'


def _sites(segments, ranges):
    # Carry the preceding clause into a split recognition result. Never convert
    # a character index or an imprecise ASR time into a suggested ranges edit.
    parts = [_norm(s['text']) for s in segments]
    for i, (s, text) in enumerate(zip(segments, parts)):
        lo, hi = s['start'], s['end']
        prev = i > 0 and 0 <= lo - segments[i-1]['end'] < .55
        nxt = i+1 < len(parts) and 0 <= segments[i+1]['start'] - hi < .55
        lead = parts[i-1][-14:] if prev and not re.search(r'[。？！.!?]$', segments[i-1]['text'].strip()) else ''
        tail = parts[i+1][:10] if nxt else ''
        # A word split at a segment boundary is intentionally a phrase-level cue.
        split = text.endswith('的') and tail.startswith('话') and not re.match(r'话[题术费筒剧语音本柄]', tail)
        for m in _SPEECH.finditer(text + (tail[:1] if split else '')):
            extra = m.end() > len(text)
            end = segments[i+1]['end'] if extra else hi
            if not any(a < end and b > lo for a, b in ranges):
                continue  # alternate take entirely discarded
            left = text[:m.start()]
            prefix = (lead if len(left) <= 5 or _CONDITION.search(lead) else '') + left
            right = (text+tail)[m.end():]
            token = m.group()
            kind = _kind(prefix, right, token)
            spans = None if extra else _token_times(s, text)
            a, b = (spans[m.start()][0], spans[m.end()-1][1]) if spans else (lo, end)
            if b <= a:
                continue
            overlap = sum(max(0., min(y, b)-max(x, a)) for x, y in ranges)
            state = 'cut' if overlap < 1e-6 else ('kept' if overlap >= b-a-1e-6 else 'edge')
            yield dict(at=round(a, 3), end=round(b, 3), timing='word' if spans else 'phrase',
                       state=state, token=token, kind=kind, context=prefix[-10:]+'「'+token+'」'+right[:7])


_LABELS = dict(quote='引语或归属，保留完整原意', condition='条件或限定，保留适用范围',
               uncertain='语义待听，默认保留', topic='可能是口头衔接', echo='连续重复，核对是否有意强调')


def _speech(folder, plan):
    locked = bool(plan.get('packagingOnly') or plan.get('keepSourceTiming'))
    path = Path(folder) / 'transcript.json'
    if path.is_symlink() or not path.is_file():
        raise ValueError('请恢复本期转写 transcript.json')
    segments = json.loads(path.read_text(encoding='utf8'))['segments']
    sites = list(_sites(segments, plan['ranges']))
    for i, site in enumerate(sites):
        kind, state = site['kind'], site['state']
        label = _LABELS[kind]
        if locked:
            action = 'lock'
        elif state == 'edge' or state == 'cut' and kind in ('condition', 'quote', 'uncertain'):
            action = 'checkCut'
        elif state == 'cut':
            action = 'checkJoin'
        elif kind in ('topic', 'echo'):
            action = 'audition'
        else:
            action = 'protect'
        if action == 'audition' and any(
                other['token'] == site['token'] and other['state'] == 'kept' and abs(other['at']-site['at']) <= 12
                for other in sites[max(0, i-4):i+5] if other is not site):
            label += '，附近重复'
        site.update(action=action, note=label+'。'+dict(
            lock='时间锁定，保留原声和气口', protect='勿按词剪',
            audition='无实义才对听试删版，保留自然停顿',
            checkCut='剪口碰到这句，复听有无半个字、漏条件或改意',
            checkJoin='已在删段，连听两侧尾音和看口型')[action])
    return dict(locked=locked, sites=sites, audition=sum(x['action']=='audition' for x in sites),
                checkCuts=sum(x['action']=='checkCut' for x in sites))


# Subject > generic action. 'shows' is the operator's observation of the clip,
# so matching it suggests review, never certifies the actual pixels or license.
_FOCUS = (
    ('报告', r'(?:体检|化验|检查|检验|影像)?报告(?:单)?|化验单|检查单|检验单|指标|箭头',
     r'指标|项目|单位|结果栏|数值|箭头|参考区间|检验值|对照栏|趋势线',
     '看清脱敏的报告项目、箭头或同项变化，别只拍低头看纸。比较时看同一栏'),
    ('读数', r'血压计|血糖仪|体温计|测量值|读数|显示屏',
     r'数值|刻度|表盘|读数|显示屏|屏幕|数字', '对准仪器与读数位置，避免把示例数字拍成诊断'),
    ('操作', r'鼻喷|喷鼻|喷药|注射|按压|扶栏|上楼|倒水|吞服|拍背|抬手|咂嘴|发呆',
     r'按下|喷入|喷出|抬起|台阶|迈|倾倒|流出|吞咽|拍|接触|停住|发呆|咂嘴|目光|口唇|动作|变化',
     '保留动作起势、关键接触或状态变化和结果，别只摆工具。连续动作可跨句'),
    ('实物', r'处方单|说明书|药瓶|药盒|药片|胶囊|试纸|处方|药单|账单|记录本|备忘录',
     r'处方|说明书|药瓶|药盒|药片|胶囊|试纸|药单|账单|记录本|备忘录|药板|包装|标签',
     '辨认时对准实物，必要时下嵌。已有清楚原物或仅重复药名时留医生'),
)
_TURN = re.compile(r'但是|反而|可是|不过|偏偏|却|而自己|但自己|结果呢|没想到|问题是')
_PERSON_SHIFT = re.compile(r'^(?:自己|你自己|换成|说到|轮到|回到|再看|可你|而你|我们自己)')
_EVENT = re.compile(r'突然|坏了|掉了|摔|倒地|倒下|打翻|溢|卡住|失控|停住|落下|松开|撞|弹出|飞出|慌|生气|发火|愣住|吓|甩|扔|抛|皱眉|反应|回应|异响|熄火|冒烟')
_PERSONAL = re.compile(r'我想说|我觉得|我也会|心里|难过|无奈|遗憾|担心|害怕|不敢|说实话|换成我')
_ORDINARY = re.compile(r'买|修|开车|出门|上班|下班|进门|开门|上车|等车|取快递|倒水|拿|吃饭|做饭|走路|熬夜|上楼|睡觉|洗澡|看手机|检查|查看|体检')


def _focus(text):
    for name, match, proof, tip in _FOCUS:
        hit = re.search(match, text)
        if hit and not (hit.group() == '报告' and re.search('报告给|向.{0,5}报告|报告一[件个下]', text)):
            return name, hit.group(), proof, tip
    return None


def _opening(plan, rows):
    # Locate the first idea and where it turns. Never assume an insert starts
    # at t=0 or force a fixed hook duration.
    lead, pivot, contrast = [], None, False
    for i, (at, end, text) in enumerate(rows[:6]):
        # The new subject can be voiced *before* the spoken contrast marker.
        shift = _PERSON_SHIFT.search(text) and i+1 < len(rows) and _TURN.search(rows[i+1][2])
        if i and (_TURN.search(text) or shift):
            contrast = True
            pivot = at
            break
        if i and sum(max(0, min(hi, at)-max(lo, rows[i-1][1])) for lo, hi in plan['ranges']) > 1.5:
            pivot = at
            break
        lead.append(text)
        if re.search('[。？！.!?]$', text.strip()) or sum(map(len, lead)) >= 38:
            break
    text = ''.join(lead)
    turn = _TURN.search(text)
    if turn and turn.start() > 1:
        text = text[:turn.start()]
        contrast = True
    focus = _focus(text)
    if _PERSONAL.search(text) or beats.ADVICE.search(text):
        intent, note = 'doctor', '先看表情和原话，严肃处置、个人感受忌戏谑。只有能补充信息的动作才出画'
    elif focus and focus[0] != '操作':
        intent, note = 'subject', focus[3]
    elif _EVENT.search(text) or _ORDINARY.search(text) and (contrast or beats.TURN.search(text)):
        intent, note = 'reaction', '抓住生活反差。优先能看清诱因、意外结果或人物反应的连续镜头，别只拍常规操作。严肃情境不用笑料'
    elif beats.QUESTION.search(text):
        intent, note = 'question', '让原声提问。可先看引发疑问的真实细节，别抢答'
    elif focus:
        intent, note = 'action', focus[3]
    elif beats.ACTION.search(text) or _ORDINARY.search(text):
        intent, note = 'action', '选择与原声相符的一次真实动作，保留变化或结果'
    else:
        intent, note = 'doctor', '先留医生。只有画面能补充场景、动作或情绪时再穿插'
    if plan.get('priorityOpening'):
        choice = 'priority'
        note = '保留指定首帧全屏和原声，已上传时先按备注从本期文件选择。'+note.replace('先留医生。', '首镜完成后回医生。').replace('先看表情和原话', '以表情和原话为准')
    else:
        choice = 'adaptive'
        note += '。无合适素材可留医生'
    if pivot is not None:
        note += f'。原片 {pivot:.3f} 秒附近转意或换段，复核前一镜是否应先退场'
    return dict(at=round(rows[0][0], 3), choice=choice, intent=intent,
                returnAt=round(pivot, 3) if pivot is not None else None, note=note)


def _visual(plan, rows, opening, mix):
    hints, attention, seen = [], [], set()
    shots = plan.get('shots', [])
    segments = (mix or {}).get('segments', [])
    def flag(at, key, reason):
        if key not in seen:
            seen.add(key)
            attention.append(dict(at=round(at, 3), reason=reason))
    for i, (at, end, text) in enumerate(rows, 1):
        focus = _focus(text)
        if not focus:
            continue
        name, subject, proof, note = focus
        refs = []
        for j, s in enumerate(shots, 1):
            for k, item in enumerate(s['items'], 1):
                if item.get('at', s['start']) >= end-1e-6 or s['end'] <= at+1e-6:
                    continue
                ref = f'{j}.{k}'
                refs.append(ref)
                if not re.search(proof, item.get('shows', '')):
                    flag(max(at, item.get('at', s['start'])), (j, name),
                         f'第 {ref} 项画面描述未体现「{subject}」关键细节。{note}，对照实帧判断')
        hints.append(dict(line=i, at=round(at, 3), subject=subject, note=note, refs=refs))
    if shots:
        first = shots[0]
        shown = ''.join(item.get('shows', '') for item in first['items'])
        if first['start'] < rows[0][1] and opening['intent'] == 'reaction' and not _EVENT.search(shown):
            flag(first['start'], 'hook', '首镜描述只有日常过程的可能性较高，复看结果或反应是否真正可见。优先遵守指定首镜')
        if opening['returnAt'] is not None and first['start'] < opening['returnAt'] < first['end']-.12:
            flag(opening['returnAt'], 'pivot', '第一镜跨过口播转折，核对是否已讲完，避免用旧对象盖住新意思')
        for item in first['items']:
            if (item.get('web') or {}).get('rights') == 'review':
                flag(first['start'], 'rights', '首镜复用许可待核，保留来源和角标，仅用于本地审片')
    if len(segments) > 1 and segments[0]['layout'] == 'doctor' and segments[0]['seconds'] < .5:
        flag(rows[0][0], 'flash', '首镜前医生短暂闪现。核对首帧、手势或原话是否有用，避免刚见人就切走')
    return hints, attention


def review(folder, plan, rows, mix):
    if not active(plan):
        return {}
    opening = _opening(plan, rows)
    speech = _speech(folder, plan)
    visual, attention = _visual(plan, rows, opening, mix)
    for cue in speech['sites']:
        if cue['action'] in ('checkCut', 'audition'):
            attention.append(dict(at=cue['at'], reason=cue['context']+' '+cue['note']))
    return dict(version=VERSION, opening=opening, speech=speech, visual=visual,
                attention=sorted(attention, key=lambda item: item['at']))


def annotated(folder, plan, rows, base):
    if not active(plan):
        return base
    # This is also called before shots exist, while writing the rough cut.
    opening = _opening(plan, rows)
    lines = base.splitlines()
    lines[0] += '  首镜 · '+opening['note']+'。优先本期素材、中国生活场景和亚洲面孔。核来源许可、首中尾与内部闪切，勿硬塞。'
    for i, (_, _, text) in enumerate(rows):
        focus = _focus(text)
        if focus:
            lines[i] += '  对象 · '+focus[1]+'。'+focus[3]
    for cue in _speech(folder, plan)['sites']:
        i = min(range(len(rows)), key=lambda n: max(rows[n][0]-cue['at'], cue['at']-rows[n][1], 0))
        unit = '词' if cue['timing']=='word' else '整句'
        lines[i] += f"  复听 · {unit}约 {cue['at']:.3f}–{cue['end']:.3f} {cue['context']} {cue['note']}"
    return '\n'.join(lines)
