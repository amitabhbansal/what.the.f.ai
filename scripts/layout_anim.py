"""“Anim” layout — a flat-vector animated world with a moving camera (spec format "animated", scene layout "anim").

One wide set + cut-out props (public/img/prop-<name>.png) live in world pixels. The set is split in two parallax planes
(back.jpg above the surface's back edge, front.jpg from it down; world.json says where) — the back plane follows the
camera at DEPTH, so every move has depth. Falls back to one plane (world.jpg / world.png). Each scene:
  anim.cam   [cx, cy, zoom]  world point shown at the screen focus (540, FOCUS_Y); the camera eases there from the previous
                             scene's end camera (so cuts feel like one continuous move), then drifts slightly.
  anim.from  optional start camera for the first scene; anim.blur → motion-blur whip on the move.
  anim.props {name: [x, y_bottom, scale, "hidden"?, "dull"?]}  bottom-centre anchored, scale of the trimmed PNG.
  anim.beats [{t: seconds|"word", prop, do: drop|pulse|arc|shake|pop-out, to:[x,y,s], from:[x,y], fade}
              {t, fx: stamp-x|check|crumbs|snow|bubble, at:[x,y]}   (world space)
              {t, fx: lens, phase: loose-to-half|half-to-full, snap: word, cold: word}   (screen space)
              {t, fx: compare, fill: "half"}]                                              (screen space)
The robot mascot (scripts/mascot.py) presents every scene unless spec/brand "mascot" is false: it lip-syncs, reacts to
beats (a stamp → facepalm, a check → cheer, the lens → think, …; scene "bot": [[t|"word", gesture], …] adds more) and fills
any lull > LULL s. Each action also emits a sound event (SFX_EVENTS → sfx_events.json → mixed in make_video.master).
Scene 0 opens on a camera slam. Everything is precomputed here (seeded positions, no DOM measuring, no randomness in the page) so renders are deterministic.
"""
import html, math, re

from PIL import Image

import mascot
from layout_cinema import BRAND, SAFE_LEFT, SAFE_TOP, title_size, vivid, _hi_words

W, H = 1080, 1920
FOCUS_Y = 820
STYLE_DULL = ' style="filter:saturate(.45) brightness(.88) sepia(.25) drop-shadow(0 18px 14px rgba(40,25,10,.28))"'  # "dull" prop: dry, stale look  # action sits above the caption band (y≈1150–1450) and below the top UI
E = html.escape
DEPTH = 0.78   # back plane moves at this fraction of the camera
LULL = 2.0     # longest stretch without an action before a filler gesture/wiggle is added
SFX_EVENTS = {}  # frame n → [(t, sound, volume)], collected by make_video.build
GESTURE_FOR = {"drop": "point", "stamp-x": "facepalm", "check": "cheer", "lens": "think", "compare": "point",
               "snow": "shock", "crumbs": "eyeroll", "stat": "shock", "steps": "point", "vanish": "eyeroll", "shake": "shock", "arc": "point", "pop-out": "shock", "pulse": "point"}
SOUND_FOR = {"vanish": [(0, "pop", 0.22)], "alert": [(0, "buzzer", 0.24)], "stat": [(0.1, "whoosh", 0.22), (0.4, "typing", 0.16), (1.3, "stamp", 0.3)],
             "steps": [(0, "whoosh", 0.2)], "drop": [(0.42, "thud", 0.35)], "pulse": [(0, "boing", 0.2)], "shake": [(0, "rattle", 0.3)],
             "arc": [(0, "whoosh", 0.26), (0.66, "thud", 0.22)], "pop-out": [(0, "pop", 0.3)],
             "stamp-x": [(0.24, "stamp", 0.4), (0.3, "buzzer", 0.16)], "check": [(0.22, "ding", 0.22)],
             "crumbs": [(0.12, "crackle", 0.3)], "snow": [(0, "sparkle", 0.24)], "bubble": [(0, "pop", 0.26), (0.45, "typing", 0.14)],
             "compare": [(0.1, "whoosh", 0.22), (0.45, "blip", 0.18), (0.8, "blip", 0.18), (1.55, "stamp", 0.34)],
             "lens": [(0, "pop", 0.26)]}


def _rng(seed):
    s = seed & 0x7FFFFFFF or 1
    while True:
        s = (1103515245 * s + 12345) & 0x7FFFFFFF
        yield s / 0x7FFFFFFF


def _wt(words, key, default):
    if isinstance(key, (int, float)):
        return float(key)
    k0 = re.sub(r"[^a-z0-9]", "", str(key).lower())
    for w in words:
        k = re.sub(r"[^a-z0-9]", "", w["text"].lower())
        if k and (k.startswith(k0[:5]) or k0.startswith(k[:5]) and len(k) >= 3):
            return max(0.0, w["start"] - 0.05)
    return default


def _size(p):
    try:
        with Image.open(p) as im:
            return im.size
    except Exception:
        return 1024, 1024


def _cam(cam, ww, wh, fx=W / 2):
    """[cx, cy, z] → clamped GSAP (x, y, scale) for the world layer so the frame never shows past the set's edges."""
    cx, cy, z = cam
    z = max(z, W / ww, H / wh)
    x = min(0, max(W - ww * z, fx - cx * z))
    y = min(0, max(H - wh * z, FOCUS_Y - cy * z))
    return round(x, 1), round(y, 1), round(z, 4)


def _back(cam, ww, seam):
    cx, cy, z = cam
    return [ww / 2 + (cx - ww / 2) * DEPTH, seam + (cy - seam) * DEPTH, 1 + (z - 1) * DEPTH]


def _meta(img):
    import json
    try:
        return json.loads((img / "world.json").read_text())
    except Exception:
        return {}


def end_cam(anim):
    cx, cy, z = anim["cam"]
    return [cx, cy, z * 1.035]


def frame(spec, f, dur, words, proj_dir, prev_cam, step_no):
    """Returns (css, body_html, root_extra_html, js_lines) — same contract as layout_cinema.frame."""
    P = "f%02d" % f["n"]
    A = f["anim"]
    acc = vivid(BRAND.get("accent") or spec.get("accent", "#FFD400"))
    img = proj_dir / "public" / "img"
    meta = _meta(img)
    seam = meta.get("seam") if (img / "back.jpg").exists() and (img / "front.jpg").exists() else None
    single = next((n for n in ("world.jpg", "world.png") if (img / n).exists()), "world.jpg")
    ww, wh = (meta["w"], meta["h"]) if meta.get("w") else _size(img / single)
    import anim_templates
    CARD.update(anim_templates.LOOKS.get((spec.get("world") or {}).get("look", "flat"), anim_templates.LOOKS["flat"])["card"])
    bot = spec.get("mascot", BRAND.get("mascot", True)) is not False
    FX = mascot.FOCUS_X if bot else W / 2
    sfx, acts, gest = [], [], []  # sound events, action times, mascot reactions

    def snd(t, items):
        for dt, name, vol in items:
            if 0 <= t + dt < dur + 0.4:
                sfx.append((round(t + dt, 2), name, vol))
    L = f["layout"]
    big = f["idx"] == 0 and L != "cta"
    rnd = _rng(sum(map(ord, f["fid"])))
    css = [f"""
      #root {{ position: absolute; inset: 0; width: {W}px; height: {H}px; overflow: hidden; background: #000;
              font-family: "Montserrat", "Inter", sans-serif; color: #fff; }}
      #{P}-world {{ position: absolute; left: 0; top: 0; width: {ww}px; height: {wh}px; transform-origin: 0 0; will-change: transform; }}
      #{P}-world > img.bg {{ position: absolute; left: 0; top: {seam or 0}px; width: {ww}px; height: {wh - (seam or 0)}px; }}
      #{P}-back {{ position: absolute; left: 0; top: 0; width: {ww}px; height: {wh}px; transform-origin: 0 0; will-change: transform; }}
      #{P}-back > img {{ position: absolute; inset: 0; width: {ww}px; height: {wh}px; }}
      #{P}-cam {{ position: absolute; inset: 0; }}
      .{P}-mote {{ position: absolute; border-radius: 50%; background: rgba(255,250,235,.75); filter: blur(1.5px); }}
      .{P}-prop {{ position: absolute; transform-origin: 50% 100%; will-change: transform; }}
      .{P}-prop img {{ display: block; width: 100%; height: 100%; filter: drop-shadow(0 18px 14px rgba(40,25,10,.28)); }}
      .{P}-w {{ display: inline-block; }}
      .{P}-hi {{ color: {acc}; }}
      .{P}-title {{ position: absolute; left: {SAFE_LEFT}px; right: 110px; font-weight: 900; text-transform: uppercase;
                   letter-spacing: -0.02em; line-height: 1.02; text-shadow: 0 6px 24px rgba(0,0,0,.65), 0 2px 4px rgba(0,0,0,.8); }}
      .{P}-chip {{ display: inline-flex; align-items: center; padding: 10px 20px; border-radius: 12px; background: {acc};
                  color: #0b0b0b; font-weight: 900; font-size: 30px; letter-spacing: .08em; text-transform: uppercase;
                  box-shadow: 0 8px 24px rgba(0,0,0,.35); }}
      .{P}-fx {{ position: absolute; will-change: transform; }}
"""]
    body, js = [], []
    world = [f'<img class="bg" src="public/img/{"front.jpg" if seam else single}" alt="">']

    # ── camera: ease in from where the previous scene ended, then a slow drift (keeps the world alive)
    slam = f["idx"] == 0 and prev_cam is None and L != "cta"
    start = A.get("from") or prev_cam or A["cam"]
    if slam:  # hook: the camera slams in from a wider, blurred frame and lands on the first action
        cx, cy, z = A.get("from") or A["cam"]
        start = [cx, cy, z * 0.72]
    planes = [(f"#{P}-world", lambda c: c)] + ([(f"#{P}-back", lambda c: _back(c, ww, seam))] if seam else [])
    move = 0
    for sel, depth in planes:
        c0, c1, c2 = (_cam(depth(c), ww, wh, FX) for c in (start, A["cam"], end_cam(A)))
        move = (0.5 if slam else 0.7) if c0 != c1 else 0.0
        js.append(f'tl.set("{sel}", {{ x: {c0[0]}, y: {c0[1]}, scale: {c0[2]} }}, 0);')
        if move:
            js.append(f'tl.to("{sel}", {{ x: {c1[0]}, y: {c1[1]}, scale: {c1[2]}, duration: {move}, ease: "{"expo.out" if slam else "power3.inOut"}" }}, 0);')
        js.append(f'tl.to("{sel}", {{ x: {c2[0]}, y: {c2[1]}, scale: {c2[2]}, duration: {max(0.5, dur + 0.5 - move):.2f}, ease: "sine.inOut" }}, {move});')
    if move and (slam or A.get("blur") or math.dist(start[:2], A["cam"][:2]) > 500):
        js.append(f'tl.fromTo("#{P}-cam", {{ filter: "blur({14 if slam else 0}px)" }}, {{ keyframes: [{{ filter: "blur({14 if slam else 16}px)", duration: {move / 2:.2f}, ease: "power2.in" }}, '
                  f'{{ filter: "blur(0px)", duration: {move / 2:.2f}, ease: "power2.out" }}] }}, 0);')
        snd(0, [(0, "whoosh", 0.3)])
    if slam:
        snd(0, [(0.42, "thud", 0.3)])
        acts.append(0.0)

    # ── props (world space, bottom-centre anchored)
    pos = {}
    for name, v in A.get("props", {}).items():
        x, y, s = v[:3]
        hidden = "hidden" in v[3:]
        pw, ph = _size(img / f"prop-{name}.png")
        w, h = round(pw * s), round(ph * s)
        pos[name] = (x, y, s, w, h)
        world.append(f'<div id="{P}-p-{name}" class="{P}-prop" style="left:{x - w / 2:.0f}px;top:{y - h:.0f}px;width:{w}px;height:{h}px'
                     f'{";opacity:0" if hidden else ""}"><img src="public/img/prop-{name}.png" alt=""'
                     f'{STYLE_DULL if "dull" in v[3:] else ""}></div>')

    lens = None
    for b in A.get("beats", []):
        t = _wt(words, b.get("t", 0), 0.5)
        t = round(min(max(t, 0), max(0.0, dur - 0.3)), 2)
        kind = b.get("do") if "prop" in b else b.get("fx")
        acts.append(t)
        if not (kind == "lens" and t <= 0.05):
            snd(t, SOUND_FOR.get(kind, []))
        if kind == "lens":
            snd(_wt(words, b.get("snap", ""), dur * 0.5), [(0, "sparkle", 0.2)])
            if b.get("cold") or b.get("hot"):
                snd(_wt(words, b.get("cold") or b.get("hot"), 0.3), [(0, "blip", 0.16)])
        if kind in GESTURE_FOR:
            gest.append((t, GESTURE_FOR[kind]))
        if "prop" in b and b["prop"] in pos:
            sel = f"#{P}-p-{b['prop']}"
            x, y, s, w, h = pos[b["prop"]]
            d = b["do"]
            if d == "drop":
                js.append(f'tl.fromTo("{sel}", {{ y: -320, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.55, ease: "bounce.out" }}, {t});')
                js.append(f'tl.fromTo("{sel}", {{ scaleY: 1 }}, {{ keyframes: [{{ scaleY: 0.9, scaleX: 1.06, duration: 0.08 }}, '
                          f'{{ scaleY: 1, scaleX: 1, duration: 0.18, ease: "back.out(3)" }}] }}, {t + 0.3:.2f});')
            elif d == "pulse":
                js.append(f'tl.fromTo("{sel}", {{ scale: 1 }}, {{ keyframes: [{{ scale: 1.07, duration: 0.14 }}, {{ scale: 1, duration: 0.2 }}, '
                          f'{{ scale: 1.05, duration: 0.12 }}, {{ scale: 1, duration: 0.2 }}], ease: "power2.out" }}, {t});')
            elif d == "shake":
                js.append(f'tl.fromTo("{sel}", {{ x: 0 }}, {{ keyframes: [{{ x: -16 }}, {{ x: 14 }}, {{ x: -11 }}, {{ x: 8 }}, {{ x: -4 }}, {{ x: 0 }}], '
                          f'duration: 0.42, ease: "none" }}, {t});')
            elif d == "arc":
                tx, ty, ts = b["to"]
                dx, dy = tx - x, ty - y
                peak = min(0, dy) - 260
                js.append(f'tl.to("{sel}", {{ keyframes: [{{ x: {dx * 0.5:.0f}, y: {peak:.0f}, scale: {(1 + ts / s) / 2:.3f}, duration: 0.35, ease: "power2.out" }}, '
                          f'{{ x: {dx:.0f}, y: {dy:.0f}, scale: {ts / s:.3f}, duration: 0.35, ease: "power2.in" }}] }}, {t});')
                if b.get("fade"):
                    js.append(f'tl.to("{sel}", {{ opacity: 0, duration: 0.15 }}, {t + 0.58:.2f});')
            elif d == "pop-out":
                fx_, fy_ = b["from"]
                js.append(f'tl.fromTo("{sel}", {{ x: {fx_ - x:.0f}, y: {fy_ - y:.0f}, scale: 0.15, opacity: 0 }}, '
                          f'{{ x: 0, y: 0, scale: 1, opacity: 1, duration: 0.6, ease: "back.out(1.5)" }}, {t});')
            elif d == "vanish":
                js.append(f'tl.to("{sel}", {{ scale: 0.2, opacity: 0, duration: 0.25, ease: "back.in(2)" }}, {t});')
            continue
        fx = b.get("fx")
        k = len(body) + len(world)
        if fx == "stamp-x":
            ax, ay = b["at"]
            world.append(f'<svg id="{P}-x{k}" class="{P}-fx" style="left:{ax - 190}px;top:{ay - 190}px;opacity:0" width="380" height="380" viewBox="0 0 100 100">'
                         f'<path d="M18 18 L82 82 M82 18 L18 82" stroke="#fff" stroke-width="22" stroke-linecap="round"/>'
                         f'<path d="M18 18 L82 82 M82 18 L18 82" stroke="#E5322D" stroke-width="14" stroke-linecap="round"/></svg>')
            js.append(f'tl.fromTo("#{P}-x{k}", {{ scale: 2.4, opacity: 0, rotation: -14 }}, {{ scale: 1, opacity: 1, rotation: 0, duration: 0.26, ease: "power4.in" }}, {t});')
            js.append(f'tl.fromTo("#{P}-x{k}", {{ x: 0 }}, {{ keyframes: [{{ x: 12, duration: 0.04 }}, {{ x: -10, duration: 0.05 }}, {{ x: 0, duration: 0.05 }}] }}, {t + 0.26:.2f});')
        elif fx == "check":
            ax, ay = b["at"]
            world.append(f'<svg id="{P}-c{k}" class="{P}-fx" style="left:{ax - 85}px;top:{ay - 85}px;opacity:0" width="170" height="170" viewBox="0 0 100 100">'
                         f'<circle cx="50" cy="50" r="46" fill="#2BB673" stroke="#fff" stroke-width="7"/>'
                         f'<path d="M28 52 L44 67 L73 35" fill="none" stroke="#fff" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/></svg>')
            js.append(f'tl.fromTo("#{P}-c{k}", {{ scale: 0.2, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.4, ease: "back.out(2.6)" }}, {t + 0.2:.2f});')
        elif fx == "crumbs":
            ax, ay = b["at"]
            for j in range(14):
                r = 8 + 14 * next(rnd)
                ang = math.pi * (1.05 + 0.9 * next(rnd))
                dist = 120 + 200 * next(rnd)
                world.append(f'<div id="{P}-k{k}-{j}" class="{P}-fx" style="left:{ax - r:.0f}px;top:{ay - r:.0f}px;width:{2 * r:.0f}px;height:{2 * r:.0f}px;'
                             f'border-radius:{40 + 20 * next(rnd):.0f}%;background:{"#D9A35B" if j % 2 else "#B97A36"};opacity:0"></div>')
                js.append(f'tl.set("#{P}-k{k}-{j}", {{ opacity: 1 }}, {t + 0.15 + 0.02 * j:.2f});')
                js.append(f'tl.fromTo("#{P}-k{k}-{j}", {{ x: 0, y: 0 }}, {{ keyframes: ['
                          f'{{ x: {math.cos(ang) * dist:.0f}, y: {math.sin(ang) * dist:.0f}, duration: 0.32, ease: "power2.out" }}, '
                          f'{{ y: {60 + 40 * next(rnd):.0f}, duration: 0.45, ease: "bounce.out" }}] }}, {t + 0.15 + 0.02 * j:.2f});')
        elif fx == "snow":
            ax, ay = b["at"]
            for j in range(18):
                r = 6 + 9 * next(rnd)
                sx = ax - 260 + 520 * next(rnd)
                world.append(f'<div id="{P}-s{k}-{j}" class="{P}-fx" style="left:{sx:.0f}px;top:{ay - 420:.0f}px;width:{2 * r:.0f}px;height:{2 * r:.0f}px;'
                             f'border-radius:50%;background:#fff;box-shadow:0 0 12px rgba(160,215,255,.9);opacity:0"></div>')
                js.append(f'tl.fromTo("#{P}-s{k}-{j}", {{ y: 0, x: 0, opacity: 0 }}, {{ keyframes: [{{ opacity: 1, duration: 0.15 }}, '
                          f'{{ y: {380 + 120 * next(rnd):.0f}, x: {-40 + 80 * next(rnd):.0f}, duration: 1.6, ease: "none" }}, {{ opacity: 0, duration: 0.2 }}] }}, '
                          f'{t + 0.08 * j:.2f});')
        elif fx == "bubble":
            on_bot = b.get("at") == "bot"
            ax, ay = (170, 645) if on_bot else b["at"]  # on_bot: screen px, centre of anim_check.BOT_BUBBLE
            dots = "".join(f'<i id="{P}-b{k}-{j}" style="display:inline-block;width:30px;height:30px;border-radius:50%;background:#9A8F86;margin:0 9px"></i>'
                           for j in range(3))
            tail = ('<i style="position:absolute;left:122px;bottom:-34px;width:30px;height:30px;border-radius:50%;background:#fff;box-shadow:0 6px 14px rgba(0,0,0,.2)"></i>'
                    '<i style="position:absolute;left:112px;bottom:-62px;width:18px;height:18px;border-radius:50%;background:#fff;box-shadow:0 6px 14px rgba(0,0,0,.2)"></i>'
                    if on_bot else
                    f'<div style="position:absolute;left:40px;bottom:-30px;width:0;height:0;border-left:22px solid transparent;'
                    f'border-right:22px solid transparent;border-top:44px solid #fff;transform:rotate(18deg)"></div>')
            (body if on_bot else world).append(
                f'<div id="{P}-b{k}" class="{P}-fx" style="left:{ax - 150}px;top:{ay - 80}px;width:300px;height:150px;opacity:0;'
                f'transform-origin:{"45% 130%" if on_bot else "20% 100%"}">{tail}<div style="position:absolute;inset:0;border-radius:75px;background:#fff;'
                f'box-shadow:0 14px 30px rgba(0,0,0,.25);display:flex;align-items:center;justify-content:center">{dots}</div></div>')
            js.append(f'tl.fromTo("#{P}-b{k}", {{ scale: 0.2, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.45, ease: "back.out(2.4)" }}, {t});')
            for j in range(3):
                js.append(f'tl.fromTo("#{P}-b{k}-{j}", {{ y: 0 }}, {{ keyframes: [{{ y: -16, duration: 0.18 }}, {{ y: 0, duration: 0.22 }}], '
                          f'repeat: {max(1, int((dur - t) / 0.75))}, repeatDelay: 0.35 }}, {t + 0.4 + 0.12 * j:.2f});')
        elif fx == "lens":
            lens = (b, t)
        elif fx == "compare":
            body.append(_compare(P, b, t, acc, js))
        elif fx == "stat":
            body.append(_stat(P, b, t, acc, js))
        elif fx == "steps":
            body.append(_steps(P, b, t, words, dur, acc, js, sfx))
        elif fx == "alert":
            body.append(f'<div id="{P}-alert{k}" style="position:absolute;inset:0;pointer-events:none;opacity:0;'
                        f'box-shadow:inset 0 0 220px 60px rgba(229,50,45,.85)"></div>')
            js.append(f'tl.fromTo("#{P}-alert{k}", {{ opacity: 0 }}, {{ keyframes: [{{ opacity: 1, duration: 0.1 }}, {{ opacity: 0.3, duration: 0.2 }}, '
                      f'{{ opacity: 0.9, duration: 0.12 }}, {{ opacity: 0, duration: 0.5 }}] }}, {t});')
    for g in f.get("bot") or []:  # explicit reactions from the spec: [t|"word", gesture]
        tg = round(_wt(words, g[0], 0.5), 2)
        gest.append((tg, g[1]))
        acts.append(tg)
    if L == "cta":
        gest.append((0.3, "wave"))
        acts.append(0.3)
    if slam:
        gest.append((0.35, "shock"))

    # ── pacing: never more than LULL s without something happening
    marks = sorted(set([0.0] + acts + [dur]))
    fill, fill_props = [], [n for n, v in A.get("props", {}).items() if "hidden" not in v[3:]]
    for a, b2 in zip(marks, marks[1:]):
        k = 1
        while b2 - a > LULL * k and a + 1.1 * k < dur - 0.4:
            fill.append(round(a + (b2 - a) * k / (int((b2 - a) / LULL) + 1), 2))
            k += 1
    for j, t in enumerate(fill):
        if bot:
            gest.append((t, ("nod", "point", "eyeroll", "think")[(j + f["n"]) % 4]))
        elif fill_props:
            sel = f"#{P}-p-{fill_props[j % len(fill_props)]}"
            js.append(f'tl.to("{sel}", {{ keyframes: [{{ rotation: -4, duration: 0.12 }}, {{ rotation: 3, duration: 0.12 }}, {{ rotation: 0, duration: 0.16 }}] }}, {t});')
            snd(t, [(0, "tick", 0.16)])

    back = f'<div id="{P}-back"><img src="public/img/back.jpg" alt=""></div>' if seam else ""
    motes = []
    for j in range(9):
        r = 3 + 5 * next(rnd)
        mx, my = 60 + 960 * next(rnd), 300 + 800 * next(rnd)
        motes.append(f'<div id="{P}-mo{j}" class="{P}-mote" style="left:{mx:.0f}px;top:{my:.0f}px;width:{2 * r:.0f}px;height:{2 * r:.0f}px;opacity:{0.25 + 0.4 * next(rnd):.2f}"></div>')
        js.append(f'tl.fromTo("#{P}-mo{j}", {{ x: 0, y: 0 }}, {{ x: {-50 + 100 * next(rnd):.0f}, y: {-40 - 90 * next(rnd):.0f}, duration: {dur + 0.5:.2f}, ease: "none" }}, 0);')
    body.insert(0, f'<div id="{P}-cam">{back}<div id="{P}-world">{"".join(world)}</div></div>' + "".join(motes))
    if lens:
        body.append(_lens(P, lens[0], lens[1], words, dur, acc, rnd, js, FX))
    if bot:
        m_html, m_js, m_sfx, _ = mascot.rig(P, dur, words, gest, acc)
        body.append(m_html)
        js += m_js
        sfx += m_sfx

    # ── legibility shades + text
    titled = big or L == "cta"
    body.append(f'<div style="position:absolute;inset:0;pointer-events:none;background:linear-gradient(180deg,'
                f'{"rgba(0,0,0,.78) 0%,rgba(0,0,0,.6) 24%,rgba(0,0,0,0) 40%" if titled else "rgba(0,0,0,.28) 0%,rgba(0,0,0,0) 22%"},'
                f'rgba(0,0,0,0) 62%,rgba(0,0,0,.42) 100%)"></div>')
    if BRAND.get("handle"):
        mark = ""
        if (img / "brand-mark.png").exists():
            mark = ('<img src="public/img/brand-mark.png" alt="" style="width:60px;height:60px;border-radius:50%;'
                    'box-shadow:0 3px 10px rgba(0,0,0,.6)">')
        body.append(f'<div id="{P}-handle" style="position:absolute;left:{SAFE_LEFT}px;top:1447px;display:flex;align-items:center;'
                    f'gap:12px;font-weight:800;font-size:30px;letter-spacing:.02em;color:rgba(255,255,255,.92);'
                    f'text-shadow:0 2px 8px rgba(0,0,0,.8)">{mark}{E(BRAND["handle"])}</div>')
    head, has_hi = _hi_words(P, f["text"], f.get("hi"), acc)
    if big:
        tag = spec.get("series_tag") or BRAND.get("series_tag", "").replace("{n}", str(spec.get("episode", ""))).strip(" #") \
            or spec.get("kicker", "")
        body.append(f'<div id="{P}-kicker" style="position:absolute;left:{SAFE_LEFT}px;top:{SAFE_TOP + 20}px"><span class="{P}-chip">{E(tag)}</span></div>')
        body.append(f'<div id="{P}-headcard" class="{P}-title" style="top:{SAFE_TOP + 105}px;font-size:{title_size(f["text"], True)}px">{head}</div>')
        js.append(f'tl.fromTo("#{P}-kicker", {{ y: -30, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.25, ease: "power3.out" }}, 0);')
        js.append(f'tl.fromTo("#{P}-headcard .{P}-w", {{ opacity: 0, scale: 0.82 }}, {{ opacity: 1, scale: 1, duration: 0.32, ease: "back.out(1.2)", stagger: 0.06 }}, 0);')
    elif L == "cta":
        body.append(f'<div id="{P}-headcard" class="{P}-title" style="top:{SAFE_TOP + 40}px;font-size:{title_size(f["text"], True)}px">{head}</div>')
        side = "right:110px" if bot else f"left:{SAFE_LEFT}px"  # the robot's thought bubble owns the left
        body.append(f'<div id="{P}-follow" style="position:absolute;{side};top:{SAFE_TOP + 420}px">'
                    f'<span class="{P}-chip" style="font-size:38px;padding:16px 28px">FOLLOW FOR MORE</span></div>')
        js.append(f'tl.fromTo("#{P}-headcard .{P}-w", {{ opacity: 0, scale: 0.85 }}, {{ opacity: 1, scale: 1, duration: 0.3, ease: "power3.out", stagger: 0.07 }}, 0.05);')
        js.append(f'tl.fromTo("#{P}-follow", {{ scale: 0.6, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.35, ease: "back.out(2.2)" }}, {max(0.6, dur - 1.6):.2f});')
        snd(max(0.6, dur - 1.6), [(0, "pop", 0.26)])
    if has_hi and (big or L == "cta"):
        cue = _wt(words, f.get("hi"), 0.4)
        js.append(f'tl.fromTo(".{P}-hi", {{ scale: 1 }}, {{ keyframes: [{{ scale: 1.12, duration: 0.12 }}, {{ scale: 1, duration: 0.2 }}] }}, {max(cue, 0.4):.2f});')
    kept = []
    for e in sorted(sfx, key=lambda e: (e[0], -e[2])):  # one hit per sound per 0.35 s
        if not any(k[1] == e[1] and e[0] - k[0] < 0.35 for k in kept):
            kept.append(e)
    SFX_EVENTS[f["n"]] = kept
    return "".join(css), "\n      ".join(body), "", _seek_safe(js)


def _seek_safe(js):
    """Later fromTo()s on an already-animated target must not render their from-values at authoring time."""
    seen, out = set(), []
    for line in js:
        m = re.match(r'tl\.(fromTo|to|set)\("([^"]+)"', line)
        if m and m.group(1) == "fromTo" and m.group(2) in seen:
            i = line.index("}, {") + 4
            line = line[:i] + " immediateRender: false," + line[i:]
        if m:
            seen.add(m.group(2))
        out.append(line)
    return out


def _compare(P, b, t, acc, js):
    """Screen-space card: time until stale, counter (full bar) vs fridge (part bar)."""
    frac = {"half": 0.5, "third": 0.34}.get(b.get("fill", "half"), 0.5)
    rows = b.get("rows") or [["ON THE COUNTER", 1.0, "#2BB673"], ["IN THE FRIDGE", frac, "#4AA8FF"]]
    pal = ["#2BB673", "#4AA8FF", "#F2994A", "#B57BFF"]
    rows = [[r[0].upper(), max(0.04, min(1.0, float(r[1]))), r[2] if len(r) > 2 else pal[j % 4]] for j, r in enumerate(rows[:4])]
    stamp = b.get("stamp") or {"half": "½ THE TIME", "third": "⅓ THE TIME"}.get(b.get("fill"), "")
    out = [f'<div id="{P}-dim" style="position:absolute;inset:0;background:rgba(12,10,8,.5);opacity:0"></div>',
           f'<div id="{P}-card" style="position:absolute;left:72px;width:858px;top:290px;padding:44px 46px 52px;border-radius:{CARD["radius"]}px;'
           f'background:{CARD["bg"]};color:{CARD["ink"]};border:{CARD["border"]};box-shadow:0 30px 70px rgba(0,0,0,.45);opacity:0">'
           f'<div style="font-weight:900;font-size:40px;letter-spacing:.06em;color:{CARD["sub"]}">{E(b.get("title", "TIME UNTIL BREAD GOES STALE").upper())}</div>']
    for j, (label, v, col) in enumerate(rows):
        out.append(f'<div style="margin-top:38px;font-weight:900;font-size:44px">{E(label)}</div>'
                   f'<div style="margin-top:14px;height:74px;border-radius:37px;background:{CARD["track"]};overflow:hidden">'
                   f'<div id="{P}-bar{j}" style="height:100%;width:{v * 100:.0f}%;border-radius:37px;background:{col};transform-origin:0 50%;transform:scaleX(0)"></div></div>')
        js.append(f'tl.fromTo("#{P}-bar{j}", {{ scaleX: 0 }}, {{ scaleX: 1, duration: {0.5 + 0.5 * v:.2f}, ease: "power2.out" }}, {t + 0.45 + 0.35 * j:.2f});')
    if stamp:
        out.append(f'<div id="{P}-stamp" style="position:absolute;right:38px;bottom:-56px;padding:14px 26px;border-radius:16px;background:{acc};'
                   f'color:#0b0b0b;font-weight:900;font-size:52px;box-shadow:0 12px 30px rgba(0,0,0,.4);opacity:0">{E(stamp)}</div>')
        js.append(f'tl.fromTo("#{P}-stamp", {{ scale: 2, opacity: 0, rotation: -10 }}, {{ scale: 1, opacity: 1, rotation: -4, duration: 0.3, ease: "power4.in" }}, {t + 1.55:.2f});')
    out.append("</div>")
    js.append(f'tl.fromTo("#{P}-dim", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.3 }}, {t});')
    js.append(f'tl.fromTo("#{P}-card", {{ y: 80, scale: 0.9, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, duration: 0.45, ease: "back.out(1.6)" }}, {t + 0.1:.2f});')
    return "".join(out)


def _stat(P, b, t, acc, js):
    """Screen-space card: a big number counts up (keeps any prefix/suffix: "50%", "2x", "$10,000", "1 in 3")."""
    import re as _re
    v = str(b["value"])
    m = _re.search(r"\d[\d,]*(\.\d+)?", v)
    num = float(m.group(0).replace(",", "")) if m else 0
    pre, suf = (v[:m.start()], v[m.end():]) if m else (v, "")
    dec = len(m.group(1)) - 1 if m and m.group(1) else 0
    steps = 14
    vals = [num * (1 - (1 - k / steps) ** 3) for k in range(steps + 1)]
    fmt = lambda x: f"{x:,.{dec}f}" if "," in (m.group(0) if m else "") or x >= 10000 else f"{x:.{dec}f}"
    spans = "".join(f'<span id="{P}-n{k}" style="position:absolute;left:0;right:0;opacity:{1 if k == 0 else 0}">{E(pre + fmt(x) + suf)}</span>'
                    for k, x in enumerate(vals))
    for k in range(1, steps + 1):
        js.append(f'tl.set("#{P}-n{k - 1}", {{ opacity: 0 }}, {t + 0.35 + 0.06 * k:.2f});')
        js.append(f'tl.set("#{P}-n{k}", {{ opacity: 1 }}, {t + 0.35 + 0.06 * k:.2f});')
    js.append(f'tl.fromTo("#{P}-sdim", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.3 }}, {t});')
    js.append(f'tl.fromTo("#{P}-scard", {{ y: 80, scale: 0.9, opacity: 0 }}, {{ y: 0, scale: 1, opacity: 1, duration: 0.45, ease: "back.out(1.6)" }}, {t + 0.1:.2f});')
    js.append(f'tl.fromTo("#{P}-snum", {{ scale: 1 }}, {{ keyframes: [{{ scale: 1.12, duration: 0.12 }}, {{ scale: 1, duration: 0.25, ease: "back.out(3)" }}] }}, {t + 0.35 + 0.06 * steps:.2f});')
    size = 190 if len(v) <= 5 else 150 if len(v) <= 8 else 110
    return (f'<div id="{P}-sdim" style="position:absolute;inset:0;background:rgba(12,10,8,.5);opacity:0"></div>'
            f'<div id="{P}-scard" style="position:absolute;left:72px;width:858px;top:290px;padding:40px 46px 50px;border-radius:{CARD["radius"]}px;'
            f'background:{CARD["bg"]};color:{CARD["ink"]};border:{CARD["border"]};box-shadow:0 30px 70px rgba(0,0,0,.45);text-align:center;opacity:0">'
            f'<div id="{P}-snum" style="position:relative;height:{size * 1.1:.0f}px;font-weight:900;font-size:{size}px;line-height:1.1;color:{acc};'
            f'text-shadow:0 4px 0 rgba(0,0,0,.12)">{spans}</div>'
            f'<div style="margin-top:14px;font-weight:900;font-size:44px;line-height:1.15">{E(b.get("label", "").upper())}</div></div>')


def _steps(P, b, t, words, dur, acc, js, sfx):
    """Screen-space numbered list; item k pops in on its word cue (or evenly through the scene)."""
    items = b["items"][:4]
    cues = b.get("cues") or []
    out = [f'<div id="{P}-ldim" style="position:absolute;inset:0;background:rgba(12,10,8,.5);opacity:0"></div>',
           f'<div id="{P}-lcard" style="position:absolute;left:72px;width:858px;top:290px;padding:30px 40px 40px;border-radius:{CARD["radius"]}px;'
           f'background:{CARD["bg"]};color:{CARD["ink"]};border:{CARD["border"]};box-shadow:0 30px 70px rgba(0,0,0,.45);opacity:0">']
    js.append(f'tl.fromTo("#{P}-ldim", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.3 }}, {t});')
    js.append(f'tl.fromTo("#{P}-lcard", {{ y: 60, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.4, ease: "back.out(1.6)" }}, {t:.2f});')
    span = max(0.6, dur - t - 0.8)
    for k, item in enumerate(items):
        tk = _wt(words, cues[k], t + 0.4 + span * k / len(items)) if k < len(cues) else t + 0.4 + span * k / len(items)
        tk = max(tk, t + 0.3)
        out.append(f'<div id="{P}-li{k}" style="display:flex;align-items:center;gap:24px;margin-top:22px;opacity:0">'
                   f'<span style="flex:none;width:76px;height:76px;border-radius:50%;background:{acc};color:#0b0b0b;font-weight:900;'
                   f'font-size:44px;display:flex;align-items:center;justify-content:center">{k + 1}</span>'
                   f'<span style="font-weight:900;font-size:44px;line-height:1.1">{E(item.upper())}</span></div>')
        js.append(f'tl.fromTo("#{P}-li{k}", {{ x: -60, opacity: 0 }}, {{ x: 0, opacity: 1, duration: 0.35, ease: "back.out(2)" }}, {tk:.2f});')
        sfx.append((round(tk, 2), "blip", 0.18))
    out.append("</div>")
    return "".join(out)


CARD = {}  # the current reel's card palette (anim_templates.LOOKS[world.look]["card"]), set by frame()
LENS_COL = {"crystallize": ("#E8A33D", "#FFF3D6"), "multiply": ("#7BC67B", "#7BC67B"), "scatter": ("#FFF3D6", "#E8A33D")}


def _lens(P, b, t, words, dur, acc, rnd, js, cx=540):
    """Screen-space magnifier on a prop, showing a process inside it:
    crystallize — loose blobs snap into a grid · multiply — a few dots become many · scatter — a neat grid breaks loose.
    phase loose-to-half / half-to-full splits one process over two scenes; loose-to-full does it in one.
    Optional cold (blue tint, thermometer drops) or hot (red tint, thermometer rises) on a word."""
    R, cy = 300, 760
    cx = min(cx, W - R - 70)
    pitch = 66
    pattern = b.get("pattern", "crystallize")
    c_loose, c_set = LENS_COL.get(pattern, LENS_COL["crystallize"])
    pts = [(gx, gy) for gy in range(-4, 5) for gx in range(-4, 5) if math.hypot(gx * pitch, gy * pitch) < R - 50]
    phase = b.get("phase", "loose-to-half")
    snap_t = _wt(words, b.get("snap", ""), dur * 0.5)
    tint = "cold" if b.get("cold") else "hot" if b.get("hot") else None
    tint_t = _wt(words, b.get(tint), 0.3) if tint else None
    instant = t <= 0.05
    dots = []
    for j, (gx, gy) in enumerate(pts):
        lx, ly = (next(rnd) - 0.5) * 120, (next(rnd) - 0.5) * 120
        rot = next(rnd) * 90
        already = phase == "half-to-full" and j % 2 == 0
        changes = (j % 2 == 0) if phase == "loose-to-half" else not already
        dots.append(f'<div id="{P}-d{j}" class="{P}-dot" style="left:{R + gx * pitch - 22}px;top:{R + gy * pitch - 22}px"></div>')
        at = snap_t + 0.025 * (j % 9)
        if pattern == "multiply":  # a few seeds, then the rest appear in waves
            seed = j % 7 == 0
            if seed or already:
                js.append(f'tl.set("#{P}-d{j}", {{ scale: 1, opacity: 1, backgroundColor: "{c_set}" }}, 0);')
            elif changes:
                js.append(f'tl.set("#{P}-d{j}", {{ scale: 0, opacity: 0, backgroundColor: "{c_set}" }}, 0);')
                js.append(f'tl.to("#{P}-d{j}", {{ scale: 1, opacity: 1, duration: 0.25, ease: "back.out(3)" }}, {snap_t + 0.04 * (j % 13):.2f});')
            else:
                js.append(f'tl.set("#{P}-d{j}", {{ scale: 0, opacity: 0 }}, 0);')
            continue
        if pattern == "scatter":  # starts as a neat grid, breaks loose
            js.append(f'tl.set("#{P}-d{j}", {{ x: 0, y: 0, rotation: 45, backgroundColor: "{c_loose}", borderRadius: "6px" }}, 0);')
            if changes or already:
                if already:
                    js.append(f'tl.set("#{P}-d{j}", {{ x: {lx:.0f}, y: {ly:.0f}, rotation: {rot:.0f}, backgroundColor: "{c_set}", borderRadius: "50%" }}, 0);')
                else:
                    js.append(f'tl.to("#{P}-d{j}", {{ x: {lx:.0f}, y: {ly:.0f}, rotation: {rot:.0f}, backgroundColor: "{c_set}", borderRadius: "50%", '
                              f'duration: 0.45, ease: "power2.out" }}, {at:.2f});')
            continue
        if already:
            js.append(f'tl.set("#{P}-d{j}", {{ x: 0, y: 0, rotation: 45, backgroundColor: "{c_set}", borderRadius: "6px" }}, 0);')
            continue
        js.append(f'tl.set("#{P}-d{j}", {{ x: {lx:.0f}, y: {ly:.0f}, rotation: {rot:.0f} }}, 0);')
        drift_end = snap_t if changes else dur + 0.5
        js.append(f'tl.to("#{P}-d{j}", {{ x: {lx * 0.6 + (next(rnd) - 0.5) * 50:.0f}, y: {ly * 0.6 + (next(rnd) - 0.5) * 50:.0f}, '
                  f'duration: {max(0.3, drift_end - t):.2f}, ease: "sine.inOut" }}, {t});')
        if changes:
            js.append(f'tl.to("#{P}-d{j}", {{ x: 0, y: 0, rotation: 45, backgroundColor: "{c_set}", borderRadius: "6px", '
                      f'duration: 0.32, ease: "back.out(2)" }}, {at:.2f});')
    css = (f'<style>.{P}-dot{{position:absolute;width:44px;height:44px;border-radius:50%;background:{c_loose};'
           f'box-shadow:inset -5px -6px 0 rgba(120,70,20,.25)}}</style>')
    tint_html, therm = "", ""
    if tint:
        grad, ring, merc, lvl = (("rgba(120,200,255,.18),rgba(70,150,255,.5)", "#8FD6FF", "#3D8BFF", 0.25) if tint == "cold"
                                 else ("rgba(255,190,120,.18),rgba(255,80,50,.5)", "#FFB199", "#FF5A3D", 1.0))
        tint_html = f'<div id="{P}-tint" style="position:absolute;inset:0;border-radius:50%;background:radial-gradient(circle,{grad});opacity:0"></div>'
        js.append(f'tl.fromTo("#{P}-tint", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.5 }}, {tint_t});')
        js.append(f'tl.to("#{P}-ring", {{ borderColor: "{ring}", duration: 0.5 }}, {tint_t});')
        therm = (f'<div id="{P}-therm" style="position:absolute;left:{cx + R - 40}px;top:{cy - R + 10}px;width:120px;height:250px;opacity:0">'
                 f'<div style="position:absolute;left:38px;top:0;width:44px;height:190px;border-radius:22px;background:#fff;box-shadow:0 8px 20px rgba(0,0,0,.35)"></div>'
                 f'<div id="{P}-merc" style="position:absolute;left:50px;top:24px;width:20px;height:160px;border-radius:10px;background:{merc};transform-origin:50% 100%"></div>'
                 f'<div style="position:absolute;left:20px;top:160px;width:80px;height:80px;border-radius:50%;background:{merc};border:8px solid #fff;box-sizing:border-box"></div></div>')
        js.append(f'tl.fromTo("#{P}-therm", {{ scale: 0.3, opacity: 0, y: 40 }}, {{ scale: 1, opacity: 1, y: 0, duration: 0.4, ease: "back.out(2)" }}, {tint_t});')
        js.append(f'tl.fromTo("#{P}-merc", {{ scaleY: {0.55 if tint == "hot" else 1} }}, {{ scaleY: {lvl}, duration: 0.8, ease: "power2.inOut" }}, {tint_t + 0.2:.2f});')
    label = (f'<div id="{P}-ltag" style="position:absolute;left:{cx - R}px;width:{2 * R}px;top:{cy + R + 22}px;text-align:center">'
             f'<span style="display:inline-block;padding:8px 18px;border-radius:12px;background:{acc};color:#0b0b0b;font-weight:900;'
             f'font-size:30px;letter-spacing:.08em">{E(b.get("label", "STARCH, ZOOMED IN").upper())}</span></div>')
    js.append(f'tl.fromTo("#{P}-lensw", {{ scale: {1 if instant else 0.1}, opacity: {1 if instant else 0} }}, '
              f'{{ scale: 1, opacity: 1, duration: {0.01 if instant else 0.45}, ease: "back.out(1.6)" }}, {t});')
    return (f'{css}<div id="{P}-lensw" style="position:absolute;inset:0;transform-origin:{cx}px {cy}px">'
            f'<div style="position:absolute;left:{cx - R}px;top:{cy - R}px;width:{2 * R}px;height:{2 * R}px;border-radius:50%;overflow:hidden;'
            f'background:radial-gradient(circle at 40% 35%,#FFF6E4,#F3DEB8)">{"".join(dots)}{tint_html}</div>'
            f'<div id="{P}-ring" style="position:absolute;left:{cx - R - 14}px;top:{cy - R - 14}px;width:{2 * R}px;height:{2 * R}px;border-radius:50%;'
            f'border:14px solid #fff;box-shadow:0 20px 50px rgba(0,0,0,.45)"></div>{label}{therm}</div>')
