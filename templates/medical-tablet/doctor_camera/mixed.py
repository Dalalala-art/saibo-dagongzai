"""Resolve one camera choice for planning, review, frame generation and rendering."""
import re

MIXED_VERSION = 'fish-20261224'
PURPOSES = {'compare':'inset', 'identify':'inset', 'explain':'pip', 'detail':'hardcut'}
DETAIL = re.compile('特写|局部细节|看清|近距离|一颗药|骤然|瞬间|结果画面|满出来|溢出|倒地|前后变化')
ACTION = re.compile('动作|喝酒|喝水|饮酒|上楼|下楼|扶栏|走路|拿药|抹药|坐下|起身|演示|过程|操作|拿起|端起|举起|放入|夹起|抬起|切开|清洗|发作|涂抹|吞服|按压|注射|喷入|流动|扩张|收缩|倒入|行走|缓慢|逐渐|连续|搀扶|出现')
COMPARE = re.compile('分别|[两三四五六][种类]|比如说|还是|第一|第二|第三|哪些|对比|比如|例如|一是|二是|辨认|区分')


def suggestion(text,tags=()):
    if DETAIL.search(text):return '看细节或结果，圆窗会挡就硬切全屏'
    if COMPARE.search(text):return '点名或比较，先看能否同框下嵌'
    if ACTION.search(text):return '有连续示范再用小窗，跨句保留到动作完成'
    if tags:return '看清具体物品可下嵌，动作需要解释再用圆窗'
    return '先看医生表情和手势，已有动作可跨句延续'


def shot_layout(mode,shot):
    if shot.get('openingCard'):return 'opening'
    if mode!='mixed':
        return mode if shot['kind']=='medical' and mode in ('pip','hardcut') else 'inset'
    choice=shot.get('layout','auto')
    if choice!='auto':return choice
    if len(shot['items'])>1:return 'inset'
    item=shot['items'][0]
    text=item.get('cue','')+' '+item.get('shows','')
    if shot.get('purpose') in PURPOSES:
        choice=PURPOSES[shot['purpose']]
    elif shot['kind'] in ('object','food') or COMPARE.search(item.get('cue','')):
        choice='inset'
    elif DETAIL.search(text):
        choice='hardcut'
    elif (item.get('file','').lower().endswith(('.png','.jpg','.webp','.jpeg','.heic'))
          or not (shot['kind']=='medical' or ACTION.search(text))):
        choice='inset'
    else:
        choice='pip'
    # Reserve the two window moves. The retained-clock check is authoritative.
    if choice=='pip' and shot['end']-shot['start']<1.74:return 'hardcut'
    return choice


def validate_mixed(plan):
    if plan.get('editMode')!='mixed':return
    if plan.get('mixedVersion')!=MIXED_VERSION:
        raise ValueError('请保留本期混合风格版本 mixedVersion')
    for i,shot in enumerate(plan['shots'],1):
        layout=shot.get('layout','auto')
        if shot.get('openingCard'):
            if layout not in ('auto','opening'):
                raise ValueError('全屏片头请用 openingCard，首镜无需另选版式')
            continue
        if layout not in ('auto','inset','hardcut','pip'):
            raise ValueError(f'第 {i} 镜 layout 应为 inset、pip、hardcut 或 auto。保留医生时不填素材镜头')
        if 'purpose' in shot and shot['purpose'] not in tuple(PURPOSES):
            raise ValueError(f'第 {i} 镜 purpose 应为 identify、compare、explain 或 detail')
        if len(shot['items'])>1 and (layout in ('pip','hardcut') or
                                   (layout=='auto' and shot.get('purpose') in ('detail','explain'))):
            raise ValueError(f'第 {i} 镜多项请同框下嵌，圆窗或全屏只能选一个主体')


def project_guide(master,version):
    """Keep a single, unambiguous primary reference in each episode snapshot."""
    shared,refs=master.split('## 本期主样片\n',1)
    fixed,rest=refs.split('## 混合风格主样片\n',1)
    mixed,tail=rest.split('## 重要断言的出处\n',1)
    if version and version!=MIXED_VERSION:raise ValueError('请恢复本期混合风格版本')
    if version:
        shared=''.join(line for line in shared.splitlines(True) if not line.startswith(
            ('- 原有三种固定模式中','- 硬切和医生小窗模式的单个矩形')))
    return shared+'## 本期主样片\n'+(mixed if version else fixed)+'## 重要断言的出处\n'+tail
