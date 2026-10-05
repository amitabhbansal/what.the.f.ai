"""The page's robot mascot ("the AI intern") — an SVG puppet that presents animated reels.

Built from the brand mark (white head, black visor face, big white eyes, dark ear pieces, accent antenna). It stands
bottom-left on screen (clear of the captions band and Instagram's right-hand buttons), floats, blinks, lip-syncs to the
narrator's word timings and reacts with gestures:
  point · shock · cheer · think · eyeroll (signature) · nod · wave · facepalm
Every gesture returns to the rest pose, all tweens use absolute times, and the rest pose is set at t=0 → seek-safe.

  html, js, sfx = rig(P, dur, words, gestures, accent)      gestures = [(t, name), ...]
"""
import re

X, BOTTOM, SCALE = 14, 1150, 0.96
VW, VH = 300, 380
FOCUS_X = 660  # with the mascot on screen, the action is framed a little right of centre
GESTURES = ("point", "shock", "cheer", "think", "eyeroll", "nod", "wave", "facepalm")
GAP = 1.3  # min seconds between gesture starts
SHOULDER_L, SHOULDER_R, NECK = (104, 252), (196, 252), (150, 228)
REST = {"armL": 18, "armR": -18}
SFX = {"shock": ("boing", 0.18), "cheer": ("sparkle", 0.16), "facepalm": ("thud", 0.18), "wave": ("blip", 0.14)}


def svg(P, acc):
    eye = lambda cx: (f'<g id="{P}-m-eye{"L" if cx < 150 else "R"}" class="{P}-m-blink">'
                      f'<ellipse cx="{cx}" cy="140" rx="21" ry="25" fill="#fff"/>'
                      f'<circle class="{P}-m-pupil" cx="{cx + 2}" cy="143" r="9" fill="#16181D"/>'
                      f'<circle cx="{cx - 6}" cy="131" r="5" fill="#fff" opacity=".9"/></g>')
    arm = lambda side, sx, sy: (f'<g id="{P}-m-arm{side}"><rect x="{sx - 13}" y="{sy - 6}" width="26" height="78" rx="13" fill="#E9E9E6"/>'
                                f'<circle cx="{sx}" cy="{sy + 78}" r="19" fill="#fff" stroke="#D5D5D0" stroke-width="3"/></g>')
    return f"""<svg id="{P}-m" width="{VW * SCALE:.0f}" height="{VH * SCALE:.0f}" viewBox="0 0 {VW} {VH}"
       style="position:absolute;left:{X}px;top:{BOTTOM - VH * SCALE:.0f}px;overflow:visible">
  <defs><clipPath id="{P}-m-visor"><rect x="66" y="86" width="168" height="108" rx="42"/></clipPath>
    <linearGradient id="{P}-m-sh" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#E4E4DF"/></linearGradient></defs>
  <ellipse id="{P}-m-shadow" cx="150" cy="368" rx="86" ry="11" fill="rgba(30,20,10,.28)"/>
  <g id="{P}-m-float">
   <g id="{P}-m-body">
    {arm("L", *SHOULDER_L)}{arm("R", *SHOULDER_R)}
    <rect x="92" y="232" width="116" height="104" rx="44" fill="url(#{P}-m-sh)"/>
    <circle id="{P}-m-core" cx="150" cy="282" r="13" fill="{acc}" stroke="#fff" stroke-width="4"/>
    <g id="{P}-m-head">
     <line x1="150" y1="58" x2="150" y2="30" stroke="#2A2D33" stroke-width="6" stroke-linecap="round"/>
     <circle id="{P}-m-ant" cx="150" cy="26" r="13" fill="{acc}"/>
     <rect x="28" y="112" width="24" height="60" rx="11" fill="#2A2D33"/><rect x="248" y="112" width="24" height="60" rx="11" fill="#2A2D33"/>
     <rect x="44" y="58" width="212" height="168" rx="62" fill="url(#{P}-m-sh)"/>
     <rect x="66" y="86" width="168" height="108" rx="42" fill="#16181D"/>
     <g clip-path="url(#{P}-m-visor)">
      <g id="{P}-m-eyes">{eye(118)}{eye(182)}</g>
      <rect id="{P}-m-lidL" x="90" y="70" width="58" height="44" fill="#16181D"/><rect id="{P}-m-lidR" x="153" y="70" width="58" height="44" fill="#16181D"/>
      <g id="{P}-m-happy" opacity="0"><rect x="66" y="86" width="168" height="108" fill="#16181D"/>
       <path d="M98 150 Q118 122 138 150 M162 150 Q182 122 202 150" fill="none" stroke="#fff" stroke-width="10" stroke-linecap="round"/></g>
      <ellipse id="{P}-m-mouth" cx="150" cy="178" rx="15" ry="7" fill="{acc}"/>
     </g>
     <path id="{P}-m-sweat" d="M238 70 Q248 88 238 96 Q228 88 238 70 Z" fill="#8FD6FF" opacity="0"/>
    </g>
   </g>
  </g>
</svg>"""


def _arm(P, side, rot, t, d=0.28, ease="back.out(1.8)", sy=1):
    sx, sy0 = SHOULDER_L if side == "L" else SHOULDER_R
    return f'tl.to("#{P}-m-arm{side}", {{ rotation: {rot}, scaleY: {sy}, svgOrigin: "{sx} {sy0}", duration: {d}, ease: "{ease}" }}, {t:.2f});'


def _head(P, rot, t, y=0, d=0.3):
    return f'tl.to("#{P}-m-head", {{ rotation: {rot}, y: {y}, svgOrigin: "{NECK[0]} {NECK[1]}", duration: {d}, ease: "power2.out" }}, {t:.2f});'


def _pupils(P, x, y, t, d=0.22):
    return f'tl.to(".{P}-m-pupil", {{ x: {x}, y: {y}, duration: {d}, ease: "power2.out" }}, {t:.2f});'


def _rest(P, t):
    return [_arm(P, "L", REST["armL"], t, 0.35, "power2.inOut"), _arm(P, "R", REST["armR"], t, 0.35, "power2.inOut"),
            _head(P, 0, t, 0, 0.35), _pupils(P, 0, 0, t, 0.3),
            f'tl.to("#{P}-m-eyes", {{ scale: 1, svgOrigin: "150 140", duration: 0.25 }}, {t:.2f});',
            f'tl.to(["#{P}-m-lidL", "#{P}-m-lidR"], {{ y: 0, duration: 0.25 }}, {t:.2f});',
            f'tl.to("#{P}-m-happy", {{ opacity: 0, duration: 0.15 }}, {t:.2f});',
            f'tl.to("#{P}-m-sweat", {{ opacity: 0, y: 0, duration: 0.2 }}, {t:.2f});',
            f'tl.to("#{P}-m-body", {{ y: 0, rotation: 0, svgOrigin: "150 336", duration: 0.35, ease: "power2.inOut" }}, {t:.2f});']


def gesture(P, name, t):
    """JS for one gesture starting at t; returns (lines, seconds until it may return to rest)."""
    j = []
    if name == "point":
        j += [_arm(P, "R", -112, t), _head(P, 6, t), _pupils(P, 9, -2, t)]
        return j, 1.1
    if name == "shock":
        j += [_arm(P, "L", 150, t, 0.2), _arm(P, "R", -150, t, 0.2), _head(P, 0, t, -12, 0.18),
              f'tl.to("#{P}-m-eyes", {{ scale: 1.25, svgOrigin: "150 140", duration: 0.16, ease: "back.out(3)" }}, {t:.2f});',
              f'tl.fromTo("#{P}-m-sweat", {{ opacity: 0, y: 0 }}, {{ opacity: 1, y: 14, duration: 0.5, ease: "power1.in" }}, {t + 0.15:.2f});',
              f'tl.to("#{P}-m-body", {{ y: -26, svgOrigin: "150 336", duration: 0.16, ease: "power2.out" }}, {t:.2f});',
              f'tl.to("#{P}-m-body", {{ y: 0, svgOrigin: "150 336", duration: 0.3, ease: "bounce.out" }}, {t + 0.18:.2f});']
        return j, 1.0
    if name == "cheer":
        j += [_arm(P, "L", 150, t, 0.2), _arm(P, "R", -150, t, 0.2),
              f'tl.to("#{P}-m-happy", {{ opacity: 1, duration: 0.1 }}, {t:.2f});']
        for k in range(2):
            j.append(f'tl.to("#{P}-m-body", {{ y: -34, svgOrigin: "150 336", duration: 0.17, ease: "power2.out" }}, {t + 0.36 * k:.2f});')
            j.append(f'tl.to("#{P}-m-body", {{ y: 0, svgOrigin: "150 336", duration: 0.17, ease: "power2.in" }}, {t + 0.36 * k + 0.17:.2f});')
        return j, 1.1
    if name == "think":
        j += [_arm(P, "R", 150, t, 0.35, "power2.out"), _head(P, -6, t), _pupils(P, 7, -9, t)]
        return j, 1.4
    if name == "eyeroll":
        j += [_pupils(P, -4, -13, t, 0.3), _head(P, 9, t, 0, 0.35),
              f'tl.to(["#{P}-m-lidL", "#{P}-m-lidR"], {{ y: 22, duration: 0.25, ease: "power2.out" }}, {t + 0.1:.2f});',
              _arm(P, "L", 40, t, 0.35, "power2.out"), _arm(P, "R", -40, t, 0.35, "power2.out")]
        return j, 1.2
    if name == "nod":
        j += [_head(P, 0, t + 0.15 * k, y, 0.13) for k, y in enumerate((8, -3, 6, 0))]
        return j, 0.6
    if name == "wave":
        j += [_arm(P, "R", -150, t, 0.25)]
        for k in range(3):
            j.append(_arm(P, "R", -125 if k % 2 == 0 else -160, t + 0.25 + 0.18 * k, 0.18, "sine.inOut"))
        j.append(f'tl.to("#{P}-m-happy", {{ opacity: 1, duration: 0.1 }}, {t:.2f});')
        return j, 1.0
    if name == "facepalm":
        j += [_arm(P, "R", 158, t, 0.3, "power3.in", sy=1.35), _head(P, 0, t, 10, 0.3), _pupils(P, 0, 8, t)]
        return j, 1.2
    return [], 0


# Mouth shapes (Preston Blair / Rhubarb set) as the visor mouth's ellipse radii (rx, ry)
MOUTH = {"X": (15, 4), "A": (13, 2), "B": (16, 6), "C": (17, 10), "D": (18, 15), "E": (13, 11), "F": (8, 8),
         "G": (15, 5), "H": (16, 9)}
_V = {"ɑ": "D", "a": "D", "æ": "C", "ʌ": "C", "ɛ": "C", "e": "C", "ə": "B", "ᵻ": "B", "ɪ": "B", "i": "B", "ɐ": "C",
      "ɔ": "E", "o": "E", "ɜ": "E", "ɚ": "E", "ɹ": "E", "r": "E", "u": "F", "ʊ": "F", "w": "F",
      "m": "A", "b": "A", "p": "A", "f": "G", "v": "G", "l": "H", "ɫ": "H"}
_VOWELS = set("ɑaæʌɛeəᵻɪiɐɔoɜɚuʊ")
_phon = None


def _phonemes(texts):
    global _phon
    if _phon is None:
        try:
            import espeakng_loader
            from phonemizer.backend import EspeakBackend
            from phonemizer.backend.espeak.wrapper import EspeakWrapper
            EspeakWrapper.set_library(espeakng_loader.get_library_path())
            EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
            _phon = EspeakBackend("en-us", with_stress=False)
        except Exception:
            _phon = False
    if not _phon:
        return [""] * len(texts)
    return _phon.phonemize(texts, strip=True)


def visemes(words, dur):
    """[(t, shape)] — each word's phonemes spread over its spoken time (vowels held longer), rest between words."""
    ws = [(float(w["start"]), float(w["end"]), w["text"]) for w in words if float(w["start"]) < dur]
    if not ws:
        return []
    phs = _phonemes([re.sub(r"[^A-Za-z0-9' -]", "", t) or "a" for _, _, t in ws])
    out = []
    for k, ((a, b, txt), ph) in enumerate(zip(ws, phs)):
        b = min(b, ws[k + 1][0] if k + 1 < len(ws) else dur)
        segs = [(c, 1.7 if c in _VOWELS else 1.0) for c in ph if c in _V or (c.isalpha() and c != "ː")]
        if not segs:
            segs = [("ə", 1.0)] * max(1, len(txt) // 3)
        total = sum(w for _, w in segs)
        t = a
        for c, w in segs:
            out.append((round(t, 3), _V.get(c, "B")))
            t += (b - a) * w / total
        nxt = ws[k + 1][0] if k + 1 < len(ws) else dur
        if nxt - b > 0.12:
            out.append((round(b, 3), "X"))
    merged = []
    for t, v in out:  # drop repeats and flickers shorter than 50 ms (unreadable at 30 fps)
        if merged and (v == merged[-1][1] or t - merged[-1][0] < 0.05):
            if t - merged[-1][0] < 0.05 and v != merged[-1][1]:
                merged[-1] = (merged[-1][0], v)
            continue
        merged.append((t, v))
    return merged


def lipsync(P, words, dur):
    js = []
    for t, v in visemes(words, dur):
        rx, ry = MOUTH[v]
        js.append(f'tl.to("#{P}-m-mouth", {{ attr: {{ rx: {rx}, ry: {ry} }}, duration: 0.05, ease: "none" }}, {t:.2f});')
    return js


def rig(P, dur, words, gestures, acc):
    """html, js lines, sfx events [(t, name, vol)] for one scene."""
    js = [f'tl.set("#{P}-m-arm{s}", {{ rotation: {REST["arm" + s]}, scaleY: 1, svgOrigin: "{(SHOULDER_L if s == "L" else SHOULDER_R)[0]} {SHOULDER_L[1]}" }}, 0);'
          for s in "LR"]
    js += [f'tl.set("#{P}-m-head", {{ rotation: 0, y: 0, svgOrigin: "{NECK[0]} {NECK[1]}" }}, 0);',
           f'tl.set(".{P}-m-pupil", {{ x: 0, y: 0 }}, 0);',
           f'tl.set("#{P}-m-mouth", {{ attr: {{ rx: {MOUTH["X"][0]}, ry: {MOUTH["X"][1]} }} }}, 0);']
    # idle float (finite repeats) + antenna glow
    n = max(1, int((dur + 0.5) / 1.2))
    js.append(f'tl.fromTo("#{P}-m-float", {{ y: 0 }}, {{ y: -10, duration: 0.6, ease: "sine.inOut", repeat: {2 * n - 1}, yoyo: true }}, 0);')
    js.append(f'tl.fromTo("#{P}-m-shadow", {{ scaleX: 1 }}, {{ scaleX: 0.9, svgOrigin: "150 368", duration: 0.6, ease: "sine.inOut", repeat: {2 * n - 1}, yoyo: true }}, 0);')
    js.append(f'tl.fromTo("#{P}-m-ant", {{ scale: 1 }}, {{ scale: 1.25, svgOrigin: "150 26", duration: 0.4, ease: "sine.inOut", repeat: {max(1, int(dur / 0.4)) - 1}, yoyo: true }}, 0);')
    # lip-sync: phoneme-accurate mouth shapes (visemes) inside each word's timing
    js += lipsync(P, words, dur)
    # gestures, spaced; blinks in the gaps
    plan, free, sfx = [], 0.0, []
    for t, name in sorted(gestures):  # a gesture may start once the previous one is back at rest
        t = round(max(0.0, min(t, dur - 0.6)), 2)
        if name in GESTURES and t >= free:
            plan.append((t, name))
            free = t + gesture(P, name, t)[1] + 0.4
    busy = []
    for t, name in plan:
        lines, hold = gesture(P, name, t)
        js += lines
        busy.append((t, t + hold + 0.35))
        if t + hold < dur - 0.1:
            js += _rest(P, t + hold)
        if name in SFX:
            sfx.append((round(t, 2), *SFX[name]))
    t = 0.9
    while t < dur - 0.2:
        if not any(a - 0.2 <= t <= b for a, b in busy):
            js.append(f'tl.to(".{P}-m-blink", {{ keyframes: [{{ scaleY: 0.1, svgOrigin: "150 140", duration: 0.06 }}, '
                      f'{{ scaleY: 1, svgOrigin: "150 140", duration: 0.09 }}] }}, {t:.2f});')
        t += 2.7
    return svg(P, acc), js, sfx, [t for t, _ in plan]
