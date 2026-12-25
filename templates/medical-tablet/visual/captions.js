(() => {
  const font = '900 59px Speech,"PingFang SC","Hiragino Sans GB","Songti SC","Microsoft YaHei",sans-serif';
  const maxWidth = 912;
  const closingMark = /^[，。？！、：；,.!?：；）】》]/u;
  const measureUnit = /[A-Za-z0-9./%–-]/u;
  const canvasCenter = 540;

  function wrapCaption(ctx, text, focus) {
    if (text.includes('\n')) return text.split('\n');
    if (ctx.measureText(text).width <= maxWidth) return [text];
    // Preserve the chosen term and the number-unit group, then favour phrase punctuation.
    const first = focus ? text.indexOf(focus) : -1;
    let bestBreak = 0;
    let bestCost = Infinity;
    for (let i = 1; i < text.length; i++) {
      if (i > first && i < first + (focus?.length || 0)) continue;
      if (closingMark.test(text[i]) || (measureUnit.test(text[i - 1]) && measureUnit.test(text[i]))) continue;
      if (text.charCodeAt(i) >= 0xdc00 && text.charCodeAt(i) <= 0xdfff) continue;
      const left = text.slice(0, i);
      const a = ctx.measureText(left).width, b = ctx.measureText(text.slice(i)).width;
      const cost = Math.abs(a-b) + 30*Math.max(0,a-maxWidth,b-maxWidth) - (closingMark.test(left.at(-1)) ? 135 : 0);
      if (cost < bestCost) { bestBreak = i; bestCost = cost; }
    }
    return bestBreak ? [text.slice(0,bestBreak).trimEnd(), text.slice(bestBreak).trimStart()] : [text];
  }

  window.drawCaption = (ctx, caption, top) => {
    ctx.save();
    ctx.font = font;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.lineWidth = 2;
    ctx.lineJoin = 'round';
    ctx.strokeStyle = '#111920';
    const lines = wrapCaption(ctx,caption.text,caption.focus);
    let y = top + (lines.length === 1 ? 45.5 : 35.4);
    let highlighted = false;
    for (const line of lines) {
      const width = ctx.measureText(line).width;
      ctx.save();
      ctx.translate(canvasCenter,y);
      ctx.scale(Math.min(1,maxWidth/Math.max(width,1)),1);
      let x = -width/2;
      ctx.shadowColor = '#101920df';
      ctx.shadowBlur = 14;
      ctx.shadowOffsetY = 3;
      ctx.strokeText(line,x,0);
      ctx.shadowColor = 'transparent';
      ctx.shadowBlur = 0;
      ctx.shadowOffsetY = 0;
      const at = caption.focus && !highlighted ? line.indexOf(caption.focus) : -1;
      const parts = at < 0 ? [[line,'#ffffff']] : [
        [line.slice(0,at),'#ffffff'], [caption.focus,'#bce5e4'], [line.slice(at+caption.focus.length),'#ffffff']
      ];
      for (const [part,color] of parts) {
        ctx.fillStyle = color;
        ctx.fillText(part,x,0);
        x += ctx.measureText(part).width;
      }
      highlighted ||= at >= 0;
      ctx.restore();
      y += 70.8;
    }
    ctx.restore();
  };
})();
