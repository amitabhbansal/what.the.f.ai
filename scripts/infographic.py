"""Motion-graphic b-roll: maps, charts and true-scale comparisons rendered by HyperFrames into a clip.

A scene asks for one in its spec (one of "map" / "chart" / "scale" / "timeline"); make_clips writes it as gen/NN.broll.mp4.

  map:   {"to": [lon, lat, zoom], "from": [lon, lat, zoom]?, "highlight": ["Brazil"], "pins": [{"at": [lon, lat],
          "label": "Point Nemo"}], "route": [[lon, lat], ...], "ring": {"at": [lon, lat], "km": 2688}}
         zoom 1 = whole globe; the camera flies from → to along the great circle while zooming.
  chart: {"bars": [{"label": "Hurricane", "value": 250}, ...], "unit": "km/h", "log": false}
  scale: {"items": [{"label": "You", "m": 1.75, "draw": "an adult man standing"}, {"label": "Blue whale", "len": 30,
          "draw": "a blue whale"}, ...]}  m = height, len = length (side view);
         the camera starts on the first item and pulls back until the biggest one fits.
  timeline: {"events": [{"label": "Titanoboa", "ago": 60e6}, {"label": "You", "ago": 0}], "focus": "Titanoboa"}
         a log-ish deep-time ruler zooms out from today until the focus event is revealed.

Every kind can carry "title" (top label). Drawing is a pure function of time (seek-safe, deterministic).
CLI: python scripts/infographic.py <kind> '<json>' out.mp4 [seconds]
"""
from html import escape as _esc
import json
import pathlib
import shutil
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
NM = ROOT / "node_modules"
sys.path.insert(0, str(ROOT / "scripts"))
import brandkit
BRAND = brandkit.load()
ACCENT = BRAND.get("accent") or "#FFD400"
KINDS = ("map", "chart", "scale", "timeline")
ASSET_DIR = ROOT / "assets" / "infographic"
EARTH_TEXTURE = ASSET_DIR / "world.topo.bathy.200412.3x5400x2700.jpg"
MACROSTRAT_PERIODS = ASSET_DIR / "macrostrat_periods.json"

HEAD = """<!doctype html><html lang="en" data-resolution="portrait"><head><meta charset="UTF-8" />
<meta name="viewport" content="width=1080, height=1920" />
<script src="vendor/gsap.min.js"></script>__LIBS__
<style>
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:1080px;height:1920px;overflow:hidden;background:#05070d}
#root{position:relative;width:1080px;height:1920px;overflow:hidden;font-family:"Montserrat","Inter",system-ui,sans-serif}
#cv{position:absolute;inset:0;width:1080px;height:1920px}
#title{position:absolute;left:70px;right:70px;top:250px;text-align:center;color:#fff;font-weight:900;font-size:64px;
  line-height:1.05;text-transform:uppercase;letter-spacing:-.01em;text-shadow:0 6px 24px rgba(0,0,0,.6)}
#title b{color:__ACC__}
</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="__DUR__" data-width="1080" data-height="1920">
<canvas id="cv" class="clip" width="1080" height="1920" data-start="0" data-duration="__DUR__" data-track-index="0"></canvas>
__BODY__
<div id="title" class="clip" data-start="0" data-duration="__DUR__" data-track-index="5">__TITLE__</div>
<div aria-hidden="true" style="position:absolute;left:-9999px;top:0;font-family:Montserrat"><b style="font-weight:700">Aa1</b><b style="font-weight:800">Aa1</b><b style="font-weight:900">Aa1</b></div>
</div>
<script>
const DUR=__DUR__, ACC="__ACC__", S=__SPEC__;
const cv=document.getElementById("cv"), ctx=cv.getContext("2d");
const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
const ease=t=>t<.5?4*t*t*t:1-Math.pow(-2*t+2,3)/2;            // cubic in-out
const out=t=>1-Math.pow(1-t,3);
const seg=(t,a,b)=>clamp((t-a)/(b-a));
function pill(x,y,text,size,bg,fg,a){
  ctx.save();ctx.globalAlpha=a;ctx.font=`900 ${size}px Montserrat, Inter, sans-serif`;
  const w=ctx.measureText(text).width+size*1.1,h=size*1.6;x=clamp(x-w/2,30,1050-w);
  ctx.fillStyle=bg;ctx.beginPath();ctx.roundRect(x,y-h/2,w,h,h/2);ctx.fill();
  ctx.fillStyle=fg;ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillText(text,x+w/2,y+2);ctx.restore();
}
__DRAW__
const D={t:0},tl=gsap.timeline({paused:true});
tl.to(D,{t:DUR,duration:DUR,ease:"none",onUpdate:()=>draw(D.t)},0);
tl.fromTo("#title",{opacity:0,y:-30},{opacity:1,y:0,duration:.5,ease:"power3.out"},.15);
window.__timelines=window.__timelines||{};window.__timelines["main"]=tl;
window.addEventListener("hf-seek",e=>draw(e.detail.time));
draw(0);
</script></body></html>"""

MAP = r"""
const world=topojson.feature(TOPO,TOPO.objects.countries), borders=topojson.mesh(TOPO,TOPO.objects.countries,(a,b)=>a!==b);
const HL=new Set((S.highlight||[]).map(s=>s.toLowerCase()));
const hl=world.features.filter(f=>HL.has((f.properties.name||"").toLowerCase()));
const to=S.to||[0,0,1], from=S.from||[to[0]-70,Math.max(-50,Math.min(50,to[1]*.3)),1];
const R0=430, CX=540, CY=1000, grat=d3.geoGraticule10(), VECTOR=S.style==="vector";
const proj=d3.geoOrthographic().translate([CX,CY]).clipAngle(90).precision(.3);
const path=d3.geoPath(proj,ctx), gi=d3.geoInterpolate([from[0],from[1]],[to[0],to[1]]);
const FLY=Math.min(DUR*.55,3.2);
const earthImg=document.getElementById("earthTexture");
const earth=document.createElement("canvas"), ectx=earth.getContext("2d",{willReadFrequently:true});
const globe=document.createElement("canvas"), gctx=globe.getContext("2d");
const GW=1080, GH=1920; globe.width=GW; globe.height=GH;
let earthData=null, outImg=null;
function prepEarth(){if(VECTOR||earthData||!earthImg||!earthImg.complete||!earthImg.naturalWidth)return;earth.width=Math.min(5400,earthImg.naturalWidth);earth.height=Math.round(earth.width/2);ectx.drawImage(earthImg,0,0,earth.width,earth.height);earthData=ectx.getImageData(0,0,earth.width,earth.height);}
function renderEarth(R,c){prepEarth();if(!earthData)return false;
  if(!outImg)outImg=gctx.createImageData(GW,GH);
  const od=outImg.data, id=earthData.data, ew=earth.width, eh=earth.height, D=Math.PI/180;
  const l0=c[0]*D, p0=c[1]*D, sp0=Math.sin(p0), cp0=Math.cos(p0);
  const x0=Math.max(0,Math.floor(CX-R)), x1=Math.min(GW,Math.ceil(CX+R)), y0=Math.max(0,Math.floor(CY-R)), y1=Math.min(GH,Math.ceil(CY+R));
  od.fill(0);
  for(let y=y0;y<y1;y++){const ny=(CY-y-.5)/R;
    for(let x=x0;x<x1;x++){const nx=(x+.5-CX)/R, rr=nx*nx+ny*ny; if(rr>1)continue;
      const rho=Math.sqrt(rr), sc=rho, cc=Math.sqrt(1-rr);
      const lat=rho?Math.asin(cc*sp0+ny*sc*cp0/rho):p0;
      const lon=l0+Math.atan2(nx*sc,rho*cc*cp0-ny*sc*sp0);
      let u=(lon/D+180)/360; u-=Math.floor(u);
      const fx=u*ew-.5, fy=Math.min(eh-1.001,Math.max(0,(90-lat/D)/180*eh-.5));
      let ix=Math.floor(fx); const ax=fx-ix; ix=(ix+ew)%ew; const ix2=(ix+1)%ew;
      const iy=Math.floor(fy), ay=fy-iy, iy2=Math.min(eh-1,iy+1);
      const a=(iy*ew+ix)*4, b=(iy*ew+ix2)*4, e=(iy2*ew+ix)*4, f=(iy2*ew+ix2)*4, di=(y*GW+x)*4;
      for(let k=0;k<3;k++){od[di+k]=(id[a+k]*(1-ax)+id[b+k]*ax)*(1-ay)+(id[e+k]*(1-ax)+id[f+k]*ax)*ay;}
      od[di+3]=255;}}
  gctx.putImageData(outImg,0,0);return true;}
function draw(t){
  const k=ease(seg(t,.2,.2+FLY)), c=gi(k), z=from[2]*Math.pow(to[2]/from[2],k)*(1+.03*t/DUR), R=R0*z;
  proj.rotate([-c[0],-c[1]]).scale(R);
  const g=ctx.createRadialGradient(CX,CY-280,80,CX,CY,1320);g.addColorStop(0,"#17213a");g.addColorStop(1,"#03050a");
  ctx.fillStyle=g;ctx.fillRect(0,0,1080,1920);
  ctx.save();ctx.shadowColor="rgba(85,160,255,.55)";ctx.shadowBlur=90;ctx.beginPath();path({type:"Sphere"});ctx.fillStyle="rgba(35,118,210,.22)";ctx.fill();ctx.restore();
  if(VECTOR){
    ctx.beginPath();path(grat);ctx.strokeStyle="rgba(140,190,255,.10)";ctx.lineWidth=1.5;ctx.stroke();
    ctx.beginPath();path(world);ctx.fillStyle="#2f4f3c";ctx.fill();
  }else{
    ctx.save();ctx.beginPath();path({type:"Sphere"});ctx.clip();ctx.imageSmoothingEnabled=true;
    if(renderEarth(R,c)){ctx.drawImage(globe,0,0);
      const sh=ctx.createRadialGradient(CX-.24*R,CY-.36*R,R*.1,CX,CY,R*.98);
      sh.addColorStop(0,"rgba(255,255,255,.18)");sh.addColorStop(.55,"rgba(0,0,0,0)");sh.addColorStop(1,"rgba(0,0,0,.52)");ctx.fillStyle=sh;ctx.fillRect(0,0,1080,1920);
    }else{ctx.fillStyle="#12345f";ctx.fill();}
    ctx.restore();
    ctx.beginPath();path(grat);ctx.strokeStyle="rgba(255,255,255,.07)";ctx.lineWidth=1;ctx.stroke();
  }
  const hk=out(seg(t,.4+FLY*.8,.9+FLY*.8));
  if(hl.length&&hk>0){ctx.save();ctx.globalAlpha=.42*hk;ctx.beginPath();hl.forEach(f=>path(f));ctx.fillStyle=ACC;ctx.fill();ctx.restore();}
  ctx.beginPath();path(borders);ctx.strokeStyle=VECTOR?"rgba(255,255,255,.35)":"rgba(255,255,255,.30)";ctx.lineWidth=VECTOR?1.4:1.05;ctx.stroke();
  ctx.save();ctx.beginPath();path({type:"Sphere"});ctx.strokeStyle="rgba(170,215,255,.34)";ctx.lineWidth=2.5;ctx.stroke();ctx.restore();
  const t1=.3+FLY;
  if(S.ring){const rk=out(seg(t,t1,t1+1.2));if(rk>0){
    ctx.beginPath();path(d3.geoCircle().center(S.ring.at).radius(S.ring.km/111.2*rk)());
    ctx.fillStyle="rgba(255,255,255,.08)";ctx.fill();ctx.setLineDash([16,12]);ctx.strokeStyle=ACC;ctx.lineWidth=5;ctx.stroke();ctx.setLineDash([]);}}
  if(S.route&&S.route.length>1){const rk=seg(t,t1,t1+Math.min(2.2,DUR-t1-.4));if(rk>0){
    const pts=[];for(let i=0;i<S.route.length-1;i++){const f=d3.geoInterpolate(S.route[i],S.route[i+1]);for(let j=0;j<=40;j++)pts.push(f(j/40));}
    const n=Math.max(2,Math.round(pts.length*rk));
    ctx.beginPath();path({type:"LineString",coordinates:pts.slice(0,n)});ctx.strokeStyle=ACC;ctx.lineWidth=8;ctx.lineCap="round";ctx.stroke();
    const p=proj(pts[n-1]);if(p){ctx.beginPath();ctx.arc(p[0],p[1],14,0,7);ctx.fillStyle="#fff";ctx.fill();}}}
  (S.pins||[]).forEach((pn,i)=>{const pk=out(seg(t,t1+.25*i,t1+.25*i+.5));if(pk<=0)return;
    const vis=d3.geoDistance(pn.at,[c[0],c[1]])<Math.PI/2, p=proj(pn.at);if(!vis||!p)return;
    const pulse=(t*1.4+i*.3)%1;
    ctx.beginPath();ctx.arc(p[0],p[1],18+60*pulse,0,7);ctx.strokeStyle=`rgba(255,255,255,${.6*(1-pulse)*pk})`;ctx.lineWidth=4;ctx.stroke();
    ctx.beginPath();ctx.arc(p[0],p[1],16*pk,0,7);ctx.fillStyle=ACC;ctx.fill();ctx.lineWidth=5;ctx.strokeStyle="#fff";ctx.stroke();
    if(pn.label)pill(p[0],p[1]-80,pn.label,40,"#fff","#0b0b0b",pk);});
  const front=at=>d3.geoDistance(at,[c[0],c[1]])<Math.PI/2;
  const TONE={warm:"255,110,40",hot:"255,60,40",cold:"90,200,255",wet:"80,150,255",dry:"240,190,90"};
  (S.heat||[]).forEach((h,i)=>{const hk=out(seg(t,t1+.3*i,t1+.3*i+1.1));if(hk<=0)return;
    const col=TONE[h.tone]||TONE.warm, pul=.82+.18*Math.sin(t*3.2+i);
    for(const [r,a,b] of [[1,.30,40],[.62,.42,26],[.3,.55,14]]){ctx.save();ctx.filter=`blur(${b}px)`;ctx.beginPath();
      path(d3.geoCircle().center(h.at).radius(h.km/111.2*r*(.6+.4*hk))());ctx.fillStyle=`rgba(${col},${a*hk*pul})`;ctx.fill();ctx.restore();}
    const p=proj(h.at);if(h.label&&p&&front(h.at))pill(p[0],p[1],h.label,34,`rgb(${col})`,"#0b0b0b",hk);});
  (S.flow||[]).forEach((fl,i)=>{const pts=[];const P=fl.path||[];
    for(let j=0;j<P.length-1;j++){const f=d3.geoInterpolate(P[j],P[j+1]);for(let q=0;q<=30;q++)pts.push(f(q/30));}
    if(pts.length<2)return;const fk=seg(t,t1+.2*i,t1+.2*i+1.4);if(fk<=0)return;
    const n=Math.max(2,Math.round(pts.length*fk)), col=TONE[fl.tone]||"255,255,255";
    ctx.save();ctx.lineCap="round";ctx.beginPath();path({type:"LineString",coordinates:pts.slice(0,n)});
    ctx.strokeStyle=`rgba(${col},.25)`;ctx.lineWidth=14;ctx.stroke();
    ctx.setLineDash([34,26]);ctx.lineDashOffset=-t*140;ctx.strokeStyle=`rgba(${col},.95)`;ctx.lineWidth=6;ctx.stroke();ctx.restore();
    const e=proj(pts[n-1]), e0=proj(pts[Math.max(0,n-4)]);
    if(e&&e0&&front(pts[n-1])){const ang=Math.atan2(e[1]-e0[1],e[0]-e0[0]);ctx.save();ctx.translate(e[0],e[1]);ctx.rotate(ang);
      ctx.beginPath();ctx.moveTo(14,0);ctx.lineTo(-16,-14);ctx.lineTo(-16,14);ctx.closePath();ctx.fillStyle=`rgb(${col})`;ctx.fill();ctx.restore();}
    if(fl.label&&fk>=1){const m=proj(pts[Math.floor(pts.length/2)]);if(m&&front(pts[Math.floor(pts.length/2)]))pill(m[0],m[1]-50,fl.label,32,"#fff","#0b0b0b",out(seg(t,t1+.2*i+1.4,t1+.2*i+1.8)));}});
  (S.icons||[]).forEach((ic,i)=>{const at0=t1+.35+.3*i, ik=seg(t,at0,at0+.45);if(ik<=0)return;
    const p=proj(ic.at);if(!p||!front(ic.at))return;const bo=ik<1?1+.35*Math.sin(ik*Math.PI):1, s=86*out(ik)*bo, bob=6*Math.sin(t*2.4+i);
    ctx.save();ctx.font=`${s}px "Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji",sans-serif`;ctx.textAlign="center";ctx.textBaseline="middle";
    ctx.shadowColor="rgba(0,0,0,.6)";ctx.shadowBlur=18;ctx.fillText(ic.icon||"📍",p[0],p[1]+bob);ctx.restore();
    if(ic.label)pill(p[0],p[1]+70,ic.label,32,"rgba(10,14,24,.85)","#fff",out(seg(t,at0+.2,at0+.6)));});
  if(S.count){const ck=ease(seg(t,t1,t1+Math.min(1.6,DUR-t1-.6))), a=out(seg(t,t1-.2,t1+.3));if(a>0){
    const v=S.count.to*ck, txt=(S.count.prefix||"")+(S.count.to>=1e4?Math.round(v).toLocaleString("en-US"):S.count.to%1?v.toFixed(1):Math.round(v).toString())+(S.count.suffix||"");
    ctx.save();ctx.globalAlpha=a;ctx.textAlign="center";ctx.textBaseline="alphabetic";ctx.font="900 128px Montserrat, Inter, sans-serif";
    ctx.shadowColor="rgba(0,0,0,.7)";ctx.shadowBlur=30;ctx.fillStyle="#fff";ctx.fillText(txt,540,1560);
    if(S.count.label){ctx.font="800 40px Montserrat, Inter, sans-serif";ctx.fillStyle=ACC;ctx.fillText(S.count.label.toUpperCase(),540,1620);}ctx.restore();}}
  if(!VECTOR){ctx.font="700 22px Montserrat, Inter, sans-serif";ctx.fillStyle="rgba(255,255,255,.42)";ctx.textAlign="right";ctx.textBaseline="bottom";ctx.fillText("Imagery: NASA Blue Marble",1042,1850);}
}"""

CHART = r"""
const B=S.bars, LOG=!!S.log, f=v=>LOG?Math.log10(Math.max(v,1)):v, MAX=Math.max(...B.map(b=>f(b.value)));
// Everything stays inside x 80–1000: long units live once in the subtitle, each bar shows just its number.
const N=B.length, GAP=Math.min(250,900/N), BH=Math.round(GAP*.42), X0=80, W=920, RIGHT=X0+W;
const TOP=640+Math.round((900-N*GAP)/2)+60, UNIT=(S.unit||"").trim(), SHORT=UNIT.length<=5;
const COUNT=Math.max(...B.map(b=>b.value))>=20;               // small scores (1–10) don't count up through "0"
const fmt=v=>v>=1e6?(v/1e6).toFixed(v>=1e7?0:1)+"M":v>=1e4?Math.round(v/1e3)+"K":v<10&&v%1?v.toFixed(1):Math.round(v).toLocaleString("en-US");
function fit(txt,max,px,wt){let s=px;do{ctx.font=`${wt} ${s}px Montserrat, Inter, sans-serif`;}while(ctx.measureText(txt).width>max&&--s>18);return s;}
function draw(t){
  const g=ctx.createLinearGradient(0,0,0,1920);g.addColorStop(0,"#0e1424");g.addColorStop(1,"#04060b");
  ctx.fillStyle=g;ctx.fillRect(0,0,1080,1920);
  if(UNIT&&!SHORT){ctx.save();ctx.globalAlpha=out(seg(t,.1,.5));fit(UNIT.toUpperCase(),W,34,"900");ctx.fillStyle=ACC;
    ctx.textAlign="center";ctx.textBaseline="alphabetic";ctx.fillText(UNIT.toUpperCase(),540,TOP-118);ctx.restore();}
  B.forEach((b,i)=>{
    const y=TOP+i*GAP, a=out(seg(t,.3+i*.35,.7+i*.35)), k=ease(seg(t,.5+i*.35,1.9+i*.35)), last=i===N-1;
    if(a<=0)return;
    ctx.save();ctx.globalAlpha=a;ctx.textAlign="left";
    fit(b.label,W,44,"800");ctx.fillStyle="rgba(255,255,255,.92)";ctx.textBaseline="alphabetic";
    ctx.fillText(b.label,X0,y-18);
    ctx.fillStyle="rgba(255,255,255,.08)";ctx.beginPath();ctx.roundRect(X0,y,W,BH,BH/2);ctx.fill();
    const w=Math.max(BH,W*f(b.value)/MAX*k);
    ctx.fillStyle=b.color||(last?ACC:"#4da3ff");ctx.beginPath();ctx.roundRect(X0,y,w,BH,BH/2);ctx.fill();
    const txt=fmt(COUNT&&k<1?Math.round(b.value*k):b.value)+(UNIT&&SHORT?" "+UNIT:"");
    fit(txt,W-60,Math.round(BH*.52),"900");
    const tw=ctx.measureText(txt).width, inside=tw+60<w||X0+w+24+tw>RIGHT-10;
    ctx.globalAlpha=a*(COUNT?1:out(seg(k,.15,.6)));ctx.fillStyle=inside?"#0b0b0b":"#fff";ctx.textBaseline="middle";
    ctx.fillText(txt,inside?Math.max(X0+24,X0+w-tw-30):X0+w+24,y+BH/2+2);ctx.restore();});
  if(LOG){ctx.font="700 26px Montserrat, Inter, sans-serif";ctx.fillStyle="rgba(255,255,255,.4)";ctx.textAlign="left";ctx.fillText("log scale",X0,TOP+N*GAP+10);}
}"""

SCALE = r"""
const IT=S.items, GROUND=1380, GAPM=r=>r*.18, imgs=[...document.querySelectorAll(".it")];
IT.forEach(it=>{it.h=it.len?it.len/it.aspect:it.m;it.size=it.len||it.m;});
let x=0;const pos=IT.map((it,i)=>{const w=it.h*it.aspect, p={x:x+(i?GAPM(Math.max(it.h,IT[i-1].h)):0),w,h:it.h};x=p.x+w;return p;});
const N=IT.length, W=960, HMAX=900;
const stage=pos.map((p,j)=>{const l=pos[0].x, r=p.x+p.w, h=Math.max(...pos.slice(0,j+1).map(q=>q.h));
  return {z:Math.min(HMAX/h,W/(r-l)), c:(l+r)/2};});                      // frame items 0..j
stage[0].z=Math.min(stage[0].z,560/pos[0].h);
const T0=.6, STEP=(DUR-1.4)/Math.max(N-1,1);
function draw(t){
  const f=clamp((t-T0)/STEP,0,N-1), j=Math.min(Math.floor(f),N-2), k=N>1?ease(f-j):0;
  const A=stage[Math.max(j,0)], B=stage[Math.min(j+1,N-1)];
  const z=A.z*Math.pow(B.z/A.z,k), cx=A.c+(B.c-A.c)*k;                   // camera (px/m, centre in metres)
  const g=ctx.createLinearGradient(0,0,0,1920);g.addColorStop(0,"#0f1a2e");g.addColorStop(.72,"#26324a");g.addColorStop(.72,"#1b2333");g.addColorStop(1,"#0b0f18");
  ctx.fillStyle=g;ctx.fillRect(0,0,1080,1920);
  ctx.fillStyle="rgba(255,255,255,.25)";ctx.fillRect(0,GROUND,1080,3);
  IT.forEach((it,i)=>{const p=pos[i], el=imgs[i], L=540+(p.x-cx)*z, H=p.h*z, w=p.w*z;
    const vis=i===0?1:clamp((f-(i-1))*2.2-.6,0,1);                           // arrives as the camera reaches it
    el.style.transform=`translate(${L}px,${GROUND-H}px)`;el.style.width=w+"px";el.style.height=H+"px";el.style.opacity=vis;
    const lab=document.getElementById("lab"+i), row=i%2&&N>2?78:0;
    lab.style.transform=`translate(${L+w/2}px,${GROUND+24+row}px) translateX(-50%)`;lab.style.opacity=vis*clamp((w-110)/50,0,1);
    lab.firstChild.textContent=it.label;const v=it.size;lab.lastChild.textContent=(v>=1000?(v/1000).toLocaleString("en-US",{maximumFractionDigits:1})+" km":v<1?Math.round(v*100)+" cm":(+v.toFixed(1))+" m")+(it.len?" long":" tall");});
}"""

SCALE_CSS = """<style>.it{position:absolute;left:0;top:0;transform-origin:0 0}
.lab{position:absolute;left:0;top:0;color:#fff;text-align:center;white-space:nowrap;font-weight:900;font-size:34px}
.lab span{display:block;font-size:30px;color:__ACC__}</style>"""

TIMELINE = r"""
const EV=[...S.events].sort((a,b)=>a.ago-b.ago), FOCUS=S.focus;
const FP=EV.find(e=>e.label===FOCUS)||EV[EV.length-1], MAX=Math.max(100,FP.ago*1.3,...EV.map(e=>e.ago*1.12));
const NOW=2026, X=220, TOP=S.title?560:430, BOT=1510, H=BOT-TOP;   // a title (scene headline) takes the top band
const PERIODS=S._periods||[], START=80, END=Math.max(250,MAX), logAge=a=>Math.log10(1+Math.max(0,a)/30);
const nice=[0,50,100,250,500,1000,2000,5000,10000,50000,100000,500000,1e6,2e6,5e6,1e7,2e7,5e7,1e8,2e8,5e8,1e9,2e9,4e9];
function years(a){if(a===0)return "today"; if(a>=1e9)return (a/1e9).toFixed(a>=1e10?0:1).replace(/\.0$/,'')+" billion years"; if(a>=1e6)return (a/1e6).toFixed(a>=1e7?0:1).replace(/\.0$/,'')+" million years"; return Math.round(a).toLocaleString("en-US")+" years";}
function hist(a){const y=Math.round(NOW-a);return y>0?String(y):Math.abs(y-1).toLocaleString("en-US")+" BC";}
function yFor(a,span){return TOP+logAge(a)/Math.max(.001,logAge(span))*H;}
function draw(t){
  const q=ease(seg(t,.15,DUR-.7)), span=START*Math.pow(END/START,q), geo=span>1e6;
  const bg=ctx.createLinearGradient(0,0,0,1920);bg.addColorStop(0,"#0d1324");bg.addColorStop(.62,"#0a0d18");bg.addColorStop(1,"#04060b");ctx.fillStyle=bg;ctx.fillRect(0,0,1080,1920);
  ctx.fillStyle="rgba(255,255,255,.06)";ctx.fillRect(X-2,TOP,4,H);
  if(geo){PERIODS.forEach(p=>{const a0=p.t_age*1e6, a1=p.b_age*1e6;if(a0>span||a1<1e6)return;const y0=yFor(Math.max(a0,1e6),span), y1=yFor(Math.min(a1,span),span);if(y1<TOP||y0>BOT)return;
      ctx.fillStyle=(p.color||"#446").replace('#','rgba('); if(ctx.fillStyle.startsWith('rgba(')){const h=p.color||"#445566",r=parseInt(h.slice(1,3),16),g=parseInt(h.slice(3,5),16),b=parseInt(h.slice(5,7),16);ctx.fillStyle=`rgba(${r},${g},${b},.13)`;}
      ctx.fillRect(76,y0,928,Math.max(1,y1-y0)); if(y1-y0>46){ctx.font="900 26px Montserrat, Inter, sans-serif";ctx.fillStyle="rgba(255,255,255,.18)";ctx.textAlign="right";ctx.textBaseline="middle";ctx.fillText(p.name,996,(y0+y1)/2);}});}
  nice.filter(v=>v<=span*1.02).forEach(v=>{const y=yFor(v,span); if(y<TOP-2||y>BOT+2)return; const major=v===0||String(v).match(/^([125]?0*)$/);
    ctx.strokeStyle=major?"rgba(255,255,255,.40)":"rgba(255,255,255,.18)";ctx.lineWidth=major?3:2;ctx.beginPath();ctx.moveTo(X-24,y);ctx.lineTo(X+22,y);ctx.stroke();
    ctx.font=`800 ${major?28:23}px Montserrat, Inter, sans-serif`;ctx.fillStyle=major?"rgba(255,255,255,.78)":"rgba(255,255,255,.46)";ctx.textAlign="left";ctx.textBaseline="middle";ctx.fillText(span<10000?hist(v):years(v),X+42,y);});
  EV.forEach((ev,i)=>{const seen=logAge(ev.ago)<logAge(span)*.96, a=out(seg(q,logAge(ev.ago)/logAge(END)-.08,logAge(ev.ago)/logAge(END)+.06));if(!seen&&a<=0)return; const y=yFor(ev.ago,span), focus=ev.label===FOCUS;
    if(y<TOP-90||y>BOT+120)return; ctx.save();ctx.globalAlpha=clamp(a);ctx.strokeStyle=focus?ACC:"rgba(255,255,255,.65)";ctx.lineWidth=focus?6:3;ctx.beginPath();ctx.moveTo(X,y);ctx.lineTo(focus?520:430,y);ctx.stroke();
    ctx.fillStyle=focus?ACC:"#fff";ctx.beginPath();ctx.arc(X,y,focus?16:10,0,7);ctx.fill();ctx.lineWidth=focus?5:3;ctx.strokeStyle="#05070d";ctx.stroke();
    if(focus){ctx.shadowColor=ACC;ctx.shadowBlur=28;ctx.fillStyle="#fff";let fs=54;do{ctx.font=`900 ${fs}px Montserrat, Inter, sans-serif`;}while(ctx.measureText(ev.label).width>470&&--fs>28);ctx.textAlign="left";ctx.textBaseline="bottom";ctx.fillText(ev.label,540,Math.max(720,Math.min(1440,y-14)));ctx.shadowBlur=0;ctx.font="900 38px Montserrat, Inter, sans-serif";ctx.fillStyle=ACC;ctx.fillText(years(ev.ago)+" ago",540,Math.max(770,Math.min(1490,y+38)));}
    else{ctx.font="900 34px Montserrat, Inter, sans-serif";ctx.fillStyle="#fff";ctx.textAlign="left";ctx.textBaseline="bottom";ctx.fillText(ev.label,448,y-6);ctx.font="800 25px Montserrat, Inter, sans-serif";ctx.fillStyle="rgba(255,255,255,.55)";ctx.fillText(ev.ago<10000?hist(ev.ago):years(ev.ago)+" ago",448,y+28);}ctx.restore();});
  ctx.font="900 28px Montserrat, Inter, sans-serif";ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillStyle="rgba(255,255,255,.9)";ctx.fillText("TODAY",X,TOP-50);
  ctx.font="800 24px Montserrat, Inter, sans-serif";ctx.fillStyle="rgba(255,255,255,.48)";ctx.textAlign="left";ctx.fillText("Camera span: "+years(span),70,1660);
  if(geo){ctx.font="700 21px Montserrat, Inter, sans-serif";ctx.fillStyle="rgba(255,255,255,.40)";ctx.textAlign="right";ctx.textBaseline="bottom";ctx.fillText("Geologic time: Macrostrat (CC BY 4.0)",1042,1850);}
}"""



def _vendor(proj):
    (proj / "vendor").mkdir(parents=True, exist_ok=True)
    src = ROOT / "projects"
    gs = next(src.glob("*/vendor/gsap.min.js"), None) or NM / "gsap" / "dist" / "gsap.min.js"
    shutil.copy(gs, proj / "vendor" / "gsap.min.js")


def _items_with_images(spec, proj, seed=11):
    """Photo cut-outs for each scale item (Z-Image on a key colour → anim_assets.chroma_key), cached by text."""
    import hashlib
    import anim_assets
    from PIL import Image
    cache = ROOT / "assets" / "gen" / "_scale"
    cache.mkdir(parents=True, exist_ok=True)
    items = []
    for it in spec["items"]:
        draw = it.get("draw") or it["label"]
        key = hashlib.sha1(draw.encode()).hexdigest()[:12]
        cut = cache / f"{key}.png"
        if not cut.exists():
            raw = cache / f"{key}.raw.png"
            for k in range(3):
                if k or not raw.exists():
                    bg = anim_assets.KEY_BG_ALT if k % 2 else anim_assets.KEY_BG
                    anim_assets.zimage(f"photo of {draw}, full body, side view, whole object visible, {bg}. "
                                       "realistic photograph, studio light, sharp", raw, 896, 896, seed + 7919 * k)
                im = anim_assets.chroma_key(Image.open(raw))
                if anim_assets.cut_ok(im)[0]:
                    im.crop(im.getchannel("A").getbbox()).save(cut)
                    break
            else:
                raise RuntimeError(f"scale: no clean cut-out for {draw!r}")
        im = Image.open(cut)
        name = f"{key}.png"
        shutil.copy(cut, proj / name)
        items.append({**it, "img": name, "aspect": im.width / im.height})
    return items


def build(kind, spec, proj, seconds):
    assert kind in KINDS, kind
    proj.mkdir(parents=True, exist_ok=True)
    _vendor(proj)
    libs, body, spec = "", "", dict(spec)
    if kind == "map":
        shutil.copy(NM / "d3" / "dist" / "d3.min.js", proj / "vendor" / "d3.min.js")
        shutil.copy(NM / "topojson-client" / "dist" / "topojson-client.min.js", proj / "vendor" / "topojson.min.js")
        topo = (NM / "world-atlas" / "countries-50m.json").read_text()
        (proj / "vendor" / "topo.js").write_text("const TOPO=" + topo + ";")
        libs = '\n<script src="vendor/d3.min.js"></script><script src="vendor/topojson.min.js"></script>' \
               '<script src="vendor/topo.js"></script>'
        if spec.get("style") != "vector":
            shutil.copy(EARTH_TEXTURE, proj / "earth.jpg")
            body = '<img id="earthTexture" src="earth.jpg" alt="" style="position:absolute;width:1px;height:1px;opacity:0;pointer-events:none">'
        draw = MAP
    elif kind == "chart":
        draw = CHART
    elif kind == "timeline":
        periods = json.loads(MACROSTRAT_PERIODS.read_text()).get("success", {}).get("data", [])
        spec["_periods"] = periods
        draw = TIMELINE
    else:
        spec["items"] = sorted(_items_with_images(spec, proj), key=lambda i: i.get("len") or i["m"])
        body = SCALE_CSS.replace("__ACC__", ACCENT) + "".join(
            f'<img class="it" src="{it["img"]}" alt="">'
            f'<div class="lab" id="lab{i}"><b></b><span></span></div>' for i, it in enumerate(spec["items"]))
        draw = SCALE
    title = _esc(spec.get("title", ""))
    html = (HEAD.replace("__LIBS__", libs).replace("__BODY__", body).replace("__DRAW__", draw)
            .replace("__TITLE__", title).replace("__SPEC__", json.dumps(spec)).replace("__DUR__", f"{seconds:.2f}")
            .replace("__ACC__", ACCENT))
    (proj / "index.html").write_text(html)
    (proj / "hyperframes.json").write_text(json.dumps({"name": proj.name}))
    return proj / "index.html"


def _lonlat(v, n=2):
    return isinstance(v, list) and len(v) >= n and all(isinstance(x, (int, float)) for x in v[:n]) \
        and -180 <= v[0] <= 180 and -90 <= v[1] <= 90


def check(kind, d):
    """Spec errors for one motion graphic (empty list = fine)."""
    if not isinstance(d, dict):
        return [f"{kind} must be an object"]
    e = []
    if kind == "map":
        if not _lonlat(d.get("to"), 3) or not 1 <= d["to"][2] <= 60:
            e.append("map.to must be [lon, lat, zoom 1–60]")
        if d.get("from") is not None and (not _lonlat(d["from"], 3) or not 1 <= d["from"][2] <= 60):
            e.append("map.from must be [lon, lat, zoom 1–60]")
        for p in d.get("pins", []):
            if not _lonlat(p.get("at")) or len(p.get("label", "")) > 22:
                e.append("map.pins: each {at: [lon, lat], label ≤ 22 chars}")
        if d.get("route") and not all(_lonlat(p) for p in d["route"]):
            e.append("map.route must be a list of [lon, lat]")
        if d.get("ring") and (not _lonlat(d["ring"].get("at")) or not 0 < d["ring"].get("km", 0) < 20000):
            e.append("map.ring must be {at: [lon, lat], km}")
        for h in d.get("heat", []):
            if not _lonlat(h.get("at")) or not 50 <= h.get("km", 0) <= 6000 or len(h.get("label", "")) > 22:
                e.append("map.heat: each {at: [lon, lat], km 50–6000, tone warm|hot|cold|wet|dry, label ≤ 22 chars}")
        for f in d.get("flow", []):
            if not isinstance(f.get("path"), list) or len(f["path"]) < 2 or not all(_lonlat(p) for p in f["path"]) \
                    or len(f.get("label", "")) > 22:
                e.append("map.flow: each {path: [[lon, lat], ≥2 points], tone, label ≤ 22 chars}")
        for ic in d.get("icons", []):
            if not _lonlat(ic.get("at")) or not isinstance(ic.get("icon"), str) or len(ic.get("label", "")) > 22:
                e.append("map.icons: each {at: [lon, lat], icon: one emoji, label ≤ 22 chars}")
        if d.get("count") is not None and not (isinstance(d["count"], dict) and isinstance(d["count"].get("to"), (int, float))
                                               and len(d["count"].get("label", "")) <= 30):
            e.append("map.count must be {to: number, label ≤ 30 chars, prefix?, suffix?}")
        if not any(d.get(k) for k in ("pins", "route", "ring", "highlight", "heat", "flow", "icons", "count")):
            e.append("map needs something to show: pins, route, ring, highlight, heat, flow, icons or count")
        if d.get("highlight"):
            names = {f["properties"].get("name", "").lower() for f in
                     json.loads((NM / "world-atlas" / "countries-50m.json").read_text())["objects"]["countries"]["geometries"]
                     if f.get("properties")} if (NM / "world-atlas").exists() else set()
            bad = [h for h in d["highlight"] if names and h.lower() not in names]
            if bad:
                e.append(f"map.highlight: unknown country names {bad} (Natural Earth short names, e.g. 'United States of America')")
    elif kind == "chart":
        b = d.get("bars")
        if not isinstance(b, list) or not 2 <= len(b) <= 5 or not all(
                isinstance(x, dict) and x.get("label") and isinstance(x.get("value"), (int, float)) and x["value"] >= 0 for x in b):
            e.append("chart.bars must be 2–5 {label, value ≥ 0} (the punchline bar last)")
        elif any(len(str(x["label"])) > 28 for x in b):
            e.append("chart.bars labels must be ≤ 28 chars (they share one line with the bar)")
    elif kind == "scale":
        it = d.get("items")
        if not isinstance(it, list) or not 2 <= len(it) <= 5 or not all(
                isinstance(x, dict) and x.get("label") and isinstance(x.get("m", x.get("len")), (int, float))
                and x.get("m", x.get("len")) > 0 for x in it):
            e.append("scale.items must be 2–5 {label, m (height in metres) or len (length, for long things), draw}")
    elif kind == "timeline":
        ev = d.get("events")
        if not isinstance(ev, list) or not 2 <= len(ev) <= 6 or not all(
                isinstance(x, dict) and x.get("label") and isinstance(x.get("ago"), (int, float)) and x["ago"] >= 0 for x in ev):
            e.append("timeline.events must be 2–6 {label, ago ≥ 0 years before today}")
        elif d.get("focus") not in {x["label"] for x in ev}:
            e.append("timeline.focus must match an event label")
    if len(d.get("title", "")) > 60:
        e.append(f"{kind}.title ≤ 60 chars")
    return e


def render(kind, spec, out, seconds=5.0, fps=30, ignore_pause=False):
    """Write the clip to out (mp4, 1080x1920, silent). Runs under the factory's heavy-job lock."""
    import factory
    import anim_assets
    anim_assets.MANUAL["on"] = ignore_pause
    out = pathlib.Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    proj = out.parent / f".{out.stem}.infographic-project-{int(time.time() * 1000)}"
    try:
        build(kind, spec, proj, seconds)
        factory.run_heavy([factory.plat.NPX, "--prefix", str(ROOT), "hyperframes", "render", "--quality", "high", "--fps", str(fps),
                           "--output", "video.mp4", "--quiet"], cwd=proj, timeout=900, ignore_pause=ignore_pause)
        if not (proj / "video.mp4").exists():
            raise RuntimeError(f"infographic {kind}: render produced no video")
        tmp = out.with_suffix(".part.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(proj / "video.mp4"), "-an", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-crf", "17", str(tmp)], check=True)
        tmp.replace(out)
    finally:
        if proj.exists():
            shutil.rmtree(proj)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    render(sys.argv[1], json.loads(sys.argv[2]), sys.argv[3], float(sys.argv[4]) if len(sys.argv) > 4 else 5.0,
           ignore_pause=True)
