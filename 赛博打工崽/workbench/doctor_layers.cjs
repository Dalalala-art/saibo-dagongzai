#!/usr/bin/env node
'use strict';
// v1.0, 2026-12-18. Render just the requested (deduplicated) RGBA layers.
// Source timestamps and the final YUV video remain in the Python compositor.
const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');

async function setup({ width, height, editMode, disclaimer, crop, woff }) {
  const type = new FontFace('Speech', 'url(data:font/woff;base64,' + woff + ')', {weight: '900'});
  document.fonts.add(await type.load());
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const c = canvas.getContext('2d', {willReadFrequently: true});
  const scale = height / 1920, W = width / scale, H = 1920;
  const fit = Math.min(1, W / 1080);
  const mixed = editMode === 'mixed';
  // Diffuse only a tiny colour field, with overscan to avoid a transparent rim.
  const bleed = mixed ? document.createElement('canvas') : null;
  if (bleed) { bleed.width = 56; bleed.height = 76; }
  c.scale(scale, scale);
  const letter = await window.doctorType(c, width, height, disclaimer);
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
  const mix = (a, b, p) => a + (b - a) * p;
  // A small LRU retains repeated food stills, never the whole motion sequence.
  const cache = new Map();
  async function image({key, url}) {
    let im = cache.get(key);
    if (!im) {
      if (!url) throw Error('素材未就绪');
      // The local decoder already produced RGB samples in the target matrix.
      // Do not turn BT.709 PNGs into a lighter sRGB image a second time.
      const input = url.slice(url.indexOf(',') + 1);
      const bytes = Uint8Array.fromBase64 ? Uint8Array.fromBase64(input)
        : Uint8Array.from(atob(input), c => c.charCodeAt(0));
      const blob = new Blob([bytes], {type: url.slice(5, url.indexOf(';'))});
      im = await createImageBitmap(blob, {colorSpaceConversion: 'none'});
    }
    cache.delete(key);
    cache.set(key, im);
    if (cache.size > 6) cache.delete(cache.keys().next().value);
    return im;
  }

  // Paint only the fixed label, in the visible area after the final crop.
  // Keep its position stable when the narration or bibliography changes.
  function credit(item, x, y, w, h, circle, full = false, captionY = 1168, windowBox) {
    if (item.credit == null) return;
    const left = item.credit[1] === 'l', top = item.credit[0] === 't';
    const text = '素材来源网络';
    const size = Math.min(w / 8, h / 3, full ? 29 * fit :
      circle ? clamp(w * .066, 14, 19) : clamp(w * .038, 16, 22));
    c.save();
    c.font = '500 ' + size + 'px "PingFang SC", "Microsoft YaHei", Speech, sans-serif';
    c.textAlign = 'center';
    c.textBaseline = 'middle';
    const half = c.measureText(text).width / 2;
    const pad = Math.min(size * .8, w * .05);
    let dx = w / 2 - pad - half, dy = h / 2 - size * 1.2;
    if (circle) {
      // A corner of the bounding square is outside the photo. Fit the
      // complete text run inside the narrowest chord it touches.
      dy = h * .29;
      dx = Math.min(w * .10, Math.sqrt((w / 2 - 4) ** 2 - (dy + size * .7) ** 2) - half);
    }
    const cx = x + w / 2 + (left ? -dx : dx);
    let cy = y + h / 2 + (top ? -dy : dy);
    if (full) {
      // Reserve both citation rows and the whole footer even on frames
      // without type. A tall live-action shot may run behind the doctor.
      const lo = Math.max(y, 100 * fit) + size, hi = Math.min(y + h, 1794) - size;
      cy = clamp(cy, lo, hi);
      const gap = 64 * fit + size;
      if (windowBox && !top) {
        const [wx, wy, d] = windowBox;
        // Reserve the largest possible diameter during the entire settle.
        // If the lower credit would be obscured, keep it at the upper corner.
        const distance = Math.hypot(Math.max(0, Math.abs(cx - wx) - half),
          Math.max(0, Math.abs(cy - wy) - size));
        if (distance < .55 * d + 8) cy = lo;
      }
      if (Math.abs(cy - captionY) < gap) {
        const above = captionY - gap, below = captionY + gap;
        cy = (top && below <= hi) || above < lo ? below : above;
      }
      if (cy < lo || cy > hi) throw Error('请调整素材画幅，为来源角标留出位置');
    }
    if (!(dx >= 0 && dy >= 0 && size >= 10 * fit)) throw Error('素材过小，请调整来源角标的展示空间');
    c.lineJoin = 'round';
    c.lineWidth = size * .085;
    c.strokeStyle = 'rgba(0,0,0,.33)';
    c.fillStyle = 'rgba(255,255,255,.68)';
    c.shadowColor = 'rgba(0,0,0,.38)';
    c.shadowBlur = 2 * scale * fit;
    c.shadowOffsetX = .6 * scale * fit;
    c.shadowOffsetY = 1.2 * scale * fit;
    c.strokeText(text, cx, cy);
    c.shadowColor = 'transparent';
    c.fillText(text, cx, cy);
    c.restore();
  }

  function card(im, item, x, y, w, h, circle) {
    const {progress = 1} = item;
    const r = progress < .5 ? mix(.972, .997, 2 * progress) : mix(.997, 1, 2 * progress - 1);
    c.save();
    c.translate(x + w / 2, y + h / 2);
    c.scale(r, r);
    c.translate(-x - w / 2, -y - h / 2);
    function edge(gap = 0) {
      c.beginPath();
      if (circle) c.arc(x + w / 2, y + h / 2, w / 2 + gap, 0, 2 * Math.PI);
      else c.roundRect(x - gap, y - gap, w + gap * 2, h + gap * 2, 25 + gap);
      c.closePath();
    }
    edge();
    c.shadowColor = 'rgba(10,15,22,.36)';
    c.shadowBlur = 24 * scale * fit;
    c.shadowOffsetY = 7 * scale * fit;
    c.fillStyle = circle ? '#514745' : '#a19688';
    c.fill();
    c.shadowColor = 'transparent';
    c.save();
    c.clip();
    c.imageSmoothingQuality = 'high';
    const sw = Math.min(im.width, im.height * w / h);
    const sh = Math.min(im.height, im.width * h / w);
    c.drawImage(im, (im.width - sw) / 2, (im.height - sh) / 2, sw, sh, x, y, w, h);
    credit(item, x, y, w, h, circle);
    c.restore();
    c.strokeStyle = circle ? 'rgba(255,252,242,.98)' : 'rgba(255,252,242,.92)';
    c.lineWidth = circle ? 3.85 : 3;
    if (circle) {
      const step = Math.PI * (w + 20) / Math.round((w + 20) / 8.3);
      c.setLineDash([step * .49, step * .51]);
      c.lineCap = 'round';
    }
    edge(circle ? 10 : 0);
    c.stroke();
    c.restore();
  }

  function inset({items, sourceBand, placementBand, insetBox, roundRow, rowCount = items.length, rowOffset = items.length - 1}, pictures) {
    c.save();
    if (sourceBand) {
      c.beginPath();
      c.rect(0, 0, W, sourceBand[0]);
      c.rect(0, sourceBand[1], W, H - sourceBand[1]);
      c.clip();
    }
    if (insetBox) {
      const [x, y, w, h] = insetBox;
      if (items.length !== 1 || w <= 0 || h <= 0 || x < 0 || x + w > W + .01 ||
          y + h > 1794 || (sourceBand && sourceBand[0] < y + h && sourceBand[1] > y)) {
        throw Error('单幅嵌入框与原字或画面边缘冲突');
      }
      card(pictures[0], items[0], x, y, w, h, false);
      c.restore();
      return;
    }
    let scale = fit, center = 1450;
    const diameter = [0, 346, 288, 264, 207][rowCount] ?? Math.floor(990 / rowCount - 36);
    const circles = rowCount > 1 || items[0].mask === 'circle';
    // Reserve room for the largest card plus a margin, using the original lettering bounds.
    if (roundRow) {
      [center, scale] = roundRow;
    } else if (placementBand) {
      // The original line can disappear while a shot continues. Reserve both
      // the standard lettering area and the measured source text until the cut.
      const [top, bottom, mixed] = placementBand;
      const up = circles ? diameter / 2 + 12 : 210;
      const down = circles ? up : 278;
      if (bottom + 20 > center - up * fit && top - 20 < center + down * fit) {
        const above = top - 20 - 1230, below = 1790 - bottom - 20;
        const room = Math.max(above, below);
        // A low original line without any new lettering can use the previous
        // above-line fallback. Keep the subject's face clear where possible.
        const useAbove = above > below || (!mixed && room < (up + down) * fit * .5);
        const space = useAbove ? (mixed ? above : top - 20) : below;
        scale = Math.min(fit, space / (up + down));
        if (scale < .5 * fit) throw Error('原字幕与主字幕之间放不下整段素材，请根据原声调整选段');
        center = useAbove ? top - 20 - down * scale : bottom + 20 + up * scale;
      }
    } else if (sourceBand && sourceBand[1] + 20 > center - 210 * fit && sourceBand[0] - 20 < center + 278 * fit) {
      const [top, bottom] = sourceBand;
      const below = 1750 - bottom - 24;
      if (below >= 280 * fit) {
        scale = Math.min(fit, below / 488);
        center = bottom + 24 + 210 * scale;
      } else {
        scale = Math.min(fit, (top - 24) / 488);
        if (scale < .5 * fit) throw Error('原字幕附近空间不足，请调整插入镜头时机');
        center = top - 24 - 278 * scale;
      }
    }
    c.translate((W - 1080 * scale) / 2, center - 1450 * scale);
    c.scale(scale, scale);
    if (circles) {
      // Reserve space only while a new item is arriving. A lone item starts
      // centered. Rows then use the 346/288/264/207 px sizes of the trial.
      const d = diameter;
      const step = d + (rowCount > 4 ? 36 : [0, 68, 68, 64, 44][rowCount]);
      if (d < 80 || rowOffset < 0 || rowOffset > rowCount - 1 + 1e-6) throw Error('请拆分过密的并列素材');
      items.forEach((item, k) => {
        const x = Math.round(540 + (k - rowOffset / 2) * step - d / 2);
        if (x < 18 || x + d > 1062) throw Error('请检查素材入场顺序与横排位置');
        card(pictures[k], item, x, Math.round(1450 - d / 2), d, d, true);
      });
    } else {
      const im = pictures[0], item = items[0], a = im.width / im.height;
      const shape = item.mask ?? 'auto';
      const sizes = {
        square: [488, 488, 1240],
        portrait: [282, 376, 1262],
        classic: [576, 432, 1240],
        landscape: [672, 378, 1265]
      };
      let box = sizes[shape];
      if (shape === 'auto') {
        // Keep all hands, joints and tools in frame for non-standard ratios.
        const target = a > 1.54 ? sizes.landscape : a > 1.14 ? sizes.classic :
          Math.abs(a - .75) < .01 ? sizes.portrait : sizes.square;
        box = [Math.min(target[0], target[1] * a), Math.min(target[1], target[0] / a), target[2]];
      }
      const [w, h, y] = box;
      card(im, item, (1080 - w) / 2, y, w, h, false);
    }
    c.restore();
  }

  // An aspect mismatch must not trim the anatomy. A diffused extension of
  // that same shot fills the unoccupied edges, never a second doctor layer.
  function fullPicture(im, pip, frame) {
    c.save();
    c.fillStyle = '#f4f2db';
    c.fillRect(0, 0, W, H);
    // Keep the whole demonstration visible above the caption. In mixed
    // live action a native vertical shot fills the frame behind the circle.
    const clear = mixed ? (frame.captionY ?? 1168) - 76 * fit : 1084;
    const available = pip && (!mixed || frame.medical) ? clear : H;
    const size = Math.min(W / im.width, available / im.height);
    const w = size * im.width, h = size * im.height;
    const x = (W - w) / 2;
    const y = mixed ? (h <= clear + .01 ? Math.max(0, clear - h) : (H - h) / 2) :
      (pip || h <= 1084 ? (1084 - h) / 2 : (H - h) / 2);
    if (h < H - .1 || w < W - .1) {
      // Extend only edge colours, not a second copy of the anatomy. Sampling a
      // tiny canvas keeps this inexpensive even at 4K.
      const layer = document.createElement('canvas');
      // A broad strip reduced to a few colour samples gives a soft bleed
      // without repeating a person or running a full-resolution blur per frame.
      layer.width = mixed ? 9 : 42;
      layer.height = mixed ? 16 : 48;
      const edge = layer.getContext('2d');
      edge.imageSmoothingQuality = 'high';
      edge.scale(layer.width / W, layer.height / H);
      const sx = mixed ? Math.max(1, im.width * .14) : 2;
      const sy = mixed ? Math.max(1, im.height * .14) : 2;
      edge.drawImage(im, x, y, w, h);
      if (y > 0) edge.drawImage(im, 0, 0, im.width, sy, x, 0, w, y + 1);
      if (y + h < H) edge.drawImage(im, 0, im.height - sy, im.width, sy, x, y + h - 1, w, H - y - h + 1);
      if (x > 0) {
        edge.drawImage(im, 0, 0, sx, im.height, 0, 0, x + 1, H);
        edge.drawImage(im, im.width - sx, 0, sx, im.height, W - x - 1, 0, x + 1, H);
      }
      if (mixed) {
        const b = bleed.getContext('2d');
        b.clearRect(0, 0, bleed.width, bleed.height);
        b.filter = 'blur(5px) saturate(.82)';
        b.drawImage(layer, 0, 0, bleed.width, bleed.height);
        c.drawImage(bleed, 14, 14, 28, 48, 0, 0, W, H);
      } else c.drawImage(layer, 0, 0, W, H);
      if (pip) {
        const wash = c.createLinearGradient(0, 1040, 0, H);
        wash.addColorStop(0, 'rgba(37,33,29,0)');
        wash.addColorStop(1, 'rgba(37,33,29,.57)');
        c.fillStyle = wash;
        c.fillRect(0, 1040, W, H - 1040);
      }
    }
    c.imageSmoothingQuality = 'high';
    c.drawImage(im, (W - w) / 2, y, w, h);
    credit(frame.items[0], x, y, w, h, false, true, frame.captionY, mixed && pip && frame.windowBox);
    c.restore();
  }

  function doctor(im, p, sourceBand, anchored, box, source, captionY) {
    const finalSize = box?.[2] ?? clamp((crop?.diameter ?? 410) * fit, 100 * fit, 500 * fit);
    const cx = box?.[0] ?? clamp((crop?.centerX ?? 360) * W / 1080, finalSize / 2 + 10, W - finalSize / 2 - 10);
    const cy = box?.[1] ?? clamp(crop?.centerY ?? 1480, 1240 + finalSize / 2, 1770 - finalSize / 2);
    const face = source ?? crop;
    let d = finalSize;
    if (anchored) {
      // Cut on the action. Settle inside the space below the caption, never
      // fly the doctor's face through the text. Keep the original crop and
      // the exact target size. Legacy projects retain their previous path.
      const room = 2 * Math.min(cx - 10, W - cx - 10,
        cy - (box ? captionY + 74 * fit : 1240), (box ? 1794 : 1770) - cy);
      d += Math.max(0, Math.min(.10 * finalSize, room - finalSize)) * (1 - p);
      p = 1;
    }
    const w = mix(W, d, p), h = mix(H, d, p);
    const x = mix(W / 2, cx, p) - w / 2, y = mix(H / 2, cy, p) - h / 2;
    const side = clamp(face?.sourceSize ?? Math.min(W, 1080), 1, Math.min(W, H));
    const photoX = face?.sourceX == null ? (W - side) / 2 : face.sourceX * W / 1080;
    const center = mix(W / 2, photoX + side / 2, p);
    const sw = Math.min(mix(W, side, p), H * w / h);
    const sh = sw * h / w;
    const sx = clamp(center - sw / 2, 0, Math.max(0, W - sw));
    const sy = clamp((face?.sourceY ?? (W > 1600 ? (H - side) / 2 : 217.5)) * p, 0, Math.max(0, H - sh));
    c.save();
    c.beginPath();
    c.roundRect(x, y, w, h, d * p / 2);
    c.clip();
    c.imageSmoothingQuality = 'high';
    c.drawImage(im, sx * im.width / W, sy * im.height / H, sw * im.width / W, sh * im.height / H, x, y, w, h);
    c.restore();
    if (p > .98) {
      c.save();
      c.strokeStyle = 'rgba(240,238,232,' + .647 * (p - .98) / .02 + ')';
      c.lineWidth = 2;
      c.beginPath();
      c.arc(cx, cy, (d - 2) / 2, 0, Math.PI * 2);
      c.stroke();
      c.restore();
    }
    // During the transition the camera may still show the original line.
    return sourceBand && sy <= sourceBand[0] && sy + sh >= sourceBand[1];
  }

  function citation(lines) {
    if (!lines) return;
    c.save();
    c.translate(W / 2, 0);
    c.scale(fit, fit);
    c.textAlign = 'center';
    c.textBaseline = 'middle';
    c.font = '500 27px "PingFang SC", "Microsoft YaHei", Arial, Speech, sans-serif';
    if (lines.some(text => c.measureText(text).width > 994)) {
      throw Error('顶部出处过长，请按书目分为两行或缩写刊名');
    }
    c.lineJoin = 'round';
    c.lineWidth = 2.8;
    c.strokeStyle = 'rgba(0,0,0,.61)';
    c.fillStyle = 'white';
    for (const [row, text] of lines.entries()) {
      const y = 35 + row * 35;
      c.shadowColor = 'rgba(0,0,0,.8)';
      c.shadowBlur = 4 * scale * fit;
      c.shadowOffsetY = 1.5 * scale * fit;
      c.strokeText(text, 0, y);
      c.shadowColor = 'transparent';
      c.fillText(text, 0, y);
    }
    c.restore();
  }

  window.renderDoctor = async frame => {
    c.clearRect(0, 0, W, H);
    const views = [];
    for (const item of frame.items) views.push(await image(item.image));
    let originalVisible = false;
    const layout = mixed ? frame.layout : (frame.medical ? editMode : 'inset');
    if (frame.openingCard) {
      const im = views[0], ratio = Math.max(W / im.width, H / im.height);
      const w = im.width * ratio, h = im.height * ratio;
      c.save();
      c.fillStyle = '#151a21';
      c.fillRect(0,0,W,H);
      if (frame.openingFit === 'blur' && Math.abs(w-W)+Math.abs(h-H)>2) {
        c.save();
        c.filter = 'blur(' + 48*scale + 'px) brightness(.78) saturate(.76)';
        c.drawImage(im,(W-w*1.28)/2,(H-h*1.28)/2,w*1.28,h*1.28);
        c.restore();
        const fitRatio=Math.min(W/im.width,H/im.height);
        const fw=im.width*fitRatio, fh=im.height*fitRatio;
        const top=clamp(frame.captionY-76-fh,0,(H-fh)/2);
        c.drawImage(im,(W-fw)/2,top,fw,fh);
      } else c.drawImage(im, (W-w)/2, (H-h)/2, w, h);
      c.restore();
      if (!frame.openingMotion) {
      const shade = c.createLinearGradient(0, 1480, 0, H);
      shade.addColorStop(0, 'rgba(13,22,43,0)');
      shade.addColorStop(1, 'rgba(13,22,43,.68)');
      c.fillStyle = shade;
      c.fillRect(0, 1480, W, H-1480);
      }
      credit(frame.items[0],0,0,W,H,false,true,frame.captionY);
      if (frame.openingAI) {
        c.save();
        c.font='500 32px "PingFang SC", "Microsoft YaHei", Speech, sans-serif';
        c.textAlign='left'; c.textBaseline='middle'; c.fillStyle='rgba(255,255,255,.65)';
        c.lineWidth=2.5; c.lineJoin='round'; c.strokeStyle='rgba(0,0,0,.33)';
        c.shadowColor='rgba(0,0,0,.47)'; c.shadowBlur=4; c.shadowOffsetY=2;
        const y=frame.sourceLines?.length ? 128 : 52;
        c.strokeText('ai生成',36,y); c.shadowColor='transparent'; c.fillText('ai生成',36,y);
        c.restore();
      }
    } else if (layout === 'pip' || layout === 'hardcut') {
      const pip = layout === 'pip';
      fullPicture(views[0], pip, frame);
      if (pip) originalVisible = doctor(await image(frame.camera), frame.pip, frame.sourceBand, frame.anchoredWindow,
                                        frame.windowBox, frame.windowCrop, frame.captionY);
    } else if (views.length) inset(frame, views);
    letter(originalVisible ? '' : frame.caption, frame.captionY, frame.highlight);
    citation(frame.sourceLines);
    const png = canvas.toDataURL('image/png');
    if (!png.startsWith('data:image/png;base64,')) throw Error('画布无法导出，请检查画幅或内存');
    return {data: png.split(',')[1], keys: [...cache.keys()]};
  };
}

async function render(manifest) {
  const {frames, font, editMode, width, height, crop, disclaimer} = manifest;
  if (!['inset', 'pip', 'hardcut', 'mixed'].includes(editMode)) throw Error('未知剪辑包装');
  const isWindow = f => editMode === 'mixed' ? f.layout === 'pip' : f.medical && editMode === 'pip';
  if (![width, height].every(v => Number.isSafeInteger(v) && v > 0)) throw Error('无效输出尺寸');
  if (!Array.isArray(frames) || !frames.length) throw Error('渲染清单为空');
  const masks = new Set(['circle', 'square', 'portrait', 'landscape', 'classic', 'auto']);
  const outputs = new Set();
  for (const [index, f] of frames.entries()) {
    const reject = reason => {throw Error('图层 ' + (index + 1) + '，' + reason);};
    if (!path.isAbsolute(f.out) || outputs.has(f.out)) reject('请检查目标路径有无重复');
    outputs.add(f.out);
    if (!Array.isArray(f.items)) reject('缺少素材清单');
    if (editMode === 'mixed') {
      if (!['doctor','inset','pip','hardcut','opening'].includes(f.layout)) reject('缺少混合风格的逐帧版式');
      if ((f.layout === 'opening') !== !!f.openingCard) reject('前置素材与版式不符');
      if ((f.layout === 'doctor') !== (f.items.length === 0)) reject('医生画面与素材清单不符');
      if (f.layout !== 'inset' && f.items.length > 1) reject('全屏或小窗应只对应一个素材');
      if (!isWindow(f) && f.camera) reject('当前版式不应显示医生小窗');
    }
    if (f.medical && f.items.length !== 1) reject('医学演示应对应一个素材');
    if (isWindow(f) &&
        (!f.camera || !Number.isFinite(f.pip) || f.pip < 0 || f.pip > 1)) reject('小窗缺少医生原帧或过渡进度');
    if (f.rowCount != null && (!Number.isInteger(f.rowCount) || f.rowCount < f.items.length)) reject('食品数量无效');
    for (const item of f.items) {
      if (!masks.has(item.mask ?? 'auto')) reject('请检查素材蒙版');
      if (item.credit != null && !['tl','tr','bl','br'].includes(item.credit)) reject('请指定网络素材角标的四角位置');
    }
  }
  const woff = (await fs.readFile(font)).toString('base64');
  const script = await fs.readFile(path.join(__dirname, 'doctor_caption.js'), 'utf8');
  const browser = await chromium.launch({headless: true, args: ['--disable-gpu', '--disable-background-networking']});
  let next = 0, completed = 0;
  try {
    const worker = async () => {
      const page = await browser.newPage({offline: true, serviceWorkers: 'block'});
      await page.route('**/*', route => route.abort());
      await page.addScriptTag({content: script});
      await page.evaluate(setup, {woff, width, height, editMode, crop, disclaimer});
      let known = new Set();
      const encode = async key => {
        if (!path.isAbsolute(key)) throw Error('素材须为本期本地文件');
        if (known.has(key)) return {key};
        const mime = /\.jpe?g$/i.test(key) ? 'jpeg' : /\.webp$/i.test(key) ? 'webp' : 'png';
        return {key, url: 'data:image/' + mime + ';base64,' + (await fs.readFile(key)).toString('base64')};
      };
      while (next < frames.length) {
        const f = frames[next++];
        try {
          const items = await Promise.all(f.items.map(async item => ({...item, image: await encode(item.image)})));
          const camera = f.camera && isWindow(f) ? await encode(f.camera) : null;
          const result = await page.evaluate(frame => window.renderDoctor(frame), {...f, items, camera});
          known = new Set(result.keys);
          await fs.writeFile(f.out, Buffer.from(result.data, 'base64'), {flag: 'wx'});
          if (manifest.progress) console.log('DOCTOR_LAYER ' + (++completed));
        } catch (e) {
          throw Error(path.basename(f.out) + ' 合成失败，' + e.message);
        }
      }
    };
    const count = frames.length >= 16 && width * height <= 4000000 ? 2 : 1;
    await Promise.all(Array.from({length: count}, worker));
    console.log('已生成 ' + frames.length + ' 个 ' + width + '×' + height + ' 透明图层');
  } finally {
    await browser.close();
  }
}

if (require.main === module) {
  fs.readFile(process.argv[2], 'utf8').then(JSON.parse).then(render)
    .catch(error => {console.error(error.message); process.exitCode = 1;});
}
