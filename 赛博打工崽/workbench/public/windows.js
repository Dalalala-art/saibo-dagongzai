// Installed apps share the original Windows endpoint. Source runs omit it.
let windowsTimer;
function setupWindows(){
  if(!config.windows || $('win-setup'))return;
  const mac=config.windows.platform==='mac';
  const videoPrompt=mac?config.windows.videoConfirm:'从 GitHub 的 GyanD/codexffmpeg 下载 FFmpeg 9.1 完整版（264 MB），校验后提取视频工具到本机数据目录。继续吗？';
  modelNamesById.auto='Codex 默认模型';
  const box=el('details','win-setup');
  box.id='win-setup';
  const summary=el('summary','', '首次使用 · 准备工作台');
  const panel=el('div','win-panel');
  const note=el('p','','请使用自己的 Codex 账号。智能任务可能联网并使用额度。仅导入已获授权的资料。');
  const info=el('p','win-error');
  box.append(summary,note,panel,info);
  $('home').querySelector('.headline').after(box);
  const actions=[
    ['login','Codex 账号','登录 Codex','在系统浏览器中授权'],
    ['video','视频组件','下载 FFmpeg',mac?config.windows.videoLabel:'GitHub · 264 MB'],
    ['voice','本地语音模型','下载语音模型',mac&&config.windows.voiceCustom?'请核对 MEDICAL_ASR_MODEL 指定的模型目录并重启':'Hugging Face · 约 3.1 GB，仅医生口播需要'],
    ['blender','三维医学图谱','', '可选 · 另装 Blender 5.2+ 后重开']
  ];
  const rows={};
  for(const [key,name,label,help] of actions){
    const row=el('div','win-row'),title=el('span','',name),status=el('span','win-hint',help),button=el('button','',label);
    button.type='button';button.hidden=!label;
    button.onclick=async()=>{
      if(key==='video'&&(!videoPrompt||!confirm(videoPrompt)))return;
      if(key==='voice'&&!confirm('从 Hugging Face 下载 Systran/faster-whisper-large-v3（约 3.1 GB）到本机，用于中文语音转写。继续吗？'))return;
      await update(key);
    };
    row.append(title,status,button);panel.append(row);rows[key]={status,button,help};
  }
  const links=el('div','win-links');
  for(const [key,name] of [['check','刷新登录状态'],['console','打开 Codex'],['folder','打开数据目录']]){
    if(mac&&key==='console')continue;
    const b=el('button','',name);b.type='button';b.onclick=()=>update(key);links.append(b);
  }
  box.append(links);
  function draw(state){
    config.windows=state;
    if(mac)info.textContent=[state.progress.check,state.progress.folder].filter(Boolean).join(' · ');
    const ready=state.login&&state.video;
    summary.textContent=ready?(state.voice?'本机环境已就绪 · 配置与数据':'主题 / 脚本已就绪 · 医生口播还需语音模型'):'首次使用 · 准备工作台';
    for(const [k,row] of Object.entries(rows)){
      const msg=state.progress[k];
      row.status.textContent=msg||(state[k]?(k==='login'?'已登录':'已就绪'):row.help);
      row.button.hidden=!!state[k]||k==='blender'||(mac&&k==='voice'&&state.voiceCustom);
      row.button.disabled=!!msg&&!msg.startsWith('失败');
      row.status.classList.toggle('win-ready',!!state[k]);
    }
    if(Object.values(state.progress).some(m=>!m.startsWith('失败')))windowsTimer=setTimeout(()=>update(),1500);
  }
  async function update(action){
    clearTimeout(windowsTimer);info.textContent='';
    try{draw(await api('/api/windows',action?{method:'POST',body:{action}}:undefined));}
    catch(e){info.textContent=e.message;}
  }
  box.open=!config.windows.login||!config.windows.video||!config.windows.voice;
  draw(config.windows);
}
