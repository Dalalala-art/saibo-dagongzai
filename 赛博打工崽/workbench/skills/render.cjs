#!/usr/bin/env node
'use strict';
// Offline, seekable, data-only drawing. Input paths are SVG path data, never SVG documents.
const fs = require('node:fs');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
// Desktop installs place Playwright alongside the bundled Node executable.
const {chromium} = require(require.resolve('playwright', {
  paths:[__dirname, path.dirname(process.execPath)]
}));

function setup({style, width, height, scenes}) {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const c = canvas.getContext('2d', {alpha:false});
  const tablet = document.createElement('canvas');
  tablet.width = Math.ceil(Math.max(width/720, height/840) * 720);
  tablet.height = Math.ceil(tablet.width * 840/720);
  const clamp = x => Math.max(0, Math.min(x, 1));
  const rad = deg => deg * Math.PI/180;
  const random = () => {
    let seed = 47;
    return () => (seed = (Math.imul(1664525, seed) + 1013904223) >>> 0) / 4294967296;
  };
  // Generate once in object coordinates so the tooth follows a moving drawing.
  function texture(wax) {
    const tile = document.createElement('canvas');
    tile.width = tile.height = 192;
    const b = tile.getContext('2d'), rnd = random();
    for(let i=0; i<(wax ? 4400 : 3800); i++) {
      const x = rnd()*192, y = rnd()*192, length = wax ? 3*rnd() : 1+rnd()*16;
      b.fillStyle = rnd()<.55 ? '#fff9eb' : '#483332';
      b.globalAlpha = rnd()*(wax ? .55 : .18);
      b.fillRect(x,y,length,wax ? 1+rnd()*1.6 : .3+rnd()*.6);
    }
    return c.createPattern(tile,'repeat');
  }
  const pencil = texture(false), wax = texture(true);
  function pose(keys, t) {
    const i = keys.findIndex(k => k[0] > t);
    if (i <= 0) return keys[i===0 ? 0 : keys.length-1];
    const a = keys[i-1], b = keys[i];
    const z = clamp((t-a[0])/(b[0]-a[0])), e = z*z*(3-2*z);
    return a.map((x,n) => x + e*(b[n]-x));
  }
  function paint(item, t) {
    const [,dx,dy,turn,fold] = pose(item.keys, t);
    const [x,y] = item.pivot;
    const shape = item.shape;
    c.save();
    c.translate(x+dx,y+dy);
    c.rotate(rad(turn));
    c.lineJoin='round';
    if (style==='paper-popup') {
      // Oblique camera. For each point above the hinge, height follows sin(fold),
      // depth follows cos(fold). Both projections keep the base on the page.
      const rise = Math.sin(rad(fold)), depth = Math.cos(rad(fold));
      if (!item.faceOnly) {
        c.save();
        c.transform(1,0,-.38*rise, .32*depth-.15*rise,0,0);
        c.translate(-x,-y);
        c.fillStyle='rgba(74,45,30,.19)';
        c.filter='blur('+(1+rise*4)+'px)';
        c.fill(shape);
        c.restore();
      }
      c.transform(1,0,.09*depth,.32*depth+rise,0,0);
      c.translate(-x,-y);
      if (!item.faceOnly) {
        c.lineWidth=12;
        for (const [d,color] of [[3,'#ae8c6e'],[0,'#fffaef']]) {
          c.save();
          c.translate(d*rise,d);
          c.strokeStyle=color;
          c.stroke(shape);
          c.restore();
        }
      }
      c.fillStyle=item.color;
      c.fill(shape);
    } else {
      c.translate(-x,-y);
      const crayon = style==='crayon-book';
      c.fillStyle=item.color;
      c.fill(shape);
      c.strokeStyle=item.stroke || (crayon ? '#563e35' : '#604940');
      c.lineWidth=item.w ?? (crayon ? 6 : 1.7);
      if(c.lineWidth && item.w!==0) c.stroke(shape);
      const grain = crayon ? wax : pencil;
      grain.setTransform(new DOMMatrix().rotate(item.grain ?? -27));
      c.fillStyle=grain;
      c.fill(shape);
      if(crayon || item.w!==0) {
        c.strokeStyle=grain;
        c.lineWidth=crayon ? 10 : 3;
        c.stroke(shape);
      }
    }
    c.restore();
  }
  for(const scene of scenes) {
    for(const item of scene.layers || []) {
      const check = document.createElementNS('http://www.w3.org/2000/svg','path');
      check.setAttribute('d',item.d);
      if(!(check.getTotalLength()>0)) throw new Error('轮廓路径为空');
      item.shape = new Path2D(item.d);
    }
  }
  window.frame = seconds => {
    const scene = scenes.findLast(s => s.at<=seconds);
    const t = seconds-scene.at;
    c.fillStyle=scene.paper || '#f8efdd';
    c.fillRect(0,0,width,height);
    if (style==='tablet') {
      window.paintTablet(tablet,t,scene);
      c.drawImage(tablet,(width-tablet.width)/2,(height-tablet.height)/2);
    } else {
      c.save();
      const scale = Math.min(width,height)/720;
      c.translate(width/2,height/2);
      c.scale(scale,scale);
      c.globalAlpha=.25;
      c.fillStyle=pencil;
      c.fillRect(-width/scale,-height/scale,2*width/scale,2*height/scale);
      c.globalAlpha=1;
      for (const item of scene.layers) paint(item,t);
      c.restore();
    }
    return canvas.toDataURL('image/png').split(',')[1];
  };
}

function valid(data) {
  const {style,width,height,fps,frames,scenes} = data;
  const dims = n => Number.isInteger(n) && n>=64 && n<=8192 && !(n%2);
  const number = n => Number.isFinite(n) && Math.abs(n)<=100000;
  const tuple = (arr,n) => Array.isArray(arr) && arr.length===n && arr.every(number);
  const timed = (arr,time) => Array.isArray(arr) && arr.length && arr.every((x,i) =>
    number(time(x)) && time(x)>=0 && (!i || time(arr[i-1])<time(x)));
  const shape = m => typeof m.d==='string' && /^[Mm][A-Za-z0-9.,+\s-]+$/.test(m.d);
  if (!['tablet','crayon-book','colored-pencil','paper-popup'].includes(style) ||
      !dims(width) || !dims(height) || !Number.isFinite(fps) || fps<1 || fps>120 ||
      !Number.isSafeInteger(frames) || frames<1 || !timed(scenes,s=>s.at) ||
      scenes[0].at!==0 || scenes.at(-1).at>=frames/fps) throw Error('检查画风、尺寸、帧率、帧数和各场起点');
  for(const s of scenes) {
    if(style==='tablet') {
      if (!Array.isArray(s.marks) || !s.marks.length || !s.marks.every(m =>
        ['line','fill'].includes(m.kind) && shape(m) && number(m.t) && m.t>=0 &&
        number(m.dur) && m.dur>0) || (s.camera && (!timed(s.camera,k=>k[0]) ||
        !s.camera.every(k=>tuple(k,5) && k[3]>0)))) throw Error('检查速写笔画、时间或机位');
    } else if (!Array.isArray(s.layers) || !s.layers.length || !s.layers.every(m =>
      shape(m) && /^#[0-9a-f]{6}$/i.test(m.color) && tuple(m.pivot,2) &&
      timed(m.keys,k=>k[0]) && m.keys.every(k=>tuple(k,5) && k[4]>=0 && k[4]<=90))) {
      throw Error('检查分层路径、颜色、铰点和运动关键帧');
    }
  }
}

function local(name) {
  const parts = name.split(/[\\/]/);
  if (path.isAbsolute(name) || parts.some(s=>!s || s==='.' || s==='..' || s.includes(':'))) {
    throw Error('请在本期工程使用相对路径');
  }
  const file = path.resolve(name);
  const parent = path.dirname(file);
  if (fs.realpathSync(parent)!==parent || fs.lstatSync(file,{throwIfNoEntry:false})?.isSymbolicLink())
    throw Error('请使用本期实际目录');
  return file;
}

async function main(input, output) {
  if (!input?.endsWith('.json') || !output?.endsWith('.mp4'))
    throw Error('node render.cjs shot.json shot.mp4');
  const data = JSON.parse(fs.readFileSync(local(input),'utf8'));
  valid(data);
  const dest = local(output);
  if (fs.existsSync(dest)) throw Error('请另取新文件名，避免覆盖已有视频');
  const browser = await chromium.launch({headless:true});
  let work, child, done;
  try {
    const page = await browser.newPage({offline:true});
    if(data.style==='tablet') await page.addScriptTag({path:path.resolve(__dirname,
      '../../../templates/medical-tablet/visual/tablet.js')});
    await page.evaluate(setup, data);
    work = fs.mkdtempSync(path.join(path.dirname(dest),'.draw-'));
    const temp = path.join(work,'clip.mp4');
    child = spawn('ffmpeg',['-nostdin','-v','error','-xerror','-f','image2pipe',
      '-framerate',String(data.fps),'-c:v','png','-i','pipe:0','-an','-c:v','libx264',
      '-threads','4','-crf','15','-pix_fmt','yuv420p','-movflags','+faststart',temp],
      {stdio:['pipe','ignore','inherit']});
    done = new Promise(resolve => {
      child.once('error',resolve);
      child.once('close',resolve);
    });
    let failed;
    child.stdin.on('error',err=>{failed=err;});
    for(let i=0;i<data.frames;i++) {
      const png = await page.evaluate(t=>window.frame(t), i/data.fps);
      if(failed || !child.stdin.writable) throw failed || Error('请检查 FFmpeg');
      if(!child.stdin.write(Buffer.from(png,'base64'))) await once(child.stdin,'drain');
    }
    child.stdin.end();
    const code = await done;
    if(code!==0 || failed) throw failed || Error('FFmpeg 编码失败 '+code);
    fs.copyFileSync(temp,dest,fs.constants.COPYFILE_EXCL);
    console.log(JSON.stringify({output, style:data.style, frames:data.frames, fps:data.fps}));
  } finally {
    if(child && child.exitCode===null) {child.kill(); await done;}
    await browser.close();
    if(work) fs.rmSync(work,{recursive:true,force:true});
  }
}
main(...process.argv.slice(2)).catch(err=>{console.error(err.message);process.exitCode=1;});
