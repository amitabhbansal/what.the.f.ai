"""Staging checker for animated reels: does every scene's placement make sense on screen?

Two layers:
  1. geometry (instant, at build): every prop's on-screen box at the start and the settled end of each scene →
     cut off by the frame edge, overlapping the robot / captions / the hook title / a card / another prop, floating
     off the ground line, too small or too big. anim_templates.expand() calls fix() so most problems are repaired
     automatically (stray props cleared, camera re-framed); whatever is left is reported.
  2. vision (after render): the judge model looks at each scene's settled frame and says whether the staging makes
     physical sense and shows the line (factory QA; a failing scene marks the reel "check" instead of "pass").

  .venv/bin/python scripts/anim_check.py specs/<slug>.json            # geometry report
  .venv/bin/python scripts/anim_check.py specs/<slug>.json --vision    # + judge the rendered output/<slug>.mp4
"""
import json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
W, H = 1080, 1920
CAPTIONS = (60, 1150, 950, 1450)
TITLE = (60, 90, 1000, 330)          # hook headline (scene 0)
CARD = (72, 290, 930, 800)           # compare / stat / steps card
CARD_FX = ("compare", "stat", "steps")
FX_BOX = {"stamp-x": (-190, -190, 380, 380), "check": (-85, -85, 170, 170), "bubble": (-150, -80, 300, 150)}  # world px, as layout_anim draws them
BOT_BUBBLE = (20, 570, 320, 720)  # screen px: the CTA thought bubble above the robot's head (layout_anim draws it)
MIN_H, MAX_H = 150, 960              # readable on a phone ↔ not swallowing the frame


def mascot_box():
    import mascot
    return (mascot.X, mascot.BOTTOM - 380 * mascot.SCALE, mascot.X + 300 * mascot.SCALE, mascot.BOTTOM)


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _inter(a, b):
    return _area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def _gsap(cam, meta, bot):
    import layout_anim, mascot
    return layout_anim._cam(cam, meta["w"], meta["h"], mascot.FOCUS_X if bot else W / 2)


def states(anim):
    """{prop: [x, y, s]} visible at the scene's start and once its beats have played."""
    props = anim.get("props", {})
    start = {k: v[:3] for k, v in props.items() if "hidden" not in v[3:]}
    end = dict(start)
    for b in anim.get("beats", []):
        p, d = b.get("prop"), b.get("do")
        if p not in props:
            continue
        if d in ("drop", "pop-out"):
            end[p] = props[p][:3]
        elif d == "vanish" or (d == "arc" and b.get("fade")):
            end.pop(p, None)
        elif d == "arc":
            end[p] = list(b["to"])
    return start, end


def boxes(state, cam, meta, bot):
    X, Y, Z = _gsap(cam, meta, bot)
    out = {}
    for k, (x, y, s) in state.items():
        pm = meta["props"].get(k)
        if not pm:
            continue
        w, h = pm["w"] * s * Z, pm["h"] * s * Z
        sx, sy = X + x * Z, Y + y * Z
        out[k] = (sx - w / 2, sy - h, sx + w / 2, sy)
    return out


def issues(anim, meta, idx=1, keep=(), bot=True):
    """[(severity, prop, problem)] for one scene. severity: 'error' (looks wrong) or 'warn'."""
    import layout_anim
    fxs = {b.get("fx") for b in anim.get("beats", [])}
    card = bool(fxs & set(CARD_FX))
    lens = "lens" in fxs
    surface = meta.get("surface")
    found = {}
    start, end = states(anim)
    for when, state, cam in (("start", start, anim["cam"]), ("end", end, layout_anim.end_cam(anim))):
        bx = boxes(state, cam, meta, bot)
        for k, b in bx.items():
            a = _area(b) or 1
            off = 1 - _inter(b, (0, 0, W, H)) / a
            if off > 0.12:
                found[(k, "cut")] = ("error" if k in keep or off < 0.9 else "warn", k, f"{off:.0%} cut off by the frame edge")
            if bot and _inter(b, mascot_box()) > 0.04 * _area(mascot_box()):
                found[(k, "bot")] = ("error", k, "overlaps the robot")
            if b[3] > CAPTIONS[1] + 25 and _inter(b, CAPTIONS) > 0.03 * a:
                found[(k, "cap")] = ("error", k, f"runs {b[3] - CAPTIONS[1]:.0f}px into the captions")
            if idx == 0 and when == "start" and _inter(b, TITLE) > 0.05 * a:
                found[(k, "title")] = ("error", k, "hidden behind the hook headline")
            if card and k in keep and _inter(b, CARD) > 0.5 * a:
                found[(k, "card")] = ("warn", k, "mostly hidden behind the card")
            h = b[3] - b[1]
            if not card and not lens and k in keep and when == "end" and not MIN_H <= h <= MAX_H:
                found[(k, "size")] = ("warn", k, f"{h:.0f}px tall on screen ({'too small' if h < MIN_H else 'too big'})")
            if surface and when == "end" and k in state and abs(state[k][1] - surface) > 8:
                found[(k, "ground")] = ("error", k, f"{'floats' if state[k][1] < surface else 'sinks'} {abs(state[k][1] - surface):.0f}px off the ground line")
        if when == "end":
            X, Y, Z = _gsap(cam, meta, bot)
            for b in anim.get("beats", []):
                if b.get("fx") == "bubble" and b.get("at") == "bot":  # screen-space thought bubble over the robot
                    for k2, pb in bx.items():
                        if _inter(BOT_BUBBLE, pb) > 0.04 * _area(BOT_BUBBLE):
                            found[(k2, "bubble")] = ("error", k2, "is covered by the robot's thought bubble")
                    continue
                if b.get("fx") not in FX_BOX or not isinstance(b.get("at"), list):
                    continue
                dx, dy, w, h = FX_BOX[b["fx"]]
                ax, ay = b["at"]
                fb = (X + (ax + dx) * Z, Y + (ay + dy) * Z, X + (ax + dx + w) * Z, Y + (ay + dy + h) * Z)
                name = {"stamp-x": "✗ stamp", "check": "✓ check", "bubble": "speech bubble"}[b["fx"]]
                if 1 - _inter(fb, (0, 0, W, H)) / (_area(fb) or 1) > 0.04:
                    found[(name, "fxcut")] = ("error", name, "cut off by the frame edge")
                if bot and _inter(fb, mascot_box()) > 0.04 * _area(fb):
                    found[(name, "fxbot")] = ("error", name, "covers the robot")
                if _inter(fb, CAPTIONS) > 0.04 * _area(fb):
                    found[(name, "fxcap")] = ("error", name, "covers the captions")
        mids = [(bx[k][0] + bx[k][2]) / 2 for k in keep if k in bx]
        for k, b in bx.items():
            if k not in keep and len(mids) >= 2 and min(mids) < (b[0] + b[2]) / 2 < max(mids):
                found[(k, "between")] = ("error", k, "a leftover prop stands between this scene's props")
        ks = sorted(bx)
        for i, p in enumerate(ks):
            for q in ks[i + 1:]:
                ov = _inter(bx[p], bx[q]) / max(1, min(_area(bx[p]), _area(bx[q])))
                if ov > 0.12 and not (card or lens):
                    found[(p + "+" + q, "overlap")] = ("error", p, f"overlaps {q} ({ov:.0%})")
    return list(found.values())


def score(found):
    return sum(10 if s == "error" else 1 for s, _, _ in found)


def fix(world, anim, idx, keep):
    """Repair one scene in place: clear props that only cause trouble, then search the camera for the cleanest
    frame. `world` is anim_templates.World (its placed props + camera are updated). Returns the remaining issues."""
    meta, bot = world.meta, world.bot
    found = issues(anim, meta, idx, keep, bot)
    if not any(s == "error" for s, _, _ in found):
        return found
    # 1) props that aren't part of this scene and are in the way → cleared from the world before the scene starts
    stray = {k for s, k, _ in found if s == "error" and k not in keep}
    stray |= {q for s, k, m in found if m.startswith("overlaps ") and (q := m.split()[1]) not in keep}
    for k in stray:
        if k in anim["props"] and "hidden" not in anim["props"][k][3:] and not any(b.get("prop") == k for b in anim["beats"]):
            anim["props"].pop(k)
            world.placed.pop(k, None)
    found = issues(anim, meta, idx, keep, bot)
    if not any(s == "error" for s, _, _ in found):
        return found
    # 2) camera search around the framed shot (pan + pull back), smallest move that scores best
    import anim_templates as T
    cx, cy, z = anim["cam"]
    best = (score(found), 0, list(anim["cam"]))
    for zf in (1, 0.94, 0.88, 0.82, 0.76):
        zz = max(T.Z_MIN * 0.92, round(z * zf, 3))
        ccy = world.surface - (T.SURFACE_Y - __import__("layout_anim").FOCUS_Y) / zz
        for dx in sorted(range(-480, 481, 40), key=abs):
            cam = [round(cx + dx), round(ccy), zz]
            sc = score(issues({**anim, "cam": cam}, meta, idx, keep, bot))
            cost = abs(dx) / 400 + (1 - zf) * 4
            if (sc, cost) < best[:2]:
                best = (sc, cost, cam)
    anim["cam"] = best[2]
    world.cam = best[2]
    return issues(anim, meta, idx, keep, bot)


def report(spec, frames, meta):
    out = []
    for i, f in enumerate(frames):
        a = f.get("anim")
        if a:
            for s, k, m in a.get("issues") or issues(a, meta, i, a.get("keep", []), spec.get("mascot", True) is not False):
                out.append((i + 1, s, k, m))
    return out


# ───────────────────────── vision layer ─────────────────────────
STAGING_SCHEMA = {"type": "object", "properties": {
    "score": {"type": "integer", "minimum": 0, "maximum": 10},
    "problems": {"type": "array", "items": {"type": "string"}}},
    "required": ["score", "problems"]}


def judge_scene(frame_jpg, line, objects):
    import agents, base64
    img = base64.b64encode(pathlib.Path(frame_jpg).read_bytes()).decode()
    prompt = f"""You check the STAGING of one frame from a flat-vector animated explainer reel (9:16). A small white robot
mascot at the bottom-left and white captions in the lower middle are always there — ignore them unless something covers them.
A round magnifier bubble labelled "... zoomed in" is a callout and is MEANT to float above its object — don't flag that.
The narrator is saying: "{line}". The objects in this scene should be: {objects}.
Does the placement make physical and visual sense? Problems to look for: an object floating in the air or sunk into
another surface, an object standing somewhere it couldn't (e.g. inside a wall, in front of a counter's cabinet doors),
objects overlapping each other or the robot, an object cut off by the frame edge, a stray half-visible object, an object
hidden behind text or a card, scale that makes no sense next to the others, the scene not showing what the line says.
If a card or list is shown, it must match the narration exactly: the narrator lists 3 things but the card shows 2, or
different words/numbers, is a real problem (score 6 or less).
List only problems you actually see (short). Score 0–10 (8+ = makes sense, 5 or less = clearly odd). Reply as JSON."""
    try:
        r = json.loads(agents._chat(prompt, img, STAGING_SCHEMA, timeout=300))
        return {"score": r["score"], "problems": [p[:140] for p in r["problems"]][:4]}
    except Exception as e:
        return {"score": None, "problems": [], "error": str(e)[:120]}


def vision(spec, mp4, proj):
    """Judge each scene's settled frame of a rendered animated reel. [{scene, score, problems}]"""
    import subprocess, tempfile, make_video
    starts = make_video.cut_times(pathlib.Path(proj))  # scene start times, starts[0] == 0
    frames = make_video.frames_of(spec)
    out = []
    with tempfile.TemporaryDirectory() as td:
        for i, f in enumerate(frames):
            t0 = starts[i] if i < len(starts) else starts[-1]
            t1 = starts[i + 1] if i + 1 < len(starts) else t0 + 3
            jpg = pathlib.Path(td) / f"{i}.jpg"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{max(t0 + 0.6 * (t1 - t0), t1 - 0.3):.2f}", "-i", str(mp4),
                            "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "3", str(jpg)], capture_output=True)
            if not jpg.exists():
                continue
            objs = ", ".join(sorted(states(f["anim"])[1])) if f.get("anim") else "none"
            r = judge_scene(jpg, f.get("vo", ""), objs or "none (a card or a zoom view)")
            out.append({"scene": i + 1, **r})
    try:
        import agents
        agents.unload()
    except Exception:
        pass
    return out


def main():
    sys.path.insert(0, str(ROOT / "scripts"))
    import make_video
    sp = pathlib.Path(sys.argv[1])
    spec = json.loads(sp.read_text())
    meta = json.loads((ROOT / "assets" / "gen" / spec["slug"] / "world.json").read_text())
    frames = make_video.frames_of(spec)
    rep = report(spec, frames, meta)
    for f in frames:
        if f.get("anim", {}).get("fixed"):
            print(f"  🔧 scene {f['idx'] + 1}: {f['anim']['fixed']}")
    print("\n".join(f"  {'✗' if s == 'error' else '⚠'} scene {n}: {k} {m}" for n, s, k, m in rep) or "  ✓ geometry: every scene is clean")
    if "--vision" in sys.argv:
        mp4 = ROOT / "output" / f"{spec['slug']}.mp4"
        if not mp4.exists():
            found = sorted((ROOT / "output" / "factory").glob(f"*/{spec['slug']}.mp4"))
            if not found:
                sys.exit(f"no rendered {spec['slug']}.mp4 in output/ or output/factory/")
            mp4 = found[-1]
        for r in vision(spec, mp4, ROOT / "projects" / spec["slug"]):
            mark = "✓" if (r.get("score") or 0) >= 7 else "✗"
            print(f"  {mark} scene {r['scene']}: {r.get('score')}/10 {'; '.join(r.get('problems') or []) or r.get('error', '')}")
    sys.exit(1 if any(s == "error" for _, s, _, _ in rep) else 0)


if __name__ == "__main__":
    main()
