'use strict';
const $ = id => document.getElementById(id);
const pages = ['home','wait','review','success','library','loading'];
const parts = {video:'视频',cover:'封面',text:'发布标题和标签'};
function partTitle(key){return key==='text' && job?.standards?'发布文案':parts[key];}
const modelNamesById={'gpt-6.3-astra':'GPT-6.3 Astra','gpt-6.2-astra':'GPT-6.2 Astra','gpt-6.2-sol':'GPT-6.2 Sol'};
const effortTitles={low:'低',medium:'中',high:'高',xhigh:'极高',max:'最大',ultra:'Ultra',persistent:'Persistent'};
function modelStageLabel(item,key='video'){
  const stage=item?.modelStage;
  if(item?.status!=='running'||item.cancelRequested||item.processStep?.waiting||!stage?.model||!stage.effort)return '';
  const phase=key==='video'?{edit:job.mode==='script'?'分镜':'剪辑',assets:'生成素材',finish:'审片'}[stage.phase]:'';
  return [phase,effortTitles[stage.effort]||stage.effort].filter(Boolean).join(' · ');
}
const suggestions = {
  video:['在关键动作时放大演示','把字幕重点落在病名上'],
  cover:['让人物的表情更有张力','把两行标题再精简一点'],
  text:['从患者的日常疑问切入','用认知反差引出讨论','换成更贴近搜索的标签']
};
const jobLabels = {processing:'处理中',review:'待审阅',saving:'保存中',saved:'已保存',finished:'已完成',failed:'需处理'};
const partLabels = {pending:'等待中',reconnecting:'等待自动重连',running:'制作中',ready:'可预览',preview:'首遍预览',failed:'需重试',question:'需你确认'};
let config, job, source, page='loading', mode='', flow='doctor', submitting=false, polling=false;
const selectedStyles={doctor:[],script:[]}, stagedRequests=new Map();
let cancelling=false, elapsedAnchor=0;
let stateVersion=0, savingRequest=false, reviewSession=false, waitIndex=0, waitActive=false, deleteTarget='', libraryGeneration=0, lastPollError=false, waitErrorCount=0;
const persistKey='cyber-worker.active.v1';
const drafts = new Map();
function el(tag,cls,txt){
  const n=document.createElement(tag);
  if(cls)n.className=cls;
  if(txt!=null)n.textContent=txt;
  return n;
}
function button(txt,cls,handler){
  const n=el('button',cls,txt);n.type='button';n.addEventListener('click',handler);return n;
}
function local(key,value){
  try{
    if(value===undefined)return localStorage.getItem(key);
    if(value===null)localStorage.removeItem(key);else localStorage.setItem(key,value);
  }catch{}
}
async function api(url,options){
  const init={cache:'no-store',...options};
  if(init.method && init.method!=='GET'){
    init.headers={'X-Studio-Token':config.token,...init.headers};
    if(init.body && typeof init.body==='object' && !(init.body instanceof Blob)){
      init.headers['Content-Type']='application/json';
      init.body=JSON.stringify(init.body);
    }
  }
  const r=await fetch(url,init);
  const data=await r.json().catch(()=>({}));
  if(!r.ok){const e=new Error(typeof data.error==='string'?data.error:(data.message||'本机服务暂时无法完成这项操作'));e.status=r.status;throw e;}
  return data;
}
function show(next){
  if(next!=='home')$('music-listen').pause();
  if(page===next)return;
  if(page==='library'){
    leaveLibrary();
    if(location.hash==='#library')history.replaceState(null,'',location.pathname+location.search);
  }
  if(page==='wait' && next!=='wait')leaveGame(false);
  if(page==='wait' && next!=='wait'){stopWait();$('play-cat').hidden=true;}
  page=next;
  for(const p of pages)$(p).hidden=p!==next;
  $('nav-home').classList.toggle('selected',next!=='library');
  $('nav-library').classList.toggle('selected',next==='library');
  if(next==='wait')startWaitVideo();
  window.scrollTo(0,0);
}
function mediaURL(value){
  if(!value)return '';
  try{const u=new URL(value,location.origin);return u.origin===location.origin?u.href:'';}catch{return '';}
}
const sampleDialog=$('sample-dialog'),samplePlayer=$('sample-player');
function selectedPreview(){
  if(flow==='doctor' && mode==='rough')return;
  for(const s of config.styles){
    if(!selectedStyles[flow].includes(s.id))continue;
    const file=s.preview || s.reference;
    if(!file)continue;
    const wait=config.waits?.find(w=>w.file===file);
    const url=wait ? '/media/wait/'+encodeURIComponent(wait.id) :
      (file.startsWith('public/samples/') ? file.slice('public'.length) : '');
    if(url)return {url, title:s.previewLabel || s.label+' · 样片', format:wait?'wide':s.id==='tablet'?'paper':'portrait'};
  }
}
$('view-sample').addEventListener('click',()=>{
  const sample=selectedPreview();
  if(!sample)return;
  sampleDialog.dataset.format=sample.format;
  $('sample-title').textContent=sample.title;
  $('sample-error').hidden=true;
  samplePlayer.src=mediaURL(sample.url);
  sampleDialog.showModal();
  samplePlayer.play().catch(()=>{}); // Manual playback remains available in WebKit.
});
$('close-sample').addEventListener('click',()=>sampleDialog.close());
samplePlayer.addEventListener('error',()=>{if(sampleDialog.open)$('sample-error').hidden=false;});
sampleDialog.addEventListener('close',()=>{
  samplePlayer.pause();samplePlayer.removeAttribute('src');samplePlayer.load();
});
function drawStyleOptions(){
  const box=$('styles');box.replaceChildren();
  const multi=flow==='doctor' && config.styleSelection==='multiple';
  for(const s of config.styles){
    if(s.doctorOnly && flow!=='doctor')continue;
    const label=el('label','style-tile');label.title=s.description||s.label;
    const input=el('input');input.type=multi?'checkbox':'radio';input.name='style';input.value=s.id;input.checked=selectedStyles[flow].includes(s.id);
    const tile=el('span','tile'),pic=el('span','tile-art');
    if(s.thumb){
      const img=el('img');img.alt='';img.draggable=false;img.src=mediaURL(s.thumb);pic.append(img);
    }
    if(!s.thumb){
      const art=Array.from($('style-art').content.children).find(node=>node.dataset.art===s.id);
      if(art)pic.append(art.cloneNode(true));
    }
    if(s.badge)pic.append(el('span','style-badge',s.badge));
    const name=el('span','tile-name',s.label),check=el('span','check','✓');check.setAttribute('aria-hidden','true');
    name.append(check);tile.append(pic,name);label.append(input,tile);box.append(label);
    if(s.id==='web-media'){
      label.classList.add('web-media');
      const icon=$('web-media-icon').content.cloneNode(true);
      const note=el('span','web-detail',s.description);
      tile.replaceChildren(icon,name,note,check);
    }
    input.addEventListener('change',()=>{
      selectedStyles[flow]=[...box.querySelectorAll('input:checked')].map(x=>x.value);
      updateForm();
    });
  }
}
function drawEditModes(){
  const options=$('edit-options');
  options.replaceChildren();
  for(const item of config.editModes || []){
    const label=el('label','edit-option');
    const input=el('input');
    input.type='radio';input.name='editMode';input.value=item.id;
    input.checked=item.id===config.defaultEditMode;
    const face=el('span','choice'),name=el('span','edit-name',item.label);
    const diagram=el('span','edit-icon');
    diagram.setAttribute('aria-hidden','true');
    if(input.checked)name.append(el('span','edit-default','首选'));
    const copy=el('span','edit-copy');
    copy.append(name,el('span','edit-description',item.description));
    face.append(diagram,copy,el('span','radio'));
    label.append(input,face);options.append(label);
  }
  if(!options.children.length){
    options.append(el('span','inline-error','未读取到剪辑包装设置，请重新打开工作台。'));
  }
}
function selectedEditMode(){
  return $('edit-options').querySelector('input:checked')?.value;
}
function editLabel(item){
  if(item.mode==='rough')return '仅粗剪';
  // Earlier doctor projects all used the circular doctor inset.
  const id=item.editMode ?? 'pip';
  return config.editModes?.find(option=>option.id===id)?.label || (id==='pip'?'医生小窗':'');
}
let lastPreset;
function drawDurations(){
  const box=$('duration-options'),custom=$('custom-slot');
  lastPreset=config.script.defaultSeconds;
  $('custom-duration').hidden=true;
  $('custom-seconds').value='';
  custom.querySelector('input[type=radio]').checked=false;
  const presets=config.script.presets.map(value=>{
    const label=el('label','duration-option script-option'),input=el('input');
    input.type='radio';input.name='seconds';input.value=value;
    input.checked=value===config.script.defaultSeconds;
    label.append(input,el('span','',value+' 秒'));return label;
  });
  box.replaceChildren(...presets,custom);
}
function drawAspectOptions(){
  const box=$('aspect-options');box.replaceChildren();
  for(const frame of config.script.aspectRatios||[]){
    const label=el('label','aspect-option script-option'),input=el('input');
    input.type='radio';input.name='aspectRatio';input.value=frame.id;
    input.checked=frame.id===config.script.defaultAspectRatio;
    const face=el('span'),icon=el('i','aspect-icon');
    icon.setAttribute('aria-hidden','true');
    const scale=20/Math.max(frame.width,frame.height);
    icon.style.width=Math.round(frame.width*scale)+'px';
    icon.style.height=Math.round(frame.height*scale)+'px';
    face.append(icon,el('span','aspect-name',frame.label));
    label.append(input,face);box.append(label);
  }
}
function selectedFrame(){
  const value=$('aspect-options').querySelector('input:checked')?.value;
  return config.script.aspectRatios?.find(frame=>frame.id===value);
}
function selectedDuration(){
  const selected=$('duration').querySelector('input:checked')?.value;
  const custom=selected==='custom',input=$('custom-seconds');
  const value=custom?input.value.trim():selected;
  const seconds=Number(value);
  const valid=/^\d+$/.test(value) && Number.isSafeInteger(seconds) && seconds>0;
  $('custom-duration').hidden=!custom;
  if(custom)input.style.width=input.value?(input.value.length+.5)+'ch':'100%';
  $('duration-error').textContent=custom && value && !valid?'请输入正整数秒数':'';
  input.setAttribute('aria-invalid',String(Boolean($('duration-error').textContent)));
  return valid?seconds:null;
}
const trackPicker=$('music-track'),trackPlayer=$('music-listen');
const SILENT_MUSIC='__no_music__';
function actualTrack(){return trackPicker.value===SILENT_MUSIC?'':trackPicker.value;}
function refreshMusic(reset=false){
  const mixed=selectedEditMode()==='mixed';
  const prior=reset?'':trackPicker.value;
  const picks=mixed?[['','按内容自动配乐（已有配乐则保留）'],[SILENT_MUSIC,'不另加配乐']]:[['','不另加配乐']];
  trackPicker.replaceChildren();
  options(trackPicker,[...picks,...(config.musicTracks||[]).map(n=>[n,n])],prior===SILENT_MUSIC&&!mixed?'':prior);
  if(reset||prior!==trackPicker.value)changeTrack();
}
$('edit-options').addEventListener('change',()=>refreshMusic());
function changeTrack(){
  trackPlayer.pause();
  if(actualTrack())trackPlayer.src=mediaURL('/media/bgm/'+encodeURIComponent(trackPicker.value));
  else trackPlayer.removeAttribute('src');
  trackPlayer.hidden=!actualTrack();
  trackPlayer.load();
}
trackPicker.addEventListener('change',changeTrack);
function selectFlow(next){
  flow=next;
  const script=flow==='script',rough=!script && mode==='rough';
  $('rough-info').hidden=!rough;
  publicationStandards.remind();
  $('edit-modes').hidden=document.querySelector('.styles').hidden=rough;
  $('tab-doctor').setAttribute('aria-pressed',String(!script));
  $('tab-script').setAttribute('aria-pressed',String(script));
  const noMusic=!config.musicTracks?.length,noEffects=!config.soundEffects?.length;
  $('music-field').hidden=script||rough||noMusic;
  const assetNote=$('asset-note');
  assetNote.hidden=script||rough||(!noMusic&&!noEffects);
  assetNote.textContent=[noMusic?'本地曲库为空，不另配乐。':'',noEffects?'本地音效库为空，不加音效。':''].join('')+'配置已授权的本地素材后刷新页面。';
  $('material-note').placeholder=noEffects?'保留原声和已有配乐。可写下画面与剪辑要求。':'默认按口播加音效，保留原声和已有配乐。可写「不加音效」。';
  if(script)trackPlayer.pause();
  $('doctor-panel').hidden=script;
  $('priority-opening-field').hidden=$('material-note-field').hidden=script||rough;
  $('script-panel').hidden=$('script-output').hidden=!script;
  $('start-label').textContent=script?'开始制作':rough?'开始粗剪':'开始处理';
  $('home-error').textContent='';
  drawStyleOptions();updateForm();
}
for(const key of ['doctor','script']){
  $('tab-'+key).onclick=()=>{if(!submitting && flow!==key)selectFlow(key);};
}
$('duration-options').onchange=e=>{
  if(e.target.name!=='seconds')return;
  const custom=e.target.value==='custom',input=$('custom-seconds');
  if(!custom)lastPreset=e.target.value;
  else if(!input.value)input.value=lastPreset;
  updateForm();
  if(custom){input.focus();input.select();}
};
$('custom-seconds').oninput=updateForm;
$('aspect-options').onchange=updateForm;
$('script').oninput=updateForm;
$('material-note').oninput=updateForm;
const openingPicker=$('opening-files'),openingBox=$('opening-materials'),openingToggle=$('priority-opening');
const openingItems=[];
function renderOpening(){
  $('opening-list').replaceChildren(...openingItems.map((item,i)=>{
    const {file}=item,row=el('div','material-item');
    const name=el('bdi','',file.name);name.title=file.name;
    const size=file.size<1048576?Math.ceil(file.size/1024)+' KB':(file.size/1048576).toFixed(1)+' MB';
    const remove=button('移除','material-remove',()=>{
      if(submitting)return;
      openingItems.splice(i,1);
      $('home-error').textContent='';
      renderOpening();updateForm();
    });
    remove.setAttribute('aria-label','移除 '+file.name);
    row.append(el('span','opening-type',/\.(mp4|mov|m4v|webm)$/i.test(file.name)?'视频':'图片'),name,el('span','',item.id?'已上传':size),remove);
    return row;
  }));
  $('opening-info').textContent=openingItems.length
    ?'已选 '+openingItems.length+' 个，优先从中选取合适的首镜。可在素材备注中指定。'
    :'不上传时，根据口播自动查找或制作开场素材。';
}
function clearOpening(){
  openingItems.length=0;openingPicker.value='';$('opening-error').textContent='';
  openingBox.classList.remove('over');renderOpening();
}
function addOpening(files){
  if(!files.length || submitting || page!=='home' || flow!=='doctor' || !openingToggle.checked)return;
  const formats=openingPicker.accept.split(',');
  // Reject the entire invalid batch. A rejected selection must never silently start an automatic search.
  let error=files.length+openingItems.length>12?'一次最多 12 个素材，请减少数量后重新选择。':'';
  for(const file of files){
    if(error)break;
    if(!formats.includes(file.name.slice(file.name.lastIndexOf('.')).toLowerCase()))error=file.name+' 格式不支持，请选择图片或视频。';
    else if(!file.size || file.size>4*1024**3)error=file.name+' 为空或超过 4 GiB，请换一个文件。';
  }
  if(error){
    $('opening-error').textContent='本次选择未添加。'+error;
    updateForm();return;
  }
  $('opening-error').textContent='';$('home-error').textContent='';
  for(const file of files)openingItems.push({file});
  renderOpening();updateForm();
  $('opening-list').scrollTop=$('opening-list').scrollHeight;
}
openingToggle.onchange=()=>{
  if(!openingToggle.checked){clearOpening();$('home-error').textContent='';}
  updateForm();
};
$('opening-dismiss').onclick=()=>{$('opening-error').textContent='';updateForm();};
$('opening-pick').onclick=()=>openingPicker.click();
openingPicker.onchange=()=>{addOpening(openingPicker.files);openingPicker.value='';};
openingBox.ondragover=e=>{e.preventDefault();if(!submitting)openingBox.classList.add('over');};
openingBox.ondragleave=e=>{if(!openingBox.contains(e.relatedTarget))openingBox.classList.remove('over');};
openingBox.ondrop=e=>{e.preventDefault();openingBox.classList.remove('over');addOpening(e.dataTransfer.files);};
async function uploadOpening(){
  for(const [index,item] of openingItems.entries()){
    if(item.id)continue;
    const progress=p=>setProgress('正在上传前置素材 '+(index+1)+' / '+openingItems.length+' · '+item.file.name,p);
    progress(0);
    try{
      item.id=await postMaterial('/api/opening-material?name='+encodeURIComponent(item.file.name),item.file,progress);
      renderOpening();
    }catch(e){
      throw new Error('前置素材「'+item.file.name+'」未上传。'+e.message+' 可再次点击“开始处理”重试，或移除后重新选择。');
    }
  }
  return openingItems.map(item=>item.id);
}
function updateForm(){
  const rough=flow==='doctor' && mode==='rough';
  const styles=selectedStyles[flow];
  const sample=selectedPreview();
  $('view-sample').hidden=!sample;
  $('view-sample').textContent=sample?'▷  '+sample.title:'';
  $('view-sample').disabled=submitting;
  const preset=config.videoDefaults?.[styles[0]] || (styles[0]==='web-media' ?
    {model:config.defaultModel,effort:config.defaultEffort}:null),info=$('video-defaults');
  info.hidden=!preset;
  info.style.whiteSpace='normal';
  info.textContent=preset?(modelNamesById[preset.model]||preset.model)+' · '+(effortTitles[preset.effort]||preset.effort)
    +(preset.assetEffort?'，仅生成画风素材时用 '+(effortTitles[preset.assetEffort]||preset.assetEffort):''):'';
  const note=$('material-note'),noteError=$('material-note-error');
  trackPicker.disabled=note.disabled=submitting||rough;
  openingToggle.disabled=submitting||rough||flow==='script';
  openingBox.hidden=rough||flow==='script'||!openingToggle.checked;
  const openingInvalid=!openingBox.hidden && Boolean($('opening-error').textContent);
  $('opening-warning').hidden=!openingInvalid;
  openingPicker.disabled=$('opening-pick').disabled=submitting||openingBox.hidden;
  openingBox.querySelectorAll('.material-remove').forEach(b=>b.disabled=submitting);
  const limit=config.materialNoteMax;
  const noteLength=flow==='doctor'?Array.from(note.value).length:0;
  const noteInvalid=noteLength>0 && (!limit || noteLength>limit);
  noteError.hidden=!noteInvalid;
  noteError.textContent=!noteInvalid?'':limit?'素材备注不能超过 '+limit+' 字':'本机服务尚未更新，请先保留备注并重新打开工作台。';
  note.setAttribute('aria-invalid',String(noteInvalid));
  let ready=source && mode && (rough || (selectedEditMode() && !noteInvalid && !openingInvalid));
  if(flow==='script'){
    const script=$('script').value,count=Array.from(script).length,seconds=selectedDuration();
    const tooLong=count>config.script.maxText;
    $('script-count').textContent=tooLong?'已超出 '+(count-config.script.maxText)+' 字':count+' 字';
    $('script-count').classList.toggle('invalid',tooLong);
    $('script').setAttribute('aria-invalid',String(tooLong));
    const frame=selectedFrame();
    $('script-output').textContent=frame
      ?frame.label+' · '+frame.width+' × '+frame.height+' · 无字无声素材 · MP4'
      :'未能读取视频画幅，请重新打开工作台';
    ready=script.trim() && !tooLong && seconds && frame;
  }
  $('start').disabled=!ready || (!rough && !styles.length) || submitting;
  $('tab-script').disabled=$('tab-doctor').disabled=submitting;
  $('duration').disabled=$('aspect').disabled=$('script').disabled=submitting;
  $('drop').disabled=submitting;
  $('modes').disabled=submitting;
  $('edit-modes').disabled=document.querySelector('.styles').disabled=submitting||rough;
  $('drop').classList.toggle('has-file',Boolean(source));
  $('drop-title').textContent=source?source.name:'拖入视频，或点此选择';
  $('drop-info').textContent=source?'点此更换视频':'从本机导入医生的口播素材';
}
function resetForm(){

  source=null;stagedRequests.clear();mode='';$('file').value='';$('script').value='';$('material-note').value='';
  openingToggle.checked=false;clearOpening();
  selectedStyles.doctor=[config.defaultStyle];
  selectedStyles.script=[config.script.defaultStyle];
  document.querySelectorAll('input[name=mode]').forEach(x=>x.checked=false);
  drawEditModes();refreshMusic(true);drawDurations();drawAspectOptions();selectFlow(flow);
}
function setSource(value){
  if(!value || page!=='home' || flow!=='doctor' || submitting)return;
  const name=typeof value==='string'?value.split('/').pop():value.name;
  if(!name || (!/\.(mp4|mov|m4v|mkv|webm|mts|m2ts|avi|mpg|mpeg)$/i.test(name) && !(value.type||'').startsWith('video/'))){
    $('home-error').textContent='请选择视频文件。';return;
  }
  $('home-error').textContent='';
  if(source && source.value!==value){$('material-note').value='';clearOpening();openingToggle.checked=false;}
  source={name,value};stagedRequests.delete('doctor');updateForm();
}
window.receiveVideoPath=setSource;
$('drop').addEventListener('click',()=>{
  const picker=window.webkit?.messageHandlers?.chooseVideo;
  if(picker)picker.postMessage({});else $('file').click();
});
$('file').addEventListener('change',e=>setSource(e.target.files[0]));
document.addEventListener('dragover',e=>{if(e.dataTransfer?.types.includes('Files'))e.preventDefault();});
document.addEventListener('drop',e=>{if(e.dataTransfer?.types.includes('Files'))e.preventDefault();});
$('drop').addEventListener('dragover',e=>{e.preventDefault();$('drop').classList.add('over');});
$('drop').addEventListener('dragleave',e=>{if(!$('drop').contains(e.relatedTarget))$('drop').classList.remove('over');});
$('drop').addEventListener('drop',e=>{e.preventDefault();$('drop').classList.remove('over');setSource(e.dataTransfer.files[0]);});
$('modes').addEventListener('change',e=>{
  const wasRough=mode==='rough';
  mode=e.target.value;
  if(mode==='rough'){
    selectedStyles.doctor=[];
    $('edit-options').querySelectorAll('input').forEach(input=>input.checked=false);
    openingToggle.checked=false;clearOpening();
    $('material-note').value='';
  }else if(wasRough){
    selectedStyles.doctor=[config.defaultStyle];
    drawEditModes();
  }else{
    updateForm();return;
  }
  refreshMusic(true);selectFlow('doctor');
});
$('edit-modes').addEventListener('change',updateForm);
function upload(file){
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();
    xhr.open('POST','/api/upload?name='+encodeURIComponent(file.name));xhr.setRequestHeader('X-Studio-Token',config.token);
    xhr.upload.onprogress=e=>{if(e.lengthComputable)setProgress('正在导入 '+file.name,100*e.loaded/e.total);};
    xhr.onload=()=>{
      let data={};try{data=JSON.parse(xhr.responseText);}catch{}
      if(xhr.status>=200 && xhr.status<300 && data.source)resolve(data.source);
      else reject(new Error(data.error||'视频导入失败'));
    };
    xhr.onerror=()=>reject(new Error('导入中断，请重新导入视频。'));xhr.send(file);
  });
}
$('start').addEventListener('click',async()=>{
  if($('start').disabled || submitting)return;
  const win=config.windows;
  if(win && (!win.login||!win.video||(flow==='doctor'&&!win.voice)||(!win.blender&&selectedStyles[flow].includes('medical-atlas')))){
    $('win-setup').open=true;$('win-setup').scrollIntoView({block:'center'});
    $('win-setup').querySelector('.win-error').textContent=(!win.login||!win.video||flow==='doctor'&&!win.voice)?
      '请先完成本次制作所需的配置。':'请先准备 Blender，或选择无需三维渲染的画风。';
    return;
  }
  submitting=true;updateForm();job=null;reviewSession=false;$('home-error').textContent='';$('wait-issues').replaceChildren();
  const fromScript=flow==='script';
  $('cancel-script').hidden=true;
  $('wait-opening').hidden=true;
  $('wait-error').textContent='';$('wait-title').textContent=fromScript?'正在制作视频':'正在处理视频';
  setProgress(fromScript?'正在提交主题或脚本':'正在读取素材',null);show('wait');
  try{
    const styles=[...selectedStyles[flow]];
    let payload;
    if(fromScript){
      payload={mode:'script',script:$('script').value,seconds:selectedDuration(),aspectRatio:selectedFrame().id,styles};
    }else{
      const path=typeof source.value==='string'?source.value:(source.uploadId || await upload(source.value));
      source.uploadId=path;
      if(mode==='rough'){
        payload={source:path,mode,styles:[]};
      }else{
        payload={source:path,mode,editMode:selectedEditMode(),styles,priorityOpening:openingToggle.checked};
        if(payload.priorityOpening && openingItems.length)payload.openingMaterials=await uploadOpening();
        const note=$('material-note').value.trim();
        if(note)payload.materialNote=note;
        if(actualTrack())payload.backgroundMusic=actualTrack();
        else if(payload.editMode==='mixed' && trackPicker.value===SILENT_MUSIC)payload.noExtraMusic=true;
      }
    }
    const signature=JSON.stringify(payload);
    if(stagedRequests.get(flow)?.signature!==signature)stagedRequests.set(flow,{signature,requestId:crypto.randomUUID()});
    payload.requestId=stagedRequests.get(flow).requestId;
    const data=await api('/api/jobs',{method:'POST',body:payload});
    acceptJob(data);
    stagedRequests.delete(flow);
  }catch(e){show('home');$('home-error').textContent=e.message;}
  finally{submitting=false;updateForm();}
});
function setProgress(msg,percent){
  $('wait-process').hidden=true;
  $('work-status').hidden=true;
  $('elapsed').hidden=true;
  $('stage').textContent=msg||'正在处理';
  $('progress').hidden=job?.mode==='script' && (job.status==='failed' || job.parts?.video?.status==='question');
  const n=typeof percent==='number'?Math.round(Math.max(0,Math.min(100,percent))):null;
  if(n===null)$('progress').removeAttribute('value');else $('progress').value=n;
  $('percent').textContent=n===null?'':n+'%';
}
function clockText(seconds){
  const n=Math.floor(Math.max(0,seconds));
  return [Math.floor(n/60),n%60].map(v=>String(v).padStart(2,'0')).join(':');
}
const measured=value=>Number.isFinite(value) && value>=0;
const validCount=value=>Number.isSafeInteger(value) && value>=0;
function stepTime(seconds){
  if(seconds>=60)return durationText(seconds);
  if(seconds>0 && seconds<.01)return '不足 0.01 秒';
  return Number(seconds.toFixed(2))+' 秒';
}
function drawVideoProcess(box,revision=false){
  const video=job.parts?.video, step=video?.processStep;
  box.replaceChildren();
  box.hidden=true;
  if(job.mode==='script' || !job.editMode || job.status!=='processing' || video?.status!=='running' ||
     typeof step?.label!=='string' || !step.label.trim())return;
  const {done,total,reused,seconds,etaSeconds,waiting}=step;
  const unit=typeof step.unit==='string' && step.unit.trim()?' '+step.unit.trim():'';
  const heading=el('div','process-title'),metrics=el('div','process-metrics');
  const label=el('strong','',step.label.trim());
  heading.append(label);box.append(heading);
  // 视频当前步骤单独计量，不能把帧数或排队时间算作任务完成比例。
  if(!waiting){
    if(validCount(done) && validCount(total) && total>0 && done<=total){
      heading.append(el('span','',done+' / '+total+unit));
      const bar=el('progress');
      bar.setAttribute('aria-label',label.textContent+'进度');
      bar.max=total;bar.value=done;box.append(bar);
    }else if(validCount(done) && total==null && unit){
      heading.append(el('span','','已完成 '+done+unit));
    }
    if(validCount(reused) && reused>0)metrics.append(el('span','','已复用 '+reused+unit));
  }
  if(measured(seconds) && (!waiting || seconds>0))metrics.append(el('span','',(waiting?'已等待 ':'本步已用 ')+stepTime(seconds)));
  if(!waiting && measured(etaSeconds) && etaSeconds>0 && !(validCount(total) && done>=total)){
    metrics.append(el('span','eta','本步预计还需 '+stepTime(Math.ceil(etaSeconds))));
  }
  if(revision && measured(job.productionTime?.seconds)){
    metrics.append(el('span','process-total','累计用时 '+clockText(job.productionTime.seconds)));
  }
  if(metrics.childElementCount)box.append(metrics);
  box.classList.toggle('queued',Boolean(waiting));
  box.hidden=false;
}
function drawVideoPerformance(){
  const box=$('doctor-performance'),video=job.parts?.video;
  const data=job.mode!=='script' && job.editMode && job.status!=='failed' && video?.status==='ready' &&
    video.sourceCheck?.ok && video.sourceCheck.performance;
  const work=video?.sourceCheck?.workStages;
  const sig=JSON.stringify([job.id,data,work,job.prepareSeconds]);
  if(box.dataset.signature===sig)return;
  box.dataset.signature=sig;box.hidden=true;box.replaceChildren();
  if(!data)return;
  const steps=Array.isArray(data.steps)?data.steps.filter(s=>
    typeof s?.label==='string' && s.label.trim() && measured(s.seconds)):[];
  const line=el(steps.length?'summary':'div','performance-line');
  if(data.reusedOutput===true && data.passes===0){
    line.append(el('strong','','沿用已核验成片'));
    if(measured(data.renderSeconds))line.append(el('span','','复核用时 '+stepTime(data.renderSeconds)));
  }else if(measured(data.renderSeconds))line.append(el('strong','','合成用时 '+stepTime(data.renderSeconds)));
  if(validCount(data.passes) && data.passes>0)line.append(el('span','','编码 '+data.passes+' 遍'));
  for(const [title,stats] of [['素材',data.media],['图层',data.layers]]){
    if(validCount(stats?.total) && stats.total>0 && validCount(stats.reused) && stats.reused<=stats.total){
      line.append(el('span','',title+'复用 '+stats.reused+' / '+stats.total+' 帧'));
    }
  }
  if(steps.length){
    const details=el('details'),times=el('dl');
    line.append(el('span','performance-toggle','分步用时'));
    for(const step of steps)times.append(el('dt','',step.label),el('dd','',stepTime(step.seconds)));
    details.append(line,times);
    const other=el('dl'),atlas=work?.atlas;
    const separate=(title,value)=>{
      if(measured(value) && value>0)other.append(el('dt','',title),el('dd','',stepTime(value)));
    };
    separate('本期原片准备（含转写和取景）',job.prepareSeconds);
    if(validCount(atlas?.batches) && atlas.batches>0 && validCount(atlas.rendered) && validCount(atlas.reused)){
      separate('本轮三维排队',atlas.waiting);
      separate('本轮三维共 '+atlas.batches+' 批，实渲 '+atlas.rendered+' 帧，复用 '+atlas.reused+' 帧',atlas.seconds);
    }
    separate('本轮单独预看图层',work?.layerSeconds);
    if(other.childElementCount){
      const title=el('dt','separate-time','其他阶段，未计入上方用时');
      other.prepend(title);
      details.append(other);
    }
    box.append(details);
  }else if(line.childElementCount)box.append(line);
  box.hidden=!box.childElementCount;
}
function tickElapsed(){
  if(page!=='wait' || !job || job.status!=='processing' || submitting || savingRequest)return;
  const timer=job.productionTime;
  if(!Number.isFinite(timer?.seconds))return;
  const extra=timer.active?.length?Math.max(0,(performance.now()-elapsedAnchor)/1000):0;
  $('elapsed').textContent='已用 '+clockText(timer.seconds+extra);
  $('elapsed').hidden=false;
}
function drawProgress(){
  const doctor=job.mode!=='script', active=job.status==='processing';
  let label=job.stage||jobLabels[job.status], value=job.progress;
  if(!active)value=null;
  if(doctor && active && !job.prepared){
    const a=job.transcription;
    if(job.prepareStage==='waiting-asr'){
      label=job.stage||'等待本机转写资源';value=null;
    }else if(a?.duration>0 && a.position>0){
      label='已转写至 '+clockText(a.position)+' / '+clockText(Math.ceil(a.duration));
    }else if(!job.prepareStage){
      label='正在准备原片并转写口播';
    }
    if(!value)value=null;
  }
  if(doctor && active && job.prepared){
    const items=Object.values(job.parts);
    const done=items.filter(p=>p.status==='ready').length;
    label='转写完成 · 总进度 '+(done+1)+'/'+(items.length+1)+' 项';
    value=100*(1+done)/(1+items.length);
  }
  if(!doctor && active)label=[modelStageLabel(job.parts?.video),label].filter(Boolean).join(' · ');
  setProgress(label,value);
  tickElapsed();
  if(!doctor || !job.prepared || !active)return;
  drawVideoProcess($('wait-process'));
  const box=$('work-status');
  box.replaceChildren();
  for(const [key,item] of Object.entries(job.parts)){
    const queued=key==='video' && !$('wait-process').hidden && item.processStep?.waiting;
    const step=el('div','work-step '+(queued?'pending':item.status));
    const msg=queued?'排队中':item.status==='running'?item.message:partLabels[item.status];
    step.append(el('strong','',partTitle(key)),el('span','',msg||'制作中'));
    const stage=modelStageLabel(item,key);
    if(stage)step.append(el('span','',stage));
    box.append(step);
  }
  box.hidden=false;
}
// Swap only the contents of the waiting player. Keep polling until the user leaves.
const catGame=$('cat-game');
function syncCatGame(){
  const states=Object.values(job.parts||{}).map(p=>p.status);
  const issue=states.includes('question')?'需要你确认':
    job.status==='failed'||states.includes('failed')?'任务需要处理':'';
  const ready=job.status==='review'?'可以预览了':['saved','finished'].includes(job.status)?'保存完成':'';
  if(!catGame.hidden && catGame.dataset.job!==job.id)leaveGame(false);
  $('play-cat').hidden=!catGame.hidden||job.status!=='processing'||!!issue||!!job.parts?.video?.cancelRequested;
  if(catGame.hidden)return;
  const message=issue||ready||(states.includes('reconnecting')?'等待自动重连':'制作仍在继续');
  if($('cat-game-status').textContent!==message)$('cat-game-status').textContent=message;
  $('see-now').hidden=!issue&&!ready;
}
$('play-cat').onclick=()=>{
  if(page!=='wait'||$('play-cat').hidden||!catGame.hidden)return;
  const video=$('loop'),frame=el('iframe');
  video.pause();video.hidden=true;
  $('wait-mute').hidden=true;
  catGame.parentElement.hidden=false;
  catGame.dataset.job=job.id;
  catGame.hidden=false;
  $('play-cat').setAttribute('aria-expanded','true');
  $('end-game').parentElement.hidden=false;
  frame.id='cat-snake-frame';frame.title='贪吃猫 · 陪初一找鸡胸肉';
  frame.src='/cat-snake.html?embedded=1&v=24';
  catGame.replaceChildren(frame);
  syncCatGame();
};
function leaveGame(resume=true){
  if(catGame.hidden)return;
  catGame.hidden=true;
  catGame.replaceChildren();
  $('end-game').parentElement.hidden=true;
  $('play-cat').setAttribute('aria-expanded','false');
  const video=$('loop');
  video.hidden=false;
  catGame.parentElement.hidden=!config.waits?.length;
  if(!resume||page!=='wait')return;
  acceptJob(job);
  if(page==='wait' && waitActive){
    $('wait-mute').hidden=false;
    video.play().catch(()=>{});
  }
  if(!$('play-cat').hidden)$('play-cat').focus({preventScroll:true});
}
$('end-game').onclick=$('see-now').onclick=()=>leaveGame();
window.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&!catGame.hidden&&!document.querySelector('dialog[open]'))leaveGame();
});
window.addEventListener('message',event=>{
  if(catGame.hidden||event.origin!==location.origin||event.data?.type!=='dalala-cat-snake:end')return;
  const frame=$('cat-snake-frame');
  if(frame&&event.source===frame.contentWindow)leaveGame();
});
function stopWait(){
  waitActive=false;const v=$('loop');v.pause();v.removeAttribute('src');v.load();$('wait-mute').hidden=true;
}
function startWaitVideo(){
  $('loop').closest('.theatre').hidden=!config?.waits?.length;
  if(!config?.waits?.length)return;
  $('loop').muted=true;
  updateWaitMute();
  $('wait-mute').hidden=false;
  waitActive=true;waitErrorCount=0;playWait();
}
function updateWaitMute(){
  $('wait-mute').textContent=$('loop').muted?'解除静音':'静音';
}
function playWait(){
  if(!waitActive||!catGame.hidden)return;
  const v=$('loop'),item=config.waits[waitIndex%config.waits.length];
  v.src=mediaURL(item.url||('/media/wait/'+encodeURIComponent(item.id)));v.volume=.74;
  const currentURL=v.src;
  v.play().catch(async err=>{
    if(!waitActive || v.src!==currentURL || err.name==='AbortError')return;
    if(err.name==='NotAllowedError'){
      v.muted=true;try{await v.play();}catch{}
    }
  });
}
$('loop').addEventListener('ended',()=>{if(waitActive&&catGame.hidden){waitIndex=(waitIndex+1)%config.waits.length;playWait();}});
$('loop').addEventListener('playing',()=>{waitErrorCount=0;if(!catGame.hidden)$('loop').pause();});
$('loop').addEventListener('error',()=>{
  if(!waitActive||!catGame.hidden)return;
  waitErrorCount++;
  if(waitErrorCount>=config.waits.length){$('wait-error').textContent='等待动画暂时加载失败，制作任务仍在执行。';return;}
  waitIndex=(waitIndex+1)%config.waits.length;playWait();
});
$('loop').addEventListener('volumechange',updateWaitMute);
$('wait-mute').addEventListener('click',()=>{
  const v=$('loop');
  v.muted=!v.muted;
  updateWaitMute();
});
function endpoint(id,action=''){return '/api/jobs/'+encodeURIComponent(id)+(action?'/'+action:'');}
function canCancel(){
  return job?.mode==='script' && job.parts?.video?.status!=='reconnecting' && !job.parts?.video?.cancelRequested &&
    (job.status==='processing' || job.parts?.video?.status==='question');
}
function drawCancel(){
  const button=$('cancel-script');
  button.hidden=!canCancel();
  if(button.hidden){
    if($('cancel-dialog').open)$('cancel-dialog').close();
    return;
  }
  const box=$(page+'-actions');
  if(button.parentElement!==box)box.append(button);
}
$('cancel-script').onclick=()=>{
  if(!canCancel() || cancelling)return;
  $('cancel-dialog').dataset.job=job.id;$('cancel-dialog').showModal();
};
$('continue-script').onclick=()=>$('cancel-dialog').close();
$('confirm-cancel').onclick=async()=>{
  const id=$('cancel-dialog').dataset.job;
  $('cancel-dialog').close();
  if(cancelling || job?.id!==id || !canCancel())return;
  cancelling=true;stateVersion++;$('cancel-script').disabled=true;
  try{
    const data=await api(endpoint(id,'cancel'),{method:'POST',body:{}});
    if(job?.id===id && ['review','wait'].includes(page)){
      reviewSession=false;acceptJob(data);
    }
  }catch(e){
    if(job?.id===id && $(page+'-error'))$(page+'-error').textContent=e.message;
  }finally{cancelling=false;$('cancel-script').disabled=false;}
};
async function refreshCurrent(){
  const id=job?.id,version=stateVersion;if(savingRequest || cancelling || !id || !['wait','review','success'].includes(page) || polling)return;
  polling=true;
  const controller=new AbortController(),limit=setTimeout(()=>controller.abort(),8000);
  try{
    const seen=job.stateVersion;
    const data=await api(endpoint(id)+(seen?'?seen='+encodeURIComponent(seen):''),{signal:controller.signal});
    if(version===stateVersion && !savingRequest && job?.id===id && ['wait','review','success'].includes(page)){
      if(lastPollError && $(page+'-error'))$(page+'-error').textContent='';
      lastPollError=false;if(data)acceptJob(data);
    }
  }catch(e){
    if(version===stateVersion && job?.id===id && $(page+'-error')){
      $(page+'-error').textContent=e.name==='AbortError'?'读取进度超时，正在重新连接…':'暂时无法读取任务状态。'+e.message;
      lastPollError=true;
    }
  }finally{clearTimeout(limit);polling=false;}
}
function acceptJob(data){
  if(!data || !data.id)throw new Error('服务未返回任务编号，请到项目库查看状态。');
  const changed=job?.id!==data.id;stateVersion++;job=data;elapsedAnchor=performance.now();
  local(persistKey,job.id);
  syncCatGame();
  const status=job.status,script=job.mode==='script',solo=script||job.mode==='rough';
  const names=Array.isArray(job.openingNames)?job.openingNames:[];
  const openingLabel=!job.priorityOpening?'未勾选':names.length?'已上传 '+names.length+' 个 · '+names.join('、'):'自动选材';
  for(const field of [$('wait-opening'),$('review-opening')]){
    field.hidden=solo || typeof job.priorityOpening!=='boolean';
    field.textContent=field.hidden?'':'重点素材前置 · '+openingLabel;
    field.classList.toggle('selected',job.priorityOpening===true);
  }
  if(changed){
    $('review-note').open=false;
    $('parts').replaceChildren();$('wait-issues').replaceChildren();$('wait-issues').dataset.signature='';
    $('review-error').textContent='';$('wait-error').textContent='';
  }
  const waitingAnswer=Object.values(job.parts||{}).some(p=>p.status==='question');
  const reconnecting=Object.entries(job.parts||{}).filter(([,p])=>p.status==='reconnecting');
  const paused=reconnecting.length && !job.productionTime?.active?.length && !waitingAnswer;
  $('wait').classList.toggle('has-reconnect',Boolean(reconnecting.length));
  if(status==='saving' || (!reviewSession && (status==='processing' || (status==='review' && waitingAnswer))) ||
      (solo && waitingAnswer && !job.parts.video.url)){
    show('wait');$('wait-title').textContent=status==='saving'?(solo?'正在保存视频':'正在保存发布包'):
      (solo?(waitingAnswer?'需要你确认':script?'正在制作视频':'正在粗剪'):'正在处理视频');
    if(paused)$('wait-title').textContent='等待自动重连';
    drawReconnect('wait',reconnecting);drawProgress();drawWaitIssues();drawCancel();return;
  }
  if(!catGame.hidden && ['review','saved','finished'].includes(status)){
    $('wait-title').textContent=status==='review'?'制作完成':'保存完成';
    setProgress($('cat-game-status').textContent,100);
    $('wait-reconnect').replaceChildren();
    $('work-status').hidden=true;
    $('wait-process').hidden=true;
    drawWaitIssues();drawCancel();return;
  }
  if(status==='saved' || status==='finished'){
    if(!reviewSession && !job.historical){
      show('success');$('saved-title').textContent=job.title||(solo?'视频已保存':'发布包已生成');
      const check=job.parts?.video?.sourceCheck;
      const n=check?.inserts?.selection?.network?.filter(x=>x.rights==='review').length;
      const m=pendingSounds(check?.sound?.events);
      const pending=[],files=[];
      if(n){pending.push(n+' 项网络素材');files.push('《网络素材来源与许可》');}
      if(check?.sound?.music)pending.push('背景音乐');
      if(m||check?.sound?.music){if(m)pending.push(m+' 种音效');files.push('《音效来源与许可》');}
      $('saved-licence').hidden=!pending.length;
      $('saved-licence').textContent=pending.length?
        pending.join('、')+'许可待核，仅供本地审片。'+(files.length>1?'\n':'')+'发布前请核对包内'+files.join('和')+'。':'';
      return;
    }
  }
  if(status==='failed' && (script || !Object.values(job.parts||{}).some(x=>x.url || x.text)) && !reviewSession){
    show('wait');drawReconnect('wait',[]);$('wait-title').textContent='任务需要处理';setProgress(job.stage||'处理遇到问题',null);drawWaitIssues();drawCancel();return;
  }
  reviewSession=true;show('review');drawReconnect('review',reconnecting);drawReview();drawCancel();
}
function drawReconnect(view,queued){
  const id=job.id, box=$(view+'-reconnect');
  const sig=JSON.stringify([id,queued.map(([key,p])=>[key,p.reconnectId,p.message])]);
  if(box.dataset.signature===sig)return;
  box.dataset.signature=sig;box.replaceChildren();
  for(const [key,p] of queued){
    const row=el('div','reconnect-row'),info=el('div');
    info.append(el('strong','',partTitle(key)+' · '+p.message),el('p','','进度已保留，恢复后会从中断处继续，无需手动重试。'));
    const stop=button('停止自动重连','secondary',async()=>{
      if(stop.disabled||job?.id!==id)return;
      stop.disabled=true;stateVersion++;
      try{
        const data=await api(endpoint(id,'stop-reconnect'),{method:'POST',body:{part:key,reconnectId:p.reconnectId}});
        if(job?.id===id&&page===view)acceptJob(data);
      }catch(e){
        if(job?.id===id&&page===view)$(view+'-error').textContent=e.message;
      }finally{stop.disabled=false;}
    });
    stop.setAttribute('aria-label','停止自动重连 · '+partTitle(key));
    row.append(info,stop);box.append(row);
  }
}
function drawWaitIssues(){
  const box=$('wait-issues'),items=Object.entries(job.parts||{});
  const issues=items.filter(([,p])=>p.status==='question'||p.status==='failed');
  const active=items.filter(([,p])=>job.status==='processing' && job.prepared &&
    !job.historical && p.status==='running' && !p.cancelRequested);
  const sig=JSON.stringify([job.id,job.status,job.error,issues.map(([k,p])=>[k,p.status,p.question,p.message]),active.map(([k])=>k)]);
  if(box.dataset.signature===sig)return;
  box.dataset.signature=sig;
  const next=[];
  if(!issues.length && job.status==='failed')next.push(issueBlock(null,job.error||job.stage||'任务中断。'));
  for(const [key,part] of issues)next.push(issueBlock(key,part.question||part.message||'需要处理',part.status==='question'));
  for(const [key] of active){
    const current=box.querySelector('.wait-steer[data-part="'+key+'"]');
    if(current){next.push(current);continue;}
    const guide=el('details','issue wait-steer');
    guide.dataset.part=key;
    guide.append(el('summary','',job.mode==='rough'?'补充粗剪要求':'引导'+partTitle(key)+' · 补充素材或说明'));
    addWaitReply(guide,key,el('div','inline-error'),true);
    next.push(guide);
  }
  for(const child of [...box.children])if(!next.includes(child))child.remove();
  next.forEach((child,i)=>{if(box.children[i]!==child)box.insertBefore(child,box.children[i]||null);});
}
function addWaitReply(box,key,error,steer=false){
  const input=el('textarea');
  input.placeholder=steer?'输入运行中的补充指令…':'输入你的确认或说明';
  input.setAttribute('aria-label',steer?partTitle(key)+'引导指令':input.placeholder);
  const send=el('button','primary inline-send',steer?'引导':'提交回答');send.type='button';
  const materials=revisionMaterials(key,input,send,error);
  input.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();send.click();}});
  box.append(input,materials,send,error);
}
function issueBlock(key,message,question=false){
  const box=el('div','issue');box.append(el('h2','',question?'需要你确认'+(key?' · '+partTitle(key):''):(key?partTitle(key)+'需要重试':'处理遇到问题')),el('p','',message));
  const error=el('div','inline-error');error.setAttribute('role','alert');
  if(question){
    addWaitReply(box,key,error);
    return box;
  }else{
    box.append(button('重新处理','secondary',async e=>{
      e.currentTarget.disabled=true;try{const data=await api(endpoint(job.id,'retry'),{method:'POST',body:key?{part:key}:{}});acceptJob(data);}
      catch(err){error.textContent=err.message;}finally{const b=box.querySelector('button');if(b)b.disabled=false;}
    }));
  }
  box.append(error);return box;
}
function options(select,vals,initial){
  for(const val of vals){const pair=Array.isArray(val)?val:[val,val],opt=el('option','',pair[1]);opt.value=pair[0];select.append(opt);}
  if(initial && [...select.options].some(o=>o.value===initial))select.value=initial;
}
const materialExtensions='.png,.jpg,.jpeg,.webp,.gif,.heic,.mp4,.mov,.m4v,.webm,.mp3,.m4a,.wav,.aac,.flac,.ogg,.pdf,.txt,.md,.srt';
function uploadMaterial(id,key,file,progress){
  const params=new URLSearchParams({part:key,name:file.name});
  return postMaterial(endpoint(id,'material')+'?'+params,file,progress);
}
function postMaterial(url,file,progress){
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();
    xhr.open('POST',url);
    xhr.setRequestHeader('X-Studio-Token',config.token);
    xhr.upload.onprogress=e=>{if(e.lengthComputable)progress(Math.floor(100*e.loaded/e.total));};
    xhr.onload=()=>{
      let result;try{result=JSON.parse(xhr.responseText);}catch{}
      if(xhr.status>=200 && xhr.status<300 && /^[0-9a-f]{32}$/.test(result?.id))resolve(result.id);
      else reject(new Error(result?.error||'素材上传失败，请重试。'));
    };
    xhr.onabort=xhr.onerror=()=>reject(new Error('素材上传中断，请重试。'));
    xhr.send(file);
  });
}
// Waiting, replying and reviewing share a draft, even when the project changes stage mid-upload.
function revisionMaterials(key,input,send,notice,settings=()=>({})){
  const id=job.id,draftKey=id+'/'+key;
  if(!drafts.has(draftKey))drafts.set(draftKey,{text:'',files:[],busy:false,info:'',error:''});
  const draft=drafts.get(draftKey),box=el('div','material-box'),picker=el('input');
  box.dataset.draft=draftKey;
  picker.type='file';picker.multiple=true;picker.accept=materialExtensions;picker.hidden=true;
  picker.setAttribute('aria-label',partTitle(key)+'补充素材');
  const pick=button('','material-pick',()=>picker.click());
  pick.append(el('strong','','＋ 上传素材'),el('span','','可多选或拖入图片、视频、音频、文档'));
  const list=el('div','material-list'),info=el('div','material-info');
  info.setAttribute('role','status');notice.setAttribute('role','alert');
  const textOnly=job.mode==='rough';
  if(textOnly)box.append(info);
  else box.append(picker,pick,list,info);
  function update(message='',error=''){
    draft.info=message;draft.error=error;
    for(const node of document.querySelectorAll('.material-box')){
      if(node.dataset.draft===draftKey)node.sync();
    }
  }
  box.sync=()=>{
    const busy=draft.busy;
    send.disabled=busy||job?.parts?.[key]?.status==='reconnecting';
    picker.disabled=pick.disabled=input.readOnly=busy;
    if(input.value!==draft.text)input.value=draft.text;
    info.textContent=draft.info;notice.textContent=draft.error;
    list.replaceChildren(...draft.files.map(item=>{
      const {file}=item,row=el('div','material-item');
      const name=el('bdi','',file.name);name.title=file.name;
      const size=file.size<1048576?Math.ceil(file.size/1024)+' KB':(file.size/1048576).toFixed(1)+' MB';
      const remove=button('移除','material-remove',()=>{
        if(!draft.busy){draft.files=draft.files.filter(f=>f!==item);update();}
      });
      remove.setAttribute('aria-label','移除 '+file.name);remove.disabled=busy;
      row.append(name,el('span','',item.id?'已上传':size),remove);return row;
    }));
  };
  input.addEventListener('input',()=>{
    draft.text=input.value;
    if(!draft.busy && (draft.info || draft.error))update();
  });
  function add(files){
    if(textOnly || draft.busy || !files.length)return;
    const errors=[];
    for(const file of files){
      if(draft.files.length>=12){errors.push('每次最多添加 12 个素材。');break;}
      if(!materialExtensions.split(',').includes(file.name.slice(file.name.lastIndexOf('.')).toLowerCase())){
        errors.push(file.name+' 的格式不支持。');continue;
      }
      if(!file.size || file.size>4*1024**3){errors.push(file.name+' 为空或超过 4 GB。');continue;}
      draft.files.push({file});
    }
    update('',errors.join('\n'));list.scrollTop=list.scrollHeight;
  }
  picker.onchange=()=>{add(picker.files);picker.value='';};
  box.ondragover=e=>{e.preventDefault();if(!draft.busy)box.classList.add('over');};
  box.ondragleave=e=>{if(!box.contains(e.relatedTarget))box.classList.remove('over');};
  box.ondrop=e=>{e.preventDefault();box.classList.remove('over');add(e.dataTransfer.files);};
  send.onclick=async()=>{
    if(job?.id!==id || send.disabled || draft.busy)return;
    const body={part:key,message:input.value.trim(),...settings()};
    if(!body.message && !draft.files.length){input.focus();return;}
    const status=job.parts[key].status,count=draft.files.length;
    draft.busy=true;update('正在提交…');
    try{
      if(count){
        for(const [i,item] of draft.files.entries()){
          if(item.id)continue;
          const progress=value=>{
            draft.info='正在上传 '+(i+1)+' / '+count+' · '+value+'%';
            info.textContent=draft.info;
          };
          progress(0);
          item.id=await uploadMaterial(id,key,item.file,progress);
          update('正在提交…');
        }
        if(job?.id===id && job.parts[key].status!==status)throw new Error('制作状态已变化，请核对后重新提交。');
        body.materials=draft.files.map(f=>f.id);
        body.expectedStatus=status;
      }
      const data=await api(endpoint(id,'revise'),{method:'POST',body});
      if(!data?.id || data.id!==id)throw new Error('未收到本项目回执，请先查看修改记录。');
      draft.files=[];draft.text='';
      update(count?'已提交 '+count+' 个素材':'已提交');
      if(job?.id===id && ['review','wait'].includes(page))acceptJob(data);
    }catch(e){update('',e.message);}
    finally{draft.busy=false;update(draft.info,draft.error);}
  };
  box.sync();
  return box;
}
function createPart(key,p){
  const host=el('article','part');host.dataset.part=key;
  const head=el('div','part-head'),status=el('span','part-status');head.append(el('h2','',partTitle(key)),status);
  if(key==='video' && job.mode!=='script'){
    head.firstChild.append(el('span','edit-label',editLabel(job)));
  }
  if(key==='text'){
    const prefs=job.standards;
    const details=[(prefs?.titleLimit??20)+' 字以内'];
    if(prefs?.bodyEnabled)details.push('含正文');
    details.push((prefs?.tagCount??5)+' 个标签');
    head.firstChild.append(el('span','edit-label',details.join(' · ')));
  }
  const artifact=el('div','artifact'),editor=el('div','editor'),notice=el('div','inline-error');
  let copyButton;
  if(key==='text'){
    copyButton=button('复制全文','review-action',async()=>{
      const pre=artifact.querySelector('pre');
      if(!pre?.textContent)return;
      try{
        if(!navigator.clipboard)throw Error();
        await navigator.clipboard.writeText(pre.textContent);
        copyButton.textContent='已复制';
      }catch{
        const range=document.createRange();range.selectNodeContents(pre);
        const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);
        copyButton.textContent=document.execCommand('copy')?'已复制':'请按 ⌘C';
      }
      setTimeout(()=>{copyButton.textContent='复制全文';},2200);
    });
    copyButton.setAttribute('aria-live','polite');head.append(copyButton);
  }
  const input=el('textarea');input.setAttribute('aria-label',partTitle(key)+'修改指令');input.placeholder='输入'+partTitle(key)+'的修改意见…';
  const draftKey=job.id+'/'+key;
  const choices=el('div','suggestions');let choice=-1;
  const prompts=job.mode==='rough'?['保留更多自然停顿','复核切点前后是否吞字']:
    key==='text' && job.standards?['从患者的日常疑问切入','用认知反差引出讨论',...(job.standards.tagCount?['换成更贴近搜索的标签']:[])]:
    job.mode==='script'?['转场时跟随主体进入剖面','放慢关键变化，留出观察时间']:
    key==='video' && job.editMode?['按原声复核素材入点','换成能看出具体状态的实拍']:suggestions[key];
  function fill(index){if(input.readOnly)return;input.value=prompts[index];input.dispatchEvent(new Event('input'));input.focus();choice=-1;syncChoice();}
  function syncChoice(){[...choices.children].forEach((n,i)=>n.classList.toggle('active',i===choice));}
  prompts.forEach((s,i)=>choices.append(button(s,'',()=>fill(i))));
  const tools=el('div','tools'),model=el('select'),effort=el('select');
  model.setAttribute('aria-label',partTitle(key)+'模型');effort.setAttribute('aria-label',partTitle(key)+'推理强度');
  const modelNames=(config.models||[]).map(x=>typeof x==='string'?x:(x.id||x.model)).filter(Boolean);
  const preset=key==='video'?config.videoDefaults?.[job.styles?.[0]]:
    {model:config.defaultModels?.[key],effort:config.defaultEfforts?.[key]||config.defaultEffort};
  options(model,modelNames.map(n=>[n,modelNamesById[n]||n]),p.nextModel||preset?.model||config.defaultModels?.[key]||config.defaultModel);
  const chosen=new Map([[model.value,p.nextEffort||(model.value===preset?.model?preset.effort:config.defaultEffort)]]);
  function showEfforts(){
    const isPreset=preset?.model===model.value;
    const available=(config.efforts||Object.keys(effortTitles)).filter(v=>v!=='persistent');
    const wanted=chosen.get(model.value)||(isPreset?preset.effort:config.defaultEffort);
    effort.replaceChildren();
    const staged=isPreset && preset.assetEffort;
    options(effort,available.map(v=>[v,staged && v===preset.effort?'Ultra（自动分阶段）':effortTitles[v]||v]),
      available.includes(wanted)?wanted:config.defaultEffort);
    effort.title=staged?'选择 Ultra 时，仅生成画风素材使用 Persistent。其余强度按手选执行。':'';
  }
  model.onchange=showEfforts;
  effort.onchange=()=>chosen.set(model.value,effort.value);
  showEfforts();
  const send=el('button','primary send','发送');send.type='button';
  const materials=revisionMaterials(key,input,send,notice,()=>({model:model.value,effort:effort.value}));
  input.addEventListener('keydown',e=>{
    if(e.isComposing||e.keyCode===229)return;
    if((e.key==='ArrowDown'||e.key==='ArrowUp') && (!input.value||choice>=0)){
      e.preventDefault();choice=(choice+(e.key==='ArrowDown'?1:-1)+choices.children.length)%choices.children.length;syncChoice();
    }else if(e.key==='Escape'){choice=-1;syncChoice();}
    else if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();if(choice>=0)fill(choice);else send.click();}
  });
  const retries=el('div');const history=el('details');history.append(el('summary','','修改记录'),el('div','entries'));
  tools.append(model,effort,send);editor.append(input,choices,materials,tools,notice,retries,history);
  if(key==='video' && job.mode!=='rough' && (job.mode!=='script' || job.aspectRatio===config.script.defaultAspectRatio)){
    const frame=el('div','phone-frame');
    frame.append(artifact);
    host.append(head,frame);
  }else host.append(head,artifact);
  let editButton;
  if(!job.historical){
    const panel=el('dialog','revision-panel'),bar=el('div','part-head');
    const label='修改'+partTitle(key);panel.setAttribute('aria-label',label);
    editButton=button('修改','review-action',()=>{panel.showModal();input.focus();});
    editButton.setAttribute('aria-label',label);
    bar.append(el('h2','',label),button('关闭','review-action',()=>panel.close()));
    head.append(editButton);panel.append(bar,editor);host.append(panel);
    if(key==='video' && job.mode!=='script'){
      const step=el('div','video-process');
      step.hidden=true;editor.before(step);
    }
  }
  host.refresh=data=>{
    const process=host.querySelector('.revision-panel .video-process');
    if(process)drawVideoProcess(process,true);
    const waiting=key==='video' && !$('review-process').hidden && data.processStep?.waiting;
    status.textContent=waiting?'排队中':data.status==='ready'?'':modelStageLabel(data,key)||partLabels[data.status]||data.status||'';
    if(editButton)editButton.textContent=data.status==='running'?'引导':data.status==='question'?'回复':data.status==='failed'?'查看问题':'修改';
    const queued=data.status==='reconnecting';
    if(editButton)editButton.disabled=queued;
    const assetSig=JSON.stringify([data.url,data.text,data.url?true:data.status,data.version,data.updated,
      !data.url&&(queued||data.status==='failed')?data.message:null]);
    if(artifact.dataset.signature!==assetSig){
      artifact.dataset.signature=assetSig;
      const url=mediaURL(data.url);
      if(copyButton)copyButton.disabled=!data.text;
      if(key==='text' && data.text)artifact.replaceChildren(el('pre','',data.text));
      else if(url && key==='video'){
        let v=artifact.querySelector('video');if(!v){v=el('video');v.controls=true;v.playsInline=true;v.preload='metadata';artifact.replaceChildren(v);}
        if(v.src!==url)v.src=url;
      }else if(url && key==='cover'){const img=el('img');img.src=url;img.alt='本期发布封面';artifact.replaceChildren(img);}
      else artifact.replaceChildren(el('span','placeholder',data.message||partLabels[data.status]||'暂无预览'));
    }
    const busy=data.status==='running';
    send.disabled=queued||drafts.get(draftKey).busy;
    input.placeholder=busy?'输入运行中的补充指令…':(data.status==='question'?'回答这项待确认内容…':'输入'+partTitle(key)+'的修改意见…');
    send.textContent=busy?'引导':data.status==='question'?'回复':'发送';model.disabled=busy||queued;effort.disabled=busy||queued;
    const detail=data.status==='question'?data.question||data.message:data.status==='failed'?data.message:'';
    if(retries.dataset.last!==JSON.stringify([detail,data.status])){
      retries.dataset.last=JSON.stringify([detail,data.status]);retries.replaceChildren();
      if(detail)retries.append(el('div','inline-error',detail));
      if(data.status==='failed')retries.append(button('重试此项','secondary',async()=>{
        try{acceptJob(await api(endpoint(job.id,'retry'),{method:'POST',body:{part:key,model:model.value,effort:effort.value}}));}catch(e){notice.textContent=e.message;}
      }));
    }
    const entries=data.history||[];history.hidden=entries.length===0;
    const hsig=JSON.stringify(entries);
    if(history.dataset.signature!==hsig){
      history.dataset.signature=hsig;history.querySelector('.entries').replaceChildren(...entries.map(h=>el('div','message',(h.role==='user'?'你 · ':'Codex · ')+(h.text||''))));
    }
  };
  return host;
}
function pendingSounds(events=[]){
  return new Set(events.filter(e=>e.review).map(e=>e.sound)).size;
}
function drawSoundSources(sound){
  const card=$('sound-sources'),events=sound?.events||[];
  if(card.dataset.job!==job.id){card.open=false;card.dataset.job=job.id;}
  card.hidden=!events.length&&!sound?.music;
  const head=card.querySelector('summary'),body=card.querySelector('div');
  if(card.hidden){head.textContent=body.textContent='';return;}
  const pending=pendingSounds(events);
  head.textContent=(sound?.music?'配乐《'+sound.music.name+'》 · 许可待核 · ':'')+'音效 '+events.length+' 处'+(pending?'，'+pending+' 种许可待核，仅供本地审片':'，查看时间和来源');
  head.style.color=pending?'#92420a':'inherit';
  const stamp=t=>{
    const n=Math.round(t*100);
    return clockText(Math.floor(n/100))+'.'+String(n%100).padStart(2,'0');
  };
  const detail=(sound?.music?'背景音乐《'+sound.music.name+'》 · '+sound.music.source+' · 仅供本地审片\n\n':'')+events.map(e=>
    '成片 '+stamp(e.time)+(stamp(e.at)!==stamp(e.time)?'（原片 '+stamp(e.at)+'）':'')+
    ' · '+e.name+' · 「'+e.cue+'」\n'+e.reason+'\n'+e.source+(e.review?' · 许可待核':'')).join('\n\n');
  if(body.textContent!==detail)body.textContent=detail;
}
function drawStructure(check){
  const card=$('structure-choice'),rec=check?.beats?.structure;
  if(!card)return;
  card.hidden=!rec;
  const key=JSON.stringify([job.id,rec]);
  if(card.cacheKey===key)return;
  card.cacheKey=key;
  card.open=false;
  const head=card.querySelector('summary'),body=card.querySelector('div');
  head.textContent=body.textContent='';
  if(!rec)return;
  const seconds=x=>Number(x.toFixed(1))+' 秒';
  head.textContent='剪辑取舍 · '+rec.label+'　'+seconds(rec.originalSeconds)+' → '+seconds(rec.duration);
  const lines=[rec.main,rec.why,rec.changes,'开头「'+rec.opening+'」　回应「'+rec.payoff+'」',rec.safety];
  if(rec.reordered){
    const points=rec.ranges.filter((r,i,a)=>i===0||r.source[0]<a[i-1].source[1]);
    for(const r of points)lines.push('成片 '+seconds(r.output[0])+' 对应原片 '+seconds(r.source[0]));
  }
  body.textContent=lines.filter(Boolean).join('\n');
}
function drawBeatReview(check){
  const card=$('beat-review'),m=check?.beats?.music,r=m?.proposal;
  const key=JSON.stringify([job.id,job.historical,job.parts?.video?.status,m,check?.sound?.music?.outputRange]);
  if(card.cacheKey===key)return;
  card.cacheKey=key;
  card.querySelector('audio')?.pause();
  card.replaceChildren();
  card.hidden=!m;
  if(!m)return;
  const seconds=x=>String(Number(x.toFixed(3)));
  const span=a=>a.map(seconds).join(' – ')+' 秒';
  if(!r){
    const range=check?.sound?.music?.outputRange;
    card.append(el('strong','',m.selected?(m.automatic?'自动配乐 · 已混入《':'已混入《')+m.selected+'》'+(range?' · 成片 '+span(range):''):
      m.bed==='present'?'保留原片配乐':m.bed==='unclear'?'原有配乐待辨认，保留原声':'保留原声，不另配乐'),
      el('p','',m.silenceReason||m.decision||m.why));
    return;
  }
  card.append(el('strong','','建议配乐《'+r.track+'》 · 未混入'),
    el('p','','成片 '+span(r.preview)+'　原片 '+span([r.start,r.end])),
    el('p','',r.mood+'　'+r.why));
  const actions=el('div','beat-actions'),a=el('audio');
  a.controls=true;a.preload='none';a.src=mediaURL('/media/bgm/'+encodeURIComponent(r.track));
  a.setAttribute('aria-label','单独试听《'+r.track+'》');
  actions.append(a);
  if(!job.historical && ['ready','preview'].includes(job.parts.video.status)){
    actions.append(button('填入配乐建议','review-action',()=>{
      const panel=document.querySelector('article[data-part="video"] .revision-panel');
      if(!panel)return;
      const input=panel.querySelector('textarea'),line='采用推荐配乐《'+r.track+'》';
      a.pause();
      if(!input.value.split('\n').includes(line)){
        input.value+=(input.value && !input.value.endsWith('\n')?'\n':'')+line+
          '\n只在原片 '+seconds(r.start)+' 至 '+seconds(r.end)+' 秒使用，保留原声和画面。';
        input.dispatchEvent(new Event('input',{bubbles:true}));
      }
      panel.showModal();input.focus();
    }));
  }
  card.append(actions,el('small','','单独试听曲目。发送修改意见后才会混入。'));
}
function drawReview(){
  const script=job.mode==='script',rough=job.mode==='rough',keys=script||rough?['video']:Object.keys(parts);
  $('review').classList.toggle('rough-review',rough);
  $('review').classList.toggle('script-review',script);
  const frame=script && config.script.aspectRatios?.find(item=>item.id===job.aspectRatio);
  $('review').classList.toggle('wide-review',Boolean(frame && frame.width>=frame.height));
  const note=$('review-note');
  note.hidden=script||rough||!job.materialNote;
  note.querySelector('p').textContent=script?'':job.materialNote||'';
  $('script-details').hidden=!script;
  if(script){
    const style=config.styles.find(item=>item.id===job.styles[0]);
    if(frame)$('parts').style.setProperty('--frame-ratio',frame.width+' / '+frame.height);
    $('script-meta').textContent=[job.seconds+' 秒',frame?.label,style?.label||job.styles[0],'无字无声'].filter(Boolean).join(' · ');
    if($('original-script').textContent!==job.script)$('original-script').textContent=job.script;
    $('script-progress').textContent=job.status==='processing' || canCancel()?
      [modelStageLabel(job.parts?.video),job.stage||'制作中'].filter(Boolean).join(' · '):'';
    if(job.status==='processing')$('review-error').textContent='';
  }
  $('review-title').textContent=job.title||'本次制作';
  const archived=job.historical || ((script||rough) && ['saved','finished'].includes(job.status));
  $('save').hidden=Boolean(archived);
  $('archive-folder').hidden=!archived;
  if(job.error)$('review-error').textContent=job.error;
  drawVideoProcess($('review-process'),true);
  drawVideoPerformance();
  const check=job.editMode && job.parts?.video?.sourceCheck;
  const card=$('footage-sources'), records=check?.inserts?.selection?.network||[];
  const pending=records.filter(r=>r.rights==='review').length;
  card.hidden=!records.length;
  if(card.dataset.job!==job.id){card.open=false;card.dataset.job=job.id;}
  if(records.length){
    const head=card.querySelector('summary');
    head.textContent='网络素材 '+records.length+' 项'+(pending?'，'+pending+' 项许可待核，仅供本地审片':'，查看来源和使用依据');
    head.style.color=pending?'#92420a':'inherit';
    card.querySelector('div').textContent=records.map(r=>
       r.at.toFixed(2)+' 秒 · '+r.cue+' · '+(r.rights==='review'?'许可待核':'已记录复用依据')+'\n'+r.source+'\n'+r.url+'\n'+r.basis).join('\n\n');
  }
  drawStructure(check);
  drawBeatReview(check);
  drawSoundSources(check?.sound);
  const info=$('doctor-export');
  const previewOnly=job.parts?.video?.status==='preview';
  info.hidden=!previewOnly && !check?.ok;
  if(previewOnly){
    info.textContent='首遍带声预览，未校准码率。可播放和提修改意见，暂不打包。';
  }else if(!info.hidden){
    const fps=check.fps.split('/').map(Number);
    const rate=bps=>(bps/1e6).toFixed(3);
    const specs=[check.displayWidth+' × '+check.displayHeight,Number((fps[0]/(fps[1]||1)).toFixed(3))+' fps',
      check.video.codec_name.toUpperCase(),check.video.color_space?.toUpperCase(),
      '视频平均码率 '+rate(check.videoBitRate)+' Mbps'+(check.bitRateDelta?'（原片 '+rate(check.sourceVideoBitRate)+' Mbps）':'（与原片一致）')];
    const review=check.inserts;
    if(review){
      specs.push('已核对 '+review.lines+' 段口播');
      specs.push(review.count?'素材 '+review.count+' 项，最短 '+Number(review.shortest.toFixed(3))+' 秒':'全程医生画面');
      const scan=review.selection?.flash;
      if(scan?.videos)specs.push('已检查 '+scan.videos+' 段素材内部切镜');
      if(review.gaps.length)specs.push('未配画面（原片时间）'+review.gaps.map(g=>g.at.toFixed(1)+' 秒 '+g.focus+'（'+g.reason+'）').join('、'));
    }
    if(check.sound?.effectNote)specs.push(check.sound.effectNote);
    else if(check.sound?.events?.length===0)specs.push('本片未新增音效');
    if(check.omittedAuxiliaryAudio?.length)specs.push('已保留主音轨。MP4 无法容纳 Apple APAC 辅助空间音轨，原件仍在。');
    info.textContent=specs.filter(Boolean).join(' · ');
  }
  $('save').disabled=!keys.every(k=>job.parts?.[k]?.status==='ready') || job.status==='processing';
  for(const key of keys){
    const p=job.parts?.[key]||{status:'pending'};
    let host=$('parts').querySelector('[data-part="'+key+'"]');
    if(!host){host=createPart(key,p);$('parts').append(host);}host.refresh(p);
  }
}
$('save').addEventListener('click',async()=>{
  if($('save').disabled || savingRequest)return;savingRequest=true;stateVersion++;$('save').disabled=true;reviewSession=false;$('review-error').textContent='';
  const script=job.mode==='script',rough=job.mode==='rough';
  $('wait-title').textContent=script||rough?'正在保存视频':'正在保存发布包';
  setProgress(script?'正在导出无字无声素材':rough?'正在保存粗剪视频':'正在打包已确认的三个文件',null);
  $('wait-issues').replaceChildren();$('wait-error').textContent='';show('wait');
  try{acceptJob(await api(endpoint(job.id,'save'),{method:'POST',body:{}}));}
  catch(e){reviewSession=true;show('review');$('review-error').textContent=e.message;drawReview();}finally{savingRequest=false;}
});
$('open-folder').addEventListener('click',async()=>{try{await api(endpoint(job.id,'open-folder'),{method:'POST',body:{}});}catch(e){$('success-error').textContent=e.message;}});
$('archive-folder').onclick=async()=>{try{await api(endpoint(job.id,'open-folder'),{method:'POST',body:{}});}catch(e){$('review-error').textContent=e.message;}};
$('finish').addEventListener('click',async()=>{
  $('finish').disabled=true;
  try{await api(endpoint(job.id,'finish'),{method:'POST',body:{}});home(true);}
  catch(e){$('success-error').textContent=e.message;}finally{$('finish').disabled=false;}
});
function home(reset=false){
  if(!config || submitting || savingRequest)return;
  local(persistKey,null);job=null;reviewSession=false;
  if(reset || page!=='home')resetForm();show('home');
}
$('brand').onclick=()=>home();$('nav-home').onclick=()=>home();$('new').onclick=()=>home(true);
function dateTime(value){
  if(!value)return '';
  const d=new Date(typeof value==='number' && value<1e11?value*1000:value);
  return Number.isNaN(d.getTime())?String(value):d.toLocaleString('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
}
function durationText(value,active=false){
  if(!Number.isFinite(value)||value<0)return '未记录';
  if(!active && value>0 && value<1)return '不足 1 秒';
  const n=active?Math.floor(value):Math.round(value);
  const h=Math.floor(n/3600),m=Math.floor(n/60)%60,s=n%60;
  return (h?h+'小时':'')+(m||h?m+'分':'')+s+'秒';
}
function projectType(item){
  if(item.mode==='script')return '主题 / 脚本';
  if(item.historical)return '历史导入';
  if(item.mode==='rough')return '医生素材 · 仅粗剪';
  if(item.mode==='fine')return '医生素材 · 精剪';
  if(item.mode==='packaging')return '医生素材 · 只做包装';
  return '医生素材';
}
const timeLabels={
  measured:'制作耗时',estimated:'制作耗时（估算）',partial:'已记录用时',unknown:'制作耗时',
  toPreview:'提交到首版（含等待）',toSave:'提交到保存（含等待）',toFailure:'失败前历时'
};
const phaseLabels={prepare:'准备',video:'视频',cover:'封面',text:'标题和标签'};
function drawTimings(view,item,elapsed){
  const t=item.productionTime||{},active=t.active||[],running=active.length>0;
  const seconds=Number.isFinite(t.seconds)?t.seconds+(running?elapsed:0):null;
  const parts=[];
  if(item.mode!=='script'){
    for(const [key,title] of Object.entries(phaseLabels)){
      const live=active.includes(key),base=t.phases?.[key];
      if(live||Number.isFinite(base)){
        const duration=durationText((base||0)+(live?elapsed:0),live);
        parts.push(title+' '+duration);
      }
    }
  }
  view.total.dataset.quality=t.quality||'unknown';
  view.total.classList.toggle('running',running);
  view.label.textContent=running&&t.quality==='measured'?'制作中 · 已用':(timeLabels[t.quality]||'制作耗时');
  view.duration.textContent=durationText(seconds,running);
  view.phases.hidden=!parts.length;
  view.phases.replaceChildren(...parts.map(text=>el('span','',text)));
}
function recordView(id){
  const row=el('div','record'),link=button('','record-link',async()=>{
    try{const fresh=await api(endpoint(id));reviewSession=['finished','saved','review'].includes(fresh.status);job=null;acceptJob(fresh);}
    catch(e){$('library-error').textContent=e.message;}
  });
  const info=el('span','record-info'),title=el('span','record-title'),meta=el('span','record-date');
  const phases=el('span','record-phases'),total=el('span','record-time'),label=el('span','record-time-label'),duration=el('span','record-duration');
  info.append(title,meta);total.append(label,duration);link.append(info,total,phases);
  const more=el('details'),summary=el('summary','','•••');summary.setAttribute('aria-label','任务操作');
  more.append(summary,button('删除记录','',()=>{more.open=false;deleteTarget=id;$('delete-dialog').showModal();}));
  row.append(link,more);
  return {row,phases,total,label,duration,update(item){
    const done=['saved','finished'].includes(item.status);
    const status=item.waiting&&!item.productionTime?.active?.length?'等待回复':item.reconnecting?'等待自动重连':
      (item.productionTime?.active?.length?'处理中':jobLabels[item.status]||item.status);
    const description=[projectType(item)];
    if(item.mode==='script'){
      description.push('成片 '+item.seconds+' 秒',item.aspectRatio);
    }else if(!item.historical && item.mode!=='rough'){
      description.push(editLabel(item),config.styles.find(s=>s.id===item.styles?.[0])?.label);
    }
    title.textContent=item.title||'未命名任务';title.title=title.textContent;
    const when=dateTime((done&&item.completed)||item.updated||item.created);
    meta.replaceChildren(...description.filter(Boolean).map(value=>el('span','record-fact',value)),
      el('span','record-when',status+'　'+when));
    more.hidden=!done&&item.status!=='failed';
    if(more.hidden)more.open=false;
    drawTimings(this,item,0);
  }};
}
function typeSummary(items,table){
  const groups=new Map();
  for(const item of items){
    const type=projectType(item),t=item.productionTime;
    if(!groups.has(type))groups.set(type,{count:0,seconds:0,estimated:false});
    const g=groups.get(type);
    if(!['saved','finished','review'].includes(item.status)||item.waiting||t?.active?.length||
       !['estimated','measured'].includes(t?.quality)||!Number.isFinite(t.seconds))continue;
    g.count++;g.seconds+=t.seconds;g.estimated||=t.quality==='estimated';
  }
  const rows=[];
  for(const [name,g] of groups){
    const line=el('div','time-type');
    const amount=n=>g.count?(g.estimated?'约 ':'')+durationText(n):'—';
    line.append(el('strong','',name),el('span','time-count',g.count+' 条'),
      el('span','time-avg',amount(g.seconds/g.count)),el('span','time-sum',amount(g.seconds)));
    rows.push(line);
  }
  table.replaceChildren(...rows);
}
function libraryShell(box){
  const head=el('div','record-overview'),count=el('p','record-count');
  const toggle=button('按类型看用时','type-toggle',()=>{
    group.hidden=!group.hidden;toggle.setAttribute('aria-expanded',String(!group.hidden));
  });
  toggle.setAttribute('aria-controls','time-groups');toggle.setAttribute('aria-expanded','false');
  head.append(count,toggle);
  const group=el('div','time-groups');group.id='time-groups';group.hidden=true;
  const headings=el('div','time-type time-head');
  for(const text of ['项目类型','有计时','平均耗时','累计耗时'])headings.append(el('span','',text));
  const table=el('div');
  group.append(headings,table,el('p','time-note','仅统计已有预览和制作计时的项目。计入准备、重试和返修，并行时间只算一次。等待回复、审片和保存不计入耗时。旧版估算用“约”标明。'));
  const error=el('p','inline-error');error.id='library-error';error.setAttribute('role','status');
  const list=el('div','records');
  box.replaceChildren(head,group,error,list);
  return {count,table,error,list,views:new Map()};
}
let libraryClock=null;
function leaveLibrary(){
  ++libraryGeneration;
  if(libraryClock!==null)clearInterval(libraryClock);
  libraryClock=null;
}
async function library(){
  if(!config||submitting||savingRequest)return;
  leaveLibrary();show('library');
  const generation=libraryGeneration,box=$('records');
  box.textContent='正在读取项目…';
  let state,items=[],anchor=0,loading=false,retry=false;
  function current(){return page==='library'&&generation===libraryGeneration;}
  function render(rows){
    items=rows;anchor=performance.now();retry=false;
    if(!items.length){box.replaceChildren(el('div','empty','还没有视频任务'));state=null;return;}
    if(!state)state=libraryShell(box);
    const {views,list,table}=state,ids=new Set(items.map(item=>item.id));
    state.error.textContent='';
    const done=items.filter(item=>['finished','saved'].includes(item.status)).length;
    state.count.textContent='共 '+items.length+' 条任务，已完成 '+done+' 条';
    for(const [id,view] of views)if(!ids.has(id)){view.row.remove();views.delete(id);}
    items.forEach((item,index)=>{
      if(!views.has(item.id))views.set(item.id,recordView(item.id));
      const view=views.get(item.id);view.update(item);
      if(list.children[index]!==view.row)list.insertBefore(view.row,list.children[index]||null);
    });
    typeSummary(items,table);
  }
  async function readLibrary(){
    if(!current()||loading)return;
    loading=true;
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),7000);
    try{
      const data=await api('/api/jobs?view=library',{signal:controller.signal});
      if(current())render(data.jobs);
    }catch(e){
      if(!current())return;
      if(state){state.error.textContent='暂时无法更新用时，正在重新连接…';retry=true;anchor=performance.now();}
      else{box.textContent=e.message;box.append(button('重新读取','secondary',library));}
    }finally{clearTimeout(timeout);loading=false;}
  }
  function updateClocks(){
    if(!current()||!state||document.hidden)return;
    const elapsed=(performance.now()-anchor)/1000;
    let poll=retry;
    for(const item of items){
      if(item.productionTime?.active?.length&&!retry){
        drawTimings(state.views.get(item.id),item,Math.min(elapsed,6));
      }
      if(item.productionTime?.active?.length||item.waiting||['processing','saving'].includes(item.status))poll=true;
    }
    if(poll&&elapsed>=3)readLibrary();
  }
  await readLibrary();
  if(current()&&state)libraryClock=setInterval(updateClocks,1000);
}
window.addEventListener('hashchange',()=>{if(location.hash==='#library'&&page!=='library')library();});
$('nav-library').onclick=library;$('cancel-delete').onclick=()=>$('delete-dialog').close();
$('confirm-delete').onclick=async()=>{
  $('confirm-delete').disabled=true;
  try{await api(endpoint(deleteTarget,'delete'),{method:'POST',body:{}});if(job?.id===deleteTarget){job=null;local(persistKey,null);}$('delete-dialog').close();await library();}
  catch(e){$('delete-dialog').close();$('records').prepend(el('p','inline-error',e.message));}finally{$('confirm-delete').disabled=false;}
};
async function boot(){
  show('loading');$('reconnect').hidden=true;$('loading-text').textContent='正在连接本机工作台…';
  try{
    config=await api('/api/config');setupWindows();resetForm();
    if(config.update)setupUpdates();
    publicationStandards.start();
    if(location.hash==='#library'){await library();return;}
    const id=local(persistKey);
    if(id){try{const current=await api(endpoint(id));if(!current.hidden){acceptJob(current);return;}local(persistKey,null);}catch(e){if(e.status!==404)throw e;local(persistKey,null);}}
    show('home');
  }catch(e){$('loading-text').textContent=e.message;$('reconnect').hidden=false;}
}
$('reconnect').onclick=boot;setInterval(tickElapsed,1000);setInterval(refreshCurrent,1400);boot();
