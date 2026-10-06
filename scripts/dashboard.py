"""Modern local dashboard for the Higgsfield Instagram Reels content factory.

Served only on http://127.0.0.1:8765.  The page is self-contained (inline CSS + vanilla JS),
keeps all state-changing operations as POSTs, and polls /api/state for live updates without
reloading the whole page.
"""
import datetime
import hashlib
import html
import json
import os
import pathlib
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import brandkit  # noqa: E402
import factory as fx  # noqa: E402
import publish as pub  # noqa: E402
from publish import parse_caption_parts  # noqa: E402

def _token():
    """Stable per-machine form token: survives dashboard restarts, so an open page keeps working."""
    f = fx.ST / "dashboard.token"
    try:
        t = f.read_text().strip()
        if len(t) >= 20:
            return t
    except OSError:
        pass
    t = secrets.token_urlsafe(18)
    f.write_text(t)
    os.chmod(f, 0o600)
    return t


TOKEN = _token()
PORT = fx.DASH_PORT
E = html.escape
ROOT = fx.ROOT
BRAND = ROOT / "assets" / "brand"
LAB = ROOT / "output" / "lab"
MEDIA = {"music": fx.MUSIC, "out": fx.OUT, "gen": ROOT / "assets" / "gen", "assets": BRAND, "lab": LAB}
CTYPE = {
    ".mp3": "audio/mpeg", ".mp4": "video/mp4", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif", ".txt": "text/plain; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
}
QUEUE_STATES = ["proposed", "revise", "ready", "producing", "review", "finishing", "failed", "rejected", "declined", "done"]
PHASE_LABELS = {
    "scout": "Scout", "images": "Visuals", "review": "Your check", "clips": "AI motion",
    "video": "Footage", "build": "Build", "render": "Render",
}
_CACHE = {"sys": (0, {}), "ollama": (0, {}), "health": (0, {})}
BRAIN = ROOT / "factory" / "brain"
BRAND_PLAN = BRAIN / "brand.json"
GENRES_FILE = getattr(fx, "GENRES_FILE", BRAIN / "genres.json")

CSS = r"""
:root{color-scheme:dark;--bg:#0b0d12;--bg2:#10141d;--card:#141925;--card2:#111722;--line:#283244;--line2:#354257;--text:#f5f7fb;--muted:#98a3b6;--yellow:#ffd400;--cyan:#3ad6ff;--green:#77e39b;--red:#ff6b7a;--orange:#ffb86b;--shadow:0 24px 80px rgba(0,0,0,.35);--r:22px}
*{box-sizing:border-box} html{scroll-behavior:smooth} body{margin:0;background:radial-gradient(circle at top left,rgba(58,214,255,.12),transparent 34rem),radial-gradient(circle at 85% 0,rgba(255,212,0,.12),transparent 28rem),var(--bg);color:var(--text);font:15px/1.5 -apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",system-ui,sans-serif}
a{color:var(--cyan);text-decoration:none} a:hover{text-decoration:underline}.muted{color:var(--muted)}.tiny{font-size:12px}.small{font-size:13px}.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}.nowrap{white-space:nowrap}.danger{color:var(--red)}
.topbar{position:sticky;top:0;z-index:20;backdrop-filter:blur(18px);background:rgba(11,13,18,.82);border-bottom:1px solid rgba(255,255,255,.08)}
.topbar-inner{max-width:1480px;margin:0 auto;padding:14px 20px;display:grid;grid-template-columns:auto 1fr auto;gap:16px;align-items:center}.brand{display:flex;gap:12px;align-items:center}.brand img{width:40px;height:40px;border-radius:13px;object-fit:contain;background:#080a0f;border:1px solid var(--line)}.brand h1{font-size:17px;line-height:1.1;margin:0;font-weight:900;letter-spacing:.01em}.brand span{display:block;color:var(--muted);font-size:12px;font-weight:700}#topbar-dynamic{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px;align-items:center}.top-actions{display:flex;gap:10px;align-items:center;justify-content:flex-end;flex-wrap:wrap}.chips{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.chip{display:inline-flex;align-items:center;gap:6px;min-height:30px;padding:5px 10px;border:1px solid var(--line);background:rgba(255,255,255,.045);border-radius:999px;color:#d9e1ee;font-size:12px;font-weight:800}.chip.good{border-color:rgba(119,227,155,.32);color:#bcf8cf;background:rgba(119,227,155,.09)}.chip.warn{border-color:rgba(255,184,107,.35);color:#ffd9ad;background:rgba(255,184,107,.09)}.chip.bad{border-color:rgba(255,107,122,.35);color:#ffc4cb;background:rgba(255,107,122,.1)}.chip.hot{border-color:rgba(255,212,0,.42);color:#fff2a1;background:rgba(255,212,0,.12)}
button,.btn{appearance:none;border:1px solid var(--line2);background:#1a2231;color:var(--text);border-radius:13px;padding:9px 13px;font:inherit;font-weight:900;cursor:pointer;transition:transform .16s ease,border-color .16s ease,background .16s ease,opacity .16s ease;display:inline-flex;align-items:center;justify-content:center;gap:7px;min-height:38px}button:hover,.btn:hover{transform:translateY(-1px);border-color:var(--cyan);text-decoration:none}button:disabled{opacity:.5;cursor:wait;transform:none}.primary{background:linear-gradient(135deg,var(--yellow),#ffad00);color:#111;border-color:#ffec78}.ok{background:linear-gradient(135deg,#86f7a9,#38d983);color:#07110b;border-color:#a3ffbd}.mid{background:linear-gradient(135deg,#48ddff,#2b92ff);color:#031018;border-color:#8febff}.no{background:linear-gradient(135deg,#ff7b89,#ff3f61);color:#190408;border-color:#ffa5af}.ghost{background:rgba(255,255,255,.04)}
main{max-width:1480px;margin:0 auto;padding:22px 20px 90px}.nav{display:flex;gap:8px;overflow:auto;padding:2px 0 18px}.nav button{white-space:nowrap;background:rgba(255,255,255,.04)}.nav button.active{background:rgba(255,212,0,.14);border-color:var(--yellow);color:#fff4a8}.view{display:none}.view.active{display:block}.section-head{display:flex;align-items:end;justify-content:space-between;gap:12px;margin:8px 0 14px}.section-head h2{margin:0;font-size:20px}.section-head p{margin:4px 0 0;color:var(--muted)}
.grid{display:grid;gap:16px}.grid.cols-2{grid-template-columns:repeat(2,minmax(0,1fr))}.grid.cols-3{grid-template-columns:repeat(3,minmax(0,1fr))}.grid.cards{grid-template-columns:repeat(auto-fill,minmax(280px,1fr))}.card{background:linear-gradient(180deg,rgba(255,255,255,.055),rgba(255,255,255,.03));border:1px solid var(--line);border-radius:var(--r);box-shadow:var(--shadow);padding:18px;overflow:hidden}.card.tight{padding:14px}.card h3{font-size:17px;margin:0 0 8px}.title{font-size:22px;font-weight:950;letter-spacing:-.02em;margin:0}.subtitle{color:var(--muted);margin:4px 0 0}.surface{background:rgba(255,255,255,.035);border:1px solid var(--line);border-radius:16px;padding:13px}.empty{border:1px dashed var(--line2);border-radius:18px;padding:28px;text-align:center;color:var(--muted);background:rgba(255,255,255,.025)}
.hero{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(320px,.8fr);gap:16px;margin-bottom:18px}.hero-main{position:relative;min-height:260px}.hero-main:before{content:"";position:absolute;inset:-1px;border-radius:var(--r);padding:1px;background:linear-gradient(135deg,rgba(255,212,0,.7),rgba(58,214,255,.5),transparent);-webkit-mask:linear-gradient(#000 0 0) content-box,linear-gradient(#000 0 0);-webkit-mask-composite:xor;mask-composite:exclude;pointer-events:none}.big-status{display:inline-flex;align-items:center;gap:8px;padding:7px 11px;border-radius:999px;background:rgba(255,212,0,.13);color:#fff0a0;border:1px solid rgba(255,212,0,.35);font-weight:900}.progress{height:12px;background:#080b10;border:1px solid var(--line);border-radius:999px;overflow:hidden}.progress>i{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--yellow),var(--cyan));border-radius:999px;transition:width .45s ease}.progress.thin{height:8px}.stepper{display:grid;grid-template-columns:repeat(7,1fr);gap:7px;margin:17px 0}.step{border:1px solid var(--line);border-radius:12px;padding:8px 5px;text-align:center;color:var(--muted);font-size:11px;font-weight:900;background:rgba(255,255,255,.035)}.step.done{color:#16210d;background:rgba(119,227,155,.9);border-color:#9df7b5}.step.current{color:#0b1017;background:var(--yellow);border-color:#ffe86a}.kv{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:14px}.kv div{background:rgba(0,0,0,.18);border:1px solid var(--line);border-radius:14px;padding:10px}.kv b{display:block;font-size:18px}.lane{display:grid;gap:10px}.event-list{display:grid;gap:7px}.event{padding:8px 10px;border-radius:12px;background:rgba(0,0,0,.18);border:1px solid rgba(255,255,255,.06);font-size:12px;color:#c9d3e6}.event time{color:var(--yellow);margin-right:7px}.queue-board{display:grid;grid-template-columns:repeat(5,minmax(190px,1fr));gap:12px}.column{background:rgba(255,255,255,.028);border:1px solid var(--line);border-radius:18px;padding:12px;min-height:160px}.column h3{display:flex;justify-content:space-between;gap:8px;align-items:center;margin:0 0 10px;font-size:14px}.qitem{border:1px solid rgba(255,255,255,.08);background:rgba(0,0,0,.18);border-radius:15px;padding:11px;margin:0 0 10px}.qitem b{display:block}.qmeta{display:flex;gap:6px;flex-wrap:wrap;margin:8px 0}.badge{display:inline-flex;align-items:center;border-radius:999px;background:rgba(255,255,255,.07);border:1px solid var(--line);padding:2px 8px;color:#cad5e7;font-size:11px;font-weight:800}.qactions{display:flex;gap:6px;flex-wrap:wrap}.qactions button{min-height:30px;padding:5px 8px;border-radius:10px;font-size:12px}
.idea-card{display:grid;grid-template-columns:minmax(0,1fr) 310px;gap:16px}.tags{display:flex;gap:7px;flex-wrap:wrap;margin:8px 0}.pitch{background:linear-gradient(135deg,rgba(255,212,0,.13),rgba(58,214,255,.07));border:1px solid rgba(255,212,0,.26);border-radius:16px;padding:12px;margin:12px 0}.scene-table{width:100%;border-collapse:separate;border-spacing:0 8px}.scene-table th{font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);text-align:left;font-weight:900}.scene-table td{vertical-align:top;background:rgba(255,255,255,.035);border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:10px}.scene-table td:first-child{border-left:1px solid var(--line);border-radius:12px 0 0 12px;color:var(--muted);width:38px}.scene-table td:last-child{border-right:1px solid var(--line);border-radius:0 12px 12px 0}.prompt{color:#bdc6d6}.motion{color:#8eeaff}.swatch{display:inline-block;width:12px;height:12px;border-radius:50%;border:1px solid #fff5;vertical-align:-1px;margin-right:5px}mark{background:var(--yellow);color:#111;border-radius:4px;padding:0 3px}.actions{display:flex;gap:9px;flex-wrap:wrap;align-items:flex-start;margin-top:12px}form{margin:0}textarea,input.q{font:inherit;color:var(--text);background:#0a0d13;border:1px solid var(--line2);border-radius:12px;padding:10px;outline:none}textarea:focus,input.q:focus{border-color:var(--cyan);box-shadow:0 0 0 3px rgba(58,214,255,.11)}textarea{min-height:42px;resize:vertical}.idea-card textarea{width:240px;height:42px}.sources{margin:8px 0 0;padding-left:18px}.sources li{margin:5px 0;word-break:break-word}
.review-card{margin-bottom:16px}.review-top{display:flex;justify-content:space-between;gap:12px;align-items:flex-start}.scene{display:grid;grid-template-columns:minmax(180px,320px) minmax(0,1fr);gap:18px;padding:18px 0;border-top:1px solid var(--line)}.scene:first-of-type{border-top:0}.scene .main{width:100%;max-width:300px;aspect-ratio:9/16;height:auto;object-fit:cover;border-radius:20px;border:1px solid var(--line2);background:#080a0f;box-shadow:0 20px 50px rgba(0,0,0,.3)}.scene .main.ok{border-color:rgba(119,227,155,.9);box-shadow:0 0 0 4px rgba(119,227,155,.15),0 20px 50px rgba(0,0,0,.3)}.noimg{display:flex;align-items:center;justify-content:center;color:var(--muted)}.strip{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}.strip form button{padding:0;border-radius:14px;overflow:hidden;background:transparent;min-height:0}.strip img{width:76px;height:134px;object-fit:cover;display:block;border:2px solid transparent;border-radius:13px}.strip img.sel{border-color:var(--yellow);box-shadow:0 0 0 3px rgba(255,212,0,.2)}.strip form button{position:relative}.strip form button.saving::after{content:'…';position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:rgba(0,0,0,.45);color:#fff;font-weight:900;font-size:22px}.strip form button:has(img.sel)::before{content:'✓ in use';position:absolute;left:4px;top:4px;z-index:1;background:var(--yellow);color:#0b0b0b;font-size:10px;font-weight:900;padding:2px 6px;border-radius:8px}.strip-group h4{margin:10px 0 0;font-size:13px}.strip-group .hint{font-size:12px;color:var(--muted)}.cap{font-size:11px;color:var(--muted);width:86px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}.status-ok{color:#98f6b4;font-weight:900}.status-wait{color:#ffd18b;font-weight:900}.scene textarea.p{width:min(520px,100%);height:66px}.scene input.q{width:min(360px,100%)}
.library-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:16px}.reel{padding:0;overflow:hidden}.poster{position:relative;background:#080a0f;aspect-ratio:9/16}.poster img,.poster video,.play-poster{width:100%;height:100%;object-fit:cover;display:block}.play-poster{position:relative;padding:0;border:0;border-radius:0;background:#080a0f;color:var(--text);min-height:0}.play-poster:hover{transform:none}.play-poster span{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);background:rgba(0,0,0,.66);border:1px solid rgba(255,255,255,.22);border-radius:999px;padding:10px 14px;font-weight:950}.play-poster .placeholder{height:100%;display:flex;align-items:center;justify-content:center;color:var(--muted);background:linear-gradient(135deg,rgba(255,212,0,.12),rgba(58,214,255,.11))}.poster video{background:#000}.reel-body{padding:14px}.metric-row{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin:10px 0}.metric{border-radius:12px;background:rgba(255,255,255,.045);padding:8px;text-align:center}.metric b{display:block}.copy-row{display:grid;grid-template-columns:1fr 1fr;gap:8px}.copy-row button,.reel .btn{font-size:12px;padding:7px 9px;border-radius:11px}.carousel-actions{display:grid;grid-template-columns:1fr;gap:8px;margin-top:10px}.slide-links{display:flex;gap:6px;flex-wrap:wrap}.slide-links a{font-size:11px;padding:4px 7px;border-radius:9px}.table-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}.analytics-table{width:100%;min-width:760px;border-collapse:separate;border-spacing:0 8px}.analytics-table th{text-align:left;color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.08em}.analytics-table td{padding:10px;background:rgba(255,255,255,.035);border-top:1px solid var(--line);border-bottom:1px solid var(--line)}.analytics-table td:first-child{border-left:1px solid var(--line);border-radius:12px 0 0 12px}.analytics-table td:last-child{border-right:1px solid var(--line);border-radius:0 12px 12px 0}.tab-badge{display:inline-flex;align-items:center;justify-content:center;min-width:18px;height:18px;margin-left:5px;padding:0 5px;border-radius:999px;background:var(--red);color:#fff;font-size:10px;font-weight:950}.tab-badge[hidden]{display:none}.bar{height:9px;background:#081018;border-radius:999px;overflow:hidden;min-width:90px}.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--cyan),var(--yellow));border-radius:999px}.health-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:12px}.kpi{background:rgba(0,0,0,.18);border:1px solid var(--line);border-radius:18px;padding:14px}.kpi span{display:block;color:var(--muted);font-size:12px;font-weight:800}.kpi b{display:block;font-size:24px;line-height:1.15;margin-top:3px}.alert-banner{border-radius:20px;padding:14px 16px;margin-bottom:16px;border:1px solid rgba(119,227,155,.35);background:rgba(119,227,155,.09);color:#d7ffe3}.alert-banner.warn{border-color:rgba(255,184,107,.38);background:rgba(255,184,107,.1);color:#ffe0ba}.alert-banner.bad{border-color:rgba(255,107,122,.42);background:rgba(255,107,122,.1);color:#ffd0d6}.alert-banner ul{margin:6px 0 0;padding-left:20px}.meter-list{display:grid;gap:10px}.meter-row{display:grid;grid-template-columns:minmax(95px,.5fr) minmax(160px,1fr) auto;gap:10px;align-items:center}.meter-row b{font-size:13px}.prebox{max-height:260px;overflow:auto;white-space:pre-wrap;background:#080a0f;border:1px solid var(--line);border-radius:14px;padding:12px;color:#cfd8ea}.run-outcome{font-weight:950}.run-done{color:#99f6b5}.run-dropped,.run-cancelled{color:#ffd18b}.run-failed{color:#ff9aa5}.carousel-modal[hidden]{display:none}.carousel-modal{position:fixed;inset:0;z-index:80;background:rgba(0,0,0,.78);backdrop-filter:blur(12px);display:grid;place-items:center;padding:22px}.carousel-dialog{width:min(1040px,96vw);max-height:94vh;background:#0d1119;border:1px solid var(--line2);border-radius:24px;box-shadow:var(--shadow);overflow:hidden}.carousel-head{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 14px;border-bottom:1px solid var(--line)}.carousel-frame{position:relative;background:#05070b}.carousel-track{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;scroll-behavior:smooth;-webkit-overflow-scrolling:touch;gap:0}.carousel-slide{position:relative;margin:0;min-width:100%;height:min(76vh,720px);display:grid;place-items:center;scroll-snap-align:center;padding:14px 14px 56px}.carousel-slide img{height:calc(min(76vh,720px) - 70px);width:auto;max-width:100%;aspect-ratio:4/5;object-fit:contain;border-radius:18px;border:1px solid var(--line);background:#000}.carousel-slide figcaption{position:absolute;bottom:12px;left:50%;transform:translateX(-50%);background:rgba(0,0,0,.68);border:1px solid rgba(255,255,255,.18);border-radius:999px;padding:7px 11px;font-size:12px}.carousel-arrow{position:absolute;top:50%;transform:translateY(-50%);z-index:2;border-radius:999px;background:rgba(10,13,19,.78)}.carousel-arrow.prev{left:14px}.carousel-arrow.next{right:14px}.carousel-counter{font-weight:950;color:#fff2a1}.log-toolbar{display:flex;gap:10px;margin-bottom:12px}.log-toolbar input{flex:1;color:var(--text);background:#0a0d13;border:1px solid var(--line2);border-radius:13px;padding:10px}.logbox{display:grid;gap:6px;max-height:620px;overflow:auto}.log-line{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px;border:1px solid rgba(255,255,255,.06);background:rgba(0,0,0,.2);border-radius:11px;padding:8px 10px;color:#cbd5e8}.settings-json{white-space:pre-wrap;background:#080a0f;border:1px solid var(--line);border-radius:16px;padding:14px;overflow:auto}.toast-wrap{position:fixed;right:18px;bottom:18px;z-index:50;display:grid;gap:10px}.toast{padding:12px 14px;border-radius:15px;border:1px solid var(--line2);background:#171e2c;box-shadow:var(--shadow);max-width:360px}.toast.ok{border-color:rgba(119,227,155,.45);color:#d7ffe3}.toast.bad{border-color:rgba(255,107,122,.55);color:#ffd4d9}.loading{opacity:.65;animation:pulse 1.2s infinite alternate}@keyframes pulse{to{opacity:.35}}
@media (max-width:1100px){#topbar-dynamic{grid-template-columns:1fr}.top-actions{justify-content:flex-start}.hero,.idea-card{grid-template-columns:1fr}.queue-board{grid-template-columns:repeat(2,minmax(0,1fr))}.topbar-inner{grid-template-columns:1fr}.top-actions{justify-content:flex-start}.kv{grid-template-columns:1fr 1fr}.grid.cols-2,.grid.cols-3{grid-template-columns:1fr}}
@media (max-width:680px){main{padding:14px 12px 80px}.topbar-inner{padding:12px}.brand h1{font-size:15px}.chips{max-height:74px;overflow:auto}.hero-main{min-height:auto}.stepper{grid-template-columns:repeat(4,1fr)}.queue-board{grid-template-columns:1fr}.scene{grid-template-columns:1fr}.review-top{display:block}.copy-row,.metric-row,.kv,.health-grid{grid-template-columns:1fr}.meter-row{grid-template-columns:1fr;gap:5px}.idea-card textarea{width:100%}.scene-table{font-size:12px}.scene-table th:nth-child(3),.scene-table td:nth-child(3){display:none}.title{font-size:19px}.carousel-modal{padding:10px}.carousel-dialog{width:100%;border-radius:18px}.carousel-slide{height:72vh;padding:8px 8px 52px}.carousel-slide img{height:calc(72vh - 60px)}.carousel-arrow{top:auto;bottom:14px;transform:none}.carousel-head h3{font-size:14px}}

/* v3 creator-first layout overrides */
body{overflow-x:hidden}.topbar{height:64px}.topbar-inner{height:64px;padding:8px 18px;grid-template-columns:minmax(0,1fr) auto}.brand{min-width:0}.brand img{width:38px;height:38px}.brand h1{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.brand span{font-size:11px}#topbar-dynamic{display:flex;justify-content:flex-end}.top-pill{min-height:34px;white-space:nowrap}.topbar form button{min-height:34px;padding:7px 11px}.app-shell{max-width:1480px;margin:0 auto;padding:18px 20px 90px}.nav-wrap{position:relative}.nav{scroll-snap-type:x proximity;overscroll-behavior-x:contain;-webkit-overflow-scrolling:touch}.nav button{scroll-snap-align:start;flex:0 0 auto}.nav-fade{pointer-events:none;position:absolute;right:-1px;top:0;width:42px;height:48px;background:linear-gradient(90deg,rgba(11,13,18,0),var(--bg))}.content{min-width:0}.needs-strip{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin-bottom:18px}.need-card{display:flex;justify-content:space-between;gap:12px;align-items:center;border:1px solid rgba(255,212,0,.24);background:linear-gradient(135deg,rgba(255,212,0,.105),rgba(58,214,255,.06));border-radius:18px;padding:14px}.need-card b{display:block;font-size:16px}.post-card{align-items:stretch;justify-content:flex-start}.post-card .post-copy{flex:1}.post-card img,.post-card .cover-ph{width:74px;aspect-ratio:9/16;object-fit:cover;border-radius:12px;border:1px solid var(--line2);background:#07090e;display:grid;place-items:center;color:var(--muted);flex:0 0 auto}.post-copy{display:grid;gap:7px;align-content:center;min-width:0}.post-copy b{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.post-actions{display:flex;gap:7px;flex-wrap:wrap}.post-actions button,.post-actions .btn{min-height:34px;font-size:12px;padding:6px 9px}.home-section{margin-top:18px}.lane-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}.lane-card{border:1px solid var(--line);border-radius:18px;background:rgba(255,255,255,.035);padding:14px}.mini-progress{display:grid;gap:8px}.mini-job{padding:8px 9px;border-radius:12px;background:rgba(0,0,0,.16);border:1px solid rgba(255,255,255,.06)}.mini-job b{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.queue-list{display:grid;gap:10px}.qitem.compact{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:12px;align-items:center}.qnum{width:30px;height:30px;border-radius:999px;display:grid;place-items:center;background:rgba(255,212,0,.15);color:#fff4a8;font-weight:950}.caption-block{white-space:pre-line;background:rgba(0,0,0,.16);border:1px solid rgba(255,255,255,.06);border-radius:14px;padding:10px;margin:10px 0;color:#e7edf8}.hashtags{display:flex;gap:5px;flex-wrap:wrap;margin:8px 0}.posted-badge{position:absolute;top:10px;left:10px;background:rgba(119,227,155,.92);color:#06140a;border:0}.roadmap-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;margin-bottom:14px}.roadmap-group{margin:18px 0}.roadmap-group h3{font-size:15px;color:#fff4a8;text-transform:uppercase;letter-spacing:.08em}.lab-card video{width:100%;max-height:560px;border-radius:12px;background:#000;display:block;margin-bottom:10px}.lab-card h3{margin:4px 0}.roadmap-card{display:grid;gap:10px}.roadmap-title{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.robot-take{display:grid;grid-template-columns:38px 1fr;gap:10px;align-items:start;background:rgba(58,214,255,.075);border:1px solid rgba(58,214,255,.24);border-radius:16px;padding:10px}.robot-take img{width:34px;height:34px;border-radius:10px;background:#080a0f}.roadmap-note{font:inherit;color:var(--text);background:#0a0d13;border:1px solid var(--line2);border-radius:12px;padding:10px;min-width:min(100%,280px);height:38px}.vote-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.done-details summary{cursor:pointer;color:var(--muted);font-weight:900;margin:12px 0}.system-links{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}.system-links a{border:1px solid var(--line);background:rgba(255,255,255,.045);border-radius:999px;padding:7px 10px;color:#dfe7f3;font-weight:850}.system-block{scroll-margin-top:78px;margin-bottom:18px}.settings-json{max-height:420px;overflow:auto;background:#080a0f;border:1px solid var(--line);border-radius:14px;padding:12px;color:#cfd8ea}.logbox{height:min(62vh,680px);overflow:auto;background:#07090e;border:1px solid var(--line);border-radius:18px;padding:10px}.log-line{font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;color:#cbd5e7;border-bottom:1px solid rgba(255,255,255,.04);padding:5px 2px;white-space:pre-wrap;word-break:break-word}.toast-wrap{position:fixed;top:74px;bottom:auto;right:auto;left:50%;transform:translateX(-50%);z-index:100;display:grid;align-content:start;gap:8px;width:min(460px,calc(100vw - 20px));pointer-events:none}.toast-wrap .toast{pointer-events:auto}.toast{font-size:15px;font-weight:800;padding:14px 16px;box-shadow:0 18px 50px rgba(0,0,0,.55);animation:toastIn .18s ease-out;transition:opacity .35s}.toast.ok{background:#12301f;border-color:rgba(119,227,155,.7);color:#d7ffe3}.toast.bad{background:#3a141a;border-color:rgba(255,107,122,.75);color:#ffd4d9}.toast.out{opacity:0}@keyframes toastIn{from{transform:translateY(-8px);opacity:0}to{transform:none;opacity:1}}.vote-row button.selected{outline:3px solid var(--yellow);outline-offset:2px;box-shadow:0 0 0 6px rgba(255,212,0,.15)}.vote-saved{background:rgba(119,227,155,.16)!important;border-color:rgba(119,227,155,.6)!important;color:#c9ffd9!important}.toast{padding:10px 12px;border-radius:14px;border:1px solid var(--line2);background:#111825;box-shadow:var(--shadow);font-weight:900}.toast.ok{border-color:rgba(119,227,155,.35)}.toast.bad{border-color:rgba(255,107,122,.4)}.loading:empty:before{content:"Loading…";display:block;color:var(--muted);padding:18px;border:1px dashed var(--line2);border-radius:18px;text-align:center}
@media (min-width:1100px){.app-shell{display:grid;grid-template-columns:210px minmax(0,1fr);gap:22px;align-items:start}.nav-wrap{position:sticky;top:82px}.nav{display:grid;overflow:visible;padding:0}.nav button{justify-content:flex-start;width:100%}.nav-fade{display:none}.topbar-inner{padding-left:20px;padding-right:20px}}
@media (max-width:1100px){#topbar-dynamic{grid-template-columns:none}.top-actions{justify-content:flex-end}.brand span{display:none}.lane-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.app-shell{padding-top:14px}}
@media (max-width:680px){body{font-size:14px}.app-shell{padding:12px 10px 80px}.topbar-inner{padding:8px 10px;gap:8px;grid-template-columns:minmax(0,1fr) auto}.brand img{width:34px;height:34px;border-radius:10px}.brand h1{font-size:14px}.top-pill{font-size:11px;padding:4px 8px;max-width:132px;overflow:hidden;text-overflow:ellipsis}.topbar form button{font-size:12px;padding:6px 9px}.chips{max-height:none;overflow:visible}.nav{padding-bottom:10px}.nav button{min-height:38px;padding:8px 10px}.section-head h2{font-size:19px}.card{padding:14px;border-radius:18px}.hero{grid-template-columns:1fr}.lane-grid,.needs-strip{grid-template-columns:1fr}.qitem.compact{grid-template-columns:auto minmax(0,1fr)}.qitem.compact .qactions{grid-column:2}.library-grid{grid-template-columns:1fr}.scene-table{min-width:620px}.idea-card>div{overflow-x:auto}.toast-wrap{left:10px;right:10px;transform:none;width:auto}.post-card{display:grid;grid-template-columns:auto minmax(0,1fr)}}
@media (max-width:430px){.post-card img,.post-card .cover-ph{width:58px}.need-card{padding:12px}.grid.cards{grid-template-columns:1fr}.analytics-table{min-width:680px}}

"""

JS = r"""

const TAB_ALIASES={overview:'home',review:'home',activity:'system',health:'system',failed:'system',settings:'system'};
function normTab(t){return TAB_ALIASES[t] || t || 'home'}
const S = {sigs:{}, sceneVersions:{}, activeTab:normTab(location.hash==='#review'?'home':(localStorage.getItem('factoryTab') || 'home')), busy:false};
const $ = (q, root=document) => root.querySelector(q);
const $$ = (q, root=document) => [...root.querySelectorAll(q)];
function toast(msg, ok=true){const w=$('#toasts'); const d=document.createElement('div'); d.className='toast '+(ok?'ok':'bad'); d.setAttribute('role','status'); d.textContent=(ok?'✅ ':'⚠️ ')+(msg || (ok?'Done':'Something went wrong')); w.appendChild(d); setTimeout(()=>d.classList.add('out'),5200); setTimeout(()=>d.remove(),5600)}
function playingWithin(el){return !!el && $$('video,audio',el).some(v=>!v.paused && !v.ended)}
document.addEventListener('click',async e=>{const b=e.target.closest('[data-gpt-copy]'); if(!b) return; const n=($('#gpt-n')?.value)||'10'; const url='/api/chatgpt-prompt?n='+encodeURIComponent(n); try{if(window.ClipboardItem&&navigator.clipboard?.write){await navigator.clipboard.write([new ClipboardItem({'text/plain':fetch(url,{cache:'no-store'}).then(r=>r.blob())})])}else{const t=await (await fetch(url,{cache:'no-store'})).text(); await navigator.clipboard.writeText(t)} toast('Prompt copied — now paste it into ChatGPT')}catch(err){toast('Could not copy automatically — opening the prompt; select all and copy it',false); window.open(url,'_blank')}});
function editingWithin(el){return !!el && (el.contains(document.activeElement) && /^(TEXTAREA|INPUT|SELECT)$/.test(document.activeElement.tagName))}
function patch(id, html, sig, force=false){const el=document.getElementById(id); if(!el) return; if(!force && S.sigs[id]===sig) return; if(!force && (playingWithin(el) || editingWithin(el) || el.dataset.busy==='1')) return; const openD=$$('details[id][open]',el).map(d=>d.id); el.innerHTML=html; openD.forEach(i=>{const d=document.getElementById(i); if(d) d.open=true}); applyLibFilter(); applyASort(); el.classList.remove('loading'); S.sigs[id]=sig; hydrateTabs(); applyLogFilter(); maybeScrollReview();}
function hydrateTabs(){S.activeTab=normTab(S.activeTab); $$('.nav button').forEach(b=>{const on=normTab(b.dataset.tab)===S.activeTab; b.classList.toggle('active',on);}); $$('.view').forEach(v=>v.classList.toggle('active', v.id==='tab-'+S.activeTab));}
function setBadge(id,n){const b=$(id); if(!b) return; b.textContent=n?String(n):''; b.hidden=!n;}
function updateCounts(c={}){setBadge('#badge-ideas',(c.proposed||0)+(c.revise||0)); setBadge('#badge-ready',c.finished||0); setBadge('#badge-system',c.alerts||0);}
function maybeScrollReview(){if(location.hash==='#review' && S.activeTab==='home'){const el=$('#review-section'); if(el && !el.classList.contains('loading')){history.replaceState(null,'',location.pathname+location.search); setTimeout(()=>el.scrollIntoView({block:'start'}),60);}}}
async function state(force=false){let r,j; try{r=await fetch('/api/state',{cache:'no-store'}); j=await r.json()}catch(e){return} if(!r.ok) return; if(j.build&&window.BUILD&&j.build!==window.BUILD){location.reload();return} for(const [id,sec] of Object.entries(j.sections)) patch(id,sec.html,sec.sig,force||id==='topbar-dynamic'||id==='hero'||id==='activity-log'); updateCounts(j.counts||{}); for(const [id,v] of Object.entries(j.scenes||{})){const el=document.getElementById(id); if(!el) continue; const busy=editingWithin(el)||el.dataset.busy==='1'; if(el.dataset.v!==v&&!busy) refreshScene(el);}}
async function refreshScene(el){if(!el) return; try{const r=await fetch(`/frag/scene?slug=${encodeURIComponent(el.dataset.slug)}&idx=${el.dataset.idx}`,{cache:'no-store'}); if(!r.ok) return; const j=await r.json(); const tmp=document.createElement('div'); tmp.innerHTML=j.html; el.replaceWith(tmp.firstElementChild); const c=document.getElementById('cnt-'+CSS.escape(el.dataset.slug)); if(c) c.textContent=`${j.ok}/${j.total} images approved`;}catch(e){}}
function closeCarousel(){const m=$('#carousel-modal'); if(m){m.hidden=true; $('#carousel-track')?.replaceChildren();}}
function updateCarouselCounter(){const t=$('#carousel-track'),c=$('#carousel-counter'); if(!t||!c||!t.children.length) return; c.textContent=`${(S.car||0)+1}/${t.children.length}`;}
function showSlide(i){const t=$('#carousel-track'); if(!t||!t.children.length) return; const n=t.children.length; S.car=Math.max(0,Math.min(n-1,i)); [...t.children].forEach((f,k)=>f.classList.toggle('on',k===S.car)); $('.carousel-arrow.prev')?.toggleAttribute('disabled',S.car===0); $('.carousel-arrow.next')?.toggleAttribute('disabled',S.car===n-1); updateCarouselCounter();}
function carouselGo(d){showSlide((S.car||0)+d)}
(()=>{let x0=null; document.addEventListener('touchstart',e=>{if(e.target.closest('#carousel-track')) x0=e.touches[0].clientX},{passive:true}); document.addEventListener('touchend',e=>{if(x0===null) return; const dx=e.changedTouches[0].clientX-x0; x0=null; if(Math.abs(dx)>40) carouselGo(dx<0?1:-1)},{passive:true});})();
function openCarousel(btn){let slides=[]; try{slides=JSON.parse(btn.dataset.slides||'[]')}catch(e){} if(!slides.length) return; const m=$('#carousel-modal'),t=$('#carousel-track'),title=$('#carousel-title'); if(!m||!t) return; title.textContent=btn.dataset.title||'Carousel'; t.replaceChildren(); slides.forEach((s,i)=>{const fig=document.createElement('figure'); fig.className='carousel-slide'; const img=document.createElement('img'); img.loading='eager'; img.decoding='async'; img.alt=s.name||`Slide ${i+1}`; img.src=s.url; const cap=document.createElement('figcaption'); const a=document.createElement('a'); a.href=s.url; a.download=s.name||''; a.textContent=`Download ${s.name||'slide'}`; cap.append(`${i+1}. `,a); fig.append(img,cap); t.append(fig);}); m.hidden=false; showSlide(0);}
document.addEventListener('keydown',e=>{if(!$('#carousel-modal')?.hidden){if(e.key==='ArrowRight'){carouselGo(1);return} if(e.key==='ArrowLeft'){carouselGo(-1);return}} if(e.key==='Escape') closeCarousel();});
document.addEventListener('click',e=>{if(e.target.id==='carousel-modal'||e.target.closest('[data-carousel-close]')){closeCarousel();return} const step=e.target.closest('[data-carousel-step]'); if(step){carouselGo(Number(step.dataset.carouselStep||1)); return} const car=e.target.closest('[data-carousel]'); if(car){openCarousel(car);return} const tab=e.target.closest('[data-tab]'); if(tab){S.activeTab=normTab(tab.dataset.tab); localStorage.setItem('factoryTab',S.activeTab); hydrateTabs(); if(tab.dataset.jump==='review'){history.replaceState(null,'','#review'); maybeScrollReview()} else if(tab.tagName==='BUTTON'){history.replaceState(null,' ',location.pathname)} return} const copy=e.target.closest('[data-copy]'); if(copy&&!copy.disabled){navigator.clipboard.writeText(copy.dataset.copy||'').then(()=>toast(copy.dataset.copyLabel||'Copied')).catch(()=>toast('Could not copy',false)); return} const play=e.target.closest('[data-video]'); if(play){const v=document.createElement('video'); v.controls=true; v.autoplay=true; v.preload='metadata'; v.src=play.dataset.video; play.replaceWith(v); v.play().catch(()=>{});}});
document.addEventListener('input',e=>{if(e.target.id==='log-filter') applyLogFilter();});
window.addEventListener('hashchange',()=>{if(location.hash==='#review'){S.activeTab='home'; hydrateTabs(); maybeScrollReview();}});
function applyLibFilter(){const f=S.lib||localStorage.getItem('libFilter')||'todo'; $$('[data-lib-filter]').forEach(b=>b.classList.toggle('on',b.dataset.libFilter===f)); let n=0; $$('#library-section .card.reel').forEach(c=>{const show=f==='all'||(f==='posted')===(c.dataset.posted==='1'); c.style.display=show?'':'none'; if(show) n++}); const c=$('#lib-count'); if(c) c.textContent=n+' shown';}
function applyASort(){const k=S.asort||localStorage.getItem('aSort')||'posted'; $$('[data-a-sort]').forEach(b=>b.classList.toggle('on',b.dataset.aSort===k)); const list=$('#a-list'); if(!list) return; const cards=$$('.a-card',list); cards.sort((a,b)=>parseFloat(b.dataset[k]||0)-parseFloat(a.dataset[k]||0)); cards.forEach(c=>list.appendChild(c));}
document.addEventListener('click',e=>{const b=e.target.closest('[data-a-sort]'); if(!b) return; S.asort=b.dataset.aSort; localStorage.setItem('aSort',S.asort); applyASort();});
document.addEventListener('click',e=>{const b=e.target.closest('[data-lib-filter]'); if(!b) return; S.lib=b.dataset.libFilter; localStorage.setItem('libFilter',S.lib); applyLibFilter();});
function applyLogFilter(){const q=($('#log-filter')?.value||'').toLowerCase(); $$('.log-line').forEach(l=>{l.style.display=!q||l.textContent.toLowerCase().includes(q)?'':'none'});}
document.addEventListener('submit',async e=>{const f=e.target; if(!(f instanceof HTMLFormElement)) return; e.preventDefault(); const path=new URL(f.action).pathname; const dangerous=['/delete-reel','/cancel','/restart-worker','/pause','/dismiss-failed']; if(dangerous.includes(path)&&!confirm(f.dataset.confirm||'Are you sure?')) return; const btn=e.submitter||f.querySelector('button'); if(btn?.disabled) return; const body=new URLSearchParams(new FormData(f,btn)); const label=btn?btn.innerHTML:''; const thumb=!!btn?.querySelector('img'); if(thumb){const st=btn.closest('.strip-group'); if(st&&!st.classList.contains('multi')) $$('img.sel',st).forEach(i=>i.classList.remove('sel')); btn.querySelector('img').classList.toggle('sel'); btn.classList.add('saving'); btn.disabled=true} else if(btn){btn.disabled=true; btn.innerHTML='⏳ Saving…'} const holder=f.closest('.scene,.card,.column,#topbar-dynamic'); if(holder) holder.dataset.busy='1'; try{const res=await fetch(path,{method:'POST',body,headers:{'X-Fetch':'1'}}); const j=await res.json().catch(()=>({ok:false,msg:'The dashboard did not answer properly — please reload the page.'})); toast(j.msg||(j.ok?'Updated':'Action failed'),!!j.ok); if(j.reload){setTimeout(()=>location.reload(),1200); return} if(document.activeElement&&f.contains(document.activeElement)) document.activeElement.blur(); const scene=f.closest('.scene'); if(scene) await refreshScene(scene); await state(true);}catch(err){toast('Dashboard not reachable',false)} finally{if(btn){btn.disabled=false; if(thumb) btn.classList.remove('saving'); else btn.innerHTML=label} if(holder) delete holder.dataset.busy;}});
window.addEventListener('load',()=>{hydrateTabs(); state(true); setInterval(()=>state(false),2500);});

"""


def form(action, slug, label, cls="", field=None, placeholder="", confirm=""):
    extra = f'<textarea name="note" placeholder="{E(placeholder)}" required></textarea> ' if field else ""
    c = f' data-confirm="{E(confirm)}"' if confirm else ""
    return (f'<form method="post" action="/{action}"{c}><input type="hidden" name="t" value="{TOKEN}">'
            f'<input type="hidden" name="slug" value="{E(slug)}">{extra}<button class="{cls}">{label}</button></form>')


def pform(action, fields, label, cls="", inner="", disabled=False, confirm=""):
    hidden = "".join(f'<input type="hidden" name="{E(str(k))}" value="{E(str(v))}">' for k, v in fields.items())
    c = f' data-confirm="{E(confirm)}"' if confirm else ""
    return (f'<form method="post" action="/{action}"{c}><input type="hidden" name="t" value="{TOKEN}">{hidden}{inner}'
            f'<button class="{cls}"{" disabled" if disabled else ""}>{label}</button></form>')


def read_json(p, default=None):
    try:
        return json.loads(p.read_text())
    except Exception:
        return {} if default is None else default


def spec_path(state, slug):
    return fx.Q / state / f"{slug}.json"


def load_spec_path(p):
    try:
        d = json.loads(p.read_text())
        d.setdefault("slug", p.stem)
        return d
    except Exception:
        return {"slug": p.stem, "title": p.stem, "genre": "?", "scenes": [], "sources": [], "hashtags": []}


def queue_paths(state):
    key = (lambda p: p.stat().st_mtime) if state in ("ready", "finishing", "proposed", "revise") else (lambda p: p.name)
    return sorted((fx.Q / state).glob("*.json"), key=key)


def queue_specs(state):
    return [load_spec_path(p) for p in queue_paths(state)]


def signature(obj):
    return hashlib.md5(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:12]


def file_sig(paths):
    data = []
    for p in paths:
        try:
            data.append((str(p.relative_to(ROOT) if p.is_relative_to(ROOT) else p), p.stat().st_mtime, p.stat().st_size))
        except Exception:
            data.append((str(p), 0, 0))
    return signature(data)


def safe_link(u):
    u = str(u)
    return f'<a href="{E(u)}" target="_blank" rel="noopener noreferrer">{E(u)}</a>' if u.startswith(("http://", "https://")) else E(u)


def fmt_dur(seconds):
    if seconds is None:
        return "—"
    try:
        seconds = max(0, int(seconds))
    except Exception:
        return "—"
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds//60}m {seconds%60:02d}s"
    if seconds < 86400:
        return f"{seconds//3600}h {(seconds%3600)//60:02d}m"
    return f"{seconds//86400}d {(seconds%86400)//3600}h"


def now_ts():
    return time.time()


def rel_media(prefix, p):
    return f'/{prefix}/' + urllib.parse.quote(str(p.relative_to(MEDIA[prefix])), safe="/")


def status_chip(text, cls=""):
    return f'<span class="chip {cls}">{text}</span>'


def health_snapshot():
    """fx.health shells out to du; keep dashboard calls cached for at least 60 seconds."""
    t, val = _CACHE["health"]
    if now_ts() - t < 60 and val:
        return val
    try:
        val = fx.health(quiet=True, days=7)
    except Exception as e:
        val = {"window_days": 7, "worker": bool(fx.worker_pid()), "paused": fx.PAUSED.exists(),
               "outcomes": {}, "avg_minutes_per_reel": None, "avg_phase_seconds": {}, "avg_score": None,
               "real_share": None, "moving_share": None, "source_hit_rate": {}, "judge_timeouts": 0,
               "stuck": [], "queue": counts_snapshot(), "recent_errors": [str(e).splitlines()[0][:260]],
               "disk_mb": {}, "free_gb": None, "drop_reasons": [], "alerts": [f"health check failed: {str(e).splitlines()[0][:220]}"]}
    _CACHE["health"] = (now_ts(), val)
    return val


def alert_count():
    return len(health_snapshot().get("alerts") or [])


def get_ig_status(insights):
    cfg = fx.ST / "instagram.json"
    if not cfg.exists():
        return {"connected": False, "label": "Instagram not connected", "last": ""}
    d = read_json(cfg, {})
    user = d.get("username") or "connected"
    last = ""
    if insights:
        last = max((str(v.get("synced", "")) for v in insights.values()), default="")
    return {"connected": True, "label": f"Instagram @{user}", "last": last}


def system_health():
    t, val = _CACHE["sys"]
    if now_ts() - t < 10:
        return val
    disk = shutil.disk_usage(ROOT)
    disk_free_gb = disk.free / (1024 ** 3)
    mem = {"label": "RAM —", "level": "warn"}
    try:
        if not fx.plat.IS_MAC:
            pct = fx.plat.ram_used_pct()
            if pct is None:
                raise RuntimeError
            free = fx.plat.ram_gb() * (100 - pct) / 100
            mem = {"label": f"RAM {free:.1f} GB free", "level": "good" if pct < 78 else "warn" if pct < 90 else "bad"}
            raise StopIteration
        total = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, timeout=2).strip())
        vm = subprocess.check_output(["vm_stat"], text=True, timeout=2)
        page_size = int(re.search(r"page size of (\d+) bytes", vm).group(1))
        vals = {}
        for line in vm.splitlines():
            m = re.match(r"Pages ([^:]+):\s+([0-9.]+)", line)
            if m:
                vals[m.group(1)] = int(m.group(2).replace(".", "")) * page_size
        free = vals.get("free", 0) + vals.get("inactive", 0) + vals.get("speculative", 0)
        pct_free = free / total if total else 0
        mem = {"label": f"RAM {free/(1024**3):.1f} GB free", "level": "good" if pct_free > .22 else "warn" if pct_free > .10 else "bad"}
    except (Exception, StopIteration):
        pass
    val = {"disk": {"label": f"Disk {disk_free_gb:.0f} GB free", "level": "good" if disk_free_gb > 40 else "warn" if disk_free_gb > 15 else "bad"}, "mem": mem}
    _CACHE["sys"] = (now_ts(), val)
    return val


def ollama_status():
    t, val = _CACHE["ollama"]
    if now_ts() - t < 10:
        return val
    out = {"loaded": False, "label": "Art Director idle", "level": "warn"}
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=0.6) as r:
            d = json.load(r)
        names = [m.get("name") or m.get("model", "") for m in d.get("models", [])]
        loaded = any("qwen" in n.lower() or "vl" in n.lower() for n in names)
        out = {"loaded": loaded, "label": "Art Director loaded" if loaded else "Art Director idle", "level": "good" if loaded else "warn"}
    except Exception:
        out = {"loaded": False, "label": "Art Director offline", "level": "bad"}
    _CACHE["ollama"] = (now_ts(), out)
    return out


def counts_snapshot():
    return {s: len(list((fx.Q / s).glob("*.json"))) for s in QUEUE_STATES}


def render_topbar():
    paused = fx.PAUSED.exists()
    alerts = alert_count()
    if alerts:
        pill = f'<button type="button" class="chip bad top-pill" data-tab="system">⚠ {alerts} alert{"s" if alerts != 1 else ""}</button>'
    else:
        pill = f'<button type="button" class="chip {"warn" if paused else "good"} top-pill" data-tab="system">{"⏸ Paused" if paused else "● Running"}</button>'
    toggle = pform("resume" if paused else "pause", {}, "▶ Resume" if paused else "⏸ Pause", "ok" if paused else "ghost",
                   confirm="Pause the factory after the current safe point?" if not paused else "")
    return f'<div class="top-actions">{pill}{toggle}</div>'


def phase_fraction(p):
    phases = list(getattr(fx, "PHASES", [])) or list(PHASE_LABELS)
    ph = p.get("phase") or "images"
    idx = phases.index(ph) if ph in phases else 0
    step = p.get("step") or 0
    total = p.get("total") or 0
    intra = max(0, min(1, step / total)) if total else 0
    return max(0, min(1, (idx + intra) / max(1, len(phases))))


def event_tail(slug=None, n=5):
    if not fx.LOG.exists():
        return []
    lines = fx.LOG.read_text(errors="replace").splitlines()[-220:]
    if slug:
        lines = [l for l in lines if slug in l]
    return lines[-n:]


def render_events(lines):
    if not lines:
        return '<div class="empty">No recent events yet.</div>'
    out = []
    for line in lines:
        ts, msg = (line[:19], line[20:]) if re.match(r"\d{4}-\d\d-\d\d ", line) else ("", line)
        out.append(f'<div class="event"><time>{E(ts)}</time>{E(msg)}</div>')
    return "".join(out)


def current_spec(slug):
    for state in ["producing", "finishing", "review", "ready", "done", "failed"]:
        p = fx.Q / state / f"{slug}.json"
        if p.exists():
            return load_spec_path(p), state
    return {"slug": slug, "title": slug, "genre": "?", "scenes": []}, "?"


def render_stepper(current):
    phases = list(getattr(fx, "PHASES", [])) or list(PHASE_LABELS)
    cur_i = phases.index(current) if current in phases else -1
    out = []
    for i, ph in enumerate(phases):
        cls = "current" if i == cur_i else "done" if cur_i >= 0 and i < cur_i else ""
        out.append(f'<div class="step {cls}">{E(PHASE_LABELS.get(ph, ph.title()))}</div>')
    return '<div class="stepper">' + "".join(out) + '</div>'


def progress_eta(p, avgs):
    phases = list(getattr(fx, "PHASES", [])) or list(PHASE_LABELS)
    ph = p.get("phase")
    if ph == "review" or ph not in phases:
        return None
    elapsed = now_ts() - (p.get("phase_started") or p.get("updated") or now_ts())
    cur_avg = avgs.get(ph)
    if not cur_avg:
        return None
    remain = max(0, cur_avg - elapsed)
    for nxt in phases[phases.index(ph) + 1:]:
        if nxt != "review":
            remain += avgs.get(nxt, 0)
    return remain if remain else None


def render_hero():
    progress = fx._read_json(fx.PROG, {})
    avgs = read_json(fx.PHASE_TIMES, {})
    active_slug = None
    for state in ["producing", "finishing", "review"]:
        ps = queue_paths(state)
        if ps:
            active_slug = ps[0].stem
            break
    if not active_slug:
        non_scout = [s for s, p in progress.items() if p.get("phase") != "scout"]
        active_slug = non_scout[0] if non_scout else None
    if active_slug:
        spec, state = current_spec(active_slug)
        p = progress.get(active_slug, {})
        ph = p.get("phase") or ("review" if state == "review" else "render" if state == "finishing" else "images")
        pct = int(phase_fraction({**p, "phase": ph}) * 100)
        elapsed = fmt_dur(now_ts() - (p.get("started") or p.get("phase_started") or now_ts()))
        eta = progress_eta({**p, "phase": ph}, avgs)
        detail = p.get("detail") or ("Waiting for the next progress update…" if state == "producing" else f"In {state}")
        step = f'{p.get("step", 0)}/{p.get("total", 0)}' if p.get("total") else "live"
        main = f"""
        <div class="card hero-main">
          <span class="big-status">Now producing · {E(PHASE_LABELS.get(ph, ph.title()))}</span>
          <h2 class="title" style="margin-top:14px">{E(spec.get('title', active_slug))}</h2>
          <p class="subtitle">{E(spec.get('genre','?'))} · {E(active_slug)} · {E(state)}</p>
          <div class="progress" style="margin:18px 0 8px"><i style="width:{pct}%"></i></div>
          <div class="tiny muted">{pct}% overall · step {E(step)} · {E(detail)}</div>
          {render_stepper(ph)}
          <div class="kv"><div><span class="muted tiny">Elapsed</span><b>{elapsed}</b></div><div><span class="muted tiny">ETA</span><b>{fmt_dur(eta)}</b></div><div><span class="muted tiny">Scenes</span><b>{len(spec.get('scenes', []))}</b></div></div>
          {scene_strip(active_slug, spec)}
        </div>"""
        events = f'<div class="card"><h3>Latest on this reel</h3><div class="event-list">{render_events(event_tail(active_slug, 5))}</div></div>'
    else:
        main = '<div class="card hero-main"><span class="big-status">Idle</span><h2 class="title" style="margin-top:14px">Nothing is producing right now</h2><p class="subtitle">Approve an idea or clear reviews to feed the pipeline.</p><div class="progress" style="margin-top:18px"><i style="width:0%"></i></div></div>'
        events = f'<div class="card"><h3>Recent activity</h3><div class="event-list">{render_events(event_tail(None, 5))}</div></div>'
    return f'<div class="hero">{main}<div class="grid hero-side">{events}{render_pipeline_card()}</div></div>'


def scene_strip(slug, spec):
    """Thumbnails of the visual picked for every scene of the reel in production (score + source)."""
    gen = ROOT / "assets" / "gen" / slug
    choices = read_json(gen / "choices.json", {}) or {}
    tiles = []
    for i, sc in enumerate(spec.get("scenes", [])):
        key = f"{i:02d}"
        img = next((gen / f"{key}{ext}" for ext in (".png", ".jpg") if (gen / f"{key}{ext}").exists()), None)
        c = choices.get(key) or {}
        pick = str(c.get("chosen") or "")
        src = "AI" if pick.startswith("ai") else "📷" if pick.startswith("stock") else ("📊" if any(sc.get(k) for k in ("map", "chart", "scale")) else "")
        moving = "🎥" if c.get("video") or (gen / f"{key}.broll.mp4").exists() else ""
        score = f'{c["score"]:.1f}' if isinstance(c.get("score"), (int, float)) else ""
        inner = f'<img loading="lazy" src="{rel_media("gen", img)}?v={int(img.stat().st_mtime)}" alt="">' if img else '<div class="strip-ph">…</div>'
        label = " ".join(x for x in (src, score and f"★{score}", moving) if x)
        tip = E(sc.get("text", ""), quote=True)
        tiles.append(f'<div class="strip-tile" title="{tip}">{inner}<span class="strip-n">{i + 1}</span>{f"<span class=strip-meta>{E(label)}</span>" if label else ""}</div>')
    if not tiles:
        return ""
    return ('<div class="strip-head tiny muted">Scenes · 📷 real photo · AI generated · ★ Art Director score · 🎥 moving footage</div>'
            '<div class="scene-strip">' + "".join(tiles) + "</div>")


def run_stats():
    """Throughput numbers from runs.jsonl: finished last 7 days, typical minutes per reel, success rate."""
    runs = []
    try:
        for line in (fx.ST / "runs.jsonl").read_text().splitlines()[-400:]:
            try:
                runs.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    week_ago = (datetime.datetime.now() - datetime.timedelta(days=7)).isoformat()
    recent = [r for r in runs if str(r.get("ts", "")) >= week_ago]
    done = [r for r in recent if r.get("outcome") == "done"]
    mins = [r["minutes"] for r in runs if r.get("outcome") == "done" and (r.get("minutes") or 0) >= 8][-25:]
    return {"week_done": len(done), "week_total": len(recent),
            "typical_min": median(mins) if mins else None,
            "success": (100 * len(done) / len(recent)) if recent else None}


def render_pipeline_card():
    st = run_stats()
    counts = counts_snapshot()
    queued = counts.get("ready", 0) + counts.get("finishing", 0) + counts.get("producing", 0)
    eta = fmt_dur(queued * st["typical_min"] * 60) if st["typical_min"] and queued else "—"
    ready_post = len(finished_videos())
    posted = len({r["slug"] for r in insights_rows()} | set(pub.published("reel")))
    cells = [("Made · 7 days", st["week_done"]), ("Typical reel", f'{st["typical_min"]:.0f} min' if st["typical_min"] else "—"),
             ("Success · 7 days", f'{st["success"]:.0f}%' if st["success"] is not None else "—"),
             ("Queue clears in", eta), ("In queue", queued), ("Finished · not posted", max(0, ready_post - posted))]
    body = "".join(f'<div><span class="muted tiny">{E(k)}</span><b>{E(str(v))}</b></div>' for k, v in cells)
    return f'<div class="card"><h3>Pipeline at a glance</h3><div class="kv kv-2">{body}</div></div>'


def scene_rows(spec):
    rows = []
    for i, sc in enumerate(spec.get("scenes", [])):
        txt = E(sc.get("text", ""))
        hi = sc.get("hi")
        if hi:
            txt = txt.replace(E(hi), f"<mark>{E(hi)}</mark>", 1)
        prompt = f'<div class="prompt">🖼 {E(sc.get("img", "reuses images"))}</div>' if sc.get("img") else '<div class="prompt">reuses images</div>'
        if sc.get("stock"):
            prompt += f'<div class="prompt">📷 {E(sc["stock"])}</div>'
        if sc.get("motion"):
            prompt += f'<div class="motion">🎬 {E(sc["motion"])}</div>'
        rows.append(f'<tr><td>{i}</td><td><b>{txt}</b><div class="tiny muted">{E(sc.get("layout", ""))}</div></td><td>“{E(sc.get("vo", ""))}”</td><td>{prompt}</td></tr>')
    if spec.get("cta"):
        c = spec["cta"]
        rows.append(f'<tr><td>CTA</td><td><b>{E(c.get("text", ""))}</b></td><td>“{E(c.get("vo", ""))}”</td><td><div class="prompt">reuses scene {E(str(c.get("img", 0)))}</div></td></tr>')
    return "".join(rows)


KINDS = {"footage": ("🎥 Footage reel", "real photos + stock video (AI clips only where nothing real exists)"),
         "animated": ("✏️ Animated reel", "a drawn world + props, explained by our robot")}


def reel_kind(spec, slug=""):
    """The two formats: 'footage' (real photos/video) or 'animated' (drawn world + robot) — a spec with a world."""
    if not spec.get("world") and slug and (fx.ROOT / "specs" / f"{slug}.json").exists():
        spec = load_spec_path(fx.ROOT / "specs" / f"{slug}.json")
    return "animated" if spec.get("world") else "footage"


def kind_badge(kind):
    return f'<span class="badge kind kind-{kind}">{KINDS.get(kind, ("?",))[0]}</span>' if kind in KINDS else ""


def idea_card(spec, revising_note=None):
    slug = spec.get("slug", "")
    tags = "".join(f'<span class="badge">{E(str(x))}</span>' for x in [spec.get("genre", "?"), spec.get("format", "?"), f"~{fx.est_seconds(spec):.0f}s" if spec.get("scenes") else "?s", f"{len(spec.get('scenes', []))} scenes", f"voice {spec.get('voice', '?')}"])
    clips = sum(1 for s in spec.get("scenes", []) if s.get("motion"))
    music_file = spec.get("music_file", "")
    music = (f'<audio controls preload="none" src="/music/{urllib.parse.quote(music_file)}.mp3" style="height:34px;width:100%;margin-top:8px"></audio>'
             if music_file and (fx.MUSIC / f"{music_file}.mp3").exists() else "")
    srcs = "".join(f"<li>{safe_link(u)}</li>" for u in spec.get("sources", []))
    hashtags = " ".join("#" + E(str(h).lstrip("#")) for h in spec.get("hashtags", []))
    kind = reel_kind(spec)
    if kind == "animated":
        look = (spec.get("world") or {}).get("look", "flat")
        why = spec.get("why_animated", "")
        fmt_line = f'{kind_badge(kind)} <b>{E(look)} look</b> — {KINDS[kind][1]}.' + (f' <span class="muted">Why not footage: {E(why)}</span>' if why else "")
        switch = pform("revise", {"slug": slug, "note": "Make this a FOOTAGE reel instead (real photos + stock video), same topic."}, "🎥 Make it a footage reel", "ghost", confirm="Send it back to be rewritten as a footage reel?")
    else:
        fmt_line = f'{kind_badge(kind)} {KINDS[kind][1]}.'
        switch = pform("revise", {"slug": slug, "note": "Make this an ANIMATED reel instead (drawn world + robot, BRAIN.md §3b), same topic — only if footage really can't show the payoff; otherwise keep it footage and say why."}, "✏️ Make it animated", "ghost", confirm="Send it back to be rewritten as an animated reel?")
    if revising_note is not None:
        actions = f'<div class="pitch">✏️ Being revised by the brain: “{E(revising_note)}”</div>'
    else:
        actions = '<div class="actions">' + form("approve", slug, "✅ Approve", "ok") + form("revise", slug, "✏️ Request revision", "mid", True, "What should change?") + form("decline", slug, "🚫 Decline", "no", True, "Why? (teaches the brain)") + switch + '</div>'
    return f"""
    <div class="card idea-card" id="idea-{E(slug)}">
      <div>
        <h3 class="title">{E(spec.get('title', slug))}</h3><div class="fmt-line">{fmt_line}</div><div class="tags">{tags}</div>
        <div class="pitch"><b>Why it works:</b> {E(spec.get('pitch', ''))}</div>
        <table class="scene-table"><tr><th>#</th><th>On screen</th><th>Voiceover</th><th>Visual direction</th></tr>{scene_rows(spec)}</table>
        {actions}
      </div>
      <aside class="surface">
        <b>{E(spec.get('kicker', ''))}</b><br><span class="muted">Theme {E(spec.get('theme', ''))} · <span class="swatch" style="background:{E(spec.get('accent', '#ffd400'))}"></span>{E(spec.get('accent', ''))}</span>
        <p><b>Music</b><br>{E(music_file)}<br><span class="muted">{E(spec.get('music', ''))}</span>{music}</p>
        <p><b>AI motion clips</b><br>{clips}</p>
        <p><b>Caption</b><br>{E(spec.get('caption', ''))}<br><span class="muted">{hashtags}</span></p>
        <b>Sources</b><ul class="sources small">{srcs}</ul>
      </aside>
    </div>"""


def chatgpt_panel(has_ideas):
    report = fx.GPT_REPORT.read_text().strip() if fx.GPT_REPORT.exists() else ""
    fix = report.split("paste it back into ChatGPT:", 1)[1].strip() if "paste it back into ChatGPT:" in report else ""
    rep = ""
    if report:
        rep = f'<div class="surface" style="margin-top:12px"><b>Last import</b><pre style="white-space:pre-wrap;margin:8px 0 0;font:12px/1.5 ui-monospace,monospace">{E(report)}</pre>'
        if fix:
            rep += f'<button type="button" class="mid" style="margin-top:10px" data-copy="{E(fix, quote=True)}" data-copy-label="Copied — paste it into the same ChatGPT chat">📋 Copy the fix-up message for ChatGPT</button>'
        rep += '</div>'
    opts = "".join(f'<option value="{k}"{" selected" if k == 10 else ""}>{k} ideas</option>' for k in (5, 10, 15))
    return (f'<details class="card" style="margin-bottom:16px"{"" if has_ideas and not report else " open"}><summary style="cursor:pointer;font-weight:900;font-size:17px">'
            '🤖 Get ideas from ChatGPT <span class="tiny muted" style="font-weight:600">— no Copilot needed</span></summary>'
            '<ol style="margin:12px 0;padding-left:20px;line-height:1.7">'
            '<li>Click <b>Copy prompt</b> (it already knows our rules, genres and every topic we have made).</li>'
            '<li>Open <a href="https://chatgpt.com" target="_blank" rel="noopener">chatgpt.com</a>, start a new chat (turn on <b>Search</b> or use a thinking model so it checks facts), paste, send.</li>'
            '<li>When it finishes, click ChatGPT\'s copy button under its answer and paste the whole answer in the box below → <b>Add these ideas</b>.</li>'
            '<li>Good ideas appear below for your approval. If some are rejected, copy the fix-up message back into the same ChatGPT chat and paste its new answer here again.</li></ol>'
            f'<div class="actions" style="align-items:center"><select id="gpt-n" class="q" style="font:inherit;color:var(--text);background:#0a0d13;border:1px solid var(--line2);border-radius:12px;padding:9px">{opts}</select>'
            '<button type="button" class="ok" data-gpt-copy>📋 Copy prompt for ChatGPT</button>'
            '<a class="btn ghost" href="/api/chatgpt-prompt?n=10" target="_blank" rel="noopener">Open prompt as text</a></div>'
            f'<form method="post" action="/import-ideas" style="margin-top:12px"><input type="hidden" name="t" value="{TOKEN}">'
            '<textarea name="text" required placeholder="Paste ChatGPT\'s whole answer here (the ```json block with the ideas)…" style="width:100%;min-height:140px;font:12px/1.5 ui-monospace,monospace"></textarea>'
            '<div class="actions"><button class="ok">➕ Add these ideas</button></div></form>' + rep + '</details>')


def render_ideas():
    proposed = queue_specs("proposed")
    revised = []
    for p in queue_paths("revise"):
        note = fx.Q / "revise" / f"{p.stem}.note.txt"
        revised.append(idea_card(load_spec_path(p), note.read_text().strip() if note.exists() else ""))
    top = chatgpt_panel(bool(proposed)) + '<div class="section-head"><div><h2>Ideas awaiting approval</h2><p>Approve the ones worth producing; ask for changes in plain English.</p></div>'
    top += (form("approve", "all", f"✅ Approve all {len(proposed)}", "ok") if len(proposed) > 1 else "") + '</div>'
    body = "".join(idea_card(s) for s in proposed) if proposed else '<div class="empty">No ideas waiting. The brain will propose more on its next run.</div>'
    if revised:
        body += '<div class="section-head"><div><h2>Being revised</h2><p>These are already sent back to the idea brain.</p></div></div>' + "".join(revised)
    return top + '<div class="grid">' + body + '</div>'


def approved_count(spec):
    ch = fx.choices(spec["slug"])
    idxs = fx.review_scenes(spec)
    return sum(1 for i in idxs if ch.get("%02d" % i, {}).get("approved")), len(idxs)


def scene_version(slug, i):
    img = fx.gen_dir(slug) / ("%02d.png" % i)
    blob = json.dumps([fx.cands(slug, i), fx.choices(slug).get("%02d" % i), fx.pending_jobs(slug).get(i), img.stat().st_mtime if img.exists() else 0, fx.PAUSED.exists()], sort_keys=True, default=str)
    return hashlib.md5(blob.encode()).hexdigest()[:10]


def candidate_img(slug, src, tip, sel):
    return f'<img class="{sel}" src="/gen/{urllib.parse.quote(slug)}/cand/{urllib.parse.quote(src)}" title="{E(tip)}" alt="">'


def scene_html(spec, i):
    slug = spec["slug"]
    sc = spec["scenes"][i]
    lst = fx.cands(slug, i)
    cur = fx.choices(slug).get("%02d" % i, {})
    wait = fx.pending_jobs(slug).get(i) or []
    chosen = cur.get("chosen") or (lst[0]["id"] if lst else None)
    approved = cur.get("approved")
    img = fx.gen_dir(slug) / ("%02d.png" % i)
    v = int(img.stat().st_mtime) if img.exists() else 0
    main = (f'<img class="main{" ok" if approved else ""}" src="/gen/{urllib.parse.quote(slug)}/{"%02d" % i}.png?v={v}" alt="">'
            if img.exists() else '<div class="main noimg">no image yet</div>')
    thumbs, vthumbs = [], []
    vid_sel = cur.get("video")
    for c in lst:
        label = "AI" if c.get("kind") == "ai" else ("🎞 video" if c.get("kind") == "video" else f'{c.get("provider", "stock").split("/")[-1]} · {c.get("license", "")}')
        if "score" in c:
            label = f'🤖 {c.get("score")}/10 · ' + label
        src = c.get("poster") or c.get("file", "")
        tip = (c.get("reason", "") + " | " if c.get("reason") else "") + (c.get("title") or c.get("prompt", ""))
        sel = "sel" if (c.get("id") == chosen or c.get("id") == vid_sel) else ""
        action, fields = (("choose-video", {"slug": slug, "idx": i, "cid": c.get("id", "")}) if c.get("kind") == "video" else ("choose", {"slug": slug, "idx": i, "cid": c.get("id", "")}))
        (vthumbs if c.get("kind") == "video" else thumbs).append('<div>' + pform(action, fields, candidate_img(slug, src, tip, sel)) + f'<div class="cap" title="{E(label)}">{E(label)}</div>' + (f'<div class="cap"><a href="{E(c["page"])}" target="_blank" rel="noopener noreferrer">source</a></div>' if c.get("page", "").startswith("http") else "") + '</div>')
    last_ai = next((c.get("prompt") for c in reversed(lst) if c.get("kind") == "ai" and c.get("prompt")), sc.get("img", ""))
    paused = " — runs when resumed" if fx.PAUSED.exists() else ""
    if wait:
        status = f'<span class="status-wait">⏳ {" + ".join("generating AI image (~2 min)" if j == "ai" else "searching stock photos" for j in wait)}{paused}</span>'
    else:
        who = "🤖 Art Director" if cur.get("by") == "agent" else "you"
        sc_txt = f' ({cur["score"]}/10)' if cur.get("score") is not None else ""
        status = (f'<span class="status-ok">✓ approved by {who}{sc_txt}</span>' if approved else f'<span class="status-wait">needs your check{" — Art Director unsure" + sc_txt if cur.get("by") == "agent" else ""}</span>')
        if sc.get("layout") == "video":
            status += (' · <span class="status-ok">🎞 stock b-roll chosen</span>' if vid_sel else ' · <span class="muted">🎬 AI video clip will be generated</span>')
    approve_btn = pform("approve-image", {"slug": slug, "idx": i, "ok": "0"}, "↩︎ Undo approval", "ghost") if approved else pform("approve-image", {"slug": slug, "idx": i, "ok": "1"}, "👍 Correct", "ok")
    ai_btn = ("⏳ AI image in progress…", "mid", True) if "ai" in wait else ("🔄 New AI image", "mid", False)
    st_btn = ("⏳ Searching…", "mid", True) if "stock" in wait else ("📷 Find stock photos", "mid", False)
    return (f'<div class="scene" id="sc-{E(slug)}-{i}" data-slug="{E(slug)}" data-idx="{i}" data-v="{scene_version(slug, i)}">'
            f'<div>{main}</div><div><b>Scene {i}</b> · <b>{E(sc.get("text", ""))}</b> · {status}<br>'
            f'<span class="small muted">“{E(sc.get("vo", ""))}”</span>'
            + (f'<div class="small motion">🎬 {E(sc["motion"])}</div>' if sc.get("motion") else "")
            + (f'<div class="strip-group"><h4>🖼 Photo for this scene</h4><div class="hint">Click one to use it — that also approves the scene.</div>'
               f'<div class="strip">{"".join(thumbs)}</div></div>' if thumbs else "")
            + (f'<div class="strip-group multi"><h4>🎞 Moving footage <span class="muted">(optional)</span></h4><div class="hint">Click to play this clip instead of the photo; click again to turn it off. The photo stays as the backup.</div>'
               f'<div class="strip">{"".join(vthumbs)}</div></div>' if vthumbs else "")
            + f'<div class="actions">{approve_btn}</div>'
            '<div class="actions">'
            + pform("image-job", {"slug": slug, "idx": i, "kind": "ai"}, ai_btn[0], ai_btn[1], f'<textarea class="p" name="text">{E(last_ai)}</textarea><br>', disabled=ai_btn[2])
            + pform("image-job", {"slug": slug, "idx": i, "kind": "stock"}, st_btn[0], st_btn[1], f'<input class="q" name="text" value="{E(sc.get("stock") or sc.get("text", ""))}"> ', disabled=st_btn[2])
            + '</div></div></div>')


def review_card(spec):
    slug = spec["slug"]
    ok, total = approved_count(spec)
    parts = [f'<div class="card review-card" id="rv-{E(slug)}"><div class="review-top"><div><h3 class="title">🖼 {E(spec.get("title", slug))}</h3><div class="tags"><span class="badge">{E(spec.get("genre", "?"))}</span><span class="badge" id="cnt-{E(slug)}">{ok}/{total} images approved</span></div></div><div class="actions" style="margin-top:0">' + pform("images-ok", {"slug": slug}, "✅ All images good — make video", "ok") + pform("cancel", {"slug": slug}, "🚫 Cancel video", "no", confirm="Cancel this video and move it to declined?") + '</div></div><p class="small muted">For each scene: click the photo you like (it’s used and approved at once — the big picture on the left updates), or press 👍 Correct if the current one is fine. Don’t like any? Edit the prompt → 🔄 New AI image, or 📷 Find stock photos. When every scene is OK, press ✅ All images good.</p>']
    parts += [scene_html(spec, i) for i in fx.review_scenes(spec)]
    parts.append('</div>')
    return "".join(parts)


def render_review():
    specs = queue_specs("review")
    head = f'<div class="section-head"><div><h2>Image review</h2><p>{len(specs)} reel{"s" if len(specs) != 1 else ""} need your eye before rendering.</p></div></div>'
    return head + ("".join(review_card(s) for s in specs) if specs else '<div class="empty">No image checks right now. If automatic review is on, the Art Director will only stop here when unsure.</div>')


def queue_item(spec, state, pos=None, total=None):
    slug = spec.get("slug", "")
    meta = f'<div class="qmeta"><span class="badge">{E(spec.get("genre", "?"))}</span><span class="badge">~{fx.est_seconds(spec):.0f}s</span>' if spec.get("scenes") else '<div class="qmeta">'
    meta += f'<span class="badge">{len(spec.get("scenes", []))} scenes</span></div>'
    actions = ""
    if state in ("ready", "finishing"):
        up_dis = pos == 0
        down_dis = pos == (total or 1) - 1
        actions = '<div class="qactions">' + pform("move-queue", {"state": state, "slug": slug, "how": "top"}, "Top", "ghost", disabled=up_dis) + pform("move-queue", {"state": state, "slug": slug, "how": "up"}, "↑", "ghost", disabled=up_dis) + pform("move-queue", {"state": state, "slug": slug, "how": "down"}, "↓", "ghost", disabled=down_dis) + pform("cancel", {"slug": slug}, "Cancel", "no", confirm="Cancel this queued reel?") + '</div>'
    elif state == "review":
        actions = '<div class="qactions"><button type="button" class="mid" data-tab="home" data-jump="review">Review images</button></div>'
    reason = ""
    if state == "declined":
        r = declined_reason(slug)
        reason = f'<div class="event">{"🗑 Dropped · not enough good visuals: " if r.startswith("dropped by quality gate:") else "🚫 Declined: "}{E(r.split(":", 1)[1].strip() if r.startswith("dropped by quality gate:") and ":" in r else r)}</div>'
    return f'<div class="qitem"><b>{E(spec.get("title", slug))}</b><div class="tiny muted">{E(slug)}</div>{meta}{reason}{actions}</div>'


def render_queue():
    ready = queue_specs("ready")
    finishing = queue_specs("finishing")
    producing = queue_specs("producing")
    combined = [(s, "producing") for s in producing] + [(s, "finishing") for s in finishing] + [(s, "ready") for s in ready]
    items = []
    for i, (spec, state) in enumerate(combined, 1):
        slug = spec.get("slug", "")
        state_badge = '<span class="badge hot">render next</span>' if state == "finishing" else '<span class="badge good">making now</span>' if state == "producing" else ""
        actions = ""
        if state in ("ready", "finishing"):
            paths = ready if state == "ready" else finishing
            pos, total = paths.index(spec), len(paths)
            actions = '<div class="qactions">' + pform("move-queue", {"state": state, "slug": slug, "how": "top"}, "Top", "ghost", disabled=pos == 0) + pform("move-queue", {"state": state, "slug": slug, "how": "up"}, "↑", "ghost", disabled=pos == 0) + pform("move-queue", {"state": state, "slug": slug, "how": "down"}, "↓", "ghost", disabled=pos == total - 1) + pform("cancel", {"slug": slug}, "Cancel", "no", confirm="Cancel this queued reel?") + '</div>'
        kind = kind_badge(reel_kind(spec))
        items.append(f'<div class="qitem compact"><div class="qnum">{i}</div><div class="qbody"><b>{E(spec.get("title", slug))}</b><div class="qmeta">{kind}<span class="badge">{E(spec.get("genre", "?"))}</span><span class="badge">{len(spec.get("scenes", []))} scenes</span>{state_badge}</div></div>{actions}</div>')
    if not items:
        return '<div class="section-head"><div><h2>Up next</h2></div></div><div class="empty">No approved reels waiting. Approve ideas and they will appear here.</div>'
    st = run_stats()
    eta = f' · clears in ~{fmt_dur(len(combined) * st["typical_min"] * 60)} at ~{st["typical_min"]:.0f} min/reel' if st["typical_min"] else ""
    mix = {}
    for spec, _ in combined:
        g = spec.get("genre", "?"); mix[g] = mix.get(g, 0) + 1
    top = sorted(mix.items(), key=lambda kv: -kv[1])
    mix_html = "".join(f'<span class="badge">{E(g)} · {n}</span>' for g, n in top[:8]) + (f'<span class="badge">+{len(top) - 8} genres</span>' if len(top) > 8 else "")
    SHOW = 8
    body = "".join(items[:SHOW])
    if len(items) > SHOW:
        body += f'<details id="queue-more" class="queue-more"><summary>Show all {len(items)} ({len(items) - SHOW} more)</summary><div class="queue-list">{"".join(items[SHOW:])}</div></details>'
    return (f'<div class="section-head"><div><h2>Up next · {len(combined)}</h2><p>Oldest approved runs first{eta}. Move a reel up when timing matters.</p></div></div>'
            f'<div class="chips genre-mix">{mix_html}</div><div class="queue-list">{body}</div>')


def parse_caption_file(txt):
    if not txt.exists():
        return "", ""
    body = txt.read_text(errors="replace").strip()
    stops = ["\nSources:", "\n📌 Pin this comment", "\nPosting:", "\nImage credits:"]
    cut = len(body)
    for marker in stops:
        i = body.find(marker)
        if i >= 0:
            cut = min(cut, i)
    cap = body[:cut].strip()
    return cap, body


def carousel_info(video_path):
    slug = video_path.stem
    cdir = video_path.parent / f"{slug}.carousel"
    slides = sorted([p for p in cdir.glob("*.jpg") if p.is_file()]) if cdir.exists() else []
    if not slides:
        return None
    cap = (video_path.parent / f"{slug}.carousel.txt")
    caption, _ = parse_caption_file(cap)
    return {"slides": slides, "caption": caption}


def insights_rows():
    data = read_json(fx.ST / "insights.json", {})
    rows = []
    for slug, d in data.items():
        m = d.get("metrics", {})
        awt = (m.get("ig_reels_avg_watch_time") or 0) / 1000
        dur = d.get("seconds") or 0
        rows.append({"slug": slug, "kind": {"live": "footage"}.get(d.get("kind"), d.get("kind")), "title": d.get("title") or slug, "genre": d.get("genre", "?"), "views": m.get("views") or 0, "reach": m.get("reach") or 0, "avg_watch": awt, "watch_pct": (100 * awt / dur) if dur else None, "skip": m.get("reels_skip_rate"), "shares": m.get("shares") or 0, "saves": m.get("saved") or 0, "permalink": d.get("permalink"), "synced": d.get("synced"), "caption": d.get("caption") or "",
                     "posted": parse_posted(d.get("posted")), "likes": m.get("likes") or 0, "comments": m.get("comments") or 0,
                     "media_id": d.get("media_id"), "thumb": d.get("thumb")})
    rows.sort(key=lambda r: (r["views"], r["shares"], r["saves"]), reverse=True)
    return rows


def avg(values):
    vals = [float(v) for v in values if v is not None]
    return (sum(vals) / len(vals)) if vals else None


def median(values):
    vals = sorted(float(v or 0) for v in values)
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


def brand_plan():
    d = read_json(BRAND_PLAN, {"pillars": {}})
    return d if isinstance(d, dict) else {"pillars": {}}


def genre_ideas_doc():
    d = read_json(fx.GENRE_IDEAS, {"ideas": []})
    return d if isinstance(d, dict) else {"ideas": []}


def genre_model():
    genres = [g for g in fx.genres() if isinstance(g, dict)]
    by_id = {g.get("id"): g for g in genres if g.get("id")}
    hist = [h for h in fx.history() if h.get("genre") in by_id]
    made = {gid: 0 for gid in by_id}
    pillar_counts = {}
    for h in hist:
        gid = h.get("genre")
        made[gid] = made.get(gid, 0) + 1
        pillar = by_id.get(gid, {}).get("pillar") or "Other"
        pillar_counts[pillar] = pillar_counts.get(pillar, 0) + 1
    measured = {gid: [] for gid in by_id}
    for r in insights_rows():
        gid = r.get("genre")
        if gid in measured:
            measured[gid].append(r)
    stats = {}
    for gid, rows in measured.items():
        stats[gid] = {
            "reels": made.get(gid, 0),
            "measured": len(rows),
            "avg_views": avg([r.get("views") for r in rows]) if rows else None,
            "avg_watch": avg([r.get("avg_watch") for r in rows]) if rows else None,
            "avg_skip": avg([r.get("skip") for r in rows if r.get("skip") is not None]) if rows else None,
            "shares": sum(int(r.get("shares") or 0) for r in rows),
            "saves": sum(int(r.get("saves") or 0) for r in rows),
        }
    return genres, stats, pillar_counts, max(1, len(hist))


def top_performer_slugs():
    rows = [r for r in insights_rows() if r.get("genre") and r.get("genre") != "?"]
    if len(rows) < 3:
        return set()
    med = median([r.get("views") or 0 for r in rows])
    if not med or med <= 0:
        return set()
    return {r["slug"] for r in rows if (r.get("views") or 0) >= 1.5 * med}


def metric_cell(label, value):
    return f'<div class="genre-stat"><b>{E(value)}</b><span>{E(label)}</span></div>'


def render_genres():
    genres, stats, pillar_counts, hist_total = genre_model()
    targets = (brand_plan().get("pillars") or {}) if isinstance(brand_plan().get("pillars"), dict) else {}
    groups = {}
    for g in genres:
        groups.setdefault(g.get("pillar") or "Other", []).append(g)
    active = sum(1 for g in genres if g.get("enabled", True))
    with_views = [(g, stats.get(g.get("id"), {}).get("avg_views")) for g in genres if stats.get(g.get("id"), {}).get("avg_views") is not None]
    best = max(with_views, key=lambda x: x[1], default=None)
    best_label = f'{best[0].get("name", best[0].get("id"))} · {best[1]:.0f} avg views' if best else "—"
    summary = (
        '<div class="genre-summary">'
        + metric_cell("active genres", f"{active}/{len(genres)}")
        + metric_cell("best by avg views", best_label)
        + '<div class="genre-help">Switch genres off to stop new ideas using them.</div></div>'
    )
    ordered = list(targets) + sorted(p for p in groups if p not in targets)
    pillar_html = []
    for pillar in ordered:
        rows = groups.get(pillar, [])
        if not rows:
            continue
        target = fmt_pct(targets.get(pillar)) if pillar in targets else "—"
        actual = fmt_pct(pillar_counts.get(pillar, 0) / hist_total)
        def sort_key(g):
            st = stats.get(g.get("id"), {})
            return (st.get("avg_views") if st.get("avg_views") is not None else -1, st.get("reels", 0), g.get("name", ""))
        cards = []
        for g in sorted(rows, key=sort_key, reverse=True):
            gid = g.get("id", "")
            st = stats.get(gid, {})
            enabled = g.get("enabled", True)
            avg_views = "—" if st.get("avg_views") is None else f'{st["avg_views"]:.0f}'
            avg_watch = "—" if st.get("avg_watch") is None else f'{st["avg_watch"]:.1f}s'
            avg_skip = "—" if st.get("avg_skip") is None else f'{st["avg_skip"]:.1f}%'
            toggle = pform("genre-toggle", {"gid": gid, "on": "0" if enabled else "1"}, "ON" if enabled else "OFF", f'toggle {"on" if enabled else "off"}', disabled=enabled and active <= 1)
            note = '<div class="genre-note">new ideas won’t use this genre</div>' if not enabled else ""
            cards.append(
                f'<div class="genre-row {"off" if not enabled else ""}"><div class="genre-main"><div class="genre-title"><b>{E(g.get("name", gid))}</b><span class="badge">{E(gid)}</span></div>'
                f'<div class="genre-examples">{E(str(g.get("examples") or ""))}</div>{note}</div>'
                f'<div class="genre-metrics">'
                + metric_cell("reels made", str(st.get("reels", 0)))
                + metric_cell("posted + measured", str(st.get("measured", 0)))
                + metric_cell("avg views", avg_views)
                + metric_cell("avg watch", avg_watch)
                + metric_cell("avg skip", avg_skip)
                + metric_cell("shares / saves", f'{st.get("shares", 0)} / {st.get("saves", 0)}')
                + f'</div><div class="genre-switch">{toggle}</div></div>'
            )
        pillar_html.append(f'<div class="card pillar-card"><div class="pillar-head"><div><h3>{E(pillar.replace("-", " ").title())}</h3><p class="tiny muted">Target {target} · actual {actual} of reels made</p></div><span class="badge">{pillar_counts.get(pillar, 0)} made</span></div><div class="genre-list">{"".join(cards)}</div></div>')

    ideas = [x for x in genre_ideas_doc().get("ideas", []) if isinstance(x, dict)]
    suggested = [x for x in ideas if x.get("status", "suggested") == "suggested"]
    decided = [x for x in ideas if x.get("status") in ("approved", "rejected")]
    idea_cards = []
    for item in suggested:
        iid = str(item.get("id", ""))
        idea_cards.append(f"""<div class="card genre-idea">
          <div class="genre-title"><h3>{E(item.get('name', iid))}</h3><span class="badge">{E(item.get('pillar', 'wildcard'))}</span></div>
          <p class="small"><b>Examples</b><br>{E(str(item.get('examples', '')))}</p>
          <div class="robot-take"><img src="/assets/mark.png" alt=""><div><b>My take</b><br>{E(str(item.get('why', '')))}<div class="tiny muted" style="margin-top:6px">{E(str(item.get('evidence', '')))}</div></div></div>
          <div class="actions">{pform("genre-idea", {"id": iid, "decision": "approve"}, "✅ Approve", "ok")}{pform("genre-idea", {"id": iid, "decision": "reject"}, "✖ Not for us", "no")}</div>
        </div>""")
    decided_html = ""
    if decided:
        rows = "".join(f'<div class="decided-row"><b>{E(x.get("name", x.get("id", "")))}</b><span class="badge {("good" if x.get("status") == "approved" else "")}">{E(str(x.get("status")))}</span></div>' for x in decided)
        decided_html = f'<details class="done-details decided-genres"><summary>Decided ({len(decided)})</summary>{rows}</details>'
    ideas_html = '<div class="section-head"><div><h2>💬 New genre ideas (from your admin)</h2><p>Approve one when you want the Brain to start pitching it.</p></div></div>' + (f'<div class="grid cards">{"".join(idea_cards)}</div>' if idea_cards else '<div class="empty">No suggested genre ideas waiting.</div>') + decided_html
    return '<div class="section-head"><div><h2>What we cover</h2><p>Genre mix, owner switches, and Instagram performance by category.</p></div></div>' + summary + ''.join(pillar_html) + ideas_html


def pid_alive(pid):
    try:
        return bool(fx.plat.pid_cmdline(int(pid)))
    except (ValueError, TypeError):
        return False


def ig_post_html(slug, ins):
    """Post-to-Instagram button or its live status."""
    done = pub.published("reel").get(slug)
    if done:
        return f'<div class="ig-post ok">✅ Posted via dashboard · {safe_link(done["permalink"]) if done.get("permalink") else ""}</div>'
    if ins:
        return ""  # already on Instagram (posted by hand) — no button, avoids duplicate posts
    st = pub.status(slug)
    if st.get("state") == "posting" and pid_alive(st.get("pid")):
        return f'<div class="ig-post busy">⏳ {E(st["msg"])}</div>'
    err = f'<div class="ig-post warn">⚠️ Last try failed: {E(st.get("msg", "interrupted"))}</div>' if st.get("state") in ("error", "posting") else ""
    return err + pform("post-reel", {"slug": slug}, "📤 Post to Instagram", "ig-btn",
                       confirm=f"Post this reel to {brandkit.handle()} now, with its caption, hashtags and cover? Remember to add the AI label in the app if it has AI clips.")


def start_reel_post(slug):
    if not next(fx.OUT.glob(f"*/{slug}.mp4"), None):
        return False, "Reel file not found"
    if slug in pub.published("reel"):
        return False, "Already posted"
    st = pub.status(slug)
    if st.get("state") == "posting" and pid_alive(st.get("pid")):
        return False, "Already posting — give it a minute"
    log = (fx.ST / "publishing"); log.mkdir(parents=True, exist_ok=True)
    with open(log / f"{slug}.log", "w") as fh:
        subprocess.Popen([fx.PY, str(fx.ROOT / "scripts" / "publish.py"), "reel", slug], cwd=fx.ROOT,
                         stdout=fh, stderr=subprocess.STDOUT, **fx.plat.detached())
    return True, "Posting to Instagram… (about 1 minute — the card updates when it's live)"


def finished_videos():
    return sorted(fx.OUT.glob("*/*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)

def library_items():
    vids = finished_videos()
    done_specs = {p.stem: load_spec_path(p) for p in (fx.Q / "done").glob("*.json")}
    insights = {r["slug"]: r for r in insights_rows()}
    top_slugs = top_performer_slugs()
    posted_set = set(pub.published("reel"))
    out = []
    qa_by = {}
    try:
        for line in (fx.ST / "runs.jsonl").read_text().splitlines():
            r = json.loads(line)
            if r.get("outcome") == "done" and r.get("qa"):
                qa_by[r["slug"]] = r["qa"]
    except (OSError, ValueError):
        pass
    for v in vids:
        slug = v.stem
        txt = v.with_suffix(".txt")
        parsed = parse_caption_parts(txt)
        cap, hashtags, copy_text = parsed["caption"], parsed["hashtags"], parsed["copy"]
        spec = done_specs.get(slug, {})
        cover = v.with_suffix(".cover.jpg")
        sheet = v.with_suffix(".sheet.jpg")
        poster = cover if cover.exists() else sheet if sheet.exists() else None
        poster_inner = f'<img src="{rel_media("out", poster)}" alt="">' if poster else '<div class="placeholder">No cover yet</div>'
        ins = insights.get(slug)
        posted = f'<span class="badge posted-badge">Posted ✓ · {ins["views"]} views</span>' if ins else ""
        poster_html = f'<button type="button" class="play-poster" data-video="{rel_media("out", v)}">{poster_inner}<span>▶ Play</span>{posted}</button>'
        metrics = f'<div class="metric-row"><div class="metric"><b>{ins["views"]}</b><span class="tiny muted">views</span></div><div class="metric"><b>{ins["shares"]}</b><span class="tiny muted">shares</span></div><div class="metric"><b>{ins["saves"]}</b><span class="tiny muted">saves</span></div></div>' if ins else ""
        top_badge = '<div class="top-performer">⭐ Top performer — carousel recommended</div>' if slug in top_slugs else ""
        pinned = parsed["pinned"] or spec.get("pinned_comment") or (spec.get("cta") or {}).get("vo", "")
        hash_chips = ''.join(f'<span class="badge">{E(h)}</span>' for h in hashtags.split()) if hashtags else '<span class="tiny muted">No hashtags in caption file yet.</span>'
        alt_btn = f'<button type="button" class="ghost" data-copy="{E(parsed["alt"], quote=True)}" data-copy-label="Alt text copied">Copy alt text</button>' if parsed["alt"] else '<button type="button" class="ghost" disabled>Copy alt text</button>'
        pinned_btn = f'<button type="button" class="ghost" data-copy="{E(pinned, quote=True)}" data-copy-label="Pinned comment copied">Copy pinned comment</button>' if pinned else '<button type="button" class="ghost" disabled>Copy pinned comment</button>'
        car = carousel_info(v)
        car_html = ""
        if car:
            slides = [{"url": rel_media("out", s), "name": s.name} for s in car["slides"]]
            slide_data = E(json.dumps(slides, ensure_ascii=False), quote=True)
            slide_links = "".join(f'<a class="btn ghost" href="{rel_media("out", s)}" download>{E(s.stem)}</a>' for s in car["slides"])
            car_html = f'<div class="carousel-actions"><button type="button" class="mid" data-carousel data-title="{E(spec.get("title", slug), quote=True)}" data-slides="{slide_data}">🎠 Carousel ({len(slides)})</button><button type="button" class="ghost" data-copy="{E(car["caption"], quote=True)}" data-copy-label="Carousel caption copied">Copy carousel caption</button><div class="slide-links">{slide_links}</div></div>'
        else:
            car_html = f'<div class="carousel-actions">{pform("make-carousel", {"slug": slug}, "🎠 Make carousel", "mid")}</div>'
        qa = qa_by.get(slug)
        if qa and "pass" in qa:
            probs = (qa.get("issues") or []) + (qa.get("ai_problems") or [])
            look = f" · look {qa['ai_score']}/10" if qa.get("ai_score") is not None else ""
            head = "✅ Final QA passed" if qa["pass"] else "⚠️ Check before posting"
            items = "".join(f"<li>{E(x)}</li>" for x in probs[:4])
            if items:
                qa_html = (f'<details class="qa {"ok" if qa["pass"] else "warn"}"{"" if qa["pass"] else " open"}><summary><b>{head}</b>{look}'
                           f' <span class="tiny muted">· {len(probs[:4])} note{"s" if len(probs[:4]) != 1 else ""}</span></summary><ul>{items}</ul></details>')
            else:
                qa_html = f'<div class="qa ok"><b>{head}</b>{look}</div>'
        else:
            qa_html = ""
        is_posted = bool(ins) or slug in posted_set
        out.append(f'<div class="card reel" data-posted="{1 if is_posted else 0}"><div class="poster">{poster_html}</div><div class="reel-body"><h3>{E(spec.get("title", slug))}</h3><div class="tiny muted">{kind_badge(reel_kind(spec, slug))} {E(slug)} · {E(v.parent.name)}</div>{qa_html}{top_badge}{metrics}<details class="caption-det"><summary class="small">Caption &amp; hashtags</summary><div class="caption-block small">{E(cap) if cap else "Caption missing."}</div><div class="hashtags">{hash_chips}</div></details><div class="copy-row"><button type="button" class="ghost" data-copy="{E(copy_text, quote=True)}" data-copy-label="Caption copied">Copy caption</button>{pinned_btn}{alt_btn}<a class="btn" href="{rel_media("out", v)}" download>Download</a></div>{ig_post_html(slug, ins)}{car_html}<div class="actions"><a class="btn ghost" href="{rel_media("out", txt)}" target="_blank">Sources</a>' + pform("delete-reel", {"slug": slug}, "🗑 Delete", "no", confirm="Delete this reel and its working data? This cannot be undone.") + '</div></div></div>')
    return out


def render_library():
    items = library_items()
    if not items:
        return '<div class="section-head"><div><h2>Ready to post</h2></div></div><div class="empty">No rendered reels yet. Finished reels will appear here with caption, download and carousel buttons.</div>'
    n_posted = sum('data-posted="1"' in x for x in items)
    bar = (f'<div class="lib-filter"><button type="button" class="ghost" data-lib-filter="todo">📝 Not posted · {len(items) - n_posted}</button>'
           f'<button type="button" class="ghost" data-lib-filter="posted">✅ Posted · {n_posted}</button>'
           f'<button type="button" class="ghost" data-lib-filter="all">All · {len(items)}</button><span id="lib-count" class="tiny muted"></span></div>')
    return ('<div class="section-head"><div><h2>Ready to post</h2><p>Newest first. 📤 posts straight to Instagram, or copy the caption and post by hand.</p></div></div>'
            + bar + f'<div class="library-grid">{"".join(items[:80])}</div>')


def parse_posted(v):
    try:
        return datetime.datetime.strptime(str(v), "%Y-%m-%dT%H:%M:%S%z").astimezone()
    except (TypeError, ValueError):
        return None


def ago_txt(dt):
    if not dt:
        return ""
    sec = max(0, (datetime.datetime.now().astimezone() - dt).total_seconds())
    if sec < 3600:
        return f"{int(sec // 60)}m ago"
    if sec < 86400:
        return f"{int(sec // 3600)}h ago"
    d = int(sec // 86400)
    return "yesterday" if d == 1 else f"{d}d ago"


def short_num(n):
    n = float(n or 0)
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.1f}k" if n >= 1e4 else f"{n:,.0f}"


def views_growth():
    """media_id → (views gained, hours covered) against the snapshot closest to 24 h ago."""
    p = fx.ST / "insights_history.jsonl"
    try:
        snaps = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    except (OSError, ValueError):
        return {}, None
    if len(snaps) < 2:
        return {}, None
    now = snaps[-1]
    target = now["ts"] - 86400
    old = min(snaps[:-1], key=lambda s: abs(s["ts"] - target))
    hours = (now["ts"] - old["ts"]) / 3600
    if hours < 1:
        return {}, None
    return {mid: v - old["v"].get(mid, 0) for mid, v in now["v"].items() if mid in old["v"]}, hours


def render_analytics():
    rows = insights_rows()
    if not rows:
        connected = (fx.ST / "instagram.json").exists()
        msg = "Connected, but no synced reel insights yet. Run scripts/insights.py sync or wait for the worker's scheduled sync." if connected else "Instagram analytics are not connected. Run: .venv/bin/python scripts/insights.py setup <ACCESS_TOKEN>. The dashboard never displays the token."
        return f'<div class="section-head"><div><h2>Analytics</h2><p>Views, watch time, skip rate, shares and saves.</p></div></div><div class="empty">{E(msg)}</div>'
    now = datetime.datetime.now().astimezone()
    covers = {}
    for v in finished_videos():
        c = v.with_suffix(".cover.jpg")
        if c.exists():
            covers.setdefault(v.stem, c)
    growth, g_hours = views_growth()
    for r in rows:
        r["eng"] = (100 * (r["likes"] + r["comments"] + r["shares"] + r["saves"]) / r["reach"]) if r["reach"] else 0
        age_d = max((now - r["posted"]).total_seconds() / 86400, 1.0) if r["posted"] else None
        r["per_day"] = r["views"] / age_d if age_d else None
        r["growth"] = growth.get(r.get("media_id"))
    synced = max((str(r.get("synced") or "") for r in rows), default="")
    total_views = sum(r["views"] for r in rows)
    med = median([r["views"] for r in rows]) or 0
    dated = sorted((r for r in rows if r["posted"]), key=lambda r: r["posted"], reverse=True)
    last = dated[0]["posted"] if dated else None
    week = [r for r in dated if (now - r["posted"]).days < 7]
    g_total = sum(v for v in growth.values() if v > 0) if growth else None
    skip_vals = [r["skip"] for r in rows if r["skip"] is not None]
    kpis = [
        ("Total views", short_num(total_views), f"+{short_num(g_total)} in last {g_hours:.0f}h" if g_total is not None else f"{len(rows)} reels tracked"),
        ("Median views", f"{med:.0f}", "per reel"),
        ("Engagement", f'{avg([r["eng"] for r in rows if r["reach"]]) or 0:.1f}%', "likes+comments+shares+saves ÷ reach"),
        ("Avg watch", f'{avg([r["avg_watch"] for r in rows]) or 0:.1f}s', f'{avg([r["watch_pct"] for r in rows if r["watch_pct"]]) or 0:.0f}% of the reel' if any(r["watch_pct"] for r in rows) else ""),
        ("Skip rate", f"{avg(skip_vals):.0f}%" if skip_vals else "—", "swiped away in the first 3s"),
        ("Last post", ago_txt(last) or "—", f"{len(week)} posted in the last 7 days"),
    ]
    kpi_html = '<div class="kpi-row">' + "".join(f'<div class="genre-stat"><b>{E(str(v))}</b><span>{E(k)}</span><em>{E(sub)}</em></div>' for k, v, sub in kpis) + "</div>"

    # posting calendar: last 14 days, bar = views of reels posted that day
    days = [(now - datetime.timedelta(days=i)).date() for i in range(13, -1, -1)]
    per_day = {d: [] for d in days}
    for r in dated:
        if r["posted"].date() in per_day:
            per_day[r["posted"].date()].append(r)
    dmax = max([sum(x["views"] for x in v) for v in per_day.values()] + [1])
    cal = "".join(
        f'<div class="cal-day{" empty-day" if not v else ""}" title="{d:%a %d %b}: {len(v)} post(s), {sum(x["views"] for x in v)} views">'
        f'<div class="cal-bar"><i style="height:{max(4, int(100 * sum(x["views"] for x in v) / dmax)) if v else 0}%"></i></div>'
        f'<b>{len(v) or ""}</b><span>{d:%a}<br>{d.day}</span></div>' for d, v in per_day.items())
    gap_days = sum(1 for v in per_day.values() if not v)
    cal_html = (f'<div class="card a-cal"><h3>Posting rhythm · last 14 days</h3><p class="tiny muted">Bar height = views earned by the reels posted that day · '
                f'number = posts. {gap_days} day(s) with no post — daily posting is what grows a new account.</p><div class="cal-row">{cal}</div></div>')

    # best time to post (local time) and best genres
    slots = [("Morning", 5, 12), ("Afternoon", 12, 17), ("Evening", 17, 22), ("Night", 22, 29)]
    slot_rows = []
    for name, a, b in slots:
        rs = [r for r in dated if a <= (r["posted"].hour if r["posted"].hour >= 5 else r["posted"].hour + 24) < b]
        if rs:
            slot_rows.append((f"{name} · {a % 24:02d}–{b % 24:02d}h", avg([x["views"] for x in rs]), len(rs)))
    smax = max([t[1] for t in slot_rows] + [1])
    best_slot = max(slot_rows, key=lambda t: t[1])[0] if slot_rows else None
    slot_html = ('<div class="card genre-rank"><h3>Best time to post · avg views</h3>'
                 + "".join(f'<div class="grow"><span class="gname">{E(n)} <span class="tiny muted">×{c}</span></span><div class="bar"><i style="width:{int(100 * v / smax)}%"></i></div><b>{v:.0f}</b><span></span></div>' for n, v, c in slot_rows)
                 + (f'<p class="tiny muted">Your local time. So far <b>{E(best_slot.split(" ·")[0].lower())}</b> posts do best — needs more posts to be sure.</p>' if best_slot else "") + "</div>")
    by_genre = {}
    for r in rows:
        if r["genre"] and r["genre"] != "?":
            by_genre.setdefault(r["genre"], []).append(r)
    ranked = sorted(((g, avg([x["views"] for x in rs]), avg([x["skip"] for x in rs if x["skip"] is not None]), len(rs)) for g, rs in by_genre.items()), key=lambda t: -(t[1] or 0))
    gmax = max([t[1] or 0 for t in ranked] + [1])
    genre_html = ('<div class="card genre-rank"><h3>Best genres · avg views per reel</h3>' + "".join(
        f'<div class="grow"><span class="gname">{E(g)} <span class="tiny muted">×{n}</span></span><div class="bar"><i style="width:{int(100 * (v or 0) / gmax)}%"></i></div><b>{v:.0f}</b><span class="tiny muted">{"skip " + format(sk, ".0f") + "%" if sk is not None else ""}</span></div>'
        for g, v, sk, n in ranked[:8]) + ('<p class="tiny muted">Reels posted by hand (not matched to a factory reel) are left out.</p>' if any(r["genre"] == "?" for r in rows) else "") + "</div>") if ranked else ""
    insight_grid = f'<div class="a-grid">{slot_html}{genre_html}</div>'

    cards = []
    for r in rows:
        cover = covers.get(r["slug"])
        src = rel_media("out", cover) if cover else (E(r["thumb"], quote=True) if str(r.get("thumb") or "").startswith("https://") else "")
        thumb = f'<img class="a-thumb" loading="lazy" referrerpolicy="no-referrer" src="{src}" alt="">' if src else '<div class="a-thumb ph">🎬</div>'
        p = r["posted"]
        when = f'📅 {p:%a %d %b · %I:%M %p}'.replace(" 0", " ") + f' · {ago_txt(p)}' if p else "📅 date unknown"
        ratio = (r["views"] / med) if med else 0
        badge = ('<span class="pill hot">🔥 {:.1f}× median</span>'.format(ratio) if ratio >= 1.5 else
                 '<span class="pill cold">below median</span>' if ratio and ratio < 0.6 else "")
        genre = E(r["genre"]) if r["genre"] != "?" else "posted by hand"
        link = f'<a class="btn ghost open-btn" href="{E(r["permalink"], quote=True)}" target="_blank" rel="noopener">Open ↗</a>' if str(r.get("permalink") or "").startswith("https://") else ""
        watch = f'{r["avg_watch"]:.1f}s' + (f' <i>{r["watch_pct"]:.0f}%</i>' if r["watch_pct"] else "")
        grow = "—" if r["growth"] is None else (f'+{r["growth"]}' if r["growth"] > 0 else "0")
        mets = [("Views", f'{r["views"]:,}'), ("Views/day", f'{r["per_day"]:.0f}' if r["per_day"] is not None else "—"),
                (f"New {g_hours:.0f}h" if g_hours else "New 24h", grow), ("Reach", f'{r["reach"]:,}'), ("Likes", r["likes"]),
                ("Comments", r["comments"]), ("Shares", r["shares"]), ("Saves", r["saves"]), ("Avg watch", watch),
                ("Skip", f'{float(r["skip"]):.0f}%' if r["skip"] is not None else "—"), ("Engagement", f'{r["eng"]:.1f}%')]
        met_html = "".join(f'<div class="a-m"><b>{v}</b><span>{E(k)}</span></div>' for k, v in mets)
        cards.append(
            f'<div class="a-card" data-views="{r["views"]}" data-posted="{int(p.timestamp()) if p else 0}" data-eng="{r["eng"]:.2f}" '
            f'data-growth="{r["growth"] or 0}" data-watch="{r["avg_watch"]:.2f}">{thumb}<div class="a-main">'
            f'<div class="a-title"><b>{E(r["title"][:90])}</b>{link}</div>'
            f'<div class="tiny muted a-meta">{when} · {kind_badge(r.get("kind"))} {genre} {badge}</div>'
            f'<div class="a-mets">{met_html}</div></div></div>')
    sort_bar = ('<div class="lib-filter"><span class="tiny muted">Sort:</span>'
                + "".join(f'<button type="button" class="ghost" data-a-sort="{k}">{E(t)}</button>' for k, t in
                          [("posted", "🕒 Newest"), ("views", "👁 Most views"), ("growth", "📈 Growing now"), ("eng", "⚡ Engagement"), ("watch", "⏱ Watch time")])
                + "</div>")
    head = (f'<div class="section-head"><div><h2>Analytics</h2><p>Instagram numbers for every reel · synced {E(synced)} · times are your local time.</p></div></div>')
    return head + kpi_html + cal_html + insight_grid + f'<div class="card"><div class="a-list-head"><h3>Every reel · {len(rows)}</h3>{sort_bar}</div><div id="a-list">{"".join(cards)}</div></div>'


def fmt_metric(v, suffix=""):
    if v is None or v == "":
        return "—"
    if isinstance(v, float):
        return f"{v:.1f}{suffix}"
    return f"{v}{suffix}"


def fmt_pct(v):
    return "—" if v is None else f"{float(v) * 100:.0f}%"


def hit_parts(s):
    try:
        a, b = str(s).split("/", 1)
        return int(a), int(b)
    except Exception:
        return 0, 0


def meter_row(label, value, frac, right=None):
    pct = max(0, min(100, int(frac * 100))) if frac is not None else 0
    return f'<div class="meter-row"><b>{E(label)}</b><div class="bar"><i style="width:{pct}%"></i></div><span class="tiny muted">{E(str(right if right is not None else value))}</span></div>'


def recent_runs(limit=15):
    p = getattr(fx, "RUNS", fx.ST / "runs.jsonl")
    if not p.exists():
        return []
    rows = []
    for line in p.read_text(errors="replace").splitlines()[-max(80, limit):]:
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            pass
    return rows[-limit:][::-1]


def render_health():
    h = health_snapshot()
    alerts = h.get("alerts") or []
    danger_words = ("not running", "failed", "45+ min", "only ", "timed out", "health check failed")
    alert_cls = "bad" if any(any(w in a for w in danger_words) for a in alerts) else "warn"
    if alerts:
        banner = f'<div class="alert-banner {alert_cls}"><b>⚠️ {len(alerts)} health alert{"s" if len(alerts) != 1 else ""}</b><ul>' + "".join(f"<li>{E(a)}</li>" for a in alerts) + "</ul></div>"
    else:
        banner = '<div class="alert-banner"><b>✅ All systems normal</b><div class="tiny">Worker, queue, sources, judge, and disk look healthy.</div></div>'
    outcomes = h.get("outcomes") or {}
    kpis = [
        ("Done this week", outcomes.get("done", 0)),
        ("Dropped", outcomes.get("dropped", 0)),
        ("Failed", outcomes.get("failed", 0)),
        ("Avg min / reel", fmt_metric(h.get("avg_minutes_per_reel"))),
        ("Avg score", fmt_metric(h.get("avg_score"))),
        ("Real photos", fmt_pct(h.get("real_share"))),
        ("Moving scenes", fmt_pct(h.get("moving_share"))),
        ("Cancelled", outcomes.get("cancelled", 0)),
    ]
    kpi_html = '<div class="health-grid">' + "".join(f'<div class="kpi"><span>{E(k)}</span><b>{E(str(v))}</b></div>' for k, v in kpis) + '</div>'
    phases = h.get("avg_phase_seconds") or {}
    max_phase = max([float(v or 0) for v in phases.values()] + [1])
    phase_html = "".join(meter_row(PHASE_LABELS.get(k, k.title()), fmt_dur(v), float(v or 0) / max_phase, fmt_dur(v)) for k, v in sorted(phases.items(), key=lambda kv: kv[1] or 0, reverse=True)) or '<div class="empty small">No completed phase timings yet.</div>'
    hit_html = []
    for name in ("stock", "web", "b-roll"):
        hits, searches = hit_parts((h.get("source_hit_rate") or {}).get(name, "0/0"))
        frac = hits / searches if searches else 0
        hit_html.append(meter_row(name, f"{hits}/{searches}", frac, f"{hits}/{searches} hits"))
    disk = h.get("disk_mb") or {}
    max_disk = max([float(v or 0) for v in disk.values()] + [1])
    disk_html = "".join(meter_row(k, f"{v} MB", float(v or 0) / max_disk, f"{v} MB") for k, v in sorted(disk.items())) or '<div class="empty small">Disk usage unavailable.</div>'
    if h.get("free_gb") is not None:
        disk_html += f'<div class="kpi" style="margin-top:10px"><span>Free disk</span><b>{E(str(h.get("free_gb")))} GB</b></div>'
    errs = h.get("recent_errors") or []
    err_html = '<pre class="prebox">' + E("\n".join(errs)) + '</pre>' if errs else '<div class="empty small">No recent tracebacks.</div>'
    drops = [d for d in (h.get("drop_reasons") or []) if d]
    drop_html = '<div class="meter-list">' + "".join(f'<div class="event">🗑 {E(str(d))}</div>' for d in drops) + '</div>' if drops else '<div class="empty small">No quality-gate drops in this window.</div>'
    run_rows = []
    for r in recent_runs(15):
        outcome = str(r.get("outcome") or "—")
        cls = "run-" + re.sub(r"[^a-z]+", "", outcome.lower())
        providers = ", ".join(f"{k}:{v}" for k, v in (r.get("providers") or {}).items()) or "—"
        phases_s = ", ".join(f"{PHASE_LABELS.get(k, k)} {fmt_dur(v)}" for k, v in (r.get("phase_seconds") or {}).items()) or "—"
        visuals = "—"
        if r.get("scenes"):
            visuals = f'{r.get("real", 0)} real · {r.get("ai", 0)} AI · {r.get("moving", 0)} moving / {r.get("scenes")}'
        reason = r.get("reason") or r.get("error") or r.get("report_error") or ""
        run_rows.append(f'<tr><td>{E(str(r.get("ts", ""))[:19])}</td><td><b>{E(str(r.get("slug", "—")))}</b></td><td class="run-outcome {cls}">{E(outcome)}</td><td>{fmt_metric(r.get("minutes"))}</td><td>{E(visuals)}</td><td>{fmt_metric(r.get("avg_score"))}<div class="tiny muted">min {fmt_metric(r.get("min_score"))}</div></td><td>{E(providers)}<div class="tiny muted">{E(phases_s)}</div></td><td>{E(str(reason)[:180])}</td></tr>')
    runs_html = '<div class="card table-scroll"><table class="analytics-table"><tr><th>Time</th><th>Slug</th><th>Outcome</th><th>Min</th><th>Visuals</th><th>Score</th><th>Providers / phases</th><th>Reason / error</th></tr>' + ("".join(run_rows) if run_rows else '<tr><td colspan="8">No run history yet.</td></tr>') + '</table></div>'
    q = h.get("queue") or {}
    queue = " · ".join(f"{k} {v}" for k, v in q.items())
    top = f'<div class="section-head"><div><h2>Health</h2><p>Last {E(str(h.get("window_days", 7)))} days · worker {"on" if h.get("worker") else "off"}{" · paused" if h.get("paused") else ""} · {E(queue)}</p></div></div>'
    return top + banner + kpi_html + '<div class="grid cols-2" style="margin-top:16px"><div class="card"><h3>Phase timing averages</h3><div class="meter-list">' + phase_html + '</div></div><div class="card"><h3>Source hit rates</h3><div class="meter-list">' + "".join(hit_html) + f'</div><p class="tiny muted">Judge timeouts: {E(str(h.get("judge_timeouts", 0)))} · stuck: {E(", ".join(h.get("stuck") or []) or "none")}</p></div><div class="card"><h3>Disk usage</h3><div class="meter-list">{disk_html}</div></div><div class="card"><h3>Recent errors</h3>{err_html}</div><div class="card"><h3>Drop reasons</h3>{drop_html}</div></div><div class="section-head"><div><h2>Last 15 runs</h2><p>From factory/state/runs.jsonl.</p></div></div>{runs_html}'


def render_log():
    lines = fx.LOG.read_text(errors="replace").splitlines()[-180:] if fx.LOG.exists() else []
    return '<div class="logbox">' + ("".join(f'<div class="log-line">{E(l)}</div>' for l in reversed(lines)) if lines else '<div class="empty">No log events yet.</div>') + '</div>'


def failed_first_line(slug, state="failed"):
    p = fx.Q / state / f"{slug}.errors.txt"
    try:
        return p.read_text(errors="replace").strip().splitlines()[0][:260]
    except Exception:
        return ""


def declined_reason(slug):
    p = fx.Q / "declined" / f"{slug}.reason.txt"
    try:
        return p.read_text(errors="replace").strip().splitlines()[0][:360]
    except Exception:
        return ""


def declined_card(p):
    spec = load_spec_path(p)
    reason = declined_reason(p.stem)
    dropped = reason.startswith("dropped by quality gate:")
    clean = reason.split(":", 1)[1].strip() if dropped and ":" in reason else reason
    head = "🗑 Dropped · not enough good visuals" if dropped else "🚫 Declined"
    cls = "warn" if dropped else ""
    return f'<div class="card"><h3>{head}</h3><b>{E(spec.get("title", p.stem))}</b><div class="tiny muted">{E(p.stem)}</div><p class="{cls}">{E(clean or "No reason recorded.")}</p></div>'


def render_failed():
    rows = []
    for p in queue_paths("failed"):
        spec = load_spec_path(p)
        choices = fx.gen_dir(p.stem) / "choices.json"
        retry_target = "finishing" if choices.exists() else "ready"
        rows.append(f'<div class="card"><h3>{E(spec.get("title", p.stem))}</h3><div class="tiny muted">{E(p.stem)} · retry goes to {retry_target}</div><p class="danger">{E(failed_first_line(p.stem))}</p><div class="actions">' + pform("retry-failed", {"slug": p.stem}, "↻ Retry", "ok") + pform("dismiss-failed", {"slug": p.stem}, "Dismiss", "no", confirm="Move this failed item to declined?") + '</div></div>')
    for p in queue_paths("rejected"):
        spec = load_spec_path(p)
        rows.append(f'<div class="card"><h3>Rejected spec · {E(spec.get("title", p.stem))}</h3><p class="danger">{E(failed_first_line(p.stem, "rejected"))}</p></div>')
    declined = sorted((fx.Q / "declined").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:12]
    declined_html = '<div class="section-head"><div><h2>Declined / dropped</h2><p>Quality-gate drops are separate from ideas you manually declined.</p></div></div>' + (f'<div class="grid cards">{"".join(declined_card(p) for p in declined)}</div>' if declined else '<div class="empty">No declined or dropped items.</div>')
    return '<div class="section-head"><div><h2>Failed items</h2><p>Retry sends finished-image reels to render, otherwise back to the approved queue.</p></div></div>' + (f'<div class="grid cards">{"".join(rows)}</div>' if rows else '<div class="empty">No failures. Nice.</div>') + declined_html



def post_today_card():
    vids = finished_videos()
    if not vids:
        return ""
    posted = {r["slug"] for r in insights_rows()}
    unposted = [v for v in vids if v.stem not in posted]
    chosen = sorted(unposted, key=lambda p: p.stat().st_mtime)[0] if unposted else vids[0]
    parsed = parse_caption_parts(chosen.with_suffix(".txt"))
    cover = chosen.with_suffix(".cover.jpg")
    sheet = chosen.with_suffix(".sheet.jpg")
    poster = cover if cover.exists() else sheet if sheet.exists() else None
    img = f'<img src="{rel_media("out", poster)}" alt="">' if poster else '<div class="cover-ph">No cover</div>'
    title = E(chosen.stem.replace("-", " ").title())
    return f'<div class="need-card post-card">{img}<div class="post-copy"><b>Post today: {title}</b><span class="tiny muted">Oldest finished reel not yet matched in Instagram insights.</span><div class="post-actions"><button type="button" class="ghost" data-copy="{E(parsed["copy"], quote=True)}" data-copy-label="Caption copied">Copy caption</button><a class="btn ghost" href="{rel_media("out", chosen)}" download>Download</a><button type="button" class="mid" data-tab="library">Open</button></div></div></div>'


def render_needs():
    counts = counts_snapshot()
    cards = []
    n = counts.get("proposed", 0) + counts.get("revise", 0)
    if n:
        cards.append(f'<div class="need-card"><div><b>{n} idea{"s" if n != 1 else ""} to approve</b><span class="tiny muted">Pick the best ones; the factory starts after approval.</span></div><button type="button" class="btn mid" data-tab="ideas">Ideas</button></div>')
    if counts.get("review"):
        rv = counts["review"]
        cards.append(f'<div class="need-card"><div><b>{rv} reel{"s" if rv != 1 else ""} with images to check</b><span class="tiny muted">Review is below on Home; it does not block other lanes.</span></div><button type="button" class="btn ok" data-tab="home" data-jump="review">Check</button></div>')
    post = post_today_card()
    if post:
        cards.append(post)
    if not cards:
        return '<div class="needs-strip"><div class="empty">✅ Nothing needs you right now. The brain will propose ideas hourly, scout will keep fetching visuals, and finished reels will land in Ready to post.</div></div>'
    return '<div class="section-head"><div><h2>Needs you</h2><p>Only the decisions that need the creator.</p></div></div><div class="needs-strip">' + ''.join(cards) + '</div>'


def render_lanes():
    progress = fx._read_json(fx.PROG, {})
    counts = counts_snapshot()
    ready_v, working = [], []
    for slug, p in progress.items():
        if p.get("phase") != "scout":
            continue
        spec, _ = current_spec(slug)
        total, step = p.get("total") or 0, p.get("step") or 0
        if total and step >= total:
            ready_v.append(f'<li title="{E(slug, quote=True)}">✓ {E(spec.get("title", slug))}</li>')
        else:
            pct = int(100 * step / total) if total else 10
            working.append(f'<div class="mini-job"><b>{E(spec.get("title", slug))}</b><div class="progress thin" style="margin:7px 0"><i style="width:{pct}%"></i></div><div class="tiny muted">{E(p.get("detail", "fetching photos/footage"))}</div></div>')
    scout = "".join(working[:2])
    if ready_v:
        more = f'<li class="muted">+{len(ready_v) - 4} more</li>' if len(ready_v) > 4 else ""
        scout += f'<div class="mini-job"><span class="badge good">{len(ready_v)} reel{"s" if len(ready_v) != 1 else ""} · visuals ready</span><ul class="ready-list">{"".join(ready_v[:4])}{more}</ul></div>'
    if not scout:
        scout = '<div class="empty small">No background scouting right now.</div>'
    current = queue_specs("producing")[:1] or queue_specs("finishing")[:1]
    if current:
        cp = progress.get(current[0].get("slug", ""), {})
        ph = PHASE_LABELS.get(cp.get("phase") or "", (cp.get("phase") or "working").title())
        studio = f'<div class="mini-job"><b>{E(current[0].get("title", current[0].get("slug", "current reel")))}</b><div class="tiny muted">now: {E(ph)}</div></div>'
    else:
        studio = '<div class="empty small">Idle until the next approved reel starts.</div>'
    ideas = counts.get("proposed", 0) + counts.get("revise", 0)
    checks = counts.get("review", 0)
    wait = (f'<button type="button" class="chip hot" data-tab="ideas">{ideas} idea{"s" if ideas != 1 else ""} to approve</button>' if ideas else '<span class="chip good">no ideas waiting</span>') + \
           (f' <button type="button" class="chip hot" data-tab="home" data-jump="review">{checks} image check{"s" if checks != 1 else ""}</button>' if checks else "")
    brain = f'<span class="badge">{counts.get("ready", 0) + counts.get("finishing", 0)} approved in queue</span>'
    return ('<div class="section-head home-section"><div><h2>Parallel lanes</h2><p>Waiting for you never blocks scouting or the current studio job.</p></div></div><div class="lane-grid">'
            f'<div class="lane-card"><h3>🧠 Brain</h3><p class="small muted">Copilot, hourly — writes new ideas.</p>{brain}</div>'
            f'<div class="lane-card"><h3>🛰 Scout</h3><p class="small muted">Fetches real photos &amp; footage for upcoming reels, in parallel.</p><div class="mini-progress">{scout}</div></div>'
            f'<div class="lane-card"><h3>🎨 Studio</h3><p class="small muted">One heavy job at a time: visuals → motion → render.</p>{studio}</div>'
            f'<div class="lane-card"><h3>⏳ Waiting for you</h3><p class="small muted">Approvals wait here; the other lanes keep moving.</p><div class="chips">{wait}</div></div></div>')


def render_system_chips():
    counts, worker = counts_snapshot(), fx.worker_pid()
    ig, sys_h, art = get_ig_status(read_json(fx.ST / "insights.json", {})), system_health(), ollama_status()
    review = fx.settings().get("image_review", "auto")
    parts = [status_chip(f"Worker {worker}" if worker else "Worker off", "good" if worker else "bad"), status_chip(f"⚠️ {alert_count()} health alerts" if alert_count() else "✅ Health normal", "bad" if alert_count() else "good"), status_chip("Video model ready" if fx.ltx_ready() else "Video model warming", "good" if fx.ltx_ready() else "warn"), status_chip(art["label"], art["level"]), status_chip(sys_h["disk"]["label"], sys_h["disk"]["level"]), status_chip(sys_h["mem"]["label"], sys_h["mem"]["level"]), status_chip((ig["label"] + (f" · {ig['last']}" if ig["last"] else "")), "good" if ig["connected"] else "warn"), status_chip(f"{counts['proposed']} ideas", "hot" if counts["proposed"] else ""), status_chip(f"{counts['review']} checks", "hot" if counts["review"] else ""), status_chip(f"{counts['ready'] + counts['finishing']} queued", ""), status_chip(f"Image review {review}", "")]
    return '<div class="card"><h3>Status chips</h3><div class="chips">' + ''.join(parts) + '</div></div>'


def render_tier():
    """Hardware tier: which AI models this computer runs (lite / standard / max)."""
    try:
        d = fx.engines.describe()
    except Exception as e:
        return f'<p class="muted small">Hardware tier unavailable: {E(str(e))}</p>'
    feats = "".join(f'<li>{"✅" if v and v != "none installed" else "❌"} {E(k)}{": " + E(v) if isinstance(v, str) else ""}</li>'
                    for k, v in d["features"].items())
    btns = "".join(pform("set-tier", {"tier": t}, ("● " if t == d["tier"] else "") + fx.engines.TIERS[t]["label"]
                         + (" (recommended)" if t == d["recommended"] else ""), "mid" if t == d["tier"] else "ghost",
                         confirm=f"Switch to the {t} tier? Missing models must be downloaded first: python scripts/get_models.py --tier {t}")
                   for t in fx.engines.TIERS)
    return (f'<h3 style="margin-top:16px">💻 Hardware tier: {E(d["label"])}</h3><p class="muted small">{E(d["about"])}<br>'
            f'This computer: {E(d["why"])} → recommended <b>{E(d["recommended"])}</b>. Art Director: {E(d["vlm"])}.</p>'
            f'<ul class="small" style="margin:6px 0 10px;padding-left:18px">{feats}</ul><div class="actions">{btns}</div>'
            f'<p class="tiny muted">After switching to a bigger tier, download its models: <code>python scripts/get_models.py --tier NAME</code> (or run the installer again).</p>')


def render_controls():
    st = fx.settings(); review = st.get("image_review", "auto")
    restart = pform("restart-worker", {}, "↻ Restart worker", "ghost", confirm="Restart the worker process? The current step may be requeued.")
    toggle = ('<p class="muted small">Image review is <b>' + ("🤖 automatic" if review == "auto" else "👤 manual") + '</b> — '
              + ("the Art Director approves good images; only doubtful scenes come to you." if review == "auto"
                 else "you check every scene before a video is made.") + '</p>'
              + pform("set-review", {"mode": "manual" if review == "auto" else "auto"},
                      "Switch to 👤 manual review" if review == "auto" else "Switch to 🤖 automatic review", "mid"))
    return f'<div class="card"><h3>Controls</h3><p class="subtitle">Image review is currently <b>{E(review)}</b>. Automatic means the Art Director only stops when unsure.</p><div class="actions">{restart}{toggle}</div>{render_tier()}<h3 style="margin-top:16px">Current settings</h3><pre class="settings-json">{E(json.dumps(st, indent=2, sort_keys=True))}</pre></div>'


ROADMAP = ROOT / "factory" / "brain" / "ROADMAP.json"
NAV_FIX = """
.carousel-track{overflow:hidden!important;display:block!important}
.carousel-slide{display:none!important;min-width:0!important}
.carousel-slide.on{display:grid!important}
.carousel-arrow[disabled]{opacity:.3;cursor:default}
.qa{margin:8px 0;padding:8px 10px;border-radius:12px;font-size:12.5px;border:1px solid var(--line)}.qa ul{margin:6px 0 0;padding-left:18px}
.ig-btn{background:linear-gradient(90deg,#f58529,#dd2a7b 50%,#8134af);color:#fff;border:0}.ig-post{margin:8px 0;padding:8px 10px;border-radius:12px;font-size:12.5px;border:1px solid var(--line)}.ig-post.ok{background:rgba(119,227,155,.08);border-color:rgba(119,227,155,.35)}.ig-post.busy{background:rgba(120,170,255,.08);border-color:rgba(120,170,255,.4)}.ig-post.warn{background:rgba(255,184,107,.09);border-color:rgba(255,184,107,.45)}
.qa.ok{background:rgba(119,227,155,.08);border-color:rgba(119,227,155,.35);color:#d7ffe3}.qa.warn{color:#ffe7c7}.qa.warn{background:rgba(255,184,107,.09);border-color:rgba(255,184,107,.45)}
.top-performer{margin:8px 0;padding:8px 10px;border:1px solid rgba(255,212,0,.45);background:rgba(255,212,0,.11);border-radius:12px;color:#fff2a1;font-size:12px;font-weight:950}
.genre-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-bottom:16px}.genre-help,.genre-stat{background:rgba(0,0,0,.18);border:1px solid var(--line);border-radius:16px;padding:12px}.genre-help{display:flex;align-items:center;color:#dbe5f5;font-weight:850}.genre-stat b{display:block;font-size:18px;line-height:1.15}.genre-stat span{display:block;color:var(--muted);font-size:11px;font-weight:850;text-transform:uppercase;letter-spacing:.05em;margin-top:3px}.pillar-card{margin-bottom:16px}.pillar-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;margin-bottom:12px}.pillar-head h3{margin:0}.genre-list{display:grid;gap:10px}.genre-row{display:grid;grid-template-columns:minmax(180px,1fr) minmax(360px,1.5fr) auto;gap:12px;align-items:center;padding:12px;border:1px solid var(--line);background:rgba(255,255,255,.032);border-radius:16px}.genre-row.off{opacity:.62;filter:grayscale(.45)}.genre-title{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.genre-title h3{margin:0}.genre-examples{margin-top:5px;color:var(--muted);font-size:12.5px}.genre-note{margin-top:6px;color:#ffd18b;font-size:12px;font-weight:900}.genre-metrics{display:grid;grid-template-columns:repeat(3,minmax(94px,1fr));gap:8px}.genre-metrics .genre-stat{padding:8px;border-radius:12px}.genre-metrics .genre-stat b{font-size:15px}.genre-switch form{display:flex}.toggle.on{background:linear-gradient(135deg,#86f7a9,#38d983);color:#07110b;border-color:#a3ffbd}.toggle.off{background:rgba(255,255,255,.04);color:#a9b4c7}.genre-idea .robot-take{margin:10px 0}.decided-genres{margin-top:14px}.decided-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 0;border-top:1px solid var(--line)}.fmt-line{margin:8px 0 6px;font-size:13px;line-height:1.5}.badge.kind{font-weight:900}.badge.kind-footage{border-color:rgba(110,190,255,.45);color:#cfe8ff;background:rgba(110,190,255,.12)}.badge.kind-animated{border-color:rgba(255,170,90,.5);color:#ffe0bf;background:rgba(255,170,90,.13)}.badge.good{border-color:rgba(119,227,155,.35);color:#bcf8cf;background:rgba(119,227,155,.09)}
@media (max-width:900px){.genre-summary{grid-template-columns:1fr}.genre-row{grid-template-columns:1fr}.genre-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.genre-switch{justify-self:start}}
@media (max-width:1099px){
  .nav-wrap{position:static}
  .nav{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;overflow:visible;padding:4px 0 14px;scroll-snap-type:none}
  .nav button{width:100%;min-width:0;justify-content:center;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
              font-size:13px;padding:9px 8px;min-height:40px;flex:none}
  .nav-fade{display:none}
}
@media (max-width:1099px){ .nav{grid-template-columns:repeat(4,minmax(0,1fr))} }
@media (max-width:760px){ .nav{grid-template-columns:repeat(3,minmax(0,1fr))} .nav button:last-child{grid-column:span 3} }
@media (max-width:520px){ .nav{grid-template-columns:repeat(2,minmax(0,1fr))} .nav button:last-child{grid-column:span 2} }
html,body{min-height:100%}body{min-height:100vh;background-attachment:fixed}
.lane-card,.lane-grid>*,.hero>*,.hero-side>*,.qbody,.reel-body{min-width:0}.lane-card{overflow:hidden}.lane-card h3{margin:0 0 4px}.mini-job{max-width:100%;overflow:hidden}.mini-job .tiny{overflow-wrap:anywhere}
.ready-list{list-style:none;margin:8px 0 0;padding:0;display:grid;gap:4px;font-size:12.5px}.ready-list li{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#d6e0ef}
.lane-card .chips .chip{cursor:pointer;min-height:28px}
.hero-main{display:flex;flex-direction:column}.kv.kv-2{grid-template-columns:repeat(2,minmax(0,1fr));margin-top:6px}.kv.kv-2 b{font-size:16px}
.strip-head{margin:16px 0 8px}.scene-strip{display:flex;gap:6px;overflow-x:auto;padding-bottom:6px;scrollbar-width:thin}.scene-strip .strip-tile{flex:0 0 84px;width:84px;height:149px;aspect-ratio:auto}.strip-tile{position:relative;aspect-ratio:9/16;border-radius:12px;overflow:hidden;border:1px solid var(--line);background:#080b10}.strip-tile img{width:100%;height:100%;object-fit:cover;display:block}.strip-ph{display:grid;place-items:center;height:100%;color:var(--muted)}.strip-n{position:absolute;top:5px;left:5px;background:rgba(0,0,0,.65);border-radius:999px;font-size:10px;font-weight:950;padding:1px 6px}.strip-meta{position:absolute;left:0;right:0;bottom:0;padding:12px 4px 3px;font-size:9px;font-weight:900;background:linear-gradient(transparent,rgba(0,0,0,.85));white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.genre-mix{margin:-4px 0 12px}.queue-more{margin-top:2px}.queue-more>summary,.caption-det>summary{cursor:pointer;color:var(--cyan);font-weight:900;padding:8px 2px;list-style:none}.queue-more>summary::-webkit-details-marker,.caption-det>summary::-webkit-details-marker{display:none}.queue-more>summary:before,.caption-det>summary:before{content:"▸ "}.queue-more[open]>summary:before,.caption-det[open]>summary:before{content:"▾ "}.queue-more .queue-list{margin-top:6px}
.qa>summary{cursor:pointer;list-style:none}.qa>summary::-webkit-details-marker{display:none}
.lib-filter{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:-4px 0 14px}.lib-filter button{min-height:34px;padding:6px 12px}.lib-filter button.on{background:rgba(255,212,0,.14);border-color:var(--yellow);color:#fff4a8}
.kpi-row{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px;margin-bottom:14px}.kpi-row .genre-stat b{font-size:20px}
.genre-rank{margin-bottom:14px}.grow{display:grid;grid-template-columns:minmax(120px,220px) minmax(0,1fr) 48px 70px;gap:10px;align-items:center;padding:5px 0}.gname{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:800;font-size:13px}.grow b{text-align:right}
.a-reel{display:flex;gap:10px;align-items:center;min-width:0}.a-thumb{width:38px;height:66px;flex:none;border-radius:8px;object-fit:cover;border:1px solid var(--line)}.a-thumb.ph{background:linear-gradient(135deg,rgba(255,212,0,.12),rgba(58,214,255,.11))}.clamp{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.open-btn{min-height:30px;padding:5px 10px;font-size:12px;white-space:nowrap}
@media (max-width:1100px){.kpi-row{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media (max-width:680px){.kpi-row{grid-template-columns:repeat(2,minmax(0,1fr))}.grow{grid-template-columns:minmax(0,1fr) 70px 40px}.grow .bar+b+span{display:none}.grow .bar{display:none}.grow .tiny:last-child{display:none}.scene-strip .strip-tile{flex-basis:58px;width:58px;height:103px}}

.kpi-row .genre-stat em{display:block;font-style:normal;color:#9fb0c3;font-size:11px;margin-top:4px;line-height:1.3}
.a-cal{margin-bottom:14px}.a-cal h3,.genre-rank h3{margin:0 0 4px}
.cal-row{display:grid;grid-template-columns:repeat(14,minmax(0,1fr));gap:6px;margin-top:10px}
.cal-day{display:flex;flex-direction:column;align-items:center;gap:3px;min-width:0}
.cal-bar{width:100%;height:64px;display:flex;align-items:flex-end;background:rgba(255,255,255,.03);border-radius:6px;overflow:hidden}
.cal-bar i{display:block;width:100%;background:linear-gradient(0deg,var(--cyan,#3ad6ff),var(--yellow,#ffd400));border-radius:6px 6px 0 0}
.cal-day b{font-size:12px;height:15px}.cal-day span{font-size:10px;color:var(--muted);text-align:center;line-height:1.2}
.cal-day.empty-day .cal-bar{background:repeating-linear-gradient(45deg,rgba(255,90,90,.06) 0 4px,transparent 4px 8px)}
.a-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px;margin-bottom:14px;align-items:start}.a-grid .genre-rank{margin:0}
.a-grid .grow{grid-template-columns:minmax(0,170px) minmax(0,1fr) 44px 64px}
.a-list-head{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:6px}.a-list-head h3{margin:0}.a-list-head .lib-filter{margin:0}
.a-card{display:flex;gap:14px;padding:14px 0;border-top:1px solid var(--line);min-width:0}
.a-card .a-thumb{width:74px;height:131px;border-radius:10px;display:grid;place-items:center;font-size:22px}
.a-main{flex:1;min-width:0}
.a-title{display:flex;justify-content:space-between;gap:10px;align-items:flex-start}.a-title b{font-size:15px;line-height:1.3;overflow-wrap:anywhere}
.a-title .open-btn{flex:none;min-height:30px;padding:4px 10px;font-size:12px}
.a-meta{margin:4px 0 10px;line-height:1.7}
.pill{display:inline-block;border-radius:999px;padding:1px 8px;font-size:11px;font-weight:900;margin-left:4px}
.pill.hot{background:rgba(255,120,40,.16);color:#ffb37a;border:1px solid rgba(255,120,40,.4)}
.pill.cold{background:rgba(255,255,255,.04);color:var(--muted);border:1px solid var(--line)}
.a-mets{display:grid;grid-template-columns:repeat(auto-fill,minmax(84px,1fr));gap:6px}
.a-m{background:rgba(0,0,0,.2);border:1px solid var(--line);border-radius:10px;padding:6px 8px;min-width:0}
.a-m b{display:block;font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.a-m b i{font-style:normal;color:var(--muted);font-size:11px;font-weight:700}
.a-m span{display:block;font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;font-weight:850}
@media (max-width:900px){.a-grid{grid-template-columns:minmax(0,1fr)}}
@media (max-width:680px){.cal-row{gap:3px}.cal-bar{height:48px}.cal-day span{font-size:9px}.a-card{gap:10px}.a-card .a-thumb{width:54px;height:96px}.a-mets{grid-template-columns:repeat(3,minmax(0,1fr))}.a-m{padding:5px 6px}.a-m b{font-size:13px}.a-grid .grow{grid-template-columns:minmax(0,1fr) 54px 0}}
"""

ROADMAP_VOTES = fx.ST / "roadmap_votes.json"

def read_roadmap():
    d = read_json(ROADMAP, {"items": []})
    return d if isinstance(d, dict) else {"items": []}

def read_votes():
    d = read_json(ROADMAP_VOTES, {})
    return d if isinstance(d, dict) else {}

def save_roadmap_vote(item_id, vote, note):
    ids = {str(x.get("id")) for x in read_roadmap().get("items", []) if isinstance(x, dict) and x.get("id")}
    if item_id not in ids: return False, "Unknown roadmap item"
    if vote not in {"yes", "later", "no"}: return False, "Choose yes, later, or no"
    votes = read_votes(); votes[item_id] = {"vote": vote, "note": (note or "").strip()[:300], "time": datetime.datetime.now().isoformat(timespec="seconds")}
    ROADMAP_VOTES.parent.mkdir(parents=True, exist_ok=True); tmp = ROADMAP_VOTES.with_name(ROADMAP_VOTES.name + ".tmp")
    tmp.write_text(json.dumps(votes, indent=2, sort_keys=True) + "\n"); os.replace(tmp, ROADMAP_VOTES)
    fx.log(f"🧭 roadmap vote {item_id}: {vote}"); return True, "Roadmap vote saved"

def render_lab():
    """Before → after demos of new capabilities (output/lab/compare/lab.json: [{title, what, video?, img?, audio?: [{label, file}]}])."""
    try:
        rows = json.loads((LAB / "compare" / "lab.json").read_text())
    except (OSError, ValueError):
        return ""
    cards = "".join('<div class="card lab-card">'
                    + (f'<video controls playsinline preload="metadata" src="/lab/compare/{E(r["video"], quote=True)}"></video>' if r.get("video") else "")
                    + (f'<img style="width:100%;border-radius:10px" loading="lazy" src="/lab/compare/{E(r["img"], quote=True)}" alt="">' if r.get("img") else "")
                    + f'<h3>{E(r.get("title", ""))}</h3><p class="tiny muted">{E(r.get("what", ""))}</p>'
                    + "".join(f'<p class="tiny"><b>{E(a.get("label", ""))}</b><br><audio controls preload="none" style="width:100%" '
                              f'src="/lab/compare/{E(a.get("file", ""), quote=True)}"></audio></p>' for a in r.get("audio") or [])
                    + '</div>' for r in rows)
    return (f'<div class="roadmap-head"><div><h2>🧪 Lab — new visual upgrades</h2><p>Each video: BEFORE (how reels look today) vs '
            f'AFTER (the new capability). These are now built into the factory.</p></div></div><div class="grid cards lab-grid">{cards}</div>')


def render_roadmap():
    d, votes = read_roadmap(), read_votes(); items = [x for x in d.get("items", []) if isinstance(x, dict)]
    groups, done = {}, []
    for item in items:
        (done if item.get("status") == "done" else groups.setdefault(item.get("category") or "Other", [])).append(item)
    def card(item):
        item_id = str(item.get("id", "")); v = votes.get(item_id, {}) if isinstance(votes.get(item_id), dict) else {}
        vlabel = {"yes": "👍 Do it", "later": "⏸ Later", "no": "👎 No"}.get(v.get("vote", ""), "")
        voted = (f'<span class="badge good vote-saved">✅ You voted {vlabel} · saved {E(str(v.get("time", ""))[11:16])}</span>'
                 if vlabel else '<span class="badge">No vote yet</span>')
        return f"""<div class="card roadmap-card" id="roadmap-{E(item_id)}"><div class="roadmap-title"><h3>{E(item.get('title', item_id))}</h3>{' <span title="Recommended">⭐</span>' if item.get('recommended') else ''}<span class="badge">{E(str(item.get('status','suggested')))}</span><span class="badge">Effort {E(str(item.get('effort','?')))}</span>{voted}</div><p><b>Why</b><br>{E(item.get('why',''))}</p><p><b>How</b><br>{E(item.get('how',''))}</p><div class="robot-take"><img src="/assets/mark.png" alt=""><div><b>My take</b><br>{E(item.get('my_take',''))}</div></div><form method="post" action="/roadmap-vote"><input type="hidden" name="t" value="{TOKEN}"><input type="hidden" name="id" value="{E(item_id, quote=True)}"><div class="vote-row"><input class="roadmap-note" name="note" maxlength="300" placeholder="Optional note" value="{E(v.get('note',''), quote=True)}">{"".join(f'<button class="{cls}{" selected" if v.get("vote") == val else ""}" name="vote" value="{val}">{"✓ " if v.get("vote") == val else ""}{lab}</button>' for val, lab, cls in (("yes", "👍 Do it", "ok"), ("later", "⏸ Later", "ghost"), ("no", "👎 No", "no")))}</div></form></div>"""
    out = render_lab() + f'<div class="roadmap-head"><div><h2>From your admin</h2><p>{E(d.get("note", "Vote on what Copilot should build next."))}</p></div><span class="badge">Updated {E(str(d.get("updated", "—")))}</span></div>'
    for cat, rows in groups.items(): out += f'<div class="roadmap-group"><h3>{E(cat)}</h3><div class="grid cards">' + ''.join(card(x) for x in rows) + '</div></div>'
    if done: out += '<details class="done-details"><summary>Done items</summary><div class="grid cards">' + ''.join(card(x) for x in done) + '</div></details>'
    return out if items else out + '<div class="empty">No admin roadmap yet.</div>'

def render_system_shell():
    return '<div class="section-head"><div><h2>System</h2><p>Controls, health, status details, activity and recovery tools.</p></div></div><div class="system-links"><a href="#system-health" data-tab="system">Health</a><a href="#system-controls" data-tab="system">Controls</a><a href="#system-status" data-tab="system">Status chips</a><a href="#system-activity" data-tab="system">Activity log</a><a href="#system-failed" data-tab="system">Failed</a></div><div id="system-health" class="system-block"><div id="health-section" class="loading"></div></div><div id="system-controls" class="system-block"><div id="settings-section" class="loading"></div></div><div id="system-status" class="system-block"><div id="status-section" class="loading"></div></div><div id="system-activity" class="system-block"><div class="section-head"><div><h2>Activity log</h2><p>Live tail of events.log.</p></div></div><div class="log-toolbar"><input id="log-filter" placeholder="Filter log lines…"></div><div id="activity-log" class="loading"></div></div><div id="system-failed" class="system-block"><div id="failed-section" class="loading"></div></div>'

def render_settings():
    return render_controls()


def page():
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{E(brandkit.name())} · Content Factory</title><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="/assets/mark.png"><style>{CSS}{NAV_FIX}</style></head><body>
<header class="topbar"><div class="topbar-inner"><div class="brand"><img src="/assets/mark.png" alt=""><div><h1>{E(brandkit.handle().lstrip("@"))}</h1><span>local Reels factory</span></div></div><div id="topbar-dynamic" class="loading"><div class="top-actions"><span class="chip">Loading…</span></div></div></div></header>
<main class="app-shell"><div class="nav-wrap"><nav class="nav" aria-label="Dashboard"><button data-tab="home">🏠 Home</button><button data-tab="ideas">💡 Ideas <span id="badge-ideas" class="tab-badge" hidden></span></button><button data-tab="library">📤 Ready to post <span id="badge-ready" class="tab-badge" hidden></span></button><button data-tab="analytics">📊 Analytics</button><button data-tab="genres">🎯 Genres</button><button data-tab="roadmap">🧭 From your admin</button><button data-tab="system">⚙️ System <span id="badge-system" class="tab-badge" hidden></span></button></nav><div class="nav-fade"></div></div><div class="content">
<section id="tab-home" class="view"><div id="needs-section" class="loading"></div><div id="hero" class="loading"></div><div id="lanes-section" class="loading"></div><div id="review-section" class="loading home-review"></div><div id="queue-board" class="loading"></div></section>
<section id="tab-ideas" class="view"><div id="ideas-section" class="loading"></div></section>
<section id="tab-library" class="view"><div id="library-section" class="loading"></div></section>
<section id="tab-analytics" class="view"><div id="analytics-section" class="loading"></div></section>
<section id="tab-genres" class="view"><div id="genres-section" class="loading"></div></section>
<section id="tab-roadmap" class="view"><div id="roadmap-section" class="loading"></div></section>
<section id="tab-system" class="view">{render_system_shell()}</section>
</div></main><div id="carousel-modal" class="carousel-modal" hidden><div class="carousel-dialog" role="dialog" aria-modal="true" aria-labelledby="carousel-title"><div class="carousel-head"><h3 id="carousel-title">Carousel</h3><div class="chips"><span id="carousel-counter" class="carousel-counter">1/1</span><button type="button" class="ghost" data-carousel-close>✕</button></div></div><div class="carousel-frame"><button type="button" class="carousel-arrow prev" data-carousel-step="-1">‹</button><div id="carousel-track" class="carousel-track"></div><button type="button" class="carousel-arrow next" data-carousel-step="1">›</button></div></div></div><div id="toasts" class="toast-wrap"></div><script>window.BUILD="{build_id()}";{JS}</script><noscript><main><div class="empty">This dashboard needs JavaScript for live updates.</div></main></noscript></body></html>"""


_BUILD = None


def build_id():
    """Changes whenever the page CSS/JS changes, so open tabs reload instead of mixing old CSS with new HTML."""
    global _BUILD
    if _BUILD is None:
        import hashlib
        _BUILD = hashlib.sha1((CSS + NAV_FIX + JS).encode()).hexdigest()[:10]
    return _BUILD


def api_state():
    health = health_snapshot()
    scenes = {}
    for p in (fx.Q / "review").glob("*.json"):
        spec = load_spec_path(p)
        for i in fx.review_scenes(spec):
            scenes[f"sc-{spec['slug']}-{i}"] = scene_version(spec["slug"], i)
    counts = counts_snapshot(); counts["finished"] = len(finished_videos()); counts["alerts"] = len(health.get("alerts") or [])
    sections = {
        "topbar-dynamic": {"html": render_topbar(), "sig": signature([fx.PAUSED.exists(), counts.get("alerts")])},
        "needs-section": {"html": render_needs(), "sig": signature([counts, [p.stat().st_mtime for p in finished_videos()[:4]], read_json(fx.ST / "insights.json", {})])},
        "hero": {"html": render_hero(), "sig": signature([fx._read_json(fx.PROG, {}), [p.name for st in ("producing", "finishing", "review") for p in queue_paths(st)], event_tail(None, 8), now_ts() // 2])},
        "lanes-section": {"html": render_lanes(), "sig": signature([fx._read_json(fx.PROG, {}), counts, [p.name for st in ("producing", "finishing") for p in queue_paths(st)]])},
        "queue-board": {"html": render_queue(), "sig": file_sig([p for st in ["ready", "producing", "finishing"] for p in queue_paths(st)])},
        "ideas-section": {"html": render_ideas(), "sig": file_sig([p for st in ["proposed", "revise"] for p in queue_paths(st)] + list((fx.Q / "revise").glob("*.note.txt")) + [fx.GPT_REPORT])},
        "review-section": {"html": render_review() if queue_paths("review") else "", "sig": signature([[(p.name, p.stat().st_mtime) for p in queue_paths("review")], fx.settings().get("image_review")])},
        "library-section": {"html": render_library(), "sig": file_sig(list(fx.OUT.glob("*/*.mp4")) + list(fx.OUT.glob("*/*.txt")) + list(fx.OUT.glob("*/*.jpg")) + list(fx.OUT.glob("*/*.carousel.txt")) + list(fx.OUT.glob("*/*.carousel/*.jpg")) + list((fx.Q / "done").glob("*.json")) + [fx.ST / "insights.json"])},
        "analytics-section": {"html": render_analytics(), "sig": file_sig([fx.ST / "insights.json", fx.ST / "instagram.json"])},
        "genres-section": {"html": render_genres(), "sig": file_sig([GENRES_FILE, BRAND_PLAN, fx.GENRE_IDEAS, fx.HIST, fx.ST / "insights.json"])},
        "roadmap-section": {"html": render_roadmap(), "sig": file_sig([ROADMAP, ROADMAP_VOTES])},
        "activity-log": {"html": render_log(), "sig": file_sig([fx.LOG])},
        "health-section": {"html": render_health(), "sig": signature([health, recent_runs(15)])},
        "settings-section": {"html": render_settings(), "sig": file_sig([fx.ST / "settings.json"])},
        "status-section": {"html": render_system_chips(), "sig": signature([counts, fx.worker_pid(), fx.ltx_ready(), fx.settings(), get_ig_status(read_json(fx.ST / "insights.json", {})), system_health(), ollama_status(), health.get("alerts")])},
        "failed-section": {"html": render_failed(), "sig": file_sig([p for st in ["failed", "rejected", "declined"] for p in list((fx.Q / st).glob("*.json")) + list((fx.Q / st).glob("*.errors.txt")) + list((fx.Q / st).glob("*.reason.txt"))])},
    }
    return {"sections": sections, "scenes": scenes, "token": TOKEN, "counts": counts, "build": build_id()}


def reorder_queue(state, slug, how):
    if state not in ("ready", "finishing"):
        return False, "that queue cannot be reordered"
    paths = queue_paths(state)
    names = [p.stem for p in paths]
    if slug not in names:
        return False, "not in that queue"
    i = names.index(slug)
    item = paths.pop(i)
    if how == "top":
        paths.insert(0, item)
    elif how == "up" and i > 0:
        paths.insert(i - 1, item)
    elif how == "down" and i < len(paths):
        paths.insert(i + 1, item)
    else:
        paths.insert(i, item)
    mtimes = [p.stat().st_mtime for p in paths if p.exists()]
    base = (min(mtimes) if mtimes else time.time()) - len(paths) - 5
    for n, p in enumerate(paths):
        os.utime(p, (base + n, base + n))
    return True, "Queue order updated"


def retry_failed(slug):
    src = fx.Q / "failed" / f"{slug}.json"
    if not src.exists():
        return False, "not failed"
    dst_state = "finishing" if (fx.gen_dir(slug) / "choices.json").exists() else "ready"
    dst = fx.Q / dst_state / src.name
    shutil.move(str(src), dst)
    (fx.Q / "failed" / f"{slug}.errors.txt").unlink(missing_ok=True)
    os.utime(dst)
    fx.log(f"↻ retry requested for {slug} → {dst_state}")
    return True, f"Retry queued in {dst_state}"


def dismiss_failed(slug):
    src = fx.Q / "failed" / f"{slug}.json"
    if not src.exists():
        return False, "not failed"
    shutil.move(str(src), fx.Q / "declined" / src.name)
    err = fx.Q / "failed" / f"{slug}.errors.txt"
    reason = "dismissed failed item from dashboard"
    if err.exists():
        reason += ": " + err.read_text(errors="replace").strip().splitlines()[0][:240]
        err.unlink(missing_ok=True)
    (fx.Q / "declined" / f"{slug}.reason.txt").write_text(reason + "\n")
    fx.feedback(slug, "dismissed-failed", reason)
    fx.log(f"🚫 dismissed failed {slug}")
    return True, "Moved to declined"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _host_ok(self):
        return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _send(self, code, body=b"", ctype="text/html; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_HEAD(self):
        return self.do_GET()

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"forbidden")
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        if path == "/":
            return self._send(200, page().encode())
        if path in ("/api/state", "/state"):
            return self._send(200, json.dumps(api_state()).encode(), "application/json")
        if path == "/api/chatgpt-prompt":
            n = (urllib.parse.parse_qs(parsed.query).get("n") or ["10"])[0]
            return self._send(200, fx.chatgpt_prompt(int(n) if n.isdigit() else 10).encode(), "text/plain; charset=utf-8")
        if path == "/frag/scene":
            qs = urllib.parse.parse_qs(parsed.query)
            slug, idx = (qs.get("slug") or [""])[0], (qs.get("idx") or [""])[0]
            f = fx.Q / "review" / f"{slug}.json"
            if re.fullmatch(r"[a-z0-9-]+", slug) and idx.isdigit() and f.exists():
                spec = load_spec_path(f)
                if int(idx) in fx.review_scenes(spec):
                    ok, total = approved_count(spec)
                    return self._send(200, json.dumps({"html": scene_html(spec, int(idx)), "ok": ok, "total": total}).encode(), "application/json")
            return self._send(404, b"{}", "application/json")
        parts = path.strip("/").split("/", 1)
        if len(parts) == 2 and parts[0] in MEDIA:
            base = MEDIA[parts[0]].resolve()
            f = (base / parts[1]).resolve()
            if base in f.parents and f.is_file() and f.suffix.lower() in CTYPE:
                return self._file(f)
        return self._send(404, b"not found")

    def _file(self, f):
        size = f.stat().st_size
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            try:
                start = int(a) if a else max(0, size - int(b))
                end = int(b) if a and b else size - 1
            except ValueError:
                start, end = 0, size - 1
            end = min(end, size - 1)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", CTYPE[f.suffix.lower()])
        self.send_header("Content-Length", str(max(0, end - start + 1)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with f.open("rb") as fh:
                fh.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = fh.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        if not self._host_ok():
            return self._send(403, b"forbidden")
        n = int(self.headers.get("Content-Length", 0) or 0)
        data = urllib.parse.parse_qs(self.rfile.read(min(n, 2_000_000 if self.path.strip("/") == "import-ideas" else 20000)).decode())
        g = lambda k: (data.get(k) or [""])[0]
        if g("t") != TOKEN:
            if self.headers.get("X-Fetch") == "1":
                return self._send(200, json.dumps({"ok": False, "reload": True,
                                                   "msg": "The dashboard was updated — reloading the page…"}).encode(), "application/json")
            return self._send(403, b"bad token - reload the page")
        action, slug, note = self.path.strip("/"), g("slug"), g("note").strip()
        if slug and slug != "all" and not re.fullmatch(r"[a-z0-9-]+", slug):
            return self._send(400, b"bad slug")
        idx = g("idx")
        ok, msg = True, "Updated"
        try:
            if action == "approve":
                done = fx.approve(["all"] if slug == "all" else [slug]); msg = f"Approved {len(done)} idea(s)"
            elif action == "choose" and idx.isdigit():
                ok = fx.choose_image(slug, int(idx), g("cid")); msg = "Image selected" if ok else "Candidate not found"
            elif action == "approve-image" and idx.isdigit():
                fx.approve_image(slug, int(idx), g("ok") == "1"); msg = "Scene updated"
            elif action == "image-job" and idx.isdigit():
                if g("kind") in (fx.pending_jobs(slug).get(int(idx)) or []):
                    ok, msg = False, "That request is already running for this scene."
                else:
                    ok = fx.request_image_job(slug, int(idx), g("kind"), g("text")); msg = "Request queued" if ok else "Please type a prompt / search words first."
            elif action == "choose-video" and idx.isdigit():
                ch = fx.choices(slug); cur = ch.get("%02d" % int(idx), {}); cur["video"] = None if cur.get("video") == g("cid") else g("cid"); ch["%02d" % int(idx)] = cur; fx._save_choices(slug, ch); msg = "Video choice updated"
            elif action == "set-tier" and g("tier") in fx.engines.TIERS:
                fx.engines.save_profile(tier=g("tier")); msg = f"Hardware tier set to {g('tier')} — restart the worker to apply"
            elif action == "set-review" and g("mode") in ("auto", "manual"):
                fx.set_setting("image_review", g("mode")); msg = f"Image review set to {g('mode')}"
            elif action == "genre-toggle":
                on = g("on") == "1"
                ok = fx.set_genre_enabled(g("gid"), on); msg = f"Genre switched {'ON' if on else 'OFF'}" if ok else "Could not change that genre"
            elif action == "genre-idea":
                if g("decision") not in ("approve", "reject"):
                    ok, msg = False, "Choose approve or reject"
                else:
                    ok, msg = fx.decide_genre_idea(g("id"), g("decision") == "approve")
            elif action == "make-carousel":
                ok, msg = fx.make_carousel(slug)
            elif action == "post-reel":
                ok, msg = start_reel_post(slug)
            elif action == "delete-reel":
                deleted = 0
                for v in fx.OUT.glob(f"*/{slug}.mp4"):
                    v.unlink(); deleted += 1
                fx.janitor(); msg = "Reel deleted" if deleted else "Reel file not found"
            elif action == "images-ok":
                ok, msg = fx.images_done(slug, all_ok=True)
            elif action == "cancel":
                ok = fx.cancel_video(slug, "cancelled from dashboard"); msg = "Video cancelled" if ok else "Could not cancel"
            elif action == "decline":
                ok = fx.decline(slug, note); msg = "Idea declined" if ok else "Could not decline"
            elif action == "revise":
                ok = fx.request_revision(slug, note); msg = "Revision requested" if ok else "Please enter a revision note"
            elif action == "pause":
                fx.stop(); msg = "Pause requested"
            elif action == "resume":
                fx.resume(); msg = "Factory resumed"
            elif action == "restart-worker":
                pid = fx.worker_pid()
                if pid:
                    fx.plat.kill_tree(pid)
                    time.sleep(1.0)
                new = fx.start_worker(); msg = f"Worker started ({new})"
            elif action == "move-queue":
                ok, msg = reorder_queue(g("state"), slug, g("how"))
            elif action == "retry-failed":
                ok, msg = retry_failed(slug)
            elif action == "dismiss-failed":
                ok, msg = dismiss_failed(slug)
            elif action == "import-ideas":
                res, _ = fx.import_ideas(g("text"))
                good = sum(1 for r in res if r["ok"])
                ok = good > 0
                msg = (f"Added {good} idea(s)" + (f", {len(res) - good} rejected — see the fix-up message" if len(res) > good else "")
                       if res else "No ideas found — paste ChatGPT's whole answer")
            elif action == "roadmap-vote":
                ok, msg = save_roadmap_vote(g("id"), g("vote"), note)
            else:
                ok, msg = False, "Unknown action"
        except Exception as e:
            ok, msg = False, str(e).splitlines()[0][:300]
        if self.headers.get("X-Fetch") == "1":
            return self._send(200, json.dumps({"ok": bool(ok), "msg": msg}).encode(), "application/json")
        self._send(303, b"", extra={"Location": "/"})


if __name__ == "__main__":
    fx.DASH_PIDF.write_text(str(os.getpid()))
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
    finally:
        fx.DASH_PIDF.unlink(missing_ok=True)
