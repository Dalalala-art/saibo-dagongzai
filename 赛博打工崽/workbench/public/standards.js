'use strict';

// Read local state on startup. Publishing preferences never gate the video form.
const publicationStandards=(()=>{
  const field=name=>document.getElementById('std-'+name);
  const dialog=document.getElementById('standards-dialog');
  const reminder=document.getElementById('standards-reminder');
  const open=document.getElementById('open-standards');
  const keys=['cover','title','body','tags'];
  const endpoint='/api/standards';
  let analyzing=false,resume=false;
  let saved,reference='',busy=false,loading,dirty=false;
  function remind(){
    reminder.hidden=flow!=='doctor'||mode==='rough'||!saved||Boolean(saved.reference||saved.cover.trim());
  }
  function status(text='',error=''){
    field('status').textContent=text;
    field('error').textContent=error;
    field('error').hidden=!error;
  }
  function lock(value){
    busy=value;
    field('save').disabled=field('fields').disabled=busy||!saved;
    field('reload').disabled=field('close').disabled=busy;
  }
  function preview(value){
    reference=value;
    const img=field('image');
    img.hidden=field('remove').hidden=field('ai').hidden=!value;
    field('upload').textContent=value?'更换参考封面':'上传参考封面';
    if(value)img.src=mediaURL(value);
    else img.removeAttribute('src');
  }
  function dependentFields(){
    field('body').hidden=!field('bodyEnabled').checked;
    field('tagFields').hidden=field('tagCount').valueAsNumber===0;
  }
  function show(values){
    if(!values || typeof values.revision!=='string' ||
        !keys.every(key=>typeof values[key]==='string') ||
        typeof values.reference!=='string' || (values.reference && !mediaURL(values.reference))){
      throw new Error('未收到有效的发布标准，请重新读取。');
    }
    saved=values;
    field('titleLimit').value=saved.titleLimit??20;
    field('bodyEnabled').checked=Boolean(saved.bodyEnabled);
    field('tagCount').value=saved.tagCount??5;
    field('fixedTags').value=(saved.fixedTags??[config.firstPublishTag||'抖出健康知识宝藏']).join(' ');
    dependentFields();
    for(const key of keys)field(key).value=saved[key];
    preview(saved.reference);
    field('reload').hidden=true;
    dirty=false;
    remind();
  }
  async function read(){
    if(loading)return loading;
    lock(true);status('正在读取发布标准…');
    field('fields').hidden=true;
    loading=api(endpoint).then(data=>{
      show(data);field('fields').hidden=false;status();
    }).catch(e=>{
      saved=null;remind();
      field('reload').hidden=false;
      status('',e.message);
    }).finally(()=>{loading=null;lock(false);});
    return loading;
  }
  function enter(){
    if(dialog.open)return;
    dialog.showModal();
    dialog.querySelector('.std-scroll').scrollTop=0;
    open.classList.remove('has-result');
    if(resume){resume=false;return;}
    read();
  }
  function modified(){
    dirty=true;
    if(!analyzing)status('更改尚未保存');
  }
  function cancel(){
    if(busy)return;
    if(analyzing){resume=true;dialog.close();return;}
    if(dirty){
      field('discard').hidden=false;
      status('关闭会放弃未保存的修改。');
    }else dialog.close();
  }
  field('discard').onclick=()=>dialog.close();
  dialog.onclose=()=>{field('discard').hidden=true;};
  dialog.oncancel=e=>{e.preventDefault();cancel();};
  field('close').onclick=cancel;
  field('reload').onclick=read;
  field('fields').oninput=e=>{
    if(e.target!==field('file')){dependentFields();modified();}
  };
  field('upload').onclick=()=>field('file').click();
  field('image').onerror=()=>{if(reference)status('','无法预览参考封面，请更换图片或移除后再保存。');};
  field('file').onchange=async e=>{
    const file=e.target.files[0];
    e.target.value='';
    if(!file||busy)return;
    if(!file.size || file.size>10*1024**2 || !/\.(png|jpe?g|webp)$/i.test(file.name)){
      status('','请选择不超过 10 MB 的 PNG、JPG 或 WebP 图片。');
      return;
    }
    lock(true);status('正在读取参考封面…');
    try{
      const result=await api(endpoint+'/image',{method:'POST',body:file});
      if(!mediaURL(result.reference))throw new Error('未收到有效的参考图地址。');
      preview(result.reference);modified();
    }catch(e){status('',e.message);}
    finally{lock(false);}
  };
  field('remove').onclick=()=>{preview('');modified();};
  field('analyze').onclick=async()=>{
    if(busy||analyzing||!reference)return;
    // If the connection drops, re-use this ID to check the original request.
    const key='cover-analysis:'+reference;
    const requestId=local(key)||crypto.randomUUID();
    local(key,requestId);
    analyzing=true;
    field('discard').hidden=true;
    field('reload').disabled=true;
    field('analyze').disabled=field('remove').disabled=field('upload').disabled=field('save').disabled=true;
    field('analyze').textContent='正在拆解…';
    status('正在拆解封面，可能需要几分钟。可暂时关闭面板。');
    try{
      const data=await api(endpoint+'/analyze',{method:'POST',body:{reference,requestId}});
      if(typeof data.cover!=='string'||!data.cover.trim())throw new Error('未收到拆解结果，请核对后重试。');
      local(key,null);
      const input=field('cover'),result=data.cover.trim();
      if(!input.value.includes(result)){
        input.value+=(input.value.trim()?'\n\n':'')+result;
      }
      dirty=true;
      input.rows=5;
      input.scrollTop=input.scrollHeight;
      status('拆解已写入封面排版。请检查、编辑后保存。');
    }catch(e){
      if(e.status===400 && !e.message.includes('正在拆解'))local(key,null);
      status('',e.message);
    }finally{
      analyzing=false;
      field('reload').disabled=false;
      field('analyze').disabled=field('remove').disabled=field('upload').disabled=field('save').disabled=false;
      field('analyze').textContent='拆解封面';
      if(!dialog.open)open.classList.add('has-result');
    }
  };
  field('save').onclick=async()=>{
    if(busy||analyzing||!saved)return;
    const titleLimit=field('titleLimit').valueAsNumber,tagCount=field('tagCount').valueAsNumber;
    const fixedTags=tagCount===0?[]:field('fixedTags').value.split(/[\s,，#＃]+/u).filter(Boolean);
    const body={reference,revision:saved.revision,titleLimit,tagCount,fixedTags,bodyEnabled:field('bodyEnabled').checked};
    function invalid(name,reason){status('',reason);field(name).focus();}
    if(!field('titleLimit').validity.valid)return invalid('titleLimit','标题字数上限应为 1 到 100 的整数。');
    if(!field('tagCount').validity.valid)return invalid('tagCount','标签数量应为 0 到 30 的整数。');
    if(fixedTags.length>tagCount)return invalid('fixedTags','固定标签数量不能超过标签总数。');
    if(new Set(fixedTags).size!==fixedTags.length)return invalid('fixedTags','请去掉重复的固定标签。');
    for(const key of keys){
      body[key]=field(key).value.trim();
      if(Array.from(body[key]).length>12000)return invalid(key,'每项标准最多填写 12000 字。');
    }
    lock(true);status('正在保存…');
    try{
      show(await api(endpoint,{method:'POST',body}));
      field('discard').hidden=true;
      status('已保存在本机，新任务将使用这份标准。');
    }catch(e){
      status('',e.message);
      if(e.status===409||e.message.includes('另一窗口'))field('reload').hidden=false;
    }finally{lock(false);}
  };
  open.onclick=reminder.querySelector('button').onclick=enter;
  return {start(){open.hidden=false;read();},remind};
})();
