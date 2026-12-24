"""Cue review and visible intervals shared by the editor's preflight and the compositor."""
import bisect
from fractions import Fraction
import json
import re
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'templates/medical-tablet'))
try:
    from doctor_camera.composition import CutTimes, bounds
    from doctor_camera.mixed import MIXED_VERSION, shot_layout, validate_mixed, suggestion
finally:
    sys.path.pop(0)

POLICY = 'doctor-inserts-20261222'
FOOTAGE = 'doctor-footage-20261223'
MIN_VISIBLE = Fraction(6, 5)


def frames_for(times, start, end):
    # Accept six-decimal cue times. No frame allowance in the minimum duration.
    if isinstance(times,CutTimes):return bounds(times,start,end)
    return range(bisect.bisect_left(times,start-.000001), bisect.bisect_left(times,end-.000001))


def insert_frame_ids(shot,plan,clock,times,visible):
    """Use the retained clock for an uninterrupted opener across speech edits."""
    fps=plan['fps']
    first=visible.start
    if shot.get('openingCard') and len(plan['ranges'])>1:
        return [round(float((clock.pts[i]-clock.pts[first])*clock.tick)*fps) for i in visible]
    return [round((times[i]-times[first])*fps) for i in visible]


def picture_times(clock):
    values=[float(clock.points[i]*clock.tick) for i in clock.selected]
    if any(y<x for x,y in zip(clock.selected,clock.selected[1:])):
        return CutTimes(values,clock.selected)
    return values


def transitions(shots, j, fps, times=None, standard=None, mode=None, revision=None):
    a,b=shots[j]['start'],shots[j]['end']
    # A PIP already visible at frame zero has no earlier talking head
    # to animate from. Preserve both the action and its reaction to the cut.
    if (revision=='doctor-mixed-20261224-r2' and mode=='mixed' and j==0 and times
            and abs(a-times[0])<.5/fps and shot_layout(mode,shots[j])=='pip'):
        return 0.,0.
    def joined(left,right):
        if mode=='mixed':
            if any(shot_layout(mode,s)!='pip' for s in (left,right)):return False
        elif left['kind']!='medical' or right['kind']!='medical':
            return False
        if times is None:
            return right['start']-left['end']<.5/fps
        # Preserve one circle across a change of view or a removed take.
        # If even one retained doctor frame intervenes, it is a separate run.
        if isinstance(times,CutTimes):
            x=frames_for(times,left['start'],left['end'])
            y=frames_for(times,right['start'],right['end'])
            return bool(x and y and x.stop==y.start)
        return not frames_for(times,left['end'],right['start'])
    enter=0 if j and joined(shots[j-1],shots[j]) else min(.46,(b-a)*.28)
    leave=0 if j+1<len(shots) and joined(shots[j],shots[j+1]) else min(.42,(b-a)*.28)
    if standard=='migraine-v4-20261222' and enter+leave:
        # Reserve a full viewing interval plus frame rounding. Never accelerate
        # the actual insert, shorten a joined sequence twice, or waive audit.
        available=b-a-float(MIN_VISIBLE)-2/fps
        fraction=max(0.,min(1.,available/(enter+leave)))
        if fraction<1:
            enter=min(enter,max(.22,enter*fraction))
            leave=min(leave,max(.22,leave*fraction))
    return enter,leave


def window_open(t, shot, transition):
    enter,leave=transition
    p=min((t-shot['start'])/enter if enter else 1,(shot['end']-t)/leave if leave else 1)
    return 1.0 if p>=1-1e-10 else p


def continues(shots, j, start, clock, mode=None):
    # Only a single, uninterrupted moving image may span a change of annotation.
    if not j or not start or start>=len(clock.selected) or clock.selected[start]!=clock.selected[start-1]+1:
        return False
    old,new=shots[j-1:j+1]
    if mode=='mixed' and shot_layout(mode,old)!=shot_layout(mode,new):return False
    if old.get("openingCard"):return False
    if old['kind'] not in ('medical','live') or old['kind']!=new['kind']:
        return False
    x,y=old['items'][0],new['items'][0]
    return (abs(old['end']-new['start'])<.000002 and x['file']==y['file']
            and x.get('crop')==y.get('crop') and x.get('mask','auto')==y.get('mask','auto')
            and abs(y.get('offset',0)-x.get('offset',0)-(old['end']-old['start']))<.000002)


def measure(plan,clock):
    """Half-open ranges on the actual encoded clock, including the very last frame."""
    times=picture_times(clock)
    edges=clock.pts+[clock.duration]
    spans,errors=[],[]
    shots=plan['shots']
    for j,shot in enumerate(shots):
        a,b=shot['start'],shot['end']
        pip=shot_layout(plan['editMode'],shot)=='pip'
        transition=transitions(shots,j,plan['fps'],times if plan.get('rhythmVersion') else None,
                               plan.get('packagingStandard'),mode=plan['editMode'],revision=plan.get('mixedRevision')) if pip else None
        for k,it in enumerate(shot['items']):
            ref=f'{j+1}.{k+1}'
            at=it.get('at',a)
            visible=frames_for(times,at,b)
            if not visible:
                errors.append(f'{at:.3f} 秒「{it["cue"]}」没有落到保留画面')
                continue
            first,last=visible.start,visible.stop
            if pip:
                while first<last and window_open(times[first],shot,transition)<1:
                    first+=1
                while last>first and window_open(times[last-1],shot,transition)<1:
                    last-=1
            if spans and spans[-1]['stop']==first and continues(shots,j,first,clock,mode=plan["editMode"]):
                spans[-1]['stop']=last
                spans[-1]['refs'].append(ref)
            else:
                spans.append(dict(refs=[ref],kind=shot['kind'],cue=it['cue'],at=at,first=first,stop=last))
    for span in spans:
        duration=(edges[span['stop']]-edges[span['first']])*clock.tick
        span['seconds']=float(duration)
        if duration<MIN_VISIBLE:
            errors.append(f'{span["at"]:.3f} 秒「{span["cue"]}」清楚显示仅 {float(duration):.6f} 秒，'
                          '至少需要 1.2 秒。请按原声延续动作、调整分组或换选段，勿定格或变速')
    return spans,errors


def speech(folder,plan):
    """Keep the original full speech, including words shortened in burned-in captions."""
    path=folder/'transcript.json'
    if not path.is_file() or path.is_symlink():
        raise ValueError('请恢复本期转写 transcript.json')
    transcript=json.loads(path.read_text(encoding='utf8'))
    rows=[]
    for lo,hi in plan['ranges']:
        part=[]
        for s in transcript['segments']:
            a,b=max(lo,s['start']),min(hi,s['end'])
            if a>=b:continue
            text=s['text']
            if s.get('words') and (a>s['start'] or b<s['end']):
                text=''.join(w['text'] for w in s['words'] if w['end']>a and w['start']<b)
            if text.strip():part.append((a,b,text.strip()))
        # Also retain manually supplied speech missed by the recognizer.
        for c in plan.get('captions',[]):
            a,b=max(lo,c['start']),min(hi,c['end'])
            if a<b and not any(x<b and a<y for x,y,_ in part):
                part.append((a,b,c['text']))
        rows.extend(sorted(part))
    if not rows:raise ValueError('保留段里缺少口播，请先校对转写和字幕')
    return rows


# A second look at common concrete cues, never a substitute for reviewing every line.
SCENES=re.compile(
    r'窗帘|灯光|阳光|屏幕|手机|电脑|备忘录|药盒|药片|止痛药|体温计|血糖仪|血压计|试纸|口罩|拐杖|轮椅|'
    r'上楼|下楼|爬楼|扶栏|起床|起身|走两步|走路|骑车|开车|跑步|打球|刷牙|洗澡|洗手|做饭|买菜|'
    r'喝水|喝了?酒|饮酒|吸烟|抽烟|熬夜|熬一晚上|睡一觉|没睡好|睡不着|翻身|打鼾|月经|经期|'
    r'说话|约了?朋友|出门|上班|通勤|聚餐|早餐|午餐|晚餐|宵夜|牛奶|酸奶|馒头|鸡蛋|鱼虾|蔬菜|水果|坚果|咖啡'
)


def hints(text):
    return list(dict.fromkeys(SCENES.findall(text)))


def outline(rows,footage=None,mode=None):
    lines=[]
    for n,(a,b,text) in enumerate(rows,1):
        tags=hints(text)
        suffix='  复核 '+'、'.join(tags) if tags else ''
        if footage==FOOTAGE:
            suffix+=selection_hint(text)
        if mode=='mixed':suffix+='  试排建议 '+suggestion(text,tags)
        lines.append(f'{n}  {a:.3f}–{b:.3f}  {text}'+suffix)
    return '\n'.join(lines)


def review(plan,rows):
    """Verify editorial decisions against retained speech and concrete, concurrent items."""
    entries=plan.get('visualReview')
    if not isinstance(entries,list) or not entries:
        raise ValueError('缺少全片 visualReview，请先用 --outline 逐段核对生活场景、动作和物品')
    items={f'{j}.{k}':(it.get('at',s['start']),s['end']) for j,s in enumerate(plan['shots'],1)
           for k,it in enumerate(s['items'],1)}
    descriptions={f'{j}.{k}':f"{it['cue']} {it['shows']}" for j,s in enumerate(plan['shots'],1)
                  for k,it in enumerate(s['items'],1)}
    covered,used,gaps=set(),set(),[]
    decisions={}
    def present(value):
        return isinstance(value,str) and value.strip() not in ('','无','略','待定','同上','医生','口播','医生口播','仅医生','留医生')
    for n,entry in enumerate(entries,1):
        if not isinstance(entry,dict):
            raise ValueError(f'visualReview 第 {n} 项须填写行号和处理方式')
        lines=entry.get('lines')
        if (not isinstance(lines,list) or len(lines)!=2 or any(type(i)!=int for i in lines)
                or not 1<=lines[0]<=lines[1]<=len(rows)):
            raise ValueError(f'visualReview 第 {n} 项请按 --outline 的首末行号填写 lines')
        first,last=lines
        segment=rows[first-1:last]
        label=f'原声第 {first}–{last} 行（{segment[0][0]:.2f} 秒）'
        choices=[key for key in ('use','doctor','missing') if key in entry]
        if len(choices)!=1:
            raise ValueError(label+'请分别写入使用素材、医生直述或找过仍缺的原因')
        choice=choices[0]
        if choice=='use':
            refs=entry['use']
            if (not isinstance(refs,list) or not refs or not present(entry.get('focus')) or
                    any(not isinstance(ref,str) or ref not in items for ref in refs)):
                raise ValueError(label+'请写明要表现的对象和动作 focus，use 对应实际镜头.项号')
            def overlaps(ref,row):
                a,b=items[ref]
                return a<row[1]-.000001 and b>row[0]+.000001
            if (any(not any(overlaps(ref,row) for ref in refs) for row in segment) or
                    any(not any(overlaps(ref,row) for row in segment) for ref in refs)):
                raise ValueError(label+'与所列素材的入画时间不对应，请拆开检查，别处的同类画面不能抵用')
            used.update(refs)
        elif choice=='doctor':
            if not present(entry['doctor']):
                raise ValueError(label+'请说明这段话保留医生的具体理由，逐项查找生活实拍与物品')
        else:
            if not all(present(entry.get(k)) for k in ('focus','searched','missing')):
                raise ValueError(label+'请写明缺少的动作或物品、实查过的候选与不能用的原因')
            gaps.append(dict(at=segment[0][0],focus=entry['focus'],reason=entry['missing']))
        # A broad doctor-only explanation must not silently swallow a concrete visual.
        detail=str(entry.get('focus',''))+' '+str(entry.get('doctor',''))
        for line in range(first,last+1):
            evidence=detail
            if choice=='use':
                evidence+=' '+' '.join(descriptions[ref] for ref in refs if overlaps(ref,rows[line-1]))
            decisions.setdefault(line,[]).append(evidence)
        covered.update(range(first,last+1))
    missed=[f'{n}（{r[0]:.2f} 秒 {r[2][:24]}）' for n,r in enumerate(rows,1) if n not in covered]
    if missed:raise ValueError('还有原声未检查画面，见第 '+'、'.join(missed[:8])+' 行')
    overlooked=[f'第 {i} 行「{cue}」' for i,(_,_,text) in enumerate(rows,1)
                for cue in hints(text) if not any(cue in detail for detail in decisions[i])]
    if overlooked:
        raise ValueError('请逐项核对 '+'、'.join(overlooked[:10])+'，在 focus 或 doctor 中写明原词及对应动作或取舍')
    if items.keys()-used:raise ValueError('这些素材未对应到原声，请检查 '+'、'.join(sorted(items.keys()-used)))
    return dict(lines=len(rows),gaps=gaps)


def mixed_report(plan,clock):
    times=picture_times(clock)
    edges=clock.pts+[clock.duration]
    segments=[]
    def add(layout,i,j,**extra):
        if j<=i:return
        segments.append(dict(layout=layout,first=i,stop=j,start=float(edges[i]*clock.tick),
                             seconds=float((edges[j]-edges[i])*clock.tick),**extra))
    end=windows=0
    for n,shot in enumerate(plan['shots'],1):
        span=frames_for(times,shot['start'],shot['end'])
        add('doctor',end,span.start)
        layout=shot_layout('mixed',shot)
        extra=dict(shot=n,cue=shot['items'][0]['cue'],purpose=shot.get('purpose'),
                   automatic=shot.get('layout','auto')=='auto')
        if layout=='hardcut':
            box=shot['items'][0].get('crop')
            if box and abs(box[2]*clock.height/(box[3]*clock.width)-1)>.035:
                extra['cropReview']='硬切裁切框和成片比例不同。核看画面上下沿，主体能完整保留时按原片画幅重新取景'
            elif not box:
                extra['cropReview']='核看全屏原始比例和主体边缘，横源优先按动作范围重取竖构图'
        if layout=='pip':
            if not segments or segments[-1]['layout']!='pip':windows+=1
            extra['window']=windows
        add(layout,span.start,span.stop,**extra)
        end=span.stop
    add('doctor',end,len(times))
    layouts=sorted({s['layout'] for s in segments}-{'doctor','opening'})
    return dict(version=plan['mixedVersion'],segments=segments,windows=windows,layouts=layouts,
                review='请复核是否有需要换版式的动作或细节，合适可保持原样' if len(layouts)==1 else '')


def audit(folder,plan,clock):
    validate_mixed(plan)
    spans,errors=measure(plan,clock)
    try:
        rows=speech(folder,plan)
        summary=review(plan,rows)
    except ValueError as exc:
        errors.append(str(exc))
    if errors:raise ValueError('\n'.join(errors))
    if plan.get('footagePolicy')==FOOTAGE:
        summary['selection']=selection_review(folder,plan,clock,spans)
    if plan['editMode']=='mixed':
        summary['mixed']=mixed_report(plan,clock)
        if plan.get('beatVersion'):
            import doctor_beats
            summary['beats']=doctor_beats.review(plan,clock,summary['mixed'])
            if doctor_beats.revised(plan):
                import doctor_mixed_editorial as editorial
                result=editorial.review(folder,plan,rows,summary['mixed'])
                summary['beats']['editorial']=result
                summary['beats']['attention'].extend(result['attention'])
                import doctor_structure as structure
                if structure.active(plan):
                    decision=structure.audit(folder,plan,clock)
                    summary['beats']['structure']=decision
                    summary['beats']['attention'].extend(decision['attention'])
    return dict(policy=POLICY,spans=spans,**summary)


SOURCE_VERSION = 'doctor-sources-20261222'
# These are editorial review triggers. The evidence itself must be read before use.
CLAIMS = re.compile(r'(?:全球|全世界|我国|中国).{0,23}?(?:致残|死因|位列|排名|首位|患病率|发病率|死亡率)'
                    r'|(?:研究|数据|调查|统计)(?:结果)?(?:显示|表明|发现)|据(?:不完全)?统计'
                    r'|(?:指南|共识)(?:明确)?(?:推荐|指出|建议)|(?:百分之[零一二三四五六七八九十百两\d]+|\d+(?:\.\d+)?[%％])'
                    r'|(?:禁用|禁忌(?:症|证|人群|包括|是)|不适合用这类药)|(?:发病率|患病率|死亡率|致残率)(?:为|是|高达|达到)'
                    r'|(?:每个?月|一个月)(?:有|超过|至少)?[一二三四五六七八九十两\d]+天.{0,9}(?:偏头痛|发作|需要治疗|考虑预防)')
WEB = re.compile(r'://|https?|www\.|[./@#]www|doi\b|10\.\d{4,9}/|@|[?=&]|'
                 r'(?:[a-z0-9-]+\.)+[a-z]{2,}\b|(?:\d+\.){3}\d+|网址|网站|扫码|链接|点击|关注|'
                 r'来源[:：]|出处[:：]|[\x00-\x1f\u200b-\u200f\u2028-\u202e\ufeff]',re.I)


def source_notes(folder,plan,clock):
    """Validate outside the canvas. Only the two display fields ever reach the layer renderer."""
    from urllib.parse import urlsplit
    import unicodedata
    from doctor_edit import media_path, digest, number, IMAGE
    required=bool(plan.get('sourceNoteVersion'))
    notes=plan.get('sourceNotes',None if required else [])
    if not isinstance(notes,list):
        raise ValueError('请逐句查证并保留 sourceNotes 数组')
    if not required and not notes:return []
    times=picture_times(clock)
    edges=clock.pts+[clock.duration]
    def clean(s):return re.sub(r'[\s，。！？、,!?；;：:“”「」]+','',s)
    captions=[(c['start'],c['end'],c['text']) for c in plan['captions'] if frames_for(times,c['start'],c['end'])]
    rows=[captions]
    if required:rows.append(speech(folder,plan))
    checked=[]
    for n in notes:
        if not isinstance(n,dict):raise ValueError('请检查每处出处的格式')
        a,b=number(n.get('start')),number(n.get('end'))
        span=frames_for(times,a,b)
        if not span or not any(x-.000001<=a<b<=y+.000001 for x,y in plan['ranges']):
            raise ValueError('出处时码必须落在一段保留原声中')
        if checked and span.start<checked[-1]['stop']:
            raise ValueError('请按顺序填写出处，重合的书目合为两行')
        if (edges[span.stop]-edges[span.start])*clock.tick<MIN_VISIBLE:
            raise ValueError('请为出处留足至少 1.2 秒阅读时间')
        lines=n.get('lines')
        if (not isinstance(lines,list) or not 1<=len(lines)<=2 or
            any(not isinstance(s,str) or not s.strip() or s.strip()!=s or len(s)>88
                or WEB.search(unicodedata.normalize('NFKC',s)) for s in lines)):
            raise ValueError('顶部限一至两行纯书目，请删除网址、网站、DOI、标签和无关文字')
        if not all(isinstance(n.get(k),str) and n[k].strip() for k in ('quote','url','locator')):
            raise ValueError('请在工程内填写原话、原始文献地址及页表定位')
        url=urlsplit(n['url'])
        if url.scheme not in ('http','https') or not url.hostname or url.username is not None:
            raise ValueError('请检查原始文献地址')
        if not clean(n['quote']) or not any(clean(n['quote']) in clean(''.join(s for x,y,s in row if x<b and y>a)) for row in rows):
            raise ValueError('请将出处对准对应的原话和字幕时码')
        file=media_path(folder,n)
        if file.suffix.lower() not in IMAGE or digest(file)!=n.get('sha256'):
            raise ValueError('请恢复已核对的本期原文截图，核实文件和 sha256')
        # Prefix the first line only. Keep bibliographic data in the project free of UI text.
        title=lines[0].removeprefix('请参考：').removeprefix('请参考:').strip()
        if not title or any('请参考' in x for x in [title,*lines[1:]]):
            raise ValueError('请只填入书目信息，首行的“请参考：”由工作台添加')
        checked.append(dict(first=span.start,stop=span.stop,lines=['请参考：'+title,*lines[1:]]))
    if required:
        for row in rows:
            for lo,hi in plan['ranges']:
                # Detect a claim across consecutive subtitle breaks, never across removed footage.
                parts=[(x,y,clean(s)) for x,y,s in row if lo<=x<hi]
                indices=[i for i,(_,_,s) in enumerate(parts) for _ in s]
                for m in CLAIMS.finditer(''.join(s for _,_,s in parts)):
                    a,b=parts[indices[m.start()]][0],parts[indices[m.end()-1]][1]
                    span=frames_for(times,a,b)
                    if span and not any(n['first']<span.stop and n['stop']>span.start for n in checked):
                        raise ValueError(f'{a:.2f} 秒「{m.group()}」请查原文、留截图，并在对应原声上标注出处')
    return checked


def selection_hint(text):
    """Advisory search directions only. The editor still reviews every utterance."""
    ideas=[]
    if re.search(r'我希望|我觉得|我想说|我理解|挺能理解|挺希望|但愿|那该多好|害怕|惦记|心疼|感受|顾虑',text):
        ideas.append('先看医生表情，仅在能补足处境时配画面')
    if re.search(r'他说|她说|刷到|采访|视频里|发了一|明星|演员|博主|原话|节目|提到过|网上说',text):
        ideas.append('核对人名与上下文，按人物、原话查原视频或对应中文字幕段')
    if hints(text) or re.search(r'怎么用|按压|针剂|注射|鼻喷|喷入|吸入|呕吐|吐出来|扶着|搀扶|站起来|示范|操作',text):
        ideas.append('动作对理解有用时查连续实拍，看清起势和结果')
    return '  '+'。'.join(ideas) if ideas else ''


def credit_corner(item):
    if item.get('origin')=='web':
        return item['web'].get('corner','br')
    return None


def _detail(text):
    return (isinstance(text,str) and text.strip() not in
            ('','无','不详','默认','待填','同上','待定','略','素材来源网络','网络','好看','丰富画面','配合口播','防止单调','凑时长','实际检索词')
            and not re.search(r'[\x00-\x1f\x7f]',text))


def _source_row(item,ref,at):
    from urllib.parse import urlsplit,parse_qsl
    origin=item.get('origin')
    label=f'{at:.3f} 秒「{item["cue"]}」素材 {ref}'
    if origin not in ('web','user','made'):
        raise ValueError(label+' 请注明来源 origin（web、user 或 made）')
    if origin!='web':
        if ('web' in item or '素材来源网络' in item['source'] or
                (origin=='user' and re.search(r'https?://|www\.',item['source'],re.I))):
            raise ValueError(label+' 网络片段请按 web 填写原页与使用条件')
        return None
    web=item.get('web')
    if not isinstance(web,dict) or not all(_detail(x) for x in
            (item['source'],web.get('url'),web.get('basis'),web.get('query'))):
        raise ValueError(label+' 请写明原作 source、检索依据 web.query、来源页 web.url 和许可依据或待核原因 web.basis')
    try:
        url=urlsplit(web['url'])
        private={'token','access_token','auth','authorization','signature','x-amz-signature','key','cookie','sig','api_key'}
        if (url.scheme not in ('http','https') or not url.hostname or url.username is not None
                or url.port==0 or re.search(r'[\s\\]',web['url'])
                or any(key.lower() in private for key,_ in parse_qsl(url.query))):
            raise ValueError
    except ValueError:
        raise ValueError(label+' 请用不含凭据的公开来源页链接，不能用临时下载地址') from None
    if credit_corner(item) not in ('tl','tr','bl','br'):
        raise ValueError(label+' 请指定网络素材角标位置 tl、tr、bl 或 br')
    if web.get('rights') not in ('cleared','review'):
        raise ValueError(label+' 请核查使用条件。许可待核填 review，仅供本地审片')
    if web['rights']=='cleared' and re.search(r'许可待核|未核实|不明确|仅供审片|仅限本地|无授权|未获授权|待确认',web['basis']):
        raise ValueError(label+' 使用范围与依据冲突，待核请填 review，明确不允许使用请换素材')
    return dict(ref=ref,at=round(at,6),cue=item['cue'],source=item['source'],url=web['url'],
                rights=web['rights'],basis=web['basis'],corner=credit_corner(item))


def selection_review(folder,plan,clock,spans):
    from doctor_flash import scan
    web,returns=[],[]
    times=picture_times(clock)
    edges=clock.pts+[clock.duration]
    prior=None
    for row in plan['visualReview']:
        if 'use' in row and not _detail(row.get('why')):
            raise ValueError(f'原声第 {row["lines"][0]} 行请填写 why，说明画面补充的具体信息。没有新增信息时按语义保留医生')
    for j,shot in enumerate(plan['shots'],1):
        frames=frames_for(times,shot['start'],shot['end'])
        # Work on the retained timeline, even when rough cut ranges are disjoint.
        if prior is not None and frames.start>prior:
            gap=(edges[frames.start]-edges[prior])*clock.tick
            # This is a prompt for an unusually brief return, not a minimum
            # duration for the doctor's expression or a reason to change speech.
            if gap<Fraction(1,2):
                if not _detail(shot.get('returnReason')):
                    raise ValueError(f'原片 {times[prior]:.3f} 秒起两段素材间仅回医生 {frames.start-prior} 帧（{float(gap):.3f} 秒）。'
                                     '请对齐口播衔接、换连续选段或去掉非必要画面。确需保留短暂表情或语气，请在后一镜写 returnReason 并原速复查')
                returns.append(dict(at=times[prior],frames=frames.start-prior,reason=shot['returnReason']))
        prior=frames.stop
        for k,item in enumerate(shot['items'],1):
            data=_source_row(item,f'{j}.{k}',item.get('at',shot['start']))
            if data:web.append(data)
    return dict(policy=FOOTAGE,network=web,briefReturns=returns,flash=scan(folder,plan,clock,spans),
                direct=sum('doctor' in row for row in plan['visualReview']))


def delivery_note(selection):
    rows=selection['network']
    if not rows:return ''
    pending=sum(x['rights']=='review' for x in rows)
    header=(f'仅供本地审片，{pending} 项网络素材许可待核。发布前请核实许可或替换。' if pending else
            '以下为本期网络素材的使用依据。发布前请按各来源要求署名并核对使用范围。')
    notes=[header,'画面中的“素材来源网络”仅标明来路。下列时间按原片计算。']
    for r in rows:
        status='许可待核，仅限本地审片' if r['rights']=='review' else '已记录复用依据'
        notes.extend(['',f'{r["at"]:.3f} 秒  {r["cue"]}  {status}',r['source'],r['url'],r['basis']])
    return '\n'.join(notes)+'\n'
