'use strict';
/* The winter dress: a garland down both sides, falling snow, and snow lying on the bottom bar, the cards and the main buttons.
   It only adds decoration on top of the usual look and puts itself on and off by the date: 1 December – 15 January, every year.
   Runs after app.js and uses its h() and `content`. The styles are in the "winter" part of style.css. */
const isWinter=(d=new Date())=>{const k=(d.getMonth()+1)*100+d.getDate();return k>=1201||k<=115};

if(isWinter())(()=>{
  const NS='http://www.w3.org/2000/svg',CELL=25;           // CELL is the page grid of field() in app.js
  const svg=(cls,w,ht,inner)=>{const s=document.createElementNS(NS,'svg');s.setAttribute('class',cls);s.setAttribute('width',w);s.setAttribute('height',ht);s.setAttribute('aria-hidden','true');s.innerHTML=inner;return s};
  const path=(d,attrs)=>`<path d="${d}" ${attrs}/>`,num=n=>+n.toFixed(2);
  const random=s=>()=>{s=s+0x6D2B79F5|0;let t=Math.imul(s^s>>>15,1|s);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296};
  /* any shape laid on a fine square grid: rows of the cells whose centre is inside */
  function raster(inside,x0,y0,x1,y1,P){
    let d='';const X0=Math.floor(x0/P),X1=Math.ceil(x1/P),Y1=Math.ceil(y1/P);
    for(let r=Math.floor(y0/P);r<Y1;r++)for(let c=X0,from=null;c<=X1;c++){
      const on=c<X1&&inside((c+.5)*P,(r+.5)*P);
      if(on)from??=c;else if(from!==null){d+=`M${num(from*P)} ${num(r*P)}h${num((c-from)*P)}v${num(P)}h${num((from-c)*P)}z`;from=null}
    }
    return d;
  }

  /* ---------- garland: one winding pixel wire with small lamps on it; x is counted from the screen's edge ---------- */
  function garland(H,phase){
    const P=1.5,C=2,tuck=y=>{const k=Math.max(0,Math.min(1,(y-92)/36));return 1-k*k*(3-2*k)};   // C is a cell of the wire; tuck is 1 beside the heading: closer to the edge there
    const col=y=>Math.round((2.5-tuck(y))*(1+Math.sin(y/19+phase)));
    let d='',last=col(0);
    for(let r=0;r<H/C;r++){const c=col(r*C),a=Math.min(c,last);d+=`M${a*C} ${r*C}h${(Math.abs(c-last)+1)*C}v${C}H${a*C}z`;last=c}
    const lamp=y0=>{
      const x=(Math.round(Math.max(4.6,Math.min(9.8,col(y0)*C+C/2))/P-.5)+.5)*P,y=Math.round(y0/P)*P;   // kept between the edge and the text
      const lay=f=>raster((X,Y)=>f(Math.abs(X-x),Y-y),x-12,y-6,x+12,y+18,P),disc=R=>lay((a,b)=>Math.hypot(a,b-5.2)<R);
      const glass=lay((a,b)=>b>1.5&&b<10.5&&a<(b<3||b>9?1.6:3.1)),socket=lay((a,b)=>b>-1.5&&b<1.5&&a<1.6);
      return path(disc(9.5),'fill="currentColor" fill-opacity=".13"')+path(disc(6.8),'fill="currentColor" fill-opacity=".24"')+path(socket+glass,'stroke="#000" stroke-width="1.6"')+
        path(socket,'fill="#55643c"')+path(glass,'fill="currentColor"')+path(`M${num(x-P*1.5)} ${y+P*2}h${P}v${P*2}h${-P}z`,'fill="#fff" fill-opacity=".85"');
    };
    const groups=['','','',''],GAP=[33,51,39,57,30,45];   // the lamps of one group change colour together; uneven gaps put them at different depths of the bends
    for(let y=20+phase*9,i=0;y<H-14;y+=GAP[(i+(phase>1?2:0))%6],i++)groups[i%4]+=lamp(y);
    return path(d,`transform="translate(0 ${C})"`)+path(d,'fill="#6c8a35"')+groups.map((g,i)=>`<g class="lamps g${i}">${g}</g>`).join('');
  }

  /* ---------- falling snow: a layer holds the same flakes twice and slides by exactly one screen, so the loop has no seam ---------- */
  function snowfall(W,H){
    return [[22,4/3,33,.55,11],[13,2,24,.7,9],[4,7/3,18,.8,8]].map(([per,p,sec,strength,sway],k)=>{
      const q=random(77+k*13),n=Math.round(per*Math.min(3,W*H/(390*780)));let sides='',middle='';
      for(let i=0;i<n;i++){
        const x=Math.round(q()*W/p)*p,y=(i+q())/n*H,off=Math.abs(x/W*2-1);let d='';
        for(const Y of [y,y+H]){const v=Math.round(Y/p)*p;d+=p>1.8&&i%2?`M${x} ${v-p}h${p}v${p}h${p}v${p}h${-p}v${p}h${-p}v${-p}h${-p}v${-p}h${p}z`:`M${x} ${v}h${p}v${p}h${-p}z`}
        if(off>.72)sides+=d;else middle+=d;      // paler in the middle, where people read
      }
      const layer=svg('fall',W,2*H,path(sides,'')+path(middle,'fill-opacity=".55"'));
      layer.style.cssText=`opacity:${strength};animation-duration:${Math.round(sec*H/780)}s;animation-timing-function:steps(${Math.round(H/3)})`;
      return h('div',{class:'sway',style:`animation-duration:${sway}s`},layer);
    });
  }

  /* cells of the page grid drifted over at the very bottom */
  function drift(W){
    const q=random(4),d=['','',''],rows=5;
    for(let c=0;c<Math.ceil(W/CELL);c++){const top=1.2+2.2*Math.abs((c+.5)*CELL/W*2-1)**1.5+q()*.9;
      for(let r=0;r<rows&&top-r>0;r++)d[top-r>2?2:top-r>1?1:0]+=`M${c*CELL+1} ${(rows-1-r)*CELL+1}h24v24h-24z`}
    return svg('drift',W,rows*CELL,d.map((x,i)=>path(x,`fill="#dfeef6" fill-opacity="${[.1,.2,.32][i]}"`)).join(''));
  }

  const back=h('div',{id:'winter','aria-hidden':'true'}),front=h('div',{id:'snow','aria-hidden':'true'});
  document.documentElement.append(back,front);   // outside <body>, like #field: its zoom would blur the pixels
  let W=0,H=0,drifted;
  function fit(){
    const w=innerWidth,ht=innerHeight;
    if(w!==W||ht>H){       // a keyboard only makes the window shorter: nothing to redraw then
      H=w===W?Math.max(H,ht):ht;W=w;
      drifted=drift(W);back.replaceChildren(drifted,svg('garland',46,H,garland(H,.2)),svg('garland right',46,H,garland(H,2)));
      front.replaceChildren(...snowfall(W,H));front.style.setProperty('--fall',H+'px');
    }
    drifted.style.top=(Math.ceil(ht/CELL)-5)*CELL+'px';   // on the grid's own rows
  }
  fit();
  let later=0;addEventListener('resize',()=>{cancelAnimationFrame(later);later=requestAnimationFrame(fit)});

  /* ---------- snow lying on the top edge of a rounded box: follows the corners and thins out to nothing ---------- */
  function lying(w,r,{over,under,from,drip=0,seed}){
    const P=2/.9,a0=from*Math.PI/180,arc=r*(Math.PI/2-a0),L=arc*2+w-2*r,N=Math.max(10,Math.round(L/5)),top=[],low=[];
    const lump=(i,k,p)=>{const t=i/k+p,a=Math.floor(t),e=t-a,at=n=>{const v=Math.sin(n*91.7+seed*13.3+p*57)*43758.5;return v-Math.floor(v)};return at(a)+(at(a+1)-at(a))*e*e*(3-2*e)};
    for(let i=0;i<=N;i++){
      const s=i/N*L,left=s<arc;let x=r+s-arc,y=0,nx=0,ny=-1;
      if(left||s>L-arc){const t=a0+(left?s:L-s)/r;nx=Math.cos(t)*(left?-1:1);ny=-Math.sin(t);x=(left?r:w-r)+nx*r;y=r+ny*r}
      const e=Math.min(1,Math.min(s,L-s)/Math.min(26,L/4)),o=over*Math.sqrt(e)*(.545+.85*lump(i,3.4,.3)),u=e*(under*(.135+1.71*lump(i,2.6,.8))+drip*([0,0,.55,1,.55][i%9]||0));
      top.push([x+nx*o,y+ny*o]);low.push([x-nx*u,y-ny*u]);
    }
    const p=[...top,...low.reverse()];
    const d=raster((x,y)=>{let on=false;for(let i=0,j=p.length-1;i<p.length;j=i++){const[a,b]=p[i],[c,e]=p[j];if(b>y!==e>y&&x<(c-a)*(y-b)/(e-b)+a)on=!on}return on},-9,-14,w+9,r+4,P);
    return path(d,`transform="translate(0 ${num(P)})" fill-opacity=".5"`)+path(d,'fill="#f7fbfd"');
  }
  const PLACES=[
    ['nav',{over:6,under:3.4,drip:4,from:16,seed:8}],
    ['#content .card.glass',{over:5,under:3,drip:3,from:22,seed:17}],
    ['#content .btn.lime:not(.sm)',{over:5.4,under:3.4,from:30,seed:6}],
    ['#content .act.big .c',{over:4.6,under:3.2,from:40,seed:6}]];
  const drawn=new WeakMap();   // element -> width its snow was drawn for
  function cover(el,look,i){
    const st=getComputedStyle(el),w=Math.round(parseFloat(st.width)*2)/2,tall=parseFloat(st.height);
    if(!(w>40&&tall>20))return;
    let cap=el.querySelector(':scope>.snowcap');
    if(cap&&drawn.get(el)===w)return;
    drawn.set(el,w);cap?.remove();
    const r=Math.min(parseFloat(st.borderTopLeftRadius)||0,w/2,tall/2);
    cap=svg('snowcap',w,Math.ceil(r)+6,lying(w,r,{...look,seed:look.seed+i*3}));
    cap.style.cssText=`left:-${st.borderLeftWidth};top:-${st.borderTopWidth}`;el.append(cap);
  }
  const sizes=new ResizeObserver(dress);
  function dress(){
    for(const [sel,look] of PLACES)document.querySelectorAll(sel).forEach((el,i)=>{sizes.observe(el);cover(el,look,i)});
  }
  dress();
  // screens are rebuilt all the time; this runs before the browser paints, so the snow never blinks
  new MutationObserver(dress).observe(content,{childList:true,subtree:true});
})();
