"""“Cinema” layout — professional full-screen Reels look (used by make_video.py when spec style is "cinema").

Built around Instagram's on-phone UI:
  - top ~250 px: Reels header/camera icon  → only background media there
  - bottom ~470 px: username, caption, audio → no text below y≈1450
  - right ~140 px from y≈900: like/comment/share column → text stays left of x≈940
Every scene = full-bleed media (photo with slow pan/zoom, or video) + dark gradients for legibility.
The hook gets a big title; other scenes get a compact numbered label at the top of the safe zone; the spoken words
appear as big karaoke captions in the centre-lower safe band (caption skin below).
"""
import html, json, re, subprocess

import pathlib
import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import brandkit  # noqa: E402
BRAND = brandkit.load()  # your page's handle / colour / logo (brand.json — git-ignored, see scripts/brandkit.py)
W, H = 1080, 1920
SAFE_TOP, SAFE_LEFT, SAFE_RIGHT = 270, 72, 150
E = html.escape


def vivid(hex_color, fallback="#FFD400"):
    """Highlight colour must pop on any photo: keep the spec accent only if it is bright and saturated."""
    import colorsys
    try:
        h = hex_color.lstrip("#")
        r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
        hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
        return hex_color if ss >= 0.6 and 0.45 <= ll <= 0.75 else fallback
    except Exception:
        return fallback


def media_size(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                              "-of", "json", str(path)], capture_output=True, text=True).stdout
        s = json.loads(out)["streams"][0]
        return int(s["width"]), int(s["height"])
    except Exception:
        return 1024, 1024


def _hi_words(P, text, hi, accent):
    key = re.sub(r"[^a-z0-9]", "", (hi or "").lower())
    out, hit = [], False
    for i, w in enumerate(text.split()):
        k = re.sub(r"[^a-z0-9]", "", w.lower())
        cls = f"{P}-w"
        if key and not hit and (k.startswith(key[:5]) or key.startswith(k[:5]) and len(k) >= 3):
            cls += f" {P}-hi"
            hit = True
        out.append(f'<span class="{cls}" id="{P}-w{i}">{E(w)}</span>')
    return " ".join(out), hit


def title_size(text, big):
    n = len(text)
    if big:
        return 124 if n <= 16 else 112 if n <= 24 else 100 if n <= 32 else 88
    return 64 if n <= 20 else 58 if n <= 28 else 52


def owns_screen(f):
    """Motion graphics that draw their own labels — headline, captions and handle stay off them."""
    return any(f.get(k) for k in ("chart", "timeline", "scale"))


def frame(spec, f, dur, cue, proj_dir, n_steps, step_no):
    """Returns (css, body_html, root_extra_html, js_lines) for one scene in the cinema style."""
    P = "f%02d" % f["n"]
    acc = vivid(BRAND.get("accent") or spec.get("accent", "#FFD400"))
    L = f["layout"]
    idx = f["idx"]
    img_ref = "%02d" % (f.get("img_from", 0) if L == "cta" else idx)
    broll = proj_dir / "public" / "img" / f"{'%02d' % idx}.broll.mp4"
    use_video = L in ("hook", "photo", "video") and broll.exists()
    clip = proj_dir / "public" / "img" / f"{img_ref}.mp4"
    use_clip = not use_video and L in ("hook", "photo", "video") and clip.exists()
    img = proj_dir / "public" / "img" / f"{img_ref}.png"
    big = L == "hook" or (L == "video" and idx == 0)
    head, has_hi = _hi_words(P, f["text"], f.get("hi"), acc)
    fs = title_size(f["text"], big)

    css = f"""
      #root {{ position: absolute; inset: 0; width: {W}px; height: {H}px; overflow: hidden; background: #000;
              font-family: "Montserrat", "Inter", sans-serif; color: #fff; }}
      #{P}-media {{ position: absolute; left: 0; top: 0; will-change: transform; }}
      #{P}-shade {{ position: absolute; inset: 0; pointer-events: none;
                   background: linear-gradient(180deg, rgba(0,0,0,.62) 0%, rgba(0,0,0,.18) 26%, rgba(0,0,0,0) 40%,
                                                       rgba(0,0,0,0) 52%, rgba(0,0,0,.35) 66%, rgba(0,0,0,.72) 100%); }}
      #{P}-stage {{ position: absolute; inset: 0; z-index: 3; }}
      .{P}-w {{ display: inline-block; }}
      .{P}-hi {{ color: {acc}; }}
      .{P}-title {{ position: absolute; left: {SAFE_LEFT}px; right: {SAFE_RIGHT - 40}px; font-weight: 900; text-transform: uppercase;
                   letter-spacing: -0.02em; line-height: 1.02; text-shadow: 0 6px 24px rgba(0,0,0,.65), 0 2px 4px rgba(0,0,0,.8); }}
      .{P}-chip {{ display: inline-flex; align-items: center; gap: 14px; padding: 10px 20px; border-radius: 12px;
                  background: {acc}; color: #0b0b0b; font-weight: 900; font-size: 30px; letter-spacing: .08em;
                  text-transform: uppercase; box-shadow: 0 8px 24px rgba(0,0,0,.35); }}
      .{P}-label {{ position: absolute; left: {SAFE_LEFT}px; right: {SAFE_RIGHT}px; top: {SAFE_TOP}px; display: flex; gap: 18px;
                   align-items: flex-start; }}
      .{P}-num {{ flex: none; width: 76px; height: 76px; border-radius: 18px; background: {acc}; color: #0b0b0b;
                 font-weight: 900; font-size: 40px; display: flex; align-items: center; justify-content: center;
                 box-shadow: 0 8px 24px rgba(0,0,0,.35); }}
      .{P}-ltext {{ font-weight: 900; font-size: {fs}px; line-height: 1.05; text-transform: uppercase; letter-spacing: -0.01em;
                   text-shadow: 0 4px 18px rgba(0,0,0,.7), 0 2px 4px rgba(0,0,0,.8); padding-top: 4px; }}
"""
    body, root_extra, js = [], [], []
    # ── media layer (direct children of #root so the renderer can drive video playback)
    if use_video or use_clip:
        src = f"public/img/{'%02d' % idx}.broll.mp4" if use_video else f"public/img/{img_ref}.mp4"
        root_extra.append(f'<video id="{P}-vid" class="clip" muted playsinline data-start="0" data-duration="{dur}" '
                          f'data-track-index="1" src="{src}" style="position:absolute;inset:0;width:{W}px;height:{H}px;'
                          f'object-fit:cover;z-index:1"></video>')
        js.append(f'tl.fromTo("#{P}-vid", {{ scale: 1.08 }}, {{ scale: 1.0, duration: 0.45, ease: "power3.out" }}, 0);')
    else:
        iw, ih = media_size(img)
        scale = max(W / iw, H / ih)
        mw, mh = round(iw * scale), round(ih * scale)
        body.append(f'<img id="{P}-media" src="public/img/{img_ref}.png" style="width:{mw}px;height:{mh}px" alt="">')
        dx, dy = mw - W, mh - H
        if dx > 60:  # landscape: slow pan across the whole picture
            a, b = (0, -dx) if f["n"] % 2 else (-dx, 0)
            js.append(f'tl.fromTo("#{P}-media", {{ x: {a}, y: {-dy // 2}, scale: 1.04 }}, '
                      f'{{ x: {b}, y: {-dy // 2}, scale: 1.0, duration: {dur + 0.5:.2f}, ease: "none" }}, 0);')
        elif dy > 60:  # tall: slow tilt
            js.append(f'tl.fromTo("#{P}-media", {{ x: {-dx // 2}, y: 0 }}, {{ x: {-dx // 2}, y: {-dy}, duration: {dur + 0.5:.2f}, ease: "none" }}, 0);')
        else:  # fits: slow push-in
            js.append(f'tl.fromTo("#{P}-media", {{ x: {-dx // 2}, y: {-dy // 2}, scale: 1.0, transformOrigin: "50% 45%" }}, '
                      f'{{ x: {-dx // 2}, y: {-dy // 2}, scale: 1.12, duration: {dur + 0.5:.2f}, ease: "none" }}, 0);')
    body.append(f'<div id="{P}-shade"></div>')

    # ── text layer (chart / timeline / scale clips fill the screen and carry their own labels — no text on top)
    if owns_screen(f) and use_video:
        return css, "\n      ".join(body), "".join(root_extra), js
    if BRAND.get("handle"):
        mark = ""
        if (proj_dir / "public" / "img" / "brand-mark.png").exists():
            mark = ('<img src="public/img/brand-mark.png" alt="" style="width:60px;height:60px;border-radius:50%;'
                    'box-shadow:0 3px 10px rgba(0,0,0,.6)">')
        body.append(f'<div id="{P}-handle" style="position:absolute;left:{SAFE_LEFT}px;top:1447px;display:flex;align-items:center;'
                    f'gap:12px;font-weight:800;font-size:30px;letter-spacing:.02em;color:rgba(255,255,255,.88);'
                    f'text-shadow:0 2px 8px rgba(0,0,0,.7)">{mark}{E(BRAND["handle"])}</div>')
    if big:
        tag = spec.get("series_tag") or BRAND.get("series_tag", "").replace("{n}", str(spec.get("episode", ""))).strip(" #") \
            or spec.get("kicker", "")
        body.append(f'<div id="{P}-kicker" style="position:absolute;left:{SAFE_LEFT}px;top:{SAFE_TOP + 40}px">'
                    f'<span class="{P}-chip">{E(tag)}</span></div>')
        body.append(f'<div id="{P}-headcard" class="{P}-title" style="top:{SAFE_TOP + 130}px;font-size:{fs}px">{head}</div>')
        js.append(f'tl.fromTo("#{P}-kicker", {{ y: -30, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.25, ease: "power3.out" }}, 0);')
        js.append(f'tl.fromTo("#{P}-headcard .{P}-w", {{ opacity: 0, scale: 0.82 }}, {{ opacity: 1, scale: 1, '
                  f'duration: 0.32, ease: "back.out(1.2)", stagger: 0.06 }}, 0.0);')
    elif L == "cta":
        body.append(f'<div id="{P}-headcard" class="{P}-title" style="top:640px;font-size:{title_size(f["text"], True)}px;text-align:left">{head}</div>')
        body.append(f'<div id="{P}-follow" style="position:absolute;left:{SAFE_LEFT}px;top:1020px">'
                    f'<span class="{P}-chip" style="font-size:38px;padding:16px 28px">FOLLOW FOR MORE</span></div>')
        js.append(f'tl.fromTo("#{P}-headcard .{P}-w", {{ opacity: 0, scale: 0.85 }}, {{ opacity: 1, scale: 1, duration: 0.3, ease: "power3.out", stagger: 0.07 }}, 0.05);')
        js.append(f'tl.fromTo("#{P}-follow", {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.35, ease: "back.out(2.2)" }}, {max(0.6, dur - 1.4):.2f});')
    else:
        body.append(f'<div id="{P}-headcard" class="{P}-label"><div class="{P}-num">{step_no}</div><div class="{P}-ltext">{head}</div></div>')
        js.append(f'tl.fromTo("#{P}-headcard .{P}-num", {{ scale: 0.4, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.3, ease: "back.out(2)" }}, 0.05);')
        js.append(f'tl.fromTo("#{P}-headcard .{P}-w", {{ opacity: 0, scale: 0.85 }}, {{ opacity: 1, scale: 1, duration: 0.28, ease: "power3.out", stagger: 0.05 }}, 0.1);')
    if has_hi:
        js.append(f'tl.fromTo(".{P}-hi", {{ scale: 1 }}, {{ keyframes: [{{ scale: 1.12, duration: 0.12 }}, {{ scale: 1, duration: 0.2 }}] }}, {max(cue, 0.4):.2f});')
    if f.get("cite") and f.get("cite_tag") and L != "cta":  # on-screen label (e.g. REAL LIFE); sources go in the post caption
        body.append(f'<div id="{P}-cite" style="position:absolute;left:{SAFE_LEFT}px;top:1072px;max-width:{W - SAFE_LEFT - SAFE_RIGHT}px;'
                    f'display:flex;align-items:center;gap:12px;padding:9px 18px 9px 12px;border-radius:12px;'
                    f'background:rgba(8,10,14,.72);border:2px solid {acc};font-weight:800;font-size:25px;letter-spacing:.01em;'
                    f'color:#fff;box-shadow:0 6px 18px rgba(0,0,0,.45);white-space:nowrap;overflow:hidden">'
                    f'<span style="flex:none;background:{acc};color:#0b0b0b;border-radius:7px;padding:3px 9px;font-size:19px;'
                    f'font-weight:900;letter-spacing:.08em">{E(f.get("cite_tag") or "SOURCE")}</span><span style="overflow:hidden;text-overflow:ellipsis">'
                    f'{E(f["cite"])}</span></div>')
        js.append(f'tl.fromTo("#{P}-cite", {{ x: -40, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.35, ease: "power3.out" }}, '
                  f'{min(0.7, max(dur - 1.0, 0.2)):.2f});')
    return css, "\n      ".join(body), "".join(root_extra), js


CAPTION_SKIN = r"""<!-- Cinema caption skin — big karaoke captions in Instagram's safe band (y≈1170–1450, left of the action column). -->
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style data-brand-tokens></style>
<style>
  #captions-root { position: absolute; inset: 0; pointer-events: none; }
  .caption-layer { position: absolute; inset: 0; z-index: 20; pointer-events: none; }
  .caption-stage { position: absolute; left: 60px; right: 130px; top: 1150px; height: 300px;
                   display: flex; align-items: center; justify-content: center; }
  .caption-group { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; opacity: 0; }
  .caption-pill { max-width: 100%; }
  .caption-line { display: flex; flex-wrap: wrap; justify-content: center; gap: 0.04em 0.55em;
                  font-family: "Montserrat", "Inter", system-ui, sans-serif; font-weight: 900; text-transform: uppercase;
                  font-size: 84px; line-height: 1.08; letter-spacing: -0.01em; text-align: center; }
  .caption-word { display: inline-block; color: #ffffff; -webkit-text-stroke: 12px #000; paint-order: stroke fill;
                  text-shadow: 0 6px 18px rgba(0,0,0,.55); }
  .caption-word.is-active { color: __ACCENT__; }
  .caption-word.is-spoken { color: #ffffff; }
</style>
<div id="captions-root" data-composition-id="captions" data-timeline-locked data-start="0" data-duration="0" data-fps="30"
     data-width="0" data-height="0">
  <div class="caption-layer" aria-hidden="true"><div id="caption-stage" class="caption-stage"></div></div>
</div>
<script>
  var GROUPS = [];
  var DURATION = 0;
  var HIDE_FRAMES = __HIDE__;
  (function () {
    GROUPS = GROUPS.filter(function (g) { return HIDE_FRAMES.indexOf(Number(g.frame)) < 0; });
    var stage = document.getElementById("caption-stage");
    GROUPS.forEach(function (group, g) {
      var groupEl = document.createElement("div"); groupEl.className = "caption-group"; groupEl.id = "caption-group-" + g;
      var pill = document.createElement("div"); pill.className = "caption-pill";
      var line = document.createElement("div"); line.className = "caption-line";
      (group.words || []).forEach(function (w, i) {
        var span = document.createElement("span"); span.className = "caption-word"; span.id = "caption-word-" + g + "-" + i;
        span.textContent = String(w.text); line.appendChild(span);
      });
      pill.appendChild(line); groupEl.appendChild(pill); stage.appendChild(groupEl);
    });
    window.__timelines = window.__timelines || {};
    var tl = gsap.timeline({ paused: true });
    GROUPS.forEach(function (group, g) {
      var groupEl = document.getElementById("caption-group-" + g);
      var words = group.words || [];
      var next = GROUPS[g + 1];
      var isLast = g === GROUPS.length - 1;
      var start = Math.max(0, Number(group.start));
      var end = isLast ? DURATION : Math.min(Number(next.start), Number(group.end) + 0.3);
      if (end <= start) end = start + 0.01;
      tl.set(groupEl, { opacity: 1 }, start);
      tl.fromTo(groupEl, { scale: 0.92 }, { scale: 1, duration: 0.14, ease: "back.out(2)" }, start);
      tl.set(groupEl, { opacity: 0 }, end);
      words.forEach(function (w, i) {
        var el = document.getElementById("caption-word-" + g + "-" + i);
        var at = Math.max(start, Number(w.start));
        tl.set(el, { className: "caption-word" }, start);
        tl.set(el, { className: "caption-word is-active" }, at);
        tl.fromTo(el, { scale: 1.12 }, { scale: 1, duration: 0.16, ease: "power2.out" }, at);
        if (i + 1 < words.length) {
          tl.set(el, { className: "caption-word is-spoken" }, Math.max(start, Number(words[i + 1].start)));
        }
      });
      if (words.length) {
        var lastEl = document.getElementById("caption-word-" + g + "-" + (words.length - 1));
        tl.set(lastEl, { className: "caption-word is-spoken" }, Math.min(end, Number(words[words.length - 1].end) + 0.1));
      }
    });
    tl.to({}, { duration: DURATION }, 0);
    window.__timelines["captions"] = tl;
  })();
</script>
"""


def caption_skin(accent, hide_frames=()):
    """hide_frames: frame numbers with no karaoke captions (timeline scenes — the ruler needs the whole screen)."""
    return (CAPTION_SKIN.replace("__ACCENT__", vivid(BRAND.get("accent") or accent or "#FFD400"))
            .replace("__HIDE__", json.dumps(sorted(int(n) for n in hide_frames))))
