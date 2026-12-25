(async () => {
  const response = await fetch('plan.json');
  if (!response.ok) throw new Error('Cannot read plan.json: ' + response.status);
  const plan = await response.json();
  const materialStyle = plan.materialStyle ?? 'tablet';
  const atlas = materialStyle === 'medical-atlas';
  const creamAtlas = atlas && plan.materialStyleVersion === 'cream-knit-20261217';
  const customMaterial = materialStyle !== 'tablet';
  if (customMaterial && !atlas && !['crayon-book', 'colored-pencil', 'paper-popup'].includes(materialStyle)) {
    throw new Error('未知的素材画风：' + materialStyle);
  }
  if (customMaterial) await window.materialReady;
  const knit = creamAtlas ? new Image() : null;
  if (knit) {
    knit.src = 'cream-knit.jpg';
    try { await knit.decode(); }
    catch { throw new Error('三维画页缺少可读取的浅奶黄针织底图 cream-knit.jpg'); }
  }
  const pages = new Map(window.pages.map(page => [page.id,page]));
  const fps = plan.fps, rate = plan.speed;
  const canvas = document.querySelector('canvas');
  const ctx = canvas.getContext('2d');
  const W = 1080, H = 1920;
  const camera = new Image();
  const sheet = document.createElement('canvas');
  sheet.width = 1080;
  sheet.height = 1260;
  const crop = Object.assign({centerX:360,centerY:1280,diameter:410,sourceY:217.5,sourceSize:1080}, plan.crop);
  const clamp = (x,a,b) => Math.max(a,Math.min(b,x));
  const ease = value => { const t = clamp(value,0,1); return t*t*(3-2*t); };
  const lerp = (a,b,u) => a + (b-a)*u;

  let retained = 0;
  const runs = plan.ranges.map(([start,end]) => {
    const offset = retained;
    retained += end-start;
    return {start,end,offset};
  });
  const speechFrames = Math.ceil(retained/rate*fps - 1e-7);
  const tailFrames = Math.round(plan.tail*fps);
  window.DUR = (speechFrames+tailFrames)/fps;

  function outputAt(source) {
    const run = runs.find(r => r.end >= source);
    return run ? (run.offset+clamp(source-run.start,0,run.end-run.start))/rate : retained/rate;
  }
  function sourceAt(time) {
    const elapsed = time*rate;
    const run = runs.findLast(r => r.offset <= elapsed) || runs[0];
    return Math.min(run.end, run.start+elapsed-run.offset);
  }

  const shots = plan.shots.map(shot => {
    const page = pages.get(shot.page);
    if (!page) throw new Error('Missing page ' + shot.page);
    if (customMaterial && (page.materialStyle !== materialStyle || typeof page.paint !== 'function')) {
      throw new Error('画页 ' + shot.page + ' 缺少 ' + materialStyle + ' 对应的动画');
    }
    return {...shot, page, from:outputAt(shot.start), to:outputAt(shot.end)};
  }).filter(shot => shot.to > shot.from);
  // Consecutive sketch clauses share the same doctor window, including across an A-roll edit.
  for (let i=0; i<shots.length; i++) {
    const shot = shots[i];
    shot.enter = i > 0 && Math.abs(shots[i-1].to-shot.from) < .5/fps ? 0 : (shot.enter ?? .46);
    shot.leave = i+1 < shots.length && Math.abs(shot.to-shots[i+1].from) < .5/fps ? 0 : (shot.leave ?? .42);
  }
  const ground = ctx.createLinearGradient(0,0,0,H);
  [[0,'#f4eee3'],[.62,'#f4eee3'],[.76,'#a2aba7'],[.87,'#5c6c70'],[1,'#35464f']]
    .forEach(([off,color]) => ground.addColorStop(off,color));
  const bottom = ctx.createLinearGradient(0,1707,0,H);
  bottom.addColorStop(0,'rgba(20,30,36,0)');
  bottom.addColorStop(1,'rgba(20,30,36,.22)');
  const lightFooter = ctx.createLinearGradient(0,1420,0,H);
  lightFooter.addColorStop(0,'rgba(37,33,29,0)');
  lightFooter.addColorStop(.68,'rgba(37,33,29,.57)');
  lightFooter.addColorStop(1,'rgba(37,33,29,.67)');

  function doctor(p) {
    const w = lerp(W,crop.diameter,p), h = lerp(H,crop.diameter,p);
    const x = lerp(W/2,crop.centerX,p)-w/2, y = lerp(H/2,crop.centerY,p)-h/2;
    // For a close-up, a wider square can include the entire recorded vertical chest area.
    const sw = Math.min(lerp(W,crop.sourceSize,p),H*w/h);
    const sh = sw*h/w;
    const targetX = crop.sourceX ?? (W-crop.sourceSize)/2;
    const center = lerp(W/2,targetX+crop.sourceSize/2,p);
    const sx = clamp(center-sw/2,Math.min(0,W-sw),Math.max(0,W-sw));
    const sy = clamp(crop.sourceY*p,0,H-sh);
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(x,y,w,h,crop.diameter*p/2);
    ctx.clip();
    if (sw <= W) {
      ctx.drawImage(camera,sx,sy,sw,sh,x,y,w,h);
    } else {
      // Extend the two marginal strips only; the photographed person keeps their proportions.
      const scale = w/sw;
      const photoX = x-sx*scale, photoWidth = W*scale;
      const left = photoX-x, right = x+w-photoX-photoWidth;
      if (left > 0) ctx.drawImage(camera,0,sy,2,sh,x,y,left+1,h);
      if (right > 0) ctx.drawImage(camera,W-2,sy,2,sh,photoX+photoWidth-1,y,right+1,h);
      ctx.drawImage(camera,0,sy,W,sh,photoX,y,photoWidth,h);
    }
    ctx.restore();
    if (p > .98) {
      ctx.strokeStyle = 'rgba(240,238,232,' + .647*ease((p-.98)/.02) + ')';
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(crop.centerX,crop.centerY,(crop.diameter-2)/2,0,Math.PI*2);
      ctx.stroke();
    }
  }
  function sketch(shot,sourceTime) {
    const elapsed = sourceTime - shot.page.start;
    if (customMaterial) {
      const drawing = sheet.getContext('2d');
      drawing.save();
      try {
        drawing.clearRect(0, 0, sheet.width, sheet.height);
        drawing.scale(sheet.width / 720, sheet.height / 840);
        shot.page.paint(drawing, elapsed, shot.page);
      } finally {
        drawing.restore();
      }
    } else {
      window.paintTablet(sheet, elapsed, shot.page);
    }
    const height = 1035, width = height*720/840;
    ctx.drawImage(sheet,(W-width)/2+12,163.5,width,height);
    if (!shot.condition) return;
    ctx.fillStyle = creamAtlas ? '#4c413a' : atlas ? '#ffdaa1' : '#675f57';
    ctx.font = '500 46.5px "Kaiti SC","STKaiti","Songti SC","KaiTi","SimSun","Microsoft YaHei",Speech,serif';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    ctx.fillText(shot.condition,100.5,121.5,W-200);
  }
  function disclaimer() {
    ctx.save();
    ctx.fillStyle = bottom;
    ctx.fillRect(0,1707,W,213);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = '400 32px "Songti SC","STSong","SimSun","Microsoft YaHei",Speech,serif';
    ctx.shadowColor = 'rgba(12,19,25,.45)';
    ctx.shadowOffsetY = 1;
    ctx.shadowBlur = 4;
    ctx.fillStyle = 'rgba(255,255,255,.5)';
    ctx.fillText('医学科普，仅供参考',W/2,1792.5);
    ctx.fillText('如有不适请及时线下就医',W/2,1836);
    ctx.restore();
  }

  // Load the approved subtitle face locally. System CJK fonts cover additional medical terms.
  await document.fonts.load('900 59px Speech','医学');
  window.render = async time => {
    const frame = clamp(Math.round(time*fps),0,speechFrames+tailFrames-1);
    const liveTime = Math.min(frame,speechFrames-1)/fps;
    const source = sourceAt(liveTime);
    const index = Math.max(0,Math.floor(source*fps+1e-7));
    const imagePath = 'cache/camera/'+String(index).padStart(6,'0')+'.jpg';
    if (camera.getAttribute('src') !== imagePath) {
      camera.src = imagePath;
      await camera.decode();
    }
    const shot = shots.find(s => liveTime>=s.from && liveTime<s.to);
    if (shot) {
      const into = shot.enter ? (liveTime-shot.from)/shot.enter : 1;
      const out = shot.leave ? (shot.to-liveTime)/shot.leave : 1;
      const p = ease(Math.min(into,out));
      const style = into < out ? shot.style : (shot.outStyle || shot.style);
      ctx.save();
      if (style === 'paper' && p < 1) {
        doctor(0);
        const edge = (H+150)*p-75;
        ctx.beginPath();
        ctx.moveTo(0,0); ctx.lineTo(W,0); ctx.lineTo(W,edge+54); ctx.lineTo(0,edge-45);
        ctx.closePath();
        ctx.clip();
      }
      if (creamAtlas) {
        // Keep fabric outside the body. A moving shot can supply its own full-frame plate.
        ctx.fillStyle = '#f4f2db';
        ctx.fillRect(0,0,W,H);
        if (typeof shot.page.paintBackground === 'function') {
          ctx.save();
          shot.page.paintBackground(ctx,source-shot.page.start,shot.page);
          ctx.restore();
        } else if (shot.page.atlasScene !== 'internal') {
          ctx.drawImage(knit,0,0,W,H);
        }
        ctx.fillStyle = lightFooter;
        ctx.fillRect(0,1420,W,H-1420);
      } else {
        ctx.fillStyle = atlas ? '#091018' : ground;
        ctx.fillRect(0,0,W,H);
      }
      sketch(shot,source);
      doctor(style === 'paper' ? 1 : p);
      ctx.restore();
    } else {
      doctor(0);
    }

    const caption = plan.captions.find(c => source>=c.start && source<c.end);
    if (frame<speechFrames && caption) {
      const overlap = shots.some(s => outputAt(caption.end)>s.from && outputAt(caption.start)<s.to);
      window.drawCaption(ctx,caption,caption.top ?? (overlap ? 1536 : 1448));
    }
    if (plan.disclaimer) disclaimer();
  };
  await window.render(0);
  window.READY = true;
})().catch(error => {
  console.error(error);
  throw error;
});
