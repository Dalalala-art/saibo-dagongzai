'use strict';

// The source checkout never advertises this UI. Only a click sends "check" to
// the updater. Polling reads local state and never repeats a POST on failure.
function setupUpdates(){
  const entry=$('check-update'),dialog=$('update-dialog');
  if(!config.update||!entry.hidden)return;
  let state=config.update,request='',timer,problem='',disconnected=0,cancelSent=false,expired=false;
  const initial=state.current;
  const action=$('update-action'),close=$('update-close'),cancel=$('update-cancel');
  const headings={
    idle:'工作台更新',checking:'正在检查更新',current:'已是最新版本',
    available:'发现新版本',downloading:'正在下载更新',verifying:'正在校验安装包',
    installing:'正在安装更新',error:'更新未完成',cancelled:'下载已取消'
  };
  const busy=()=>['downloading','verifying','installing'].includes(state.phase)||request==='install'||!!disconnected;
  const changed=()=>state.current!==initial;
  const size=n=>n>=1e9?(n/1e9).toFixed(2)+' GB':(n/1e6).toFixed(1)+' MB';
  function detail(id,text){
    const field=$(id);
    if(field.textContent!==text)field.textContent=text;
    field.hidden=!text;
  }
  function draw(){
    const {phase,version,platform,current,notes,message,received,size:total}=state;
    const checking=phase==='checking'||request==='check';
    const available=phase==='available'&&!!version&&!changed()&&!busy()&&!expired;
    const label=available?'发现新版':checking?'检查中':busy()?'更新中':'检查更新';
    entry.querySelector('span').textContent=label;
    entry.setAttribute('aria-label',label);
    entry.title=available?'查看版本 '+version+' 的更新说明':label;
    entry.classList.toggle('available',available);
    const heading=changed()?'工作台已更新':expired?'页面会话已变更':disconnected?'正在重新连接工作台':
      request==='install'?'正在准备更新':checking?headings.checking:headings[phase];
    $('update-heading').textContent=heading+(available?' '+version:'');
    detail('update-version','当前版本 '+current+' · '+platform+(available&&total?' · '+size(total):''));
    let text=message||'';
    if(['当前已是最新版本。','有新版本可用','下载已取消。'].includes(text))text='';
    if(changed()||expired)text='请切换到新窗口，或刷新此页后继续使用。';
    else if(request==='check')text='正在获取适合这台电脑的版本…';
    else if(request==='install')text='正在准备下载…';
    else if(disconnected)text='更新过程中连接中断，正在核对安装状态，请勿重复安装。';
    else if(cancelSent||request==='cancel')text='正在取消下载…';
    detail('update-message',text);
    detail('update-notes',available?notes||'':'');
    detail('update-warning',available?'安装后工作台会自动重启。未提交的脚本、素材选择和修改意见不会保留，请先保存。':'');
    detail('update-error',problem);

    const meter=$('update-progress'),downloading=phase==='downloading';
    meter.hidden=changed()||expired||!(checking||busy());
    if(downloading&&total>0){
      meter.max=total;
      meter.value=received||0;
    }else meter.removeAttribute('value');
    detail('update-transfer',downloading&&!changed()&&!expired&&!disconnected?size(received||0)+(total>0?' / '+size(total)+' · '+Math.floor(100*meter.position)+'%':''):'');
    close.hidden=busy()||changed()||expired;
    close.textContent=available?'稍后再说':'关闭';
    cancel.hidden=!downloading||changed()||expired||!!disconnected;
    cancel.disabled=!!request||cancelSent;
    action.hidden=!changed()&&!expired&&!available&&phase!=='error'&&phase!=='cancelled'&&!problem;
    action.disabled=!!request;
    action.textContent=changed()||expired?'刷新页面':disconnected?'重新连接':available?'更新并重启':'重新检查';
    if((changed()||expired||busy())&&!dialog.open)dialog.showModal();
  }

  function installingBlocked(){
    const active=['wait','review'].includes(page)&&['processing','saving'].includes(job?.status);
    const working=Object.values(config.windows?.progress||{}).some(m=>!m.startsWith('失败'));
    return active||working||savingRequest||submitting||cancelling||[...drafts.values()].some(d=>d.busy);
  }

  async function sync(command=''){
    if(request||changed())return;
    clearTimeout(timer);
    problem='';
    if(command==='install'&&installingBlocked()){
      problem='有任务或首次配置正在进行，请等完成后再更新。';
      draw();
      return;
    }
    request=command||'status';
    draw();
    const controller=new AbortController(),limit=setTimeout(()=>controller.abort(),10000);
    try{
      const options={signal:controller.signal};
      if(command){
        options.method='POST';
        options.body={action:command};
        if(command==='install')options.body.version=state.version;
      }
      const next=await api('/api/update',options);
      if(!next?.current||!Object.hasOwn(headings,next.phase))throw new Error('无效的更新状态');
      if(busy()&&next.phase==='idle'&&next.current===initial)expired=true;
      state=config.update=next;
      disconnected=0;
      cancelSent=next.phase==='downloading'&&(cancelSent||command==='cancel');
    }catch(e){
      if(e.status===403){
        expired=true;
      }else if(busy()&&(!command||!e.status||e.status>=500||command==='cancel')){
        // An installer may already have stopped the old server. Read until the
        // new instance answers and never replay the installation request.
        if(!disconnected)disconnected=Date.now();
        if(Date.now()-disconnected>120000)problem='暂时无法连接。请重新打开工作台，或点击重新连接。';
      }else{
        problem=e.status?e.message:'无法读取更新状态，请检查本机工作台是否在运行。';
      }
    }finally{
      clearTimeout(limit);
      request='';
      draw();
      if(!changed()&&!expired&&!problem&&(busy()||state.phase==='checking')){
        timer=setTimeout(()=>sync(),disconnected?2000:1000);
      }
    }
  }

  entry.hidden=false;
  entry.onclick=()=>{
    if(!dialog.open)dialog.showModal();
    if(state.phase==='available'&&problem)sync();
    else if(state.phase!=='available'&&!busy()&&state.phase!=='checking')sync('check');
    else draw();
  };
  close.onclick=()=>dialog.close();
  dialog.oncancel=e=>{if(busy()||changed()||expired)e.preventDefault();};
  cancel.onclick=()=>sync('cancel');
  action.onclick=()=>{
    if(changed()||expired)location.reload();
    else if(disconnected)sync();
    else if(state.phase==='available'&&state.version)sync('install');
    else sync('check');
  };
  draw();
  if(busy()||state.phase==='checking')sync();
}
