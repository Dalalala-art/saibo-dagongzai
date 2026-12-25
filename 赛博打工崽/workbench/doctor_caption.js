// Canvas lettering for vertical talking-head videos.
// Scene geometry is expressed in units of a 1920-high display. The footer is
// measured at the real export size, because CJK rasterisation can shift a pixel.
window.doctorType = async function (ctx, width, height, enabled) {
  const scale = height / 1920;
  const W = width / scale;
  const fit = Math.min(1, W / 1080);
  if (!(await document.fonts.load('900 78px Speech', '医学')).length) {
    throw Error('无法加载口播字幕字体 speech.woff');
  }
  function speech(t, y = 1168, highlight) {
    if (!t) return;
    if (typeof t !== 'string' || /[\r\n]/.test(t)) throw Error('口播字幕须按原声拆成单行短句');
    ctx.save();
    if (!Number.isFinite(y) || y < 0 || y > 1750) throw Error('请检查口播字幕与人物的取景结果');
    ctx.translate(W / 2, y);
    ctx.scale(fit, fit);
    ctx.font = '900 78px Speech, "PingFang SC","Microsoft YaHei",sans-serif';
    ctx.textBaseline = 'alphabetic';
    ctx.textAlign = 'left';
    const m = ctx.measureText(t), anchor = ctx.measureText('就带着一群成年人');
    const sx = 69.5 / ctx.measureText('国').width;
    const sy = 72 / (anchor.actualBoundingBoxAscent + anchor.actualBoundingBoxDescent);
    const half = (m.actualBoundingBoxRight + m.actualBoundingBoxLeft) * sx / 2;
    if (half > Math.min(490, W / 2 - 50) / fit + 1 || !Number.isFinite(sy)) {
      throw Error('口播字幕过长，请根据原声断句并校准起止点。「' + t + '」');
    }
    const base = Math.round((anchor.actualBoundingBoxAscent - anchor.actualBoundingBoxDescent) * .5 * sy);
    ctx.translate(-(m.actualBoundingBoxRight - m.actualBoundingBoxLeft) * sx * .5, base);
    ctx.scale(sx, sy);
    ctx.lineJoin = 'round';
    ctx.fillStyle = '#fff';
    if (highlight) {
      // Use one text run for the shadow, outline and fill, keeping the
      // original baseline, shaping and centring even on the accented line.
      const at = t.indexOf(highlight);
      if (at < 0) throw Error('重点词必须是这句字幕中的原词');
      const lo = ctx.measureText(t.slice(0, at)).width / m.width;
      const hi = ctx.measureText(t.slice(0, at + highlight.length)).width / m.width;
      const ink = ctx.createLinearGradient(0, 0, m.width, 0);
      ink.addColorStop(0, '#fff');
      ink.addColorStop(lo, '#fff');
      ink.addColorStop(lo, '#ffda69');
      ink.addColorStop(hi, '#ffda69');
      if (hi < 1) {
        ink.addColorStop(hi, '#fff');
        ink.addColorStop(1, '#fff');
      }
      ctx.fillStyle = ink;
    }
    ctx.strokeStyle = 'rgba(0,0,0,.72)';
    ctx.lineWidth = 2.2;
    ctx.shadowColor = 'rgba(0,0,0,.85)';
    ctx.shadowOffsetX = 3.4 * scale * fit;
    ctx.shadowOffsetY = 5 * scale * fit;
    ctx.shadowBlur = 8 * scale * fit;
    ctx.fillText(t, 0, 0);
    ctx.shadowColor = 'transparent';
    ctx.strokeText(t, 0, 0);
    ctx.fillText(t, 0, 0);
    ctx.restore();
  }
  if (!enabled) return speech;

  const footScale = scale * fit;
  const strip = document.createElement('canvas');
  strip.width = width;
  strip.height = Math.ceil(145 * footScale) + 10;
  const draw = strip.getContext('2d', {willReadFrequently: true});
  draw.textAlign = 'center';
  draw.textBaseline = 'middle';
  draw.font = '400 ' + (32 * footScale) + 'px "Songti SC","STSong","SimSun","Microsoft YaHei",Speech,serif';
  await document.fonts.load(draw.font, '医学科普');
  draw.fillStyle = 'rgba(255,255,255,.5)';
  function lettering(y) {
    draw.clearRect(0, 0, width, strip.height);
    draw.fillText('医学科普，仅供参考', width / 2, y - 43.5 * footScale);
    draw.fillText('如有不适请及时线下就医', width / 2, y);
  }
  // Locate the last visible non-shadow pixel with room below it, then shift
  // the uncut glyphs onto the last row. Do not clip the text to force a match.
  const probe = Math.round(strip.height * .67);
  lettering(probe);
  const buf = draw.getImageData(0, 0, width, strip.height).data;
  let end = buf.length - 1;
  while (end >= 0 && !buf[end]) end -= 4;
  if (end < 0) throw Error('未画出医疗提示，请检查字体');
  const footY = height - 1 - Math.floor(end / (width * 4)) + probe;
  return function paintText(t, y, highlight) {
    ctx.save();
    const grad = ctx.createLinearGradient(0, 1688, 0, 1874);
    grad.addColorStop(0, 'rgba(18,24,32,0)');
    grad.addColorStop(1, 'rgba(18,24,32,.47)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 1688, W, 232);
    ctx.restore();
    ctx.save();
    ctx.resetTransform();
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = '400 ' + (32 * footScale) + 'px "Songti SC","STSong","SimSun","Microsoft YaHei",Speech,serif';
    ctx.shadowColor = 'rgba(12,19,25,.45)';
    ctx.shadowOffsetY = footScale;
    ctx.shadowBlur = 4 * footScale;
    ctx.fillStyle = 'rgba(255,255,255,.5)';
    ctx.fillText('医学科普，仅供参考', width / 2, footY - 43.5 * footScale);
    ctx.fillText('如有不适请及时线下就医', width / 2, footY);
    ctx.restore();
    speech(t, y, highlight);
  };
};
