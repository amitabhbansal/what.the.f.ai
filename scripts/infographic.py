"""Motion-graphic b-roll: maps, charts and true-scale comparisons rendered by HyperFrames into a clip.

A scene asks for one in its spec (one of "map" / "chart" / "scale"); make_clips writes it as gen/NN.broll.mp4.

  map:   {"to": [lon, lat, zoom], "from": [lon, lat, zoom]?, "highlight": ["Brazil"], "pins": [{"at": [lon, lat],
          "label": "Point Nemo"}], "route": [[lon, lat], ...], "ring": {"at": [lon, lat], "km": 2688}}
         zoom 1 = whole globe; the camera flies from → to along the great circle while zooming.
  chart: {"bars": [{"label": "Hurricane", "value": 250}, ...], "unit": "km/h", "log": false}
  scale: {"items": [{"label": "You", "m": 1.75, "draw": "an adult man standing"}, {"label": "Blue whale", "len": 30,
          "draw": "a blue whale"}, ...]}  m = height, len = length (side view);
         the camera starts on the first item and pulls back until the biggest one fits.

Every kind can carry "title" (top label). Drawing is a pure function of time (seek-safe, deterministic).
CLI: python scripts/infographic.py <kind> '<json>' out.mp4 [seconds]
"""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
NM = ROOT / "node_modules"
sys.path.insert(0, str(ROOT / "scripts"))
BRAND = json.loads((ROOT / "factory" / "brain" / "brand.json").read_text()) \
    if (ROOT / "factory" / "brain" / "brand.json").exists() else {}
ACCENT = BRAND.get("accent") or "#FFD400"
KINDS = ("map", "chart", "scale")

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
const R0=430, CX=540, CY=1000, grat=d3.geoGraticule10();
const proj=d3.geoOrthographic().translate([CX,CY]).clipAngle(90).precision(.3);
const path=d3.geoPath(proj,ctx), gi=d3.geoInterpolate([from[0],from[1]],[to[0],to[1]]);
const FLY=Math.min(DUR*.55,3.2);                                       // camera move, then the story beats
function draw(t){
  const k=ease(seg(t,.2,.2+FLY)), c=gi(k), z=from[2]*Math.pow(to[2]/from[2],k)*(1+.03*t/DUR);
  proj.rotate([-c[0],-c[1]]).scale(R0*z);
  const g=ctx.createRadialGradient(CX,CY-300,50,CX,CY,1400);g.addColorStop(0,"#13203a");g.addColorStop(1,"#03050a");
  ctx.fillStyle=g;ctx.fillRect(0,0,1080,1920);
  ctx.save();ctx.shadowColor="rgba(80,160,255,.45)";ctx.shadowBlur=90;
  ctx.beginPath();path({type:"Sphere"});ctx.fillStyle="#0d2a4a";ctx.fill();ctx.restore();
  ctx.beginPath();path(grat);ctx.strokeStyle="rgba(140,190,255,.10)";ctx.lineWidth=1.5;ctx.stroke();
  ctx.beginPath();path(world);ctx.fillStyle="#2f4f3c";ctx.fill();
  const hk=out(seg(t,.4+FLY*.8,.9+FLY*.8));
  if(hl.length&&hk>0){ctx.save();ctx.globalAlpha=hk;ctx.beginPath();hl.forEach(f=>path(f));ctx.fillStyle=ACC;ctx.fill();ctx.restore();}
  ctx.beginPath();path(borders);ctx.strokeStyle="rgba(255,255,255,.35)";ctx.lineWidth=1.4;ctx.stroke();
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
}"""

CHART = r"""
const B=S.bars, LOG=!!S.log, f=v=>LOG?Math.log10(Math.max(v,1)):v, MAX=Math.max(...B.map(b=>f(b.value)));
const TOP=520, GAP=Math.min(230,900/B.length), BH=GAP*.5, X0=80, W=920;
const fmt=v=>v>=1e6?(v/1e6).toFixed(v>=1e7?0:1)+"M":v>=1e4?Math.round(v/1e3)+"K":Math.round(v).toLocaleString("en-US");
function draw(t){
  const g=ctx.createLinearGradient(0,0,0,1920);g.addColorStop(0,"#0e1424");g.addColorStop(1,"#04060b");
  ctx.fillStyle=g;ctx.fillRect(0,0,1080,1920);
  B.forEach((b,i)=>{
    const y=TOP+i*GAP, a=out(seg(t,.3+i*.35,.7+i*.35)), k=ease(seg(t,.5+i*.35,1.9+i*.35)), last=i===B.length-1;
    if(a<=0)return;
    ctx.save();ctx.globalAlpha=a;
    ctx.font="800 42px Montserrat, Inter, sans-serif";ctx.fillStyle="rgba(255,255,255,.9)";ctx.textBaseline="alphabetic";
    ctx.fillText(b.label,X0,y-16);
    ctx.fillStyle="rgba(255,255,255,.08)";ctx.beginPath();ctx.roundRect(X0,y,W,BH,BH/2);ctx.fill();
    const w=Math.max(BH,W*f(b.value)/MAX*k);
    ctx.fillStyle=b.color||(last?ACC:"#4da3ff");ctx.beginPath();ctx.roundRect(X0,y,w,BH,BH/2);ctx.fill();
    const txt=fmt(b.value*k)+(S.unit?" "+S.unit:"");ctx.font=`900 ${Math.round(BH*.5)}px Montserrat, Inter, sans-serif`;
    const tw=ctx.measureText(txt).width, inside=tw+60<w;
    ctx.fillStyle=inside?"#0b0b0b":"#fff";ctx.textBaseline="middle";
    ctx.fillText(txt,inside?X0+w-tw-30:X0+w+24,y+BH/2+2);ctx.restore();});
  if(LOG){ctx.font="700 26px Montserrat, Inter, sans-serif";ctx.fillStyle="rgba(255,255,255,.4)";ctx.fillText("log scale",X0,TOP+B.length*GAP+10);}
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
        draw = MAP
    elif kind == "chart":
        draw = CHART
    else:
        spec["items"] = sorted(_items_with_images(spec, proj), key=lambda i: i.get("len") or i["m"])
        body = SCALE_CSS.replace("__ACC__", ACCENT) + "".join(
            f'<img class="it" src="{it["img"]}" alt="">'
            f'<div class="lab" id="lab{i}"><b></b><span></span></div>' for i, it in enumerate(spec["items"]))
        draw = SCALE
    title = spec.get("title", "")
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
        if not (d.get("pins") or d.get("route") or d.get("ring") or d.get("highlight")):
            e.append("map needs something to show: pins, route, ring or highlight")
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
    elif kind == "scale":
        it = d.get("items")
        if not isinstance(it, list) or not 2 <= len(it) <= 5 or not all(
                isinstance(x, dict) and x.get("label") and isinstance(x.get("m", x.get("len")), (int, float))
                and x.get("m", x.get("len")) > 0 for x in it):
            e.append("scale.items must be 2–5 {label, m (height in metres) or len (length, for long things), draw}")
    if len(d.get("title", "")) > 60:
        e.append(f"{kind}.title ≤ 60 chars")
    return e


def render(kind, spec, out, seconds=5.0, fps=30, ignore_pause=False):
    """Write the clip to out (mp4, 1080x1920, silent). Runs under the factory's heavy-job lock."""
    import factory
    import anim_assets
    anim_assets.MANUAL["on"] = ignore_pause
    out = pathlib.Path(out)
    with tempfile.TemporaryDirectory(prefix=f"info-{kind}-") as d:
        proj = pathlib.Path(d)
        build(kind, spec, proj, seconds)
        factory.run_heavy(["npx", "--prefix", str(ROOT), "hyperframes", "render", "--quality", "high", "--fps", str(fps),
                           "--output", "video.mp4", "--quiet"], cwd=proj, timeout=900, ignore_pause=ignore_pause)
        if not (proj / "video.mp4").exists():
            raise RuntimeError(f"infographic {kind}: render produced no video")
        tmp = out.with_suffix(".part.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(proj / "video.mp4"), "-an", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-crf", "17", str(tmp)], check=True)
        tmp.replace(out)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    render(sys.argv[1], json.loads(sys.argv[2]), sys.argv[3], float(sys.argv[4]) if len(sys.argv) > 4 else 5.0,
           ignore_pause=True)
