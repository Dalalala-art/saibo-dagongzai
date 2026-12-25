// Seekable sketch marks. Geometry, pressure and paper tooth stay anchored to the drawing.
(() => {
  const W=720,H=840, graph='#443b35', paper='#f4eee3';
  const clamp=v=>Math.max(0,Math.min(1,v)), mix=(a,b,k)=>a+(b-a)*k;
  const ease=x=>{x=clamp(x);return x*x*(3-2*x)};
  function generator(seed) {
    return ()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296};
  }
  function hash(s) {
    let n=2166136261;
    for(const ch of s)n=Math.imul(n^ch.charCodeAt(0),16777619);
    return n>>>0;
  }
  function buffer(w,h){const c=document.createElement('canvas');c.width=w;c.height=h;return c}
  const cache=new WeakMap(), inkGlyphs=new Map();
  let grain;
  function paperTooth(c){
    if(!grain){
      grain=buffer(384,384);
      const d=grain.getContext('2d'), im=d.createImageData(384,384), rnd=generator(532971);
      for(let y=0;y<384;y++)for(let x=0;x<384;x++){
        const i=(y*384+x)*4, v=(rnd()+rnd()-1)*14+1.6*Math.cos(x*Math.PI/64)*Math.sin(y*Math.PI/48);
        im.data[i]=244+v;im.data[i+1]=238+v;im.data[i+2]=227+v;im.data[i+3]=255;
      }
      d.putImageData(im,0,0);
      for(let k=0;k<600;k++){
        const x=rnd()*384,y=rnd()*384;
        d.strokeStyle='rgba(117,102,80,.045)';d.lineWidth=.65;d.beginPath();d.moveTo(x,y);d.lineTo(x+1+rnd()*2,y+rnd());d.stroke();
      }
    }
    c.save();c.fillStyle=c.createPattern(grain,'repeat');c.scale(.62,.62);c.fillRect(-6000,-6000,14000,14000);c.restore();
  }
  function samplePath(d) {
    const p=document.createElementNS('http://www.w3.org/2000/svg','path');p.setAttribute('d',d);
    const length=p.getTotalLength(),count=Math.max(2,Math.ceil(length/1.1)),pts=[];
    for(let i=0;i<=count;i++){const a=p.getPointAtLength(length*i/count);pts.push([a.x,a.y])}
    return pts;
  }
  function bounds(pts,margin=5){
    let l=Infinity,t=Infinity,r=-Infinity,b=-Infinity;
    for(const [x,y] of pts){l=Math.min(l,x);r=Math.max(r,x);t=Math.min(t,y);b=Math.max(b,y)}
    l=Math.floor(l-margin);t=Math.floor(t-margin);return {l,t,r:Math.ceil(r+margin),b:Math.ceil(b+margin)};
  }
  function startTile(q){
    const sprite=buffer(Math.max(1,(q.r-q.l)*2),Math.max(1,(q.b-q.t)*2));
    const c=sprite.getContext('2d');c.scale(2,2);c.translate(-q.l,-q.t);return {sprite,c};
  }
  function drawTile(c,sp,q){c.drawImage(sp,q.l,q.t,q.r-q.l,q.b-q.t)}
  function buildLine(m){
    const pts=samplePath(m.d),w=m.w||3.3,q=bounds(pts,w+4),{sprite,c}=startTile(q),rnd=generator(hash(m.d));
    const seeds=pts.map(([x,y],i)=>{
      const j=Math.min(i+1,pts.length-1),k=Math.max(i-1,0),dx=pts[j][0]-pts[k][0],dy=pts[j][1]-pts[k][1],ll=Math.hypot(dx,dy)||1;
      const offset=.35*Math.sin(i/21+.71)+.22*Math.sin(i/8+.37);
      const pressure=(.73+.12*Math.sin(i/23)+.10*Math.sin(i/9))*(.4+.6*Math.min(1,(i+2)/7,(pts.length-i+1)/7));
      const xx=x-offset*dy/ll,yy=y+offset*dx/ll, stamps=[];
      for(let n=0;n<9;n++){const off=(rnd()*2-1)*w*pressure*.63;stamps.push([xx-off*dy/ll+(rnd()-.5),yy+off*dx/ll+(rnd()-.5),.28+.75*rnd(),.18+.56*rnd()])}
      return {x:xx,y:yy,dots:stamps};
    });
    function ink(ctx,n){
      ctx.save();ctx.fillStyle=m.color||graph;
      for(let i=0;i<n;i++){
        const s=seeds[i];
        for(const [x,y,r,a] of s.dots){ctx.globalAlpha=a*(m.opacity??1);ctx.fillRect(x,y,r,r*.8)}
      }
      ctx.restore()
    }
    ink(c,seeds.length);
    return {render(ctx,u){if(u>=1)drawTile(ctx,sprite,q);else ink(ctx,Math.ceil(seeds.length*u))},
      tip(u){const s=seeds[Math.min(seeds.length-1,Math.floor(u*(seeds.length-1)))];return [s.x,s.y]}};
  }
  function buildFill(m){
    const pts=samplePath(m.d),offX=m.dx??6,offY=m.dy??6,q=bounds(pts,Math.max(Math.abs(offX),Math.abs(offY))+5);
    const {sprite,c}=startTile(q),poly=new Path2D(m.d),rnd=generator(hash(m.d+'fill'));
    c.save();c.translate(offX,offY);c.fillStyle=m.color||'#9ebcc1';c.globalAlpha=m.opacity??.72;c.fill(poly,'evenodd');
    // Small dry gaps on the contour and chalk flecks in the fill, fixed over time.
    c.globalCompositeOperation='destination-out';
    for(let i=0;i<pts.length;i+=2){const [x,y]=pts[i];c.globalAlpha=.18+.44*rnd();c.fillRect(x-1+rnd()*2,y-1+rnd()*2,1+rnd()*1.8,1+rnd())}
    for(let i=0;i<(q.r-q.l)*(q.b-q.t)*.033;i++){const x=mix(q.l,q.r,rnd()),y=mix(q.t,q.b,rnd());c.globalAlpha=.13+.35*rnd();c.fillRect(x,y,.3+rnd()*1.2,.3+rnd()*.7)}
    c.restore();
    const row=9,rows=Math.ceil((q.b-q.t)/row),span=q.r-q.l;
    const tip=u=>{const n=Math.min(rows-.00001,rows*u),idx=Math.floor(n),p=n-idx;return [q.l+(idx%2?1-p:p)*span,q.t+idx*row+row/2]};
    return {render(ctx,u){ctx.save();ctx.globalCompositeOperation='multiply';u*=m.stop??1;
        if(u<1){const n=u*rows,j=Math.floor(n),p=n-j;ctx.beginPath();ctx.rect(q.l,q.t,span,j*row+.5);
          const x=j%2?q.r-span*p:q.l;ctx.rect(x,q.t+j*row,span*p,row);ctx.clip()}
        drawTile(ctx,sprite,q);ctx.restore()},tip:u=>tip(u*(m.stop??1))};
  }
  // Thin a rendered kai-style glyph to a one-pixel pencil route. The original
  // glyph's alpha clips the revealing brush, preserving counters and terminals.
  function glyph(char){
    if(inkGlyphs.has(char))return inkGlyphs.get(char);
    const N=72,c=buffer(N,N),ctx=c.getContext('2d',{willReadFrequently:true}),used=new Uint8Array(N*N),nbr=[-N,-N+1,1,N+1,N,N-1,-1,-N-1];
    ctx.font='60px "Kaiti SC","STKaiti","BiauKai","Songti SC","KaiTi","SimSun","Microsoft YaHei",Speech,serif';ctx.textAlign='center';ctx.fillText(char,N/2,58);
    const px=ctx.getImageData(0,0,N,N).data;
    for(let i=0;i<used.length;i++)used[i]=px[4*i+3]>55;
    for(let round=0;round<25;round++){
      let change=0;
      for(let pass=0;pass<2;pass++){
        const remove=[];
        for(let i=N+1;i<N*(N-1)-1;i++){
          if(!used[i])continue;
          const p=nbr.map(o=>used[i+o]);const count=p.reduce((s,x)=>s+x,0);
          if(count<2||count>6)continue;
          let trans=0;for(let j=0;j<8;j++)if(!p[j]&&p[(j+1)%8])trans++;
          if(trans!==1)continue;
          if(pass===0?(p[0]*p[2]*p[4]||p[2]*p[4]*p[6]):(p[0]*p[2]*p[6]||p[0]*p[4]*p[6]))continue;
          remove.push(i);
        }
        for(const id of remove)used[id]=0;change+=remove.length;
      }
      if(!change)break;
    }
    const cells=new Set();
    for(let i=0;i<used.length;i++)if(used[i])cells.add(i);
    const points=[];
    while(cells.size){
      let pos,score=Infinity;
      for(const i of cells){
        const endpoints=nbr.filter(o=>cells.has(i+o)).length<2;
        const priority=(endpoints?0:130)+(i%N)*.48+Math.floor(i/N);
        if(priority<score){pos=i;score=priority}
      }
      let previous=pos;
      while(cells.has(pos)){
        cells.delete(pos);const x=pos%N,y=Math.floor(pos/N);points.push([x,y]);
        const next=nbr.map(o=>pos+o).filter(i=>cells.has(i));
        if(!next.length)break;
        const dx=x-(previous%N),dy=y-Math.floor(previous/N);
        next.sort((a,b)=>{function s(i){return ((i%N)-x)*(dx+.35)+(Math.floor(i/N)-y)*(dy+.45)}return s(b)-s(a)});
        previous=pos;pos=next[0]
      }
    }
    const g={c,points,N};inkGlyphs.set(char,g);return g;
  }
  function buildText(m){
    const size=m.size||40,chars=Array.from(m.text||''),glys=chars.map(glyph);
    const total=glys.reduce((a,b)=>a+Math.max(1,b.points.length),0),s=size/60;
    let x0=m.x||0;const width=chars.length*size;
    if(m.align==='center')x0-=width/2;if(m.align==='right')x0-=width;
    const y=m.y||0;
    const tiles=glys.map((v,i)=>{
      const layer=buffer(72,72),ctx=layer.getContext('2d');ctx.drawImage(v.c,0,0);ctx.globalCompositeOperation='source-in';ctx.fillStyle=m.color||graph;ctx.fillRect(0,0,72,72);
      const rng=generator(hash(chars[i]));ctx.globalCompositeOperation='destination-out';
      for(let j=0;j<530;j++){ctx.fillStyle='rgba(0,0,0,'+(rng()*.48)+')';ctx.fillRect(rng()*72,rng()*72,.3+rng(),.25+rng()*.5)}
      return layer;
    });
    const tmp=buffer(72,72),ct=tmp.getContext('2d');
    function place(i,pt){return [x0+i*size+(pt[0]-6)*s,y+(pt[1]-58)*s]}
    return {render(ctx,u){
      let budget=Math.ceil(total*u);
      ctx.save();ctx.globalAlpha*=m.opacity??1;
      for(let i=0;i<glys.length;i++){
        const gg=glys[i],n=Math.max(1,gg.points.length),pos=place(i,[0,0]);
        if(budget>=n)ctx.drawImage(tiles[i],pos[0],pos[1],72*s,72*s);
        else if(budget>0){
          ct.clearRect(0,0,72,72);ct.globalCompositeOperation='source-over';ct.fillStyle='black';ct.beginPath();
          for(let j=0;j<budget&&j<gg.points.length;j++){
            const [x,y]=gg.points[j];ct.moveTo(x+4.1,y);ct.arc(x,y,4.1,0,Math.PI*2);
          }ct.fill();ct.globalCompositeOperation='source-in';ct.drawImage(tiles[i],0,0);
          ctx.drawImage(tmp,pos[0],pos[1],72*s,72*s);break;
        }else break;budget-=n;
      }ctx.restore();
    },tip(u){let n=Math.max(0,Math.floor(u*total)-1);for(let i=0;i<glys.length;i++){
      const pts=glys[i].points;if(n<pts.length)return place(i,pts[n]);n-=Math.max(1,pts.length);
    }return [x0+width,y]}};
  }
  function material(m){
    let s=cache.get(m);if(!s){s=m.kind==='fill'?buildFill(m):m.kind==='text'?buildText(m):buildLine(m);cache.set(m,s)}return s;
  }
  function view(keys,t){
    if(!keys?.length)return [360,420,1,0];
    if(t<=keys[0][0])return keys[0].slice(1);
    let i=0;while(i+1<keys.length&&keys[i+1][0]<=t)i++;
    if(i===keys.length-1)return keys[i].slice(1);
    const a=keys[i],b=keys[i+1],u=ease((t-a[0])/(b[0]-a[0]));
    return [1,2,3,4].map((k)=>mix(a[k]||0,b[k]||0,u));
  }
  function stylus(c,point,lift,alpha){
    if(alpha<.01)return;
    c.save();c.translate(point[0],point[1]);c.rotate(-.68);c.globalAlpha=alpha;
    c.shadowColor='rgba(55,61,64,.24)';c.shadowBlur=4+lift*5;c.shadowOffsetX=4+lift*3;c.shadowOffsetY=6+lift*3;
    const silver=c.createLinearGradient(-4,0,5,0);
    silver.addColorStop(0,'#a6adaf');silver.addColorStop(.32,'#fffefa');silver.addColorStop(.65,'#eeeae0');silver.addColorStop(1,'#adb2b0');
    c.beginPath();c.roundRect(-5.2,-105,10.4,87,4);c.fillStyle=silver;c.fill();
    c.shadowColor='transparent';c.beginPath();c.moveTo(-5.2,-21);c.lineTo(5.2,-21);c.lineTo(2,-4);c.lineTo(0,0);c.lineTo(-1.7,-4);c.closePath();c.fillStyle='#f4efe5';c.fill();c.strokeStyle='#827f77';c.lineWidth=.85;c.stroke();
    c.fillStyle='#514a42';c.beginPath();c.moveTo(-1.8,-4);c.lineTo(1.8,-4);c.lineTo(0,.3);c.closePath();c.fill();c.restore();
  }
  function textVisibility(m,cam){
    if(m.kind!=='text')return 1;
    const size=m.size||40,width=Array.from(m.text||'').length*size;
    let left=m.x||0;
    if(m.align==='center')left-=width/2;if(m.align==='right')left-=width;
    const angle=(cam[3]||0)*Math.PI/180,cs=Math.cos(angle),sn=Math.sin(angle);
    let margin=Infinity;
    for(const x of [left,left+width])for(const y of [(m.y||0)-size*.94,(m.y||0)+size*.14]){
      const dx=(x-cam[0])*cam[2],dy=(y-cam[1])*cam[2];
      const sx=W/2+cs*dx-sn*dy,sy=H/2+sn*dx+cs*dy;
      margin=Math.min(margin,sx,sy,W-sx,H-sy);
    }
    return ease((margin+2)/23);
  }
  const interp=(m,t)=>clamp((t-(m.t??0))/Math.max(.001,m.dur??.4));
  window.paintTablet=function(canvas,t,shot){
    const ctx=canvas.getContext('2d'),marks=shot.marks||[],cam=view(shot.camera,t);
    ctx.save();ctx.setTransform(canvas.width/W,0,0,canvas.height/H,0,0);ctx.fillStyle=paper;ctx.fillRect(0,0,W,H);
    ctx.translate(W/2,H/2);ctx.rotate((cam[3]||0)*Math.PI/180);ctx.scale(cam[2],cam[2]);ctx.translate(-cam[0],-cam[1]);paperTooth(ctx);
    let active=null,prev=null,next=null;
    for(const m of marks){
      const a=m.t??0,b=a+(m.dur??.4);
      if(t>=a&&t<b&&(!active||a>active.t))active=m;
      if(t>=b&&(!prev||b>prev.t+prev.dur))prev=m;
      if(t<a&&(!next||a<next.t))next=m;
    }
    for(const layer of ['fill','line','text']){
      for(const m of marks)if((m.kind||'line')===layer&&t>=m.t){
        const alpha=textVisibility(m,cam);
        if(alpha<=0)continue;
        ctx.save();ctx.globalAlpha*=alpha;material(m).render(ctx,interp(m,t));ctx.restore();
      }
    }
    if(active){stylus(ctx,material(active).tip(interp(active,t)),0,textVisibility(active,cam))}
    else if(prev&&next){
      const end=prev.t+prev.dur,gap=next.t-end,u=clamp((t-end)/Math.max(.001,gap));
      const p=material(prev).tip(1),q=material(next).tip(0),arc=Math.sin(Math.PI*u);
      const alpha=gap<.7?1:Math.max(1-clamp((t-end)/.20),1-clamp((next.t-t)/.20));
      stylus(ctx,[mix(p[0],q[0],ease(u)),mix(p[1],q[1],ease(u))-arc*22],arc,alpha)
    }else if(prev){const dt=t-prev.t-prev.dur;stylus(ctx,material(prev).tip(1),clamp(dt/.20),1-clamp(dt/.20))}
    ctx.restore();
  };
})();
