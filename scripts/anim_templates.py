"""Scene templates for animated reels — the idea writer says WHAT happens, this file decides WHERE.

A spec with a "world" (see anim_assets.py) writes scenes like
  {"text": "Starch Locks Into Crystals", "hi": "crystals", "vo": "...", "do": "zoom", "on": "stale", "at": "crystals"}
and expand() turns each one into the low-level anim dict layout_anim renders (camera, prop positions, beats), keeping
one persistent world: props stay where they were put, new ones get a free spot near the camera, old ones are cleared
when space runs out, and the camera frames whatever the scene is about (clear of the mascot and the captions).

"at" values are a word from that scene's voiceover (the action lands when it is spoken) or seconds.
Templates (args in brackets are optional):
  reveal   prop [at] [mark: x|check] [mark_at]        a prop drops onto the surface (x = myth/wrong, check = right)
  show     props:[a, b] [pulse] [at] [mark] [mark_at]  frame props side by side (new ones drop in); pulse one on a word
  move     prop  into|next_to  [at]                  prop jumps in an arc into another (vanishes inside) or next to it
  emerge   prop  from [at]                            `from` shakes, then prop pops out of it
  swap     from  prop [at] [fx: crumbs]               `from` turns into prop in place (fresh loaf → stale loaf)
  zoom     on [pattern: crystallize|multiply|scatter] [stage: start|finish|all] [at] [tint: cold|hot] [tint_at] [label]
           a magnifier over a prop showing what happens inside; "start" then "finish" splits one process over 2 scenes
  versus   good bad [at_good] [at_bad]                side by side, a tick on one and a cross on the other
  compare  title rows:[[label, 0..1], ...] [stamp] [at]   bar chart card (biggest = 1)
  stat     value label [at]                           a big number counts up (value like "50%", "2x", "10,000")
  steps    items:[..] [at:[word, ...]]                  numbered list card, one item per word cue
  alert    prop [at]                                  red flash, the prop shakes, the robot panics
  question [props]                                    thinking bubble — for the CTA
Any scene may add "extra": [{"fx": "check|x|crumbs|snow|bubble|pulse|shake", "on": prop, "at": word}] and
"bot": [[word, gesture], ...] (point · shock · cheer · think · eyeroll · nod · wave · facepalm).
"""
import copy, json, pathlib, re
import anim_check

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATES = ("reveal", "show", "move", "emerge", "swap", "zoom", "versus", "compare", "stat", "steps", "alert", "question")
SIZES = {"s": (320, 250), "m": (430, 350), "l": (520, 820)}  # max box (w, h) per size; every prop stands on the one ground line
Z_MIN = 0.76
X_LO, X_HI = 560, 1900          # props live between these world x (camera can frame them without hitting the edges)
GAP = 40
SURFACE_Y = 1090                 # screen y where the surface sits (just above the captions band)
FX_OUT = {"x": "stamp-x", "check": "check", "crumbs": "crumbs", "snow": "snow", "bubble": "bubble"}

# Art directions for animated reels: what Z-Image draws (style) + the matching card palette. world.look picks one;
# consecutive animated reels must use different looks and settings, so the page never feels like one template.
_NO = ", no text, no letters, no watermark"
# "paper" (cut-out collage) was tried and dropped: Z-Image renders whole rooms photo-real in it
LOOKS = {
    "flat": {"lead": "A flat vector illustration of", "style": "flat vector illustration, modern 2D motion-graphics explainer style, clean geometric shapes, subtle soft "
                      "gradients and soft shadows, muted harmonious palette, crisp edges, no outlines" + _NO,
             "card": {"bg": "#FFF8EC", "ink": "#2B211A", "sub": "#8A7766", "track": "#EADFCF", "radius": 36, "border": "none"}},
    "clay": {"lead": "A claymation plasticine diorama of", "style": "soft 3D claymation style, cute plasticine clay models, rounded chunky shapes, subtle fingerprint texture, "
                      "soft studio lighting, pastel colours" + _NO,
             "card": {"bg": "#FFFFFF", "ink": "#2D2A4A", "sub": "#8B86B5", "track": "#ECEAF7", "radius": 48, "border": "none"}},
    "storybook": {"lead": "A watercolour children's storybook illustration of", "style": "children's storybook illustration, soft watercolour washes with gentle ink linework, visible paper grain, "
                           "warm cosy palette" + _NO,
                  "card": {"bg": "#FBF5E8", "ink": "#33302B", "sub": "#7A8C6E", "track": "#E9E0CC", "radius": 24, "border": "2px solid #33302B"}},
    "retro": {"lead": "A 1960s retro risograph print illustration of", "style": "1960s mid-century modern illustration, retro risograph print look, grainy texture, limited palette of burnt "
                       "orange, teal and mustard yellow, flat bold shapes" + _NO,
              "card": {"bg": "#F6EAD3", "ink": "#2E2A24", "sub": "#C2562F", "track": "#E6D3AE", "radius": 20, "border": "none"}},
    "comic": {"lead": "A bold comic book panel drawing of", "style": "bold comic book illustration, thick black ink outlines, halftone dot shading, vivid saturated primary colours, "
                       "dynamic pop-art look" + _NO,
              "card": {"bg": "#FFFFFF", "ink": "#111111", "sub": "#E5322D", "track": "#E8E8E8", "radius": 6, "border": "5px solid #111111"}},
}

# words in a line that describe how something LOOKS — the prop shown at that moment must be drawn that way
STATES = [("brown", "browning", "browned", "oxidized", "oxidised", "rusty"), ("cut", "slice", "sliced", "slices", "halved", "chopped"),
          ("stale",), ("melt", "melted", "melting", "melts"), ("frozen", "freeze", "frost", "frosty", "icy"),
          ("rotten", "rot", "rots", "mould", "mold", "moldy", "mouldy"), ("burnt", "burned", "charred"),
          ("broken", "cracked", "shattered", "smashed"), ("empty",), ("wet", "soggy"), ("glowing", "glows", "glow"),
          ("boiling", "boils", "bubbling"), ("wilted", "wilting", "wilts"), ("dead", "died")]


class World:
    def __init__(self, spec, meta, bot=True):
        self.spec, self.meta, self.bot = spec, meta, bot
        self.ww, self.wh = meta["w"], meta["h"]
        self.surface = meta.get("surface") or self.wh - 800
        self.placed, self.used = {}, {}
        self.cam = [X_LO + 0.65 * (X_HI - X_LO), self.surface - 300, 1.0]  # first prop right of centre: room for a big one on the left

    def pdef(self, name):
        v = self.spec["world"]["props"][name]
        return {"draw": v, "size": "m"} if isinstance(v, str) else {"size": "m", **v}

    def dims(self, name):
        p = self.meta["props"][name]
        bw, bh = SIZES.get(self.pdef(name)["size"], SIZES["m"])
        s = min(bw / p["w"], bh / p["h"])
        return s, p["w"] * s, p["h"] * s

    def base_y(self, name):
        return self.surface

    def free(self, x, w, skip=()):
        return all(abs(x - p[0]) >= (w + p[3]) / 2 + GAP for n, p in self.placed.items() if n not in skip)

    def place(self, name, near, n, keep=(), side=0):
        """Put a prop at the free x nearest `near` (side +1/-1 = only to that side). Evicts the stalest prop if full."""
        if name in self.placed:
            return self.placed[name]
        s, w, h = self.dims(name)
        lo, hi = X_LO + w / 2, X_HI - w / 2
        for _ in range(len(self.placed) + 1):
            cands = sorted((x for x in range(int(lo), int(hi) + 1, 20) if not side or (x - near) * side > 0),
                           key=lambda x: abs(x - near))
            x = next((c for c in cands if self.free(c, w)), None)
            if x is not None:
                self.placed[name] = [x, self.base_y(name), s, w, h]
                self.used[name] = n
                return self.placed[name]
            old = [k for k in self.placed if k not in keep and k != name]
            if not old:
                break
            del self.placed[min(old, key=lambda k: self.used.get(k, -1))]
        # no room even after clearing: pack this scene's props into one row (shifts them a little)
        self.placed[name] = [near, self.base_y(name), s, w, h]
        self.used[name] = n
        row = sorted(self.placed, key=lambda k: self.placed[k][0])
        total = sum(self.placed[k][3] for k in row) + GAP * (len(row) - 1)
        mid = min(max(sum(self.placed[k][0] for k in row) / len(row), X_LO + total / 2), X_HI - total / 2)
        x = mid - total / 2
        for k in row:
            self.placed[k][0] = round(x + self.placed[k][3] / 2)
            x += self.placed[k][3] + GAP
        return self.placed[name]

    def frame(self, names, zmax=1.35, tight=False):
        """Camera [cx, cy, z] that shows these props in the free part of the screen, surface just above the captions."""
        names = [k for k in names if k in self.placed]
        if not names:
            return list(self.cam)
        x0 = min(self.placed[k][0] - self.placed[k][3] / 2 for k in names)
        x1 = max(self.placed[k][0] + self.placed[k][3] / 2 for k in names)
        top = min(self.placed[k][1] - self.placed[k][4] for k in names)
        avail = (1080 - 340 - 50) if self.bot else 1080 - 140
        z = min(zmax, avail / (x1 - x0 + (60 if tight else 140)))
        z = min(z, (SURFACE_Y - 330) / max(1, self.surface - top + 40))  # tallest prop on a surface stays below the top UI
        z = max(z, Z_MIN, 1920 / self.wh, 1080 / self.ww)
        cx = (x0 + x1) / 2
        from layout_anim import FOCUS_Y
        cy = self.surface - (SURFACE_Y - FOCUS_Y) / z
        return [round(cx), round(cy), round(z, 3)]

    def at(self, name, where="mid"):
        x, y, s, w, h = self.placed[name]
        return {"mid": [round(x), round(y - h * 0.5)], "top": [round(x), round(y - h - 60)],
                "low": [round(x), round(y - h * 0.3)], "above": [round(x), round(y - h)],
                "bubble": [round(x + w * 0.45), round(y - h - 70)]}[where]


def _t(v, default):
    return v if v is not None else default


def expand_scene(W, sc, n, prev_names, last):
    do = sc.get("do") or ("question" if last else "show")
    beats, hidden, gone, focus, bot = [], set(), set(), [], list(sc.get("bot") or [])
    zmax, blur, start = 1.35, False, {}
    near = W.cam[0]
    refs = [sc.get(k) for k in ("prop", "from", "on", "good", "bad", "into", "next_to", "pulse")] + list(sc.get("props") or []) \
        + [e.get("on") for e in sc.get("extra") or []]
    refs = [r for r in refs if r]

    def need(name, side=0, anchor=None, t=0.15, drop=True):
        """Make sure a prop is in the world; a new one drops in at t (unless the template animates its entrance)."""
        if name not in W.placed:
            W.place(name, anchor if anchor is not None else near, n, keep=refs + [name], side=side)
            hidden.add(name)
            if drop:
                beats.append({"t": t, "prop": name, "do": "drop"})
            return True
        W.used[name] = n
        return False

    if do == "reveal":
        p = sc["prop"]
        new = need(p, t=_t(sc.get("at"), 0.15))
        focus = [p]
        zmax = 1.3
        if not new:
            beats.append({"t": _t(sc.get("at"), 0.3), "prop": p, "do": "pulse"})
        if sc.get("mark"):
            beats.append({"t": _t(sc.get("mark_at"), sc.get("hi") or 1.0), "fx": FX_OUT[sc["mark"]],
                          "at": W.at(p, "mid" if sc["mark"] == "x" else "top")})
    elif do in ("show", "versus"):
        ps = sc.get("props") or [sc["good"], sc["bad"]]
        cues = sc.get("cues") or []
        for j, p in enumerate(ps):
            need(p, side=1 if j and ps[j - 1] in W.placed else 0,
                 anchor=W.placed[ps[j - 1]][0] if j and ps[j - 1] in W.placed else None,
                 t=cues[j] if j < len(cues) else 0.15 + 0.45 * j)
            focus.append(p)
        if sc.get("pulse"):
            beats.append({"t": _t(sc.get("at"), sc.get("hi") or 0.6), "prop": sc["pulse"], "do": "pulse"})
        if do == "versus":
            beats.append({"t": _t(sc.get("at_good"), 0.9), "fx": "check", "at": W.at(sc["good"], "top")})
            beats.append({"t": _t(sc.get("at_bad"), 1.6), "fx": "stamp-x", "at": W.at(sc["bad"], "mid")})
        elif sc.get("mark"):
            tgt = sc.get("pulse") or ps[-1]
            beats.append({"t": _t(sc.get("mark_at"), sc.get("hi") or 1.0), "fx": FX_OUT[sc["mark"]],
                          "at": W.at(tgt, "mid" if sc["mark"] == "x" else "top")})
    elif do == "move":
        p, tgt = sc["prop"], sc.get("into") or sc.get("next_to")
        if p in W.placed and tgt not in W.placed:  # put the target on the roomier side of the prop
            px = W.placed[p][0]
            need(tgt, t=0.5, anchor=px + 650 if px < (X_LO + X_HI) / 2 else px - 650)
        need(tgt, t=0.5)
        need(p, anchor=W.placed[tgt][0] - 500)
        focus = [p, tgt]
        tx, ty = W.placed[tgt][0], W.placed[tgt][1] - W.placed[tgt][4] * (0.45 if sc.get("into") else 0)
        if sc.get("into"):
            beats.append({"t": _t(sc.get("at"), 1.2), "prop": p, "do": "arc", "to": [tx, ty, W.placed[p][2] * 0.4], "fade": True})
            gone.add(p)
        else:
            start[p] = W.placed.pop(p)
            nx = W.place(p, tx, n, keep=refs, side=1 if start[p][0] > tx else -1)
            beats.append({"t": _t(sc.get("at"), 1.2), "prop": p, "do": "arc", "to": [nx[0], nx[1], nx[2]]})
    elif do == "emerge":
        p, src = sc["prop"], sc["from"]
        need(src)
        need(p, side=-1 if W.placed[src][0] > (X_LO + X_HI) / 2 else 1, anchor=W.placed[src][0], drop=False)
        focus = [src, p]
        t = _t(sc.get("at"), 1.0)
        beats.append({"t": 0.2, "prop": src, "do": "shake"})
        sx, sy = W.at(src, "mid")
        beats.append({"t": t, "prop": p, "do": "pop-out", "from": [sx, sy + round(W.placed[p][4] / 2)]})
    elif do == "swap":
        old, p = sc["from"], sc["prop"]
        need(old)
        x, y = W.placed[old][0], W.placed[old][1]
        s, w, h = W.dims(p)
        W.placed[p] = [x, W.base_y(p), s, w, h]
        W.used[p] = n
        hidden.add(p)
        focus = [p]
        t = _t(sc.get("at"), 1.0)
        beats += [{"t": max(0.1, t - 0.5) if isinstance(t, (int, float)) else 0.2, "prop": old, "do": "shake"},
                  {"t": t, "prop": old, "do": "vanish"}, {"t": t, "prop": p, "do": "pop-out", "from": [x, y]}]
        if sc.get("fx"):
            beats.append({"t": t, "fx": FX_OUT.get(sc["fx"], sc["fx"]), "at": W.at(p, "low")})
        gone.add(old)
    elif do == "zoom":
        p = sc["on"]
        need(p)
        focus = [p]
        zmax = 1.55
        stage = sc.get("stage", "all")
        phase = {"start": "loose-to-half", "finish": "half-to-full", "all": "loose-to-full"}.get(stage, "loose-to-full")
        beats.append({"t": 0 if stage == "finish" else 0.1, "fx": "lens", "phase": phase, "pattern": sc.get("pattern", "crystallize"),
                      "snap": sc.get("at") or sc.get("hi") or "", "label": sc.get("label") or f"{p.upper()}, ZOOMED IN",
                      **({"cold" if sc["tint"] == "cold" else "hot": sc.get("tint_at") or sc.get("hi") or 0.4} if sc.get("tint") else {})})
    elif do in ("compare", "stat", "steps"):
        focus = list(prev_names)
        blur = True
        b = {"t": _t(sc.get("at"), 0.1), "fx": do}
        for k in ("title", "rows", "stamp", "value", "label", "items"):
            if k in sc:
                b[k] = sc[k]
        if do == "steps":
            b["cues"] = sc.get("at") if isinstance(sc.get("at"), list) else []
            b["t"] = 0.1
        beats.append(b)
    elif do == "alert":
        p = sc["prop"]
        need(p)
        focus = [p]
        t = _t(sc.get("at"), sc.get("hi") or 0.4)
        beats += [{"t": t, "fx": "alert"}, {"t": t, "prop": p, "do": "shake"}]
        bot.append([t, "shock"])
    elif do == "question":
        ps = [k for k in (sc.get("props") or prev_names) if k in W.spec["world"]["props"]][:2]
        for p in ps:
            need(p)
        focus = ps
        if W.spec.get("mascot", True) is not False:  # the robot is the one wondering — never a bubble on a prop
            beats.append({"t": 0.4, "fx": "bubble", "at": "bot"})
            bot.append([0.4, "think"])
        elif ps:
            beats.append({"t": 0.4, "fx": "bubble", "at": W.at(ps[-1], "bubble")})
    else:
        raise ValueError(f"unknown template {do!r} (one of {', '.join(TEMPLATES)})")

    for e in sc.get("extra") or []:
        p = e.get("on")
        if p and p not in W.placed:
            need(p)
            focus.append(p)
        fx = e["fx"]
        if fx in ("pulse", "shake"):
            beats.append({"t": _t(e.get("at"), 0.8), "prop": p, "do": fx})
        else:
            where = {"x": "mid", "check": "top", "crumbs": "low", "snow": "above", "bubble": "bubble"}.get(fx, "mid")
            beats.append({"t": _t(e.get("at"), 0.8), "fx": FX_OUT.get(fx, fx), "at": W.at(p, where) if p else [round(W.cam[0]), round(W.surface - 300)]})

    cam = W.frame(focus, zmax) if do not in ("compare", "stat", "steps") else [W.cam[0], W.cam[1], round(W.cam[2] * 0.94, 3)]
    props = {}
    for k, pl in W.placed.items():
        x, y, s, w, h = start.get(k, pl)
        flags = (["hidden"] if k in hidden else []) + (["dull"] if W.pdef(k).get("dull") else [])
        props[k] = [round(x), round(y), round(s, 3), *flags]
    for k in gone:
        W.placed.pop(k, None)
    W.cam = cam
    out = {"cam": cam, "props": props, "beats": beats, "keep": sorted(set(focus) | {r for r in refs if r in props})}
    if blur:
        out["blur"] = True
    return out, bot, focus


def expand(spec, frames, meta=None, bot=True):
    """Fill f["anim"] / f["bot"] for every frame that uses a template. Needs world.json (after anim_assets)."""
    if meta is None:
        mp = ROOT / "assets" / "gen" / spec["slug"] / "world.json"
        if not mp.exists():
            return False
        meta = json.loads(mp.read_text())
    W = World(spec, meta, bot)
    prev = []
    gen = ROOT / "assets" / "gen" / spec["slug"]
    for k, f in enumerate(frames):
        if f.get("anim"):
            continue
        real = f.get("real")
        if real and (gen / ("%02d.broll.mp4" % f["idx"])).exists() and (gen / ("%02d.png" % f["idx"])).exists():
            # real-life cutaway: the actual thing on camera (photoreal time-lapse), full screen, tagged REAL LIFE
            f.update(layout="video", cite_tag="REAL LIFE", cite=real.get("label") or "what it really looks like")
            continue
        snap = copy.deepcopy((W.placed, W.used, W.cam))
        anim, gest, prev_focus = expand_scene(W, f, k, prev, f["layout"] == "cta")
        before = (len(anim["props"]), list(anim["cam"]))
        anim["issues"] = anim_check.fix(W, anim, k, anim["keep"])
        if any(s == "error" for s, _, _ in anim["issues"]):  # re-stage on a cleared stage: only this scene's props
            first = (anim, gest, prev_focus, copy.deepcopy((W.placed, W.used, W.cam)))
            W.placed, W.used, W.cam = copy.deepcopy(snap)
            for p in [p for p in W.placed if p not in anim["keep"]]:
                del W.placed[p]
            anim, gest, prev_focus = expand_scene(W, f, k, prev, f["layout"] == "cta")
            anim["issues"] = anim_check.fix(W, anim, k, anim["keep"])
            if anim_check.score(anim["issues"]) >= anim_check.score(first[0]["issues"]):
                anim, gest, prev_focus, (W.placed, W.used, W.cam) = first
            else:
                before = (before[0], before[1], "cleared the stage")
        if before[:2] != (len(anim["props"]), anim["cam"]) or len(before) > 2:
            anim["fixed"] = (f"staging repaired (props {before[0]}→{len(anim['props'])}, camera {before[1]}→{anim['cam']}"
                             + (", cleared the stage" if len(before) > 2 else "") + ")")
        f["anim"] = anim
        if gest:
            f["bot"] = gest
        prev = prev_focus or prev
    return True


def check(spec):
    """Spec-level errors for the validator (template names, prop references, required args)."""
    errs = []
    props = (spec.get("world") or {}).get("props") or {}
    if not (spec.get("world") or {}).get("set"):
        errs.append('world.set: describe the set (a place with a long empty surface across the bottom third)')
    if not 2 <= len(props) <= 6:
        errs.append(f"world.props: 2–6 props (got {len(props)})")
    for name, v in props.items():
        d = {"draw": v} if isinstance(v, str) else v
        if not d.get("draw"):
            errs.append(f"world.props.{name}: needs a 'draw' description")
        if d.get("size", "m") not in SIZES:
            errs.append(f"world.props.{name}: size must be s, m or l")
    need = {"reveal": ["prop"], "show": ["props"], "move": ["prop"], "emerge": ["prop", "from"], "swap": ["from", "prop"],
            "zoom": ["on"], "versus": ["good", "bad"], "compare": ["rows"], "stat": ["value", "label"], "steps": ["items"],
            "alert": ["prop"], "question": []}
    for i, sc in enumerate(spec.get("scenes", []) + ([spec["cta"]] if spec.get("cta") else [])):
        do = sc.get("do") or ("question" if i == len(spec.get("scenes", [])) else "show")
        if do not in need:
            errs.append(f"scene {i}: do={do!r} is not a template ({', '.join(TEMPLATES)})")
            continue
        if do == "move" and not (sc.get("into") or sc.get("next_to")):
            errs.append(f"scene {i}: move needs 'into' or 'next_to'")
        for k in need[do]:
            if k not in sc:
                errs.append(f"scene {i}: {do} needs '{k}'")
        refs = [sc.get(k) for k in ("prop", "from", "on", "good", "bad", "into", "next_to", "pulse")] + list(sc.get("props") or []) \
            + [e.get("on") for e in sc.get("extra") or []]
        for r in refs:
            if r and r not in props:
                errs.append(f"scene {i}: unknown prop {r!r} (define it in world.props)")
        if do == "steps" and isinstance(sc.get("items"), list):
            # a card must list exactly what the voice lists ("add lemon, dunk in salt water, or keep them cold" = 3)
            parts = [p for p in re.split(r",|;|\bor\b|\band\b|\bthen\b", sc.get("vo", "")) if len(p.split()) >= 2]
            if len(parts) > len(sc["items"]) and len(parts) <= 6:
                errs.append(f"scene {i}: the line lists ~{len(parts)} things but the steps card shows {len(sc['items'])} "
                            "— put every one the voice names on the card (or cut it from the line)")
            if isinstance(sc.get("at"), list) and len(sc["at"]) != len(sc["items"]):
                errs.append(f"scene {i}: steps 'at' needs one cue word per item ({len(sc['items'])})")
        shown = {"reveal": ["prop"], "show": ["props"], "move": ["prop", "into", "next_to"], "emerge": ["prop", "from"],
                 "swap": ["prop"], "versus": ["good", "bad"], "alert": ["prop"], "question": ["props"]}.get(do)
        if shown:
            names = [x for k in shown for x in (sc.get(k) if isinstance(sc.get(k), list) else [sc.get(k)]) if x in props]
            names += [e.get("on") for e in sc.get("extra") or [] if e.get("on") in props]
            drawn = set(re.findall(r"[a-z]+", " ".join(((props[n] if isinstance(props[n], str) else props[n].get("draw", "")) + " " + n)
                                                          for n in names).lower()))
            said = set(re.findall(r"[a-z]+", sc.get("vo", "").lower()))
            for group in STATES:
                if names and said & set(group) and not drawn & set(group):
                    errs.append(f"scene {i}: the voice says '{sorted(said & set(group))[0]}' but nothing shown ({', '.join(names)}) "
                                f"is drawn that way — show a prop in that state (the picture must match the line)")
    w = spec.get("world") or {}
    if w.get("look", "flat") not in LOOKS:
        errs.append(f"world.look must be one of {', '.join(LOOKS)}")
    if len(str(spec.get("why_animated", "")).split()) < 6:
        errs.append("why_animated: say in one sentence why this can't be shown with real footage/photos "
                    "(if it can, make a normal footage reel instead)")
    errs += variety(spec)
    return errs


PLACES = ("kitchen", "bathroom", "bedroom", "living", "office", "desk", "lab", "laboratory", "classroom", "garage", "garden",
          "beach", "forest", "street", "ocean", "underwater", "space", "desert", "mountain", "farm", "cafe", "restaurant",
          "supermarket", "workshop", "hospital", "park", "pool", "cave", "museum", "library", "attic", "basement", "playground")
_STOP = set("a an the of and with in on at to from its it is seen straight very wide panorama long empty running across whole "
            "bottom third top surface completely plain above below few some soft light left right one two".split())


def _words(s):
    return {x for x in re.findall(r"[a-z]+", s.lower()) if x not in _STOP and len(x) > 2}


def recent_animated(slug, n=4):
    """The last n other animated specs (made or queued), newest first."""
    paths = list((ROOT / "specs").glob("*.json"))
    for q in ("proposed", "ready", "producing", "done"):
        paths += list((ROOT / "factory" / "queue" / q).glob("*.json"))
    seen, out = set(), []
    for p in sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(p.read_text())
        except Exception:
            continue
        key = d.get("slug") or p.stem
        if key == slug or key in seen:
            continue
        seen.add(key)
        if d.get("world"):
            out.append(d)
        if len(out) >= n:
            break
    return out


def variety(spec, recent=None):
    """Errors when this animated reel would look like a recent one (same look, same place, same scene structure)."""
    import difflib
    recent = recent_animated(spec.get("slug", "")) if recent is None else recent
    errs, w = [], spec.get("world") or {}
    seq = [s.get("do") for s in spec.get("scenes", [])] + ["question"]
    places = {p for p in PLACES if p in _words(w.get("set", ""))}
    for k, r in enumerate(recent):
        rw, rseq = r["world"], [s.get("do") for s in r.get("scenes", [])] + ["question"]
        if k < 2 and w.get("look", "flat") == rw.get("look", "flat"):
            errs.append(f"world.look '{w.get('look', 'flat')}' was used by '{r['slug']}' — pick a different look")
        same = places & {p for p in PLACES if p in _words(rw.get("set", ""))}
        a, b = _words(w.get("set", "")), _words(rw.get("set", ""))
        if k < 3 and (same or (a and b and len(a & b) / len(a | b) >= 0.3)):
            errs.append(f"world.set looks like '{r['slug']}' ({', '.join(sorted(same)) or 'similar description'}) — choose a different place")
        if k < 3 and difflib.SequenceMatcher(None, seq, rseq).ratio() >= 0.6:
            errs.append(f"scene templates follow the same pattern as '{r['slug']}' ({' → '.join(rseq)}) — restructure the story")
        if k == 0 and seq and rseq and seq[0] == rseq[0]:
            errs.append(f"scene 0 opens with '{seq[0]}' like '{r['slug']}' — open differently")
    return list(dict.fromkeys(errs))
