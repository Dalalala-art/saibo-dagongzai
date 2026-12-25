"""Trusted workbench entry point. The editable project supplies JSON and local media, never code."""
try:
    import fcntl
except ModuleNotFoundError:  # Windows
    from atlas_kit import win_io as fcntl
import json
import math
import time
import uuid
import shutil
from pathlib import Path
import os
import subprocess as sp
import sys
import tempfile

import doctor_cache as records
import doctor_structure as structure
from render_slot import Report, atomic_json, heavy_slot, worker_frames
from doctor_edit import HERE, IMAGE, VIDEO, assets_digest, digest, media_path, validate
from doctor_export import RHYTHM, export_video, rhythm_review, _timeline, camera_filter
from doctor_inserts import FOOTAGE, insert_frame_ids, credit_corner, SOURCE_VERSION, source_notes, POLICY, audit, continues, frames_for, outline, picture_times, speech, transitions, window_open, shot_layout


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def check_rhythm(meta,plan):
    structure.locked(meta,plan)
    revision=meta.get('mixedRevision')
    if (revision!=plan.get('mixedRevision') or
            revision is not None and (revision!='doctor-mixed-20261224-r2' or
                                      plan.get('editMode')!='mixed' or not plan.get('framingVersion'))):
        raise ValueError('请保留本期混合风格版本、包装方式和取景设置')
    if meta.get('beatVersion')!=plan.get('beatVersion'):
        raise ValueError('请恢复本工程节奏判断版本')
    if meta.get('mixedVersion')!=plan.get('mixedVersion'):
        raise ValueError("请恢复本期混合风格版本，不能在计划中更换剪辑包装")
    if meta.get("priorityOpening",False) is not plan.get("priorityOpening",False):
        raise ValueError("请恢复工程创建时的重点素材前置选项")
    if meta.get('soundPolicy')!=plan.get('soundPolicy'):
        raise ValueError('请恢复工程创建时的医生音效版本')
    if meta.get("footagePolicy")!=plan.get("footagePolicy"):
        raise ValueError("请恢复工程创建时的选材检查版本")
    if (meta.get('sourceNoteVersion') not in (None,SOURCE_VERSION)
            or meta.get('sourceNoteVersion')!=plan.get('sourceNoteVersion')):
        raise ValueError('请保留工程创建时的出处标注版本')
    if (meta.get('framingVersion')!=plan.get('framingVersion') or
            (meta.get('framingVersion') and meta.get('rhythmVersion')!=RHYTHM) or
            (not meta.get('framingVersion') and ('framing' in plan or 'cameraHash' in plan))):
        raise ValueError('当前工程和剪辑计划的取景版本不一致，请恢复创建时配置。')
    version=meta.get('rhythmVersion')
    if version not in (None,RHYTHM) or version!=plan.get('rhythmVersion'):
        raise ValueError('请沿用创建工程时的 rhythmVersion，历史工程保留原景')
    if version and (plan.get('insertPolicy')!=POLICY or not isinstance(plan.get('pushIns'),list)):
        raise ValueError('请保留本期的素材核对版本和 pushIns 数组，无需推近时填 []')
    if not version and plan.get('pushIns'):
        raise ValueError('历史工程不追加推近，请保留原构图')


def framing_for(folder,plan,clock):
    if not plan.get('framingVersion'):
        check_window_text(plan,clock)
        return None
    # Trusted template files only. The editable project supplies data, not modules.
    templates=HERE.parents[1]/'templates/medical-tablet'
    sys.path.insert(0,str(templates))
    try:
        from doctor_camera.planning import resolve
        return resolve(folder,read(folder/'project.json'),plan,clock,speech(folder,plan))
    finally:
        sys.path.pop(0)


def check_window_text(plan,clock):
    """Keep marked source lettering out of a settled camera crop, even on entry."""
    if (plan.get('rhythmVersion')!=RHYTHM or plan['editMode'] not in ('pip','mixed')
            or not plan.get('sourceCaptionRanges')):
        return
    shots=[s for s in plan['shots'] if shot_layout(plan['editMode'],s)=='pip']
    if not shots:
        return
    # Same upright, 1920-high space as doctor_layers.cjs doctor(..., anchored).
    crop=plan.get('crop') or {}
    if not isinstance(crop,dict):
        raise ValueError('请核对小窗取景 crop')
    def length(key,default):
        value=crop.get(key)
        if value is None:return default
        if type(value) not in (int,float) or not math.isfinite(value):
            raise ValueError(f'请用原片坐标填写小窗 {key}')
        return value
    width=1920*clock.width/clock.height
    side=min(width,max(1,length('sourceSize',min(width,1080))))
    extent=min(side,1920)
    y=max(0,min(1920-extent,length('sourceY',(1920-side)/2 if width>1600 else 217.5)))
    times=picture_times(clock)
    for a,b,top,bottom in plan['sourceCaptionRanges']:
        if bottom<=y or top>=y+extent:
            continue
        for shot in shots:
            frames=frames_for(times,max(a,shot['start']),min(b,shot['end']))
            if frames:
                raise ValueError(f'{times[frames.start]:.3f} 秒医生小窗取景 {y:g}–{y+extent:g} 会带入原字幕 {top:g}–{bottom:g}。'
                                 '请看原片调整 crop.sourceY 和 sourceSize，保留发顶与下巴，避开原字，在窗外补全主字幕')


def stable_cards(frames,shots,times,clock,mode):
    """Reserve the original caption area for the entire action, even between lines."""
    groups=[]
    for j,shot in enumerate(shots):
        if shot_layout(mode,shot) in ('pip','hardcut'):
            continue
        js=frames_for(times,shot['start'],shot['end'])
        if groups and continues(shots,j,js.start,clock,mode=mode):
            groups[-1]=range(groups[-1].start,js.stop)
        else:
            groups.append(js)
    for js in groups:
        bands=[frames[i]['sourceBand'] for i in js if 'sourceBand' in frames[i]]
        if bands:
            # Reserve the space for a new line only when there really is one.
            band=[min(x[0] for x in bands),max(x[1] for x in bands),any(frames[i]['caption'] for i in js)]
            for i in js:
                frames[i]['placementBand']=band


def smooth(x):
    u=max(0,min(1,x))
    return u*u*(3-2*u)


def decode(file, target, offset, crop, limit, fps, count, camera=False, source_ids=None,
           *,wanted=None,report=None,base=0,camera_light=None):
    """Decode the requested excerpt, muting insert audio. Never loop a too-short demonstration."""
    target.mkdir()
    picture=file.suffix.lower() in IMAGE and not camera
    info=json.loads(sp.check_output(['ffprobe','-v','error','-select_streams','V:0','-show_streams',
                                    '-of','json',file]))['streams'][0]
    vf=[]
    if crop:
        x,y,w,h=crop
        rotated=any(s.get('rotation',0)%180 for s in info.get('side_data_list',[]))
        iw,ih=info['width'],info['height']
        if rotated:iw,ih=ih,iw
        if x+w>iw or y+h>ih:raise ValueError(f'{file.name} 的裁切框超出画面')
        vf.append(f'crop={w}:{h}:{x}:{y}:exact=1')
    total=1 if picture else count
    partial=wanted is not None and len(wanted)!=total
    if partial and (not wanted or sorted(set(wanted))!=wanted or min(wanted)<0 or max(wanted)>=total):
        raise ValueError('本次缺帧位置超出素材区间')
    if source_ids is not None:
        if not camera or offset or len(source_ids)!=count or not count:
            raise ValueError('小窗需提供实际保留的医生画面帧号')
        spans=[]
        for n in ([source_ids[i] for i in wanted] if partial else source_ids):
            if spans and n==spans[-1][1]+1:spans[-1][1]=n
            else:spans.append([n,n])
        expr='+'.join(f'between(n,{a},{b})' for a,b in spans)
        vf.insert(0,f"select='{expr}'")
    elif not picture:
        vf.insert(0,f'fps={fps:.10f}:round=up')
    if info.get('color_transfer') in ('arib-std-b67','smpte2084'):
        # Only the SDR artwork plane (including the tiny doctor circle) needs this conversion.
        vf.extend(['zscale=t=linear:npl=100','format=gbrpf32le','zscale=p=bt709',
                   'tonemap=tonemap=mobius:desat=0','zscale=t=bt709:m=bt709:r=tv'])
    matrix={'bt709':'bt709','smpte170m':'bt601','bt470bg':'bt601'}.get(info.get('color_space'),'auto')
    if camera and camera_light:
        vf.append(camera_light)
        if matrix=='auto':matrix='bt709' if max(info['width'],info['height'])>=1280 else 'bt601'
    vf += [f"scale=w='min(iw,{limit})':h='min(ih,{limit})':force_original_aspect_ratio=decrease:flags=lanczos:in_color_matrix={matrix}:out_range=pc",
           'format=rgba' if picture or file.suffix.lower()=='.gif' else 'format=rgb24']
    if partial:
        if source_ids is None:
            # The original local fps clock precedes this filter. Do not reseek
            # into a GOP or retime the first missing frame in a VFR source.
            spans=[]
            for i in wanted:
                if spans and i==spans[-1][1]+1:spans[-1][1]=i
                else:spans.append([i,i])
            vf.insert(1,"select='"+'+'.join(f'between(n,{a},{b})' for a,b in spans)+"'")
        total=len(wanted)
    args=['ffmpeg','-v','error','-nostdin','-xerror','-threads','3','-protocol_whitelist','file,pipe']
    if offset and not picture:args+=['-ss',str(offset)]
    if file.suffix.lower()=='.gif':
        args += ['-ignore_loop','1']
    graph=','.join(vf)
    if len(graph)>16000:
        filters=target/'extract.ffgraph'
        filters.write_text(graph,encoding='utf-8')
        graph_args=['-/filter:v',str(filters.resolve())]
    else:
        graph_args=['-vf',graph]
    args += ['-i',str(file),'-an',*graph_args,'-frames:v',str(total),'-threads','2']
    if source_ids is not None or partial:args+=['-fps_mode','passthrough']
    # PNG compression affects only intermediate storage, never the decoded pixels.
    args+=['-compression_level','1','-start_number','0',str(target/'%07d.png')]
    if report:
        worker_frames([*args[:1],'-nostats','-progress','pipe:1',*args[1:]],report,cwd=target,
                      on_frame=lambda n:report.advance(base+min(n,total)))
    else:
        sp.run(args,check=True)
    paths=[str(target/f'{i:07d}.png') for i in range(total)]
    if not Path(paths[-1]).is_file():
        raise ValueError(f'素材「{file.name}」从 {offset:.3f} 秒起不足所需时长，请换用足够长的选段，确保动作完整且每项清楚显示至少 1.2 秒')
    return paths


def opening_info(plan,clock):
    shots=plan['shots']
    if not shots or not shots[0].get('openingCard'):return None
    s=shots[0]
    visible=frames_for(picture_times(clock),s['start'],s['end'])
    if not visible or visible[0]!=0:raise ValueError('全屏片头必须从首帧可见')
    if plan.get('priorityOpening'):
        from doctor_inserts import MIN_VISIBLE
        if (visible.stop>=len(clock.pts) or
                (len(shots)>1 and shot_layout(plan['editMode'],shots[1]) in ('pip','hardcut')
                 and frames_for(picture_times(clock),shots[1]['start'],shots[1]['end']).start==visible.stop)):
            raise ValueError('重点素材只放在开头，讲到对应语义落点即切回医生')
        if (clock.pts[visible.stop]-clock.pts[0])*clock.tick<MIN_VISIBLE:
            raise ValueError('重点素材首镜须清晰显示至少 1.2 秒，请按实际保留帧核对')
    return dict(first=0,stop=visible.stop,fit=s.get('openingFit','cover'),motion=s['kind']=='live',
                file=s['items'][0]['file'],captionY=s.get('openingCaptionY',1168 if s['kind']=='live' else 1655))


def compose(folder,source,plan,work,checks=None,*,store=None,clock=None):
    clock=clock or _timeline(source,plan)
    times,width,height=picture_times(clock),clock.width,clock.height
    if plan.get('insertPolicy')==POLICY:
        result=audit(folder,plan,clock)
        if checks is not None:checks['inserts']=result
    framing=framing_for(folder,plan,clock)
    light=camera_filter(framing)
    def decoder(*args,**kwargs):
        return decode(*args,**kwargs,camera_light=light)
    request=store.request if store else decoder
    if framing is not None and checks is not None:checks['framing']=framing
    frames=[dict(caption='',items=[],medical=False) for _ in times]
    notes=source_notes(folder,plan,clock)
    if notes and checks is not None:checks['sourceNotes']=notes
    for note in notes:
        for f in frames[note['first']:note['stop']]:
            f['sourceLines']=note['lines']
    for c in plan['captions']:
        for i in frames_for(times,c['start'],c['end']):
            frames[i]['caption']=c['text']
            if c.get('highlight'):
                frames[i]['highlight']=c['highlight']
    if not any(f['caption'] for f in frames):
        raise ValueError('保留时间线上没有口播字幕')
    mode=plan['editMode']
    if mode=='mixed':
        for f in frames:f['layout']='doctor'
    fps=plan['fps']
    shots=plan['shots']
    camera_by_frame=None
    if framing and framing['windows']:
        # Read actual display frames once across all windows. An average-fps
        # seek would duplicate or miss doctor frames on VFR phone footage.
        indices=[i for w in framing['windows'] for i in range(w['first'],w['stop'])]
        if structure.reordered(plan):indices.sort(key=clock.selected.__getitem__)
        source_ids=[clock.selected[i] for i in indices]
        # Camera frames may be re-used only for this exact lighting decision.
        # Keep the source inserts' original cache namespace untouched.
        if store and light:
            original_version=store.version
            store.version=records.identity([original_version,light])
        try:
            images=request(source,work/'camera',0,None,max(width,height),fps,len(indices),True,source_ids)
        finally:
            if store and light:store.version=original_version
        camera_by_frame=dict(zip(indices,images))
    for j,shot in enumerate(shots):
        a,b=shot['start'],shot['end']
        js=frames_for(times,a,b)
        if not js:raise ValueError(f'{a} 秒素材没有落到保留画面')
        medical=shot['kind']=='medical'
        layout=shot_layout(mode,shot)
        row=shot['items']
        if layout in ('pip','hardcut') and len(row)!=1:
            raise ValueError(f'{a} 秒的小窗或全屏镜头只能使用单项素材')
        cues=[x.get('at',a) for x in row]
        for i in js:
            t=times[i]
            if mode=='mixed':frames[i]['layout']=layout
            frames[i].update(medical=medical,rowCount=len(row),
                             rowOffset=round(sum(smooth(1+(t-at)*6) for at in cues[1:]),5))
        for k,item in enumerate(row):
            path=media_path(folder,item)
            at=cues[k]
            visible=frames_for(times,at,b)
            if not visible:raise ValueError(f'{at} 秒的「{item["cue"]}」未落到画面上')
            motion=path.suffix.lower() in VIDEO
            mask=item.get('mask','circle' if len(row)>1 or shot['kind']=='food' else 'auto')
            ids=insert_frame_ids(shot,plan,clock,times,visible)
            count=ids[-1]+1
            limit=max(width,height) if layout!='inset' else max(720,round(height*.45))
            paths=request(path,work/f'media-{j}-{k}',item.get('offset',0),item.get('crop'),limit,fps,count)
            credit=credit_corner(item) if plan.get('footagePolicy')==FOOTAGE else None
            for i,index in zip(visible,ids):
                age=times[i]-times[visible.start]
                frames[i]['items'].append(dict(image=paths[index if motion else 0],mask=mask,
                    progress=1 if motion else round(min(1,age*15),4)))
                if credit:frames[i]['items'][-1]['credit']=credit
        if layout=='pip':
            # Use original timestamps, even for disjoint retained ranges. Contiguous shots share the window.
            transition=transitions(shots,j,fps,times if plan.get('rhythmVersion')==RHYTHM else None,
                                   plan.get('packagingStandard'),mode=mode,revision=plan.get('mixedRevision'))
            if camera_by_frame is None:
                camera=request(source,work/f'camera-{j}',times[js[0]],None,max(width,height),fps,
                              round((times[js[-1]]-times[js[0]])*fps)+1,True)
            for i in js:
                t=times[i]
                progress=window_open(t,shot,transition)
                original=(camera_by_frame[i] if camera_by_frame is not None else
                          camera[round((t-times[js[0]])*fps)])
                frames[i].update(camera=original,pip=smooth(progress))
                if plan.get('rhythmVersion')==RHYTHM:
                    frames[i]['anchoredWindow']=True
    # Captions are still the cue clock even when the source already carries text.
    for a,b,top,bottom in plan.get('sourceCaptionRanges',[]):
        hits=(i for span in times.spans(a,b) for i in span) if hasattr(times,'spans') else frames_for(times,a,b)
        for i in hits:
            f=frames[i]
            if shots and shots[0].get('openingCard') and shots[0]['start']<=times[i]<shots[0]['end']:continue
            layout=f['layout'] if mode=='mixed' else (mode if f['medical'] else 'inset')
            if layout in ('pip','hardcut'):
                if layout=='pip':f['sourceBand']=[top,bottom]
                continue
            f['caption']=''
            f.pop('highlight',None)
            if f['items']:f['sourceBand']=[top,bottom]
    info=opening_info(plan,clock)
    if info:
        for f in frames[:info['stop']]:f['openingCard']=True
    if framing is not None:
        from doctor_camera.planning import on_frames
        on_frames(frames,framing,mode)
    elif plan.get('rhythmVersion')==RHYTHM:
        stable_cards(frames,shots,times,clock,mode)
    if info:
        if checks is not None:checks['opening']=info
        opening=shots[0]
        item=opening['items'][0]
        for i in range(info['stop']):
            f=frames[i]
            f.update(openingCard=True,captionY=info['captionY'],openingFit=info['fit'],
                     openingMotion=info['motion'],openingAI=opening.get('openingAI',False))
            if item.get('origin')=='web':
                corner=(item.get('web') or {}).get('corner','br')
                f['items'][0]['credit']=None if opening.get('openingCreditInSource') else (corner if corner in ('tl','tr','bl','br') else 'br')
            if f['caption']==opening.get('embeddedTitleLine'):
                f['caption']=''
                f.pop('highlight',None)
        # In mixed mode the opening position belongs only to the opening.
        # A continuing line must clear the face and any inset on the first doctor frame.
        for c in (() if mode=='mixed' else plan['captions']):
            if c['start'] < opening['end'] < c['end']:
                for i in frames_for(times,opening['end'],min(c['end'],shots[1]['start'] if len(shots)>1 else c['end'])):
                    frames[i]['captionY']=info['captionY']
    if store:
        store.extract(decoder)
        return store.layers(frames,dict(width=width,height=height,editMode=mode,
            font=str(folder/'speech.woff'),crop=plan.get('crop'),disclaimer=plan['disclaimer']))
    unique={}
    layers=[]
    for f in frames:
        key=json.dumps(f,sort_keys=True,ensure_ascii=False)
        if key not in unique:
            unique[key]=dict(f,out=str(work/f'layer-{len(unique)}.png'))
        layers.append(Path(unique[key]['out']))
    manifest=work/'layers.json'
    manifest.write_text(json.dumps(dict(width=width,height=height,editMode=mode,frames=list(unique.values()),
       font=str(folder/'speech.woff'),crop=plan.get('crop'),disclaimer=plan['disclaimer']),ensure_ascii=False),encoding='utf-8')
    sp.run(['node',HERE/'doctor_layers.cjs',manifest],check=True)
    return layers


def _make_preview(folder, work, cache, secret, progress, operation):
    """Prepare disposable planes or stage a fully verified local review.
    Only the final workbench hand-off may replace the live output.
    """
    progress.begin('check')
    meta=read(folder/'project.json')
    plan=read(folder/'plan.json')
    src=Path(meta['source']).resolve(strict=True)
    if digest(src)!=meta['sourceSha256']:
        raise ValueError('原片文件已经发生变化，请先核对原片')
    check_rhythm(meta,plan)
    validate(folder,plan,meta['duration'])
    binding=records.inputs(folder,plan,meta,assets_digest(folder,plan),records.runtime())
    if meta!=read(folder/'project.json') or plan!=read(folder/'plan.json'):
        raise ValueError('计划核对过程中发生变化，请重新检查')
    fingerprint=binding['assets']
    files=binding['files']
    commit=operation=='final'
    shared=records.inside(cache,'render-review') if secret else work
    target=folder/'output.mp4' if commit else shared/'review.mp4'
    stamp=folder/'render-proof.json' if commit else shared/'proof.json'
    if target.is_symlink() or stamp.is_symlink() or (target.exists() and src.samefile(target)):
        raise ValueError('请恢复本期独立的预览和渲染记录')
    temp=work/'preview.mp4'

    def unchanged():
        if (digest(src)!=meta['sourceSha256'] or
                records.inputs(folder,plan,meta,assets_digest(folder,plan),records.runtime())!=binding):
            raise ValueError('渲染中原片、计划、字幕、时间线、素材或渲染程序变化，已保留前一版，请重新核对。')

    def publish(proof):
        record=work/'render-proof.json'
        atomic_json(record,proof)
        if secret:
            receipt=shared/('final.json' if commit else 'review.json')
            records.signed_write(receipt,dict(binding=binding,proof=proof,run=progress.run),secret)
        os.replace(temp,target)
        os.replace(record,stamp)

    if secret and operation!='layers':
        for key,prior in [('review',shared/'review.mp4'),('final',folder/'output.mp4')]:
            receipt=records.signed_read(shared/(key+'.json'),secret)
            if (receipt.get('binding')!=binding or prior.is_symlink() or not prior.is_file()
                    or prior.stat().st_nlink!=1):continue
            proof=receipt['proof']
            if digest(prior)!=proof['outputHash']:continue
            progress.begin('handoff')
            shutil.copyfile(prior,temp)
            if digest(temp)!=proof['outputHash']:raise ValueError('审片回读不一致，请重新检查')
            unchanged()
            # A review prepared in this same turn counts exactly once. A new
            # turn reusing an older output performed zero encodes.
            perf=proof['performance']
            if receipt.get('run')==progress.run:
                spent=progress.finish()
                perf['steps'].extend(spent['steps'])
                perf['renderSeconds']=round(perf['renderSeconds']+spent['renderSeconds'],3)
            else:
                spent=progress.finish()
                for kind in ('media','layers'):
                    n=perf[kind]['total']
                    spent[kind]=dict(total=n,reused=n)
                proof['performance']=perf=spent
            perf['reusedOutput']=True
            publish(proof)
            print('复用经过核验的同版视频',proof['outputHash'],flush=True)
            return

    with heavy_slot(lambda:progress.begin('waiting')):
        if progress.stage=='waiting':progress.begin('check')
        checks={}
        if plan.get('insertPolicy')==POLICY:checks['transcriptHash']=files['transcript.json']
        clock=_timeline(src,plan)
        if plan.get('soundPolicy'):
            import doctor_sound
            doctor_sound.inspect(plan,clock)
        store=None
        if secret:
            root=records.inside(cache,'render-frames')
            store=records.FrameStore(root,work,binding,secret,progress)
        layers=compose(folder,src,plan,work,checks,store=store,clock=clock)
        if store:
            # No re-use of an editable frame ordering. Recompute all PTS, camera
            # placements and on-screen durations for each requested cut.
            store.verify()
            # An asset changed during decode must never be registered against
            # the earlier bytes, even if a later export or verification fails.
            unchanged()
            store.save()
            if operation=='layers':
                progress.begin('commit')
                atomic_json(root/'lineup.json',dict(frames=[x.name for x in layers],pts=clock.pts,
                    timeBase=str(clock.tick),duration=clock.duration,framing=checks.get('framing'),
                    planHash=files['plan.json'],performance=progress.finish()))
                return
        enc=work/'encoding'
        enc.mkdir()
        report=export_video(src,plan,layers,enc,temp,framing=checks.get('framing'),
                            progress=progress,clock=clock)
        progress.begin('commit')
        if store:store.verify()
        unchanged()
        print('原参数复核',report,flush=True)
        proof=dict(editMode=plan['editMode'],layoutVersion=plan['layoutVersion'],frames=len(layers),
                   distinctLayers=len(set(layers)),planHash=files['plan.json'],assets=fingerprint,
                   inputFiles=files,sourceHash=meta['sourceSha256'],outputHash=digest(temp),export=report,**checks)
        proof['performance']=progress.finish()
        publish(proof)


def render(folder, *, operation='final', secret=None, run=None):
    if operation not in ('layers','review','final') or (not secret and operation!='final'):
        raise ValueError('请通过本期工作台请求审片')
    cache=records.inside(folder,'cache')
    if (cache/'render.lock').is_symlink() or (folder/'output.mp4').is_symlink():
        raise ValueError('请将缓存和输出保存在本期工程内')
    progress=Report(cache,run)
    with (cache/'render.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with tempfile.TemporaryDirectory(dir=cache,prefix="render-") as td:
            try:_make_preview(folder,Path(td),cache,secret,progress,operation)
            except BaseException:
                if progress.stage:progress.emit('failed')
                raise


def request_review(folder,kind):
    """Signal only the current controller. The editable job cannot pass a
    filename, executable, secret or command line into the host renderer.
    """
    cache=folder/'cache'
    marker=cache/'doctor-session.json'
    if cache.is_symlink() or marker.is_symlink() or not marker.is_file():
        raise ValueError('当前没有工作台视频会话。请保留计划交给工作台合成')
    session=read(marker)
    run=session['run']
    token=uuid.uuid4().hex
    if not session.get('active'):raise ValueError('本次审片请求已结束')
    req=cache/'doctor-request.json'
    plan_hash=digest(folder/'plan.json')
    guard=cache/'doctor-session.lock'
    if (cache/'review.lock').is_symlink() or guard.is_symlink() or not guard.is_file():
        raise ValueError('请恢复本期审片锁文件')
    with (cache/'review.lock').open('a') as lock, guard.open('rb') as controller:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        atomic_json(req,dict(run=run,request=token,operation=kind,plan=plan_hash))
        response=cache/'doctor-response.json'
        started=time.monotonic()
        while True:
            data=read(response) if response.is_file() and not response.is_symlink() else {}
            if data.get('run')==run and data.get('request')==token and data.get('status')!='accepted':
                if data.get('status')!='ready':raise ValueError(data.get('error','请检查本期预检结果'))
                if digest(folder/'plan.json')!=plan_hash:raise ValueError('本次审片对应的计划已变化')
                name='render-frames/lineup.json' if kind=='layers' else 'render-review/review.mp4'
                print(json.dumps(dict(path=str(cache/name),planHash=plan_hash),ensure_ascii=False))
                return
            if marker.is_symlink() or read(marker)!=session:raise ValueError('审片会话已变更，请回到工作台核对')
            try:fcntl.flock(controller,fcntl.LOCK_SH|fcntl.LOCK_NB)
            except BlockingIOError:pass
            else:raise ValueError('工作台审片服务已退出，请先核对任务状态')
            if time.monotonic()-started>20 and (data.get('request')!=token or data.get('run')!=run):
                raise ValueError('工作台尚未受理，请检查任务状态，勿重复提交')
            if time.monotonic()-started>86400:raise ValueError('请在工作台检查本次审片进度，勿重复提交')
            time.sleep(.35)



def preflight(folder,command):
    plan=read(folder/'plan.json')
    if command=='--outline':
        import doctor_beats
        rows=speech(folder,plan)
        modern=doctor_beats.active(plan)
        base=outline(rows,plan.get('footagePolicy'),None if modern else plan.get('editMode'))
        base=doctor_beats.annotated(rows,base) if modern else base
        if plan.get('mixedRevision'):
            import doctor_mixed_editorial
            if doctor_mixed_editorial.active(plan):
                base=doctor_mixed_editorial.annotated(folder,plan,rows,base)
        if structure.active(plan):base=structure.reading(folder,plan)+base
        print(base)
        return
    meta=read(folder/'project.json')
    check_rhythm(meta,plan)
    validate(folder,plan,meta['duration'])
    if plan.get('framingVersion') and digest(Path(meta['source']))!=meta.get('sourceSha256'):
        raise ValueError('原片已变化，请检查本期素材与构图数据。')
    clock=_timeline(Path(meta['source']),plan)
    report=audit(folder,plan,clock)
    info=opening_info(plan,clock)
    if info:report['opening']=info
    # Legacy card captions never reach the drawing manifest. Keep the spoken
    # subtitle track, the source excerpts and the rights record independent.
    ignored=[{'at':item.get('at',shot['start']),'cue':item['cue']}
             for shot in plan['shots'] for item in shot['items'] if item.get('caption')]
    if ignored:
        report['ignoredInsertCaptions']=ignored
    if plan.get('soundPolicy'):
        import doctor_sound
        report['sound']=doctor_sound.inspect(plan,clock)
    notes=source_notes(folder,plan,clock)
    if notes or plan.get('sourceNoteVersion'):report['sourceNotes']=notes
    framing=framing_for(folder,plan,clock)
    if framing is not None:
        report.update(framing=framing,pushIns=framing['pushIns'],rhythmNotes=framing['rhythmNotes'])
    elif plan.get('rhythmVersion')==RHYTHM:
        report.update(rhythm_review(clock))
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:
        if len(sys.argv)==3 and sys.argv[1] in ('--outline','--check'):
            preflight(Path(sys.argv[2]).resolve(),sys.argv[1])
        elif len(sys.argv)==3 and sys.argv[1] in ('--review','--layers'):
            request_review(Path(sys.argv[2]).resolve(),sys.argv[1][2:])
        elif len(sys.argv)==3 and sys.argv[1]=='--worker':
            data=json.loads(sys.stdin.buffer.readline(1024))
            render(Path(sys.argv[2]).resolve(),operation=data['operation'],
                   run=data['run'],secret=bytes.fromhex(data['secret']))
        elif len(sys.argv)==2 and not sys.argv[1].startswith('-'):
            render(Path(sys.argv[1]).resolve())
        else:sys.exit('请提供本期 video 目录，检查时在路径前加 --outline 或 --check')
    except (KeyError,IndexError,ValueError,TypeError,OSError,sp.CalledProcessError) as exc:
        label='医生素材检查未通过' if sys.argv[1:2] in (['--outline'],['--check']) else '医生视频合成失败'
        sys.exit(f'{label}，{exc}')
