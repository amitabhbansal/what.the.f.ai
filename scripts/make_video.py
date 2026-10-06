"""Spec-driven faceless short-video pipeline (HyperFrames + Kokoro + FLUX images).

Usage:
  .venv/bin/python scripts/make_video.py prep   specs/<slug>.json   # project, script, storyboard, voice, music
  .venv/bin/python scripts/make_video.py build  specs/<slug>.json   # images → frames → captions → assemble → transitions
  .venv/bin/python scripts/make_video.py render specs/<slug>.json   # check → render → output/<slug>.mp4

Spec fields: slug, title, theme (pastel|editorial|warm|dark), accent, voice, speed, kicker, music
(file stem in assets/music/norm), scenes[{text, vo, hi, img, layout, ...}], cta{text, vo, img} | null.
Images are read from assets/gen/<slug>/NN.png (NN = scene index) or <src>.png for layout "letter"/"trio" refs.
"""
import difflib
import json, os, re, shutil, subprocess, sys, pathlib, html
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

ROOT = pathlib.Path(__file__).resolve().parent.parent
import plat  # noqa: E402
SKILLS = pathlib.Path.home() / ".agents" / "skills"
FE = SKILLS / "faceless-explainer" / "scripts"
MEDIA = SKILLS / "media-use" / "scripts"
ENV = dict(os.environ, HYPERFRAMES_PYTHON=str(plat.venv_python(ROOT / ".venv")), HYPERFRAMES_SKIP_SKILLS="1",
           FFMPEG_ENCODE_TIMEOUT_MS="5400000")
W, H = 1080, 1920
SAFE_BOTTOM = 1574  # caption keep-out (0.83 × 1920 minus safety)


def run(cmd, cwd, check=True):
    r = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"✗ {' '.join(map(str, cmd))}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r


def load(spec_path):
    spec = json.loads(pathlib.Path(spec_path).read_text())
    proj = ROOT / "projects" / spec["slug"]
    return spec, proj


def frames_of(spec):
    """Every frame = one scene, plus an optional CTA frame."""
    fr = []
    for i, s in enumerate(spec["scenes"]):
        layout = s.get("layout") or ("hook" if i == 0 else "photo")
        fr.append(dict(s, idx=i, layout=layout))
    if spec.get("cta"):
        c = spec["cta"]
        fr.append(dict(text=c["text"], vo=c["vo"], hi=c.get("hi"), idx=len(spec["scenes"]), layout="cta", img_from=c.get("img", 0),
                       **{k: v for k, v in c.items() if k not in ("text", "vo", "hi", "img", "layout")}))
    for n, f in enumerate(fr, 1):
        f["n"] = n
        f["fid"] = "%02d-%s" % (n, re.sub(r"[^a-z0-9]+", "-", f["text"].lower()).strip("-")[:24].strip("-"))
    if spec.get("world"):  # animated reel: scene templates → camera/props/beats (once the world's assets exist)
        import anim_templates
        anim_templates.expand(spec, fr, bot=spec.get("mascot", True) is not False)
    return fr


TRANSITION = {"pastel": "push-slide LEFT", "editorial": "blur-crossfade", "warm": "push-slide UP", "dark": "push-slide LEFT"}


# The page's one narrator (user's pick, 2026-10-05 voice test): every reel uses it, whatever the spec says.
PAGE_VOICE = "am_michael"

# ───────────── signature voice (opt-in per reel: spec "voice_engine": "signature") ─────────────
SIGNATURE = ROOT / "assets" / "voice" / "signature.wav"
MLX_PY = plat.venv_python(pathlib.Path.home() / ".venvs" / "mlx-audio")


def _norm(t):
    return re.sub(r"[^a-z0-9]+", "", t.lower())


def speakable(text, say):
    """Spoken-only respellings (spec "say": {"Chiranjeevi": "Chirun-jeevee"}) — captions keep the real spelling."""
    for word, sound in (say or {}).items():
        text = re.sub(rf"\b{re.escape(word)}\b", sound, text, flags=re.I)
    return text


def script_spelling(words, script):
    """Whisper hears names its own way ("Jambavan" → "Gemma Vayne"); re-label the timed words with the script's
    tokens so captions always show what we wrote. Mismatched spans share the heard span's time evenly."""
    toks = script.split()
    if not words or not toks:
        return words
    sm = difflib.SequenceMatcher(None, [_norm(w["text"]) for w in words], [_norm(t) for t in toks], autojunk=False)
    if sm.ratio() < 0.5:
        return words
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "delete":
            continue
        if op == "equal":
            out += [dict(words[i], text=toks[j]) for i, j in zip(range(i1, i2), range(j1, j2))]
            continue
        if i1 < i2:
            t0, t1 = words[i1]["start"], words[i2 - 1]["end"]
        else:  # script words Whisper skipped: squeeze them in right after the previous word
            t0 = out[-1]["end"] if out else words[0]["start"]
            t1 = words[i1]["start"] if i1 < len(words) else t0 + 0.2 * (j2 - j1)
            t1 = max(t1, t0 + 0.05 * (j2 - j1))
        step = (t1 - t0) / (j2 - j1)
        for k, j in enumerate(range(j1, j2)):
            out.append({"text": toks[j], "start": round(t0 + k * step, 3), "end": round(t0 + (k + 1) * step, 3)})
    return [dict(w, id=f"w{i}") for i, w in enumerate(out)]


def _transcribe(wav, proj):
    """Whisper word timings for one line — same engine + model the media-use voice pipeline uses."""
    td = proj / ".transcribe"
    shutil.rmtree(td, ignore_errors=True)
    r = run([plat.NPX, "hyperframes", "transcribe", str(wav), "--model", "small.en", "--dir", str(td)], proj, check=False)
    try:
        words = json.loads((td / "transcript.json").read_text()) if r.returncode == 0 else []
    except (OSError, ValueError):
        words = []
    shutil.rmtree(td, ignore_errors=True)
    return [{"id": f"w{i}", "text": w["text"], "start": w["start"], "end": w["end"]} for i, w in enumerate(words)]


def signature_voice(spec, proj, fr, meta):
    """Re-voice every line with the page's one signature voice (cloned from assets/voice/signature.wav).
    All-or-nothing: if any line can't be cloned cleanly (Whisper must hear the script), the Kokoro take stays."""
    if spec.get("voice_engine", "kokoro") != "signature" or not (SIGNATURE.exists() and MLX_PY.exists()):
        return False
    tmp = proj / ".sig"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    lines = {f["n"]: f["vo"].strip() for f in fr if f.get("vo", "").strip()}
    takes, todo = {}, dict(lines)
    try:
        for temp in (0.7, 0.5):  # one retry at a calmer temperature for lines Whisper didn't recognise
            if not todo:
                break
            job = {"ref": str(SIGNATURE), "lines": [{"text": speakable(t, spec.get("say")), "out": str(tmp / f"raw{n:02d}.wav"),
                                                     "temperature": temp}
                                                     for n, t in todo.items()]}
            (tmp / "job.json").write_text(json.dumps(job))
            r = subprocess.run([str(MLX_PY), str(ROOT / "scripts" / "voice_clone.py"), str(tmp / "job.json")],
                               cwd=ROOT, env=dict(ENV, HF_HUB_OFFLINE="1"), capture_output=True, text=True, timeout=900)
            if r.returncode != 0:
                print(f"  signature voice failed: {(r.stderr or r.stdout)[-300:]}")
                return False
            for n, text in list(todo.items()):
                raw, wav = tmp / f"raw{n:02d}.wav", tmp / f"{n:02d}.wav"
                # trim silence/breaths at both ends (keep a 0.08 s lead-in), match Kokoro's 24 kHz mono
                run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-af",
                     "silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
                     "silenceremove=start_periods=1:start_threshold=-45dB,areverse,adelay=80,apad=pad_dur=0.05",
                     "-ar", "24000", "-ac", "1", str(wav)], proj)
                words = _transcribe(wav, proj)
                heard = " ".join(w["text"] for w in words)
                sim = difflib.SequenceMatcher(None, _norm(speakable(text, spec.get("say"))), _norm(heard)).ratio()
                if sim >= 0.85 and words:
                    takes[n] = words
                    del todo[n]
                else:
                    print(f"  line {n}: clone heard as “{heard[:80]}” ({sim:.2f}) — retrying")
        if todo:
            print(f"  signature voice: line(s) {sorted(todo)} unclear — keeping Kokoro for this reel")
            return False
        vdir = proj / "assets" / "voice"
        by_frame = {int(v["frame"]): v for v in meta["voices"]}
        for n, words in takes.items():
            rel = f"assets/voice/{n:02d}.wav"
            shutil.move(str(tmp / f"{n:02d}.wav"), vdir / f"{n:02d}.wav")
            dur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                             str(vdir / f"{n:02d}.wav")], proj).stdout.strip())
            v = by_frame.setdefault(n, {"frame": n})
            v.update(path=rel, duration_s=round(dur, 3), words=words)
        meta["voices"] = [by_frame[k] for k in sorted(by_frame)]
        meta["voice_engine"] = "signature"
        return True
    except (subprocess.TimeoutExpired, OSError, ValueError, SystemExit) as e:
        print(f"  signature voice failed: {e}")
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ───────────────────────────── prep ─────────────────────────────
def prep(spec, proj):
    if PAGE_VOICE and spec.get("voice_engine", "kokoro") == "kokoro":
        spec["voice"] = PAGE_VOICE
    if not (proj / "hyperframes.json").exists():
        run([plat.NPX, "hyperframes", "init", str(proj), "--non-interactive", "--example=blank",
             "--resolution", "portrait", "--skill=faceless-explainer"], ROOT)
    fr = frames_of(spec)
    (proj / "capture" / "extracted").mkdir(parents=True, exist_ok=True)
    (proj / "capture" / "extracted" / "visible-text.txt").write_text("\n".join(f["vo"] for f in fr) + "\n")
    (proj / "capture" / "extracted" / "tokens.json").write_text(json.dumps(
        {"title": spec["title"], "description": spec["title"], "colors": [], "fonts": []}))
    (proj / "BRIEF.md").write_text(f"""---
workflow: faceless-explainer
flow: automation
storyboard: no
message: "{spec['title']}"
destination: instagram-reels
aspect: 1080x1920
language: en
length: 30s
angle: listicle
voice: {spec['voice']}
---

## Intent

{spec['title']} — faceless short built from a spec (specs/{spec['slug']}.json) with the local free stack.

## Assets

- public/img/*.png — images for each scene (local Z-Image Turbo / FLUX.2 Klein, or real photos where noted).
- assets/music/bgm.mp3 — {spec['music']} (original ACE-Step score when generated, else CC0 stock — see assets/music/SOURCES.md).

## Notes

- Free/local only. Theme: {spec['theme']} · accent {spec['accent']}.
""")
    if not (proj / "frame.md").exists():
        run(["node", str(FE / "build-frame.mjs"), "--preset", "blockframe", "--hyperframes", "."], proj)

    # SCRIPT.md
    lines = [f"# SCRIPT — {spec['slug']}", "", f"**Voice:** {spec['voice']} (Kokoro, local)",
             f"**Voice settings:** speed {spec['speed']}", "**Voice direction:** natural, punchy, short pauses at commas.", "", "---", ""]
    for f in fr:
        lines += [f"## Line {f['n']} — {f['text']} (Frame {f['n']})", "", f"    {f['vo']}", ""]
    (proj / "SCRIPT.md").write_text("\n".join(lines))

    # STORYBOARD.md
    tr = TRANSITION[spec["theme"]]
    sb = [f"""---
format: 1080x1920
duration: 30s
message: "{spec['title']}"
arc: listicle
audience: Reels / Shorts / TikTok viewers
mode: autonomous
music: {spec['music']}
---

## Video direction

- Theme `{spec['theme']}`, accent {spec['accent']}; one full-bleed ground per frame on a class="clip" layer; bordered cards with hard offset shadows.
- Each frame: headline card + hero image; the key word gets a marker sweep exactly when the VO says it; then hold still.
- Content stays above the caption band (y < {SAFE_BOTTOM}px). No narration sentences on screen beyond the short headline.
"""]
    for f in fr:
        t = "cut" if f["n"] == 1 else ("zoom-through" if f["layout"] == "cta" else ("cut" if is_cinema(spec) else tr))
        sb.append(f"""## Frame {f['n']} — {f['text']}

- scene: {f['layout']} layout — "{f['text']}"
- voiceover: "{f['vo']}"
- duration: 3s
- transition_in: {t}
- status: animated
- src: compositions/frames/{f['fid']}.html
- type: {'hook' if f['n'] == 1 else ('cta' if f['layout'] == 'cta' else 'feature_showcase')}
- persuasion: Question→answer pairing
- beat: curiosity
- blueprint: compose

narrativeRole: {f['text']}
keyMessage: {f['vo']}
""")
    (proj / "STORYBOARD.md").write_text("\n".join(sb))

    # Voice + word timings
    vdir = proj / "assets" / "voice"
    if vdir.exists():
        shutil.rmtree(vdir)
    run(["node", str(FE / "audio.mjs"), "--script", "./SCRIPT.md", "--storyboard", "./STORYBOARD.md", "--hyperframes", ".",
         "--out", "./audio_meta.json", "--voice", spec["voice"], "--speed", str(spec["speed"])], proj)
    meta = json.loads((proj / "audio_meta.json").read_text())
    if signature_voice(spec, proj, fr, meta):
        print("✓ signature voice (cloned)")
    for v in meta["voices"]:
        if v.get("words"):
            v["words"] = script_spelling(v["words"], fr[int(v["frame"]) - 1]["vo"])
    lost = [f["n"] for f in fr if f.get("vo", "").strip() and not any(int(v["frame"]) == f["n"] for v in meta["voices"])]
    if lost:  # the engine silently omits a line when one TTS call fails, which left a mute scene in a finished reel
        sys.exit(f"✗ voice missing for frame(s) {lost} — re-run prep")
    # Breathing room: pad each line with silence (longer on the last frame / explicit pad_after)
    for v in meta["voices"]:
        f = fr[v["frame"] - 1]
        pad = f.get("pad_after", 0.9 if v["frame"] == len(fr) else 0.25)
        wav = proj / v["path"]
        tmp = wav.with_suffix(".pad.wav")
        run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-af", f"apad=pad_dur={pad}", str(tmp)], proj)
        tmp.replace(wav)
        v["duration_s"] = round(v["duration_s"] + pad, 3)
    # Music bed (CC0, loudness-normalized)
    (proj / "assets" / "music").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "assets" / "music" / "norm" / f"{spec['music_file']}.mp3", proj / "assets" / "music" / "bgm.mp3")
    meta["bgm"] = {"path": "assets/music/bgm.mp3", "volume": 0.14}
    meta["bgm_pending"] = False
    (proj / "audio_meta.json").write_text(json.dumps(meta, indent=2))
    run(["node", str(FE / "audio.mjs"), "sync-durations", "--audio-meta", "./audio_meta.json", "--storyboard", "./STORYBOARD.md"], proj)
    total = sum(v["duration_s"] for v in meta["voices"])
    print(f"✓ prep {spec['slug']}: {len(fr)} frames, voice {total:.1f}s")


# ───────────────────────────── themes ─────────────────────────────
PASTELS = ["#FE90E8", "#C0F7FE", "#99E885", "#F7CB46", "#FFDC8B"]


def theme(spec, n):
    t, acc = spec["theme"], spec["accent"]
    if t == "pastel":
        g = PASTELS[(n - 1) % len(PASTELS)]
        if g.lower() == acc.lower():
            g = PASTELS[n % len(PASTELS)]
        return dict(ground=g, dots="#000", dots_op=0.16, ink="#000", card="#FFFFFF", border="4px solid #000",
                    shadow="8px 8px 0 #000", photo_shadow="12px 12px 0 #000", font="Inter", upper=True, weight=900,
                    track="-0.03em", accent=acc, mark_ink="#000", pill_bg="#FFFFFF", pill_ink="#000", grid=False)
    if t == "editorial":
        return dict(ground="#F3EEE4", dots="#1A1A1A", dots_op=0.0, ink="#141414", card="#FFFDF8", border="3px solid #141414",
                    shadow="6px 6px 0 #141414", photo_shadow="10px 10px 0 #141414", font="Playfair Display", upper=False,
                    weight=900, track="-0.02em", accent=acc, mark_ink="#141414", pill_bg=acc, pill_ink="#FFFFFF", grid=True)
    if t == "warm":
        grounds = ["#FFE8B0", "#FFD98A", "#FFF1CC"]
        return dict(ground=grounds[(n - 1) % 3], dots="#2B1B0E", dots_op=0.14, ink="#2B1B0E", card="#FFFFFF",
                    border="4px solid #2B1B0E", shadow="8px 8px 0 #2B1B0E", photo_shadow="12px 12px 0 #2B1B0E",
                    font="Archivo Black", upper=True, weight=400, track="-0.02em", accent=acc, mark_ink="#FFFFFF",
                    pill_bg=acc, pill_ink="#FFFFFF", grid=False)
    # dark
    return dict(ground="#0B0B10", dots=acc, dots_op=0.22, ink="#F5F5F7", card="#16161E", border="3px solid #F5F5F7",
                shadow=f"8px 8px 0 {acc}", photo_shadow=f"12px 12px 0 {acc}", font="Montserrat", upper=True, weight=900,
                track="-0.03em", accent=acc, mark_ink="#0B0B10", pill_bg=acc, pill_ink="#0B0B10", grid=False)


def fit(text, big=False):
    n = len(text)
    if big:
        return 132 if n <= 18 else 116 if n <= 26 else 100 if n <= 34 else 88
    return 104 if n <= 14 else 92 if n <= 20 else 82 if n <= 26 else 72


def word_time(words, hi, default):
    if not hi:
        return default
    key = re.sub(r"[^a-z0-9]", "", hi.lower())
    for w in words:
        k = re.sub(r"[^a-z0-9]", "", w["text"].lower())
        if k and (k.startswith(key[:5]) or key.startswith(k[:5]) and len(k) >= 3):
            return max(0.0, w["start"] - 0.05)
    return default


def headline_html(P, text, hi):
    out, key = [], re.sub(r"[^a-z0-9]", "", (hi or "").lower())
    hit = False
    for i, w in enumerate(text.split()):
        k = re.sub(r"[^a-z0-9]", "", w.lower())
        cls = f"{P}-w"
        if key and not hit and k.startswith(key[:5]):
            cls += f" {P}-hi"
            hit = True
        out.append(f'<span class="{cls}" id="{P}-w{i}">{html.escape(w)}</span>')
    return " ".join(out), hit


# ───────────────────────────── frame builder ─────────────────────────────
def cinema_html(spec, f, dur, words, fr_all, proj_dir):
    import layout_cinema as lc
    P = "f%02d" % f["n"]
    cue = word_time(words, f.get("hi"), min(1.0, dur * 0.35))
    steps = [x for x in fr_all if x["layout"] not in ("hook", "cta") and not (x["layout"] == "video" and x["idx"] == 0)]
    step_no = next((k + 1 for k, x in enumerate(steps) if x["n"] == f["n"]), 1)
    if f.get("anim"):  # animated world: camera continues from the previous scene's end
        import layout_anim as la
        prev = next((la.end_cam(x["anim"]) for x in fr_all if x["n"] == f["n"] - 1 and x.get("anim")), None)
        css, body, root_extra, js = la.frame(spec, f, dur, words, proj_dir, prev, step_no)
    else:
        css, body, root_extra, js = lc.frame(spec, f, dur, cue, proj_dir, len(steps), step_no)
    script = "\n      ".join(js)
    return f"""<template>
  <script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
  <style>{css}  </style>
  <div id="root" data-composition-id="{f['fid']}" data-start="0" data-duration="{dur}" data-width="{W}" data-height="{H}">
    <div id="{P}-bg" class="clip" data-start="0" data-duration="{round(dur + 0.5, 3)}" data-track-index="0"
         style="position:absolute;inset:0;background:#000"></div>
    {root_extra}
    <div id="{P}-stage">
      {body}
    </div>
  </div>
  <script>
    (function () {{
      window.__timelines = window.__timelines || {{}};
      const tl = gsap.timeline({{ paused: true }});
      {script}
      window.__timelines["{f['fid']}"] = tl;
    }})();
  </script>
</template>
"""


def is_anim(spec):
    return bool(spec.get("world"))


def fps_of(spec):
    """Animated worlds render at 60 fps (flat art judders at 30 on camera moves); everything else at 30."""
    return int(spec.get("fps") or (60 if is_anim(spec) else 30))


def is_cinema(spec):
    return spec.get("style", "cinema" if spec.get("genre") else "classic") == "cinema"


def frame_html(spec, f, dur, words, fr_all, proj_dir):
    if is_cinema(spec) and (f["layout"] in ("hook", "photo", "video", "cta", "anim") or f.get("anim")):
        return cinema_html(spec, f, dur, words, fr_all, proj_dir)
    P = "f%02d" % f["n"]
    th = theme(spec, f["n"])
    upper = "uppercase" if th["upper"] else "none"
    big = f["layout"] == "hook"
    fs = fit(f["text"], big)
    head, has_hi = headline_html(P, f["text"], f.get("hi"))
    cue = word_time(words, f.get("hi"), min(1.0, dur * 0.35))
    bg_dur = round(dur + 0.5, 3)
    grid_css = ("background-image: linear-gradient(rgba(20,20,20,0.07) 1px, transparent 1px),"
                "linear-gradient(90deg, rgba(20,20,20,0.07) 1px, transparent 1px); background-size: 90px 90px;") if th["grid"] else \
        f"background-image: radial-gradient({th['dots']} 2.2px, transparent 2.4px); background-size: 44px 44px; opacity: {th['dots_op']};"
    css = f"""
      #root {{ position: absolute; inset: 0; width: {W}px; height: {H}px; overflow: hidden;
              font-family: "{th['font']}", "Inter", sans-serif; color: {th['ink']}; }}
      #{P}-ground {{ position: absolute; inset: 0; background: {th['ground']}; }}
      #{P}-tex {{ position: absolute; inset: 0; {grid_css} }}
      .{P}-card {{ position: absolute; background: {th['card']}; border: {th['border']}; box-shadow: {th['shadow']}; }}
      .{P}-photo {{ position: absolute; background: {th['card']}; border: {th['border']}; box-shadow: {th['photo_shadow']};
                   padding: 16px; overflow: hidden; }}
      .{P}-photo .{P}-clip {{ position: relative; width: 100%; height: 100%; overflow: hidden; border: {th['border'].replace('4px', '3px')}; }}
      .{P}-photo img {{ display: block; width: 100%; height: 100%; object-fit: cover; }}
      .{P}-pill {{ position: absolute; display: inline-flex; align-items: center; padding: 12px 28px; border: {th['border'].replace('4px', '3px')};
                  border-radius: 9999px; box-shadow: 4px 4px 0 {th['ink'] if spec['theme'] != 'dark' else th['accent']};
                  background: {th['pill_bg']}; color: {th['pill_ink']}; font-family: "Inter", sans-serif; font-weight: 900;
                  font-size: 28px; letter-spacing: 0.1em; text-transform: uppercase; }}
      .{P}-head {{ font-weight: {th['weight']}; font-size: {fs}px; line-height: 1.04; letter-spacing: {th['track']};
                  text-transform: {upper}; }}
      .{P}-w {{ display: inline-block; }}
      .{P}-hi {{ padding: 0 10px; margin: 0 -4px; color: {th['ink']};
                background-image: linear-gradient({th['accent']}, {th['accent']}); background-repeat: no-repeat;
                background-position: 0 85%; background-size: 0% 80%; }}
      .{P}-badge {{ position: absolute; display: flex; align-items: center; justify-content: center; width: 120px; height: 120px;
                   border-radius: 50%; background: {th['accent']}; color: {th['mark_ink']}; border: {th['border'].replace('4px', '3px')};
                   box-shadow: 4px 4px 0 {th['ink'] if spec['theme'] != 'dark' else '#F5F5F7'}; font-family: "Inter", sans-serif;
                   font-weight: 900; font-size: 68px; }}
      .{P}-stamp {{ position: absolute; padding: 10px 26px; border: 4px solid #000; font-family: "Inter", sans-serif;
                   font-weight: 900; font-size: 56px; letter-spacing: 0.04em; box-shadow: 6px 6px 0 #000; }}
"""
    body, js = [], []
    hide = []
    L = f["layout"]

    def img_src(ref):
        return f"public/img/{ref}.png"

    vids = []
    bw = int(re.match(r"(\d+)px", th["border"]).group(1))

    def photo(id_, x, y, w, h, ref, rot):
        body.append(f'<div id="{P}-{id_}" class="{P}-photo" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;transform:rotate({rot}deg)">'
                    f'<div class="{P}-clip"><img id="{P}-{id_}-img" src="{img_src(ref)}" alt=""></div></div>')
        if id_ == "photo" and (proj_dir / "public" / "img" / f"{ref}.mp4").exists():
            o = bw + 16 + 3
            vids.append(f'<video id="{P}-vid" class="clip" muted playsinline data-start="0" data-duration="{dur}" data-track-index="2" '
                        f'src="public/img/{ref}.mp4" style="position:absolute;z-index:3;left:{x + o}px;top:{y + o}px;'
                        f'width:{w - 3}px;height:{h - 3}px;object-fit:cover;transform:rotate({rot}deg)"></video>')
            return True
        return False

    def tgt(id_):
        return f'["#{P}-{id_}", "#{P}-vid"]' if vids else f'"#{P}-{id_}"'

    def ken(id_, d):
        js.append(f'tl.fromTo("#{P}-{id_}-img", {{ scale: 1.0 }}, {{ scale: 1.07, duration: {d:.2f}, ease: "none" }}, 0);')

    hi_from = th["mark_ink"] if L == "cta" else th["ink"]

    def mark(t):
        if has_hi:
            js.append(f'tl.fromTo(".{P}-hi", {{ backgroundSize: "0% 80%", color: "{hi_from}" }}, {{ backgroundSize: "100% 80%", color: "{th["mark_ink"]}", duration: 0.35, ease: "power2.out" }}, {t:.2f});')
            js.append(f'tl.fromTo(".{P}-hi", {{ scale: 1 }}, {{ keyframes: [{{ scale: 1.08, duration: 0.12 }}, {{ scale: 1, duration: 0.18 }}] }}, {t:.2f});')

    def words_in(start, step=0.07):
        js.append(f'tl.fromTo("#{P}-headcard .{P}-w", {{ y: 40, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.3, ease: "power3.out", stagger: {step} }}, {start:.2f});')

    total_n = len([x for x in fr_all if x["layout"] not in ("hook", "cta")])
    broll = proj_dir / "public" / "img" / ("%02d.broll.mp4" % f["idx"])
    if L == "video" and not broll.exists():
        L = "hook" if f["idx"] == 0 else "photo"

    if L == "video":
        css += f"""
      #{P}-shade {{ position: absolute; inset: 0; z-index: 2;
                   background: linear-gradient(180deg, rgba(0,0,0,0.55) 0%, rgba(0,0,0,0) 32%, rgba(0,0,0,0) 62%, rgba(0,0,0,0.55) 100%); }}
      #{P}-stage {{ z-index: 3; }}
"""
        vids.append(f'<video id="{P}-bvid" class="clip" muted playsinline data-start="0" data-duration="{dur}" data-track-index="1" '
                    f'src="public/img/{"%02d" % f["idx"]}.broll.mp4" style="position:absolute;inset:0;width:{W}px;height:{H}px;'
                    f'object-fit:cover;z-index:1"></video><div id="{P}-shade"></div>')
        if f["idx"] == 0:
            body.append(f'<div id="{P}-kicker" class="{P}-pill" style="left:70px;top:110px;transform:rotate(-3deg)">{html.escape(spec["kicker"])}</div>')
        else:
            k = sum(1 for x in fr_all[:f["n"]] if x["layout"] not in ("hook", "cta"))
            body.append(f'<div id="{P}-kicker" class="{P}-pill" style="left:70px;top:105px;transform:rotate(-3deg)">{k} / {total_n}</div>')
        body.append(f'<div id="{P}-headcard" class="{P}-card" style="left:55px;right:55px;top:185px;min-height:230px;padding:34px 40px;'
                    f'display:flex;align-items:center;transform:rotate(-1deg)"><div class="{P}-head">{head}</div></div>')
        js.append(f'tl.fromTo("#{P}-bvid", {{ opacity: 0 }}, {{ opacity: 1, duration: 0.35, ease: "power2.out" }}, 0);')
        js.append(f'tl.fromTo("#{P}-kicker", {{ y: -50, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.3, ease: "power3.out" }}, 0.05);')
        js.append(f'tl.fromTo("#{P}-headcard", {{ y: -80, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.4, ease: "back.out(1.5)" }}, 0.1);')
        words_in(0.18)
        mark(max(cue, 0.55))
    elif L == "hook":
        body.append(f'<div id="{P}-kicker" class="{P}-pill" style="left:70px;top:110px;transform:rotate(-3deg)">{html.escape(spec["kicker"])}</div>')
        body.append(f'<div id="{P}-headcard" style="position:absolute;left:60px;right:60px;top:190px;height:380px;display:flex;align-items:center">'
                    f'<div class="{P}-head" style="width:100%">{head}</div></div>')
        photo("photo", 130, 610, 820, 820, "%02d" % f["idx"], -2.5)
        js.append(f'tl.fromTo("#{P}-kicker", {{ y: -50, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.3, ease: "power3.out" }}, 0);')
        words_in(0.05, 0.09)
        js.append(f'tl.fromTo({tgt("photo")}, {{ scale: 0.5, opacity: 0, rotation: -12 }}, {{ scale: 1, opacity: 1, rotation: -2.5, duration: 0.55, ease: "back.out(1.6)" }}, 0.25);')
        ken("photo", dur + 0.5)
        mark(max(cue, 0.6))
    elif L == "photo":
        k = sum(1 for x in fr_all[:f["n"]] if x["layout"] not in ("hook", "cta"))
        rot = 1.5 if f["n"] % 2 else -1.5
        body.append(f'<div id="{P}-step" class="{P}-pill" style="left:70px;top:105px;transform:rotate(-3deg)">{k} / {total_n}</div>')
        body.append(f'<div id="{P}-headcard" class="{P}-card" style="left:55px;right:55px;top:185px;min-height:250px;padding:34px 40px;'
                    f'display:flex;align-items:center;transform:rotate({-rot / 1.5:.1f}deg)"><div class="{P}-head">{head}</div></div>')
        photo("photo", 90, 540, 900, 900, "%02d" % f["idx"], rot)
        js.append(f'tl.fromTo({tgt("photo")}, {{ y: 160, opacity: 0, rotation: {rot * 3} }}, {{ y: 0, opacity: 1, rotation: {rot}, duration: 0.55, ease: "power3.out" }}, 0);')
        js.append(f'tl.fromTo("#{P}-step", {{ y: -50, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.3, ease: "power3.out" }}, 0.1);')
        js.append(f'tl.fromTo("#{P}-headcard", {{ y: -80, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.4, ease: "back.out(1.5)" }}, 0.12);')
        words_in(0.2)
        ken("photo", dur + 0.5)
        mark(max(cue, 0.55))
    elif L in ("trio", "countdown", "answer"):
        refs = f["trio"]
        labels = f.get("labels") or ["1", "2", "3"]
        body.append(f'<div id="{P}-headcard" class="{P}-card" style="left:55px;right:55px;top:110px;min-height:220px;padding:30px 40px;'
                    f'display:flex;align-items:center;transform:rotate(-1deg)"><div class="{P}-head">{head}</div></div>')
        pos = [(50, 410, -2), (560, 410, 2), (305, 930, -1)]
        for j, (ref, lab) in enumerate(zip(refs, labels)):
            r = ref if isinstance(ref, str) else "%02d" % ref
            x, y, rot = pos[j]
            photo(f"c{j}", x, y, 470, 470, r, rot)
            body.append(f'<div id="{P}-b{j}" class="{P}-badge" style="left:{x - 20}px;top:{y - 30}px">{html.escape(lab)}</div>')
        js.append(f'tl.fromTo("#{P}-headcard", {{ y: -80, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.4, ease: "back.out(1.5)" }}, 0);')
        words_in(0.08)
        for j, lab in enumerate(labels):
            t = 0.2 + 0.18 * j
            if L == "trio" and spec["slug"] != "real-or-ai":
                t = word_time(words, {"1": "one", "2": "two", "3": "three"}.get(lab, lab), t)
            js.append(f'tl.fromTo("#{P}-c{j}", {{ scale: 0.3, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.45, ease: "back.out(1.7)" }}, {min(t, 0.2 + 0.18 * j) if L != "trio" else t:.2f});')
            js.append(f'tl.fromTo("#{P}-b{j}", {{ scale: 0, rotation: -90 }}, {{ scale: 1, rotation: 0, duration: 0.35, ease: "back.out(2.5)" }}, {(t if L == "trio" else 0.2 + 0.18 * j) + 0.15:.2f});')
            ken(f"c{j}", dur + 0.5)
        mark(max(cue, 0.5))
        if L == "countdown":
            vo_end = max(w["end"] for w in words) if words else 1.5
            css += f"""
      .{P}-num {{ position: absolute; left: 0; right: 0; top: 560px; text-align: center; font-family: "Inter", sans-serif;
                 font-weight: 900; font-size: 560px; line-height: 1; color: {th['accent']}; z-index: 5;
                 -webkit-text-stroke: 10px #000; paint-order: stroke fill; text-shadow: 14px 14px 0 #000; }}
"""
            for k, num in enumerate([5, 4, 3, 2, 1]):
                t0 = vo_end + 0.15 + k
                if t0 >= dur:
                    break
                body.append(f'<div id="{P}-n{num}" class="{P}-num" data-layout-allow-overlap>{num}</div>')
                hide.append(f'gsap.set("#{P}-n{num}", {{ opacity: 0 }});')
                js.append(f'tl.fromTo("#{P}-n{num}", {{ opacity: 0, scale: 1.6 }}, {{ opacity: 1, scale: 1, duration: 0.18, ease: "power3.out" }}, {t0:.2f});')
                if num != 1 and t0 + 0.95 < dur:
                    js.append(f'tl.to("#{P}-n{num}", {{ opacity: 0, duration: 0.05 }}, {t0 + 0.95:.2f});')
        if L == "answer":
            ans = f["answer"]
            t = word_time(words, ans, 0.8)
            for j, lab in enumerate(labels):
                x, y, rot = pos[j]
                is_ai = lab == ans
                txt, bg = ("AI", th["accent"]) if is_ai else ("REAL", "#FFFFFF")
                body.append(f'<div id="{P}-s{j}" class="{P}-stamp" style="left:{x + 150}px;top:{y + 330}px;background:{bg};color:#000;'
                            f'transform:rotate(-8deg)">{txt}</div>')
                tj = t + (0 if is_ai else 0.35 + 0.15 * j)
                js.append(f'tl.fromTo("#{P}-s{j}", {{ scale: 2.5, opacity: 0, rotation: -25 }}, {{ scale: 1, opacity: 1, rotation: -8, duration: 0.28, ease: "back.out(2.2)" }}, {tj:.2f});')
                if is_ai:
                    js.append(f'tl.to("#{P}-c{j}", {{ scale: 1.08, duration: 0.3, ease: "power3.out" }}, {t:.2f});')
                else:
                    js.append(f'tl.to("#{P}-c{j}", {{ opacity: 0.55, duration: 0.3 }}, {tj:.2f});')
    elif L == "letter":
        letter = f["letter"]
        css += f"""
      #{P}-big {{ position: absolute; left: 50px; top: 70px; font-family: "Inter", sans-serif; font-weight: 900; font-size: 380px;
                 line-height: 1; color: {th['accent']}; -webkit-text-stroke: 8px {'#000' if spec['theme'] != 'dark' else '#F5F5F7'};
                 paint-order: stroke fill; }}
"""
        body.append(f'<div id="{P}-big">{letter}</div>')
        body.append(f'<div id="{P}-tag" class="{P}-pill" style="right:70px;top:250px;transform:rotate(3deg)">REAL OR AI?</div>')
        photo("photo", 90, 520, 900, 900, f["src"], 1.5 if letter != "B" else -1.5)
        js.append(f'tl.fromTo("#{P}-big", {{ scale: 2.2, opacity: 0 }}, {{ scale: 1, opacity: 1, duration: 0.35, ease: "power4.out" }}, 0);')
        js.append(f'tl.fromTo("#{P}-tag", {{ y: -40, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.3, ease: "power3.out" }}, 0.15);')
        js.append(f'tl.fromTo("#{P}-photo", {{ y: 160, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.5, ease: "power3.out" }}, 0.05);')
        ken("photo", dur + 0.5)
    elif L == "cta":
        photo("photo", 160, 140, 760, 760, "%02d" % f["img_from"], 2)
        body.append(f'<div id="{P}-headcard" class="{P}-card" style="left:55px;right:55px;top:990px;min-height:260px;padding:36px 44px;'
                    f'display:flex;align-items:center;background:{th["accent"]};transform:rotate(-2deg)">'
                    f'<div class="{P}-head" style="color:{th["mark_ink"]}">{head}</div></div>')
        body.append(f'<div id="{P}-follow" class="{P}-pill" style="right:70px;top:1330px;transform:rotate(-4deg);font-size:34px;padding:16px 34px">FOLLOW FOR MORE</div>')
        js.append(f'tl.fromTo("#{P}-photo", {{ scale: 0.5, opacity: 0, rotation: 14 }}, {{ scale: 1, opacity: 1, rotation: 2, duration: 0.5, ease: "back.out(1.7)" }}, 0);')
        js.append(f'tl.fromTo("#{P}-headcard", {{ y: 120, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.4, ease: "power3.out" }}, 0.1);')
        words_in(0.18, 0.08)
        vo_end = max(w["end"] for w in words) if words else dur - 0.8
        js.append(f'tl.fromTo("#{P}-follow", {{ scale: 0, opacity: 0, rotation: -30 }}, {{ scale: 1, opacity: 1, rotation: -4, duration: 0.35, ease: "back.out(2.4)" }}, {min(vo_end, dur - 0.5):.2f});')
        ken("photo", dur)
        css = css.replace(f".{P}-hi {{ padding: 0 10px;", f".{P}-hi {{ padding: 0 10px; color: {th['mark_ink']};")
    else:
        sys.exit(f"unknown layout {L}")

    inner = "\n      ".join(body)
    script = "\n      ".join(hide + js)
    return f"""<template>
  <script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
  <style>{css}  </style>
  <div id="root" data-composition-id="{f['fid']}" data-start="0" data-duration="{dur}" data-width="{W}" data-height="{H}">
    <div id="{P}-bg" class="clip" data-start="0" data-duration="{bg_dur}" data-track-index="0" style="position:absolute;inset:0">
      <div id="{P}-ground"></div>
      <div id="{P}-tex"></div>
    </div>
    <div id="{P}-stage" style="position:absolute;inset:0">
      {inner}
    </div>
    {"".join(vids)}
  </div>
  <script>
    (function () {{
      window.__timelines = window.__timelines || {{}};
      const tl = gsap.timeline({{ paused: true }});
      {script}
      window.__timelines["{f['fid']}"] = tl;
    }})();
  </script>
</template>
"""


def localize_gsap(proj):
    """Serve GSAP from the project instead of the jsdelivr CDN, so a network blip can't break a render."""
    local = ROOT / "node_modules" / "gsap" / "dist" / "gsap.min.js"
    if not local.exists():
        return
    (proj / "vendor").mkdir(exist_ok=True)
    shutil.copy(local, proj / "vendor" / "gsap.min.js")
    cdn = re.compile(r"https://cdn\.jsdelivr\.net/npm/gsap@[\d.]+/dist/gsap\.min\.js")
    for f in [*proj.glob("*.html"), *proj.glob("compositions/**/*.html"), *proj.glob(".hyperframes/*.html")]:
        s = f.read_text()
        if cdn.search(s):
            f.write_text(cdn.sub("/vendor/gsap.min.js", s))


def _duration(clip, proj):
    """Clip length in seconds; 0 for an unreadable/partial file so the scene falls back to its still."""
    try:
        return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(clip)], proj, check=False).stdout.strip())
    except Exception:
        print(f"warning: skipping unreadable clip {clip.name}")
        return 0.0


def build(spec, proj):
    fr = frames_of(spec)
    gen = ROOT / "assets" / "gen" / spec["slug"]
    pub = proj / "public" / "img"
    pub.mkdir(parents=True, exist_ok=True)
    for old in pub.glob("*.mp4"):  # rebuilt below from assets/gen — never reuse footage the factory has since dropped
        old.unlink()
    for p in [*gen.glob("*.png"), *gen.glob("*.jpg"), *gen.glob("world.json"), *gen.glob("*.labels.json")]:
        shutil.copy(p, pub / p.name)
    from layout_cinema import BRAND
    mark = ROOT / BRAND.get("mark", "assets/brand/mark.png")
    if mark.exists():
        shutil.copy(mark, pub / "brand-mark.png")
    meta = json.loads((proj / "audio_meta.json").read_text())
    sbtxt0 = (proj / "STORYBOARD.md").read_text()
    durs0 = {int(m.group(1)): float(m.group(2)) for m in
             re.finditer(r"^## Frame (\d+) — .*?^- duration: ([\d.]+)s", sbtxt0, re.M | re.S)}
    for clip in sorted(gen.glob("[0-9][0-9].clip.mp4")):
        idx = int(clip.name[:2])
        target = durs0.get(idx + 1, 3.0) + 0.6
        src_d = _duration(clip, proj)
        if src_d <= 0:
            continue
        f = max(1.0, target / src_d)
        vf = (f"setpts={f:.4f}*PTS,fps=30,scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,format=yuv420p"
              if is_cinema(spec) else f"setpts={f:.4f}*PTS,fps=30,scale=900:900:flags=lanczos,format=yuv420p")
        run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-an", "-vf", vf,
             "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-movflags", "+faststart",
             str(pub / f"{clip.name[:2]}.mp4")], proj)
    for clip in sorted(gen.glob("[0-9][0-9].broll.mp4")):
        idx = int(clip.name[:2])
        target = durs0.get(idx + 1, 3.0) + 0.6
        src_d = _duration(clip, proj)
        if src_d <= 0:
            continue
        f = max(1.0, target / src_d)
        run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-an", "-t", f"{target:.2f}", "-vf",
             f"setpts={f:.4f}*PTS,fps={fps_of(spec)},scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,format=yuv420p",
             "-c:v", "libx264", "-crf", "19", "-preset", "veryfast", "-movflags", "+faststart",
             str(pub / f"{clip.name[:2]}.broll.mp4")], proj)
    for amb in pub.glob("[0-9][0-9].amb.wav"):
        amb.unlink()
    for amb in gen.glob("[0-9][0-9].amb.wav"):  # an AI clip's own ambience, only while that clip is still used
        if any((gen / f"{amb.name[:2]}.{k}.mp4").exists() for k in ("clip", "broll")):
            shutil.copy(amb, pub / amb.name)
    words = {v["frame"]: v["words"] for v in meta["voices"]}
    sbtxt = (proj / "STORYBOARD.md").read_text()
    durs = {int(m.group(1)): float(m.group(2)) for m in
            re.finditer(r"^## Frame (\d+) — .*?^- duration: ([\d.]+)s", sbtxt, re.M | re.S)}
    out = proj / "compositions" / "frames"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    if is_anim(spec):
        import layout_anim as la
        la.SFX_EVENTS.clear()
    for f in fr:
        (out / f"{f['fid']}.html").write_text(frame_html(spec, f, durs[f["n"]], words.get(f["n"], []), fr, proj))
    ev = proj / "sfx_events.json"
    ev.unlink(missing_ok=True)
    if is_anim(spec):
        ev.write_text(json.dumps(la.SFX_EVENTS, indent=0))
    if is_cinema(spec):
        import layout_cinema as lc
        (proj / ".hyperframes").mkdir(exist_ok=True)
        (proj / ".hyperframes" / "caption-skin.html").write_text(lc.caption_skin(spec.get("accent"), [f["n"] for f in fr if lc.owns_screen(f) and f["layout"] in ("hook", "photo", "video") and (pub / ("%02d.broll.mp4" % f["idx"])).exists()]))
    run(["node", str(FE / "captions.mjs"), "build", "--storyboard", "./STORYBOARD.md", "--audio-meta", "./audio_meta.json",
         "--hyperframes", ".", "--out", "./caption_groups.json"], proj)
    run(["node", str(FE / "assemble-index.mjs"), "--storyboard", "./STORYBOARD.md", "--hyperframes", "."], proj)
    run(["node", str(FE / "transitions.mjs"), "inject", "--storyboard", "./STORYBOARD.md", "--hyperframes", "."], proj)
    run(["node", str(FE / "transitions.mjs"), "verify", "--storyboard", "./STORYBOARD.md", "--index", "./index.html"], proj)
    idx = proj / "index.html"
    s = idx.read_text()
    if 'data-track-kind="captions"' not in s:
        s = s.replace('id="el-captions"', 'id="el-captions"\n        data-track-kind="captions"', 1)
        idx.write_text(s)
    localize_gsap(proj)
    missing = [f for f in fr for ref in _refs(f) if not any((pub / f"{ref}.{x}").exists() for x in ("png", "jpg"))]
    print(f"✓ build {spec['slug']}: {len(fr)} frames" + (f" — WAITING on {len(missing)} image(s)" if missing else " — all images present"))


def _refs(f):
    L = f["layout"]
    if f.get("anim"):
        return ["world"] + [f"prop-{p}" for p in f["anim"].get("props", {})]
    if L in ("hook", "photo", "video"):
        return ["%02d" % f["idx"]]
    if L == "cta":
        return ["%02d" % f["img_from"]]
    if L == "letter":
        return [f["src"]]
    return [r if isinstance(r, str) else "%02d" % r for r in f["trio"]]


SFX = ROOT / "assets" / "sfx"


def cut_times(proj):
    """Start time of every scene (top-level frame compositions in index.html)."""
    s = (proj / "index.html").read_text()
    ts = []
    for m in re.finditer(r'<div[^>]*data-composition-src="compositions/frames/[^"]+"[^>]*>', s):
        st = re.search(r'data-start="([\d.]+)"', m.group(0))
        if st:
            ts.append(float(st.group(1)))
    return sorted(set(ts))


def master(proj, src, dst, sfx=True, fps=30):
    """Final master for Instagram: SFX (riser on the hook, a varied whoosh on every cut, a bass hit on the payoff
    scene, a ping on the CTA card; animated reels add the layout's per-action sounds from sfx_events.json and skip
    the generic cut whoosh where a scene brings its own) + high-bitrate H.264 / 48 kHz AAC."""
    inputs, filt, labels = ["-i", str(src)], [], ["[0:a]"]
    if sfx and SFX.exists():
        cues = [("riser.wav", 0.0, 0.22)]
        # (file, seconds from file start to its peak) so each whoosh crests on the cut
        whooshes = [("whoosh1.wav", 0.12), ("whoosh2.wav", 0.12), ("whoosh3.wav", 0.12),
                    ("whoosh4.wav", 0.12), ("whoosh5.wav", 0.8)]
        whooshes = [w for w in whooshes if (SFX / w[0]).exists()]
        starts = cut_times(proj)
        cuts = starts[1:]
        evp = proj / "sfx_events.json"
        events = json.loads(evp.read_text()) if evp.exists() else {}
        own = {int(n) for n, evs in events.items() if any(e[1] == "whoosh" and e[0] < 0.5 for e in evs)}
        first = sum(map(ord, proj.name)) % len(whooshes)
        for k, t in enumerate(cuts):
            if k + 2 in own:
                continue
            name, lead = whooshes[(first + k) % len(whooshes)]
            cues.append((name, max(0.0, t - lead), 0.29))
        for n, evs in events.items():
            if int(n) - 1 < len(starts):
                for t, name, vol in evs:
                    if (SFX / "act" / f"{name}.wav").exists():
                        cues.append((f"act/{name}.wav", starts[int(n) - 1] + t, vol))
        # last cut is the CTA card; the one before it is the story's payoff line
        if len(cuts) >= 3 and (SFX / "impact1.wav").exists():
            cues.append(("impact1.wav", cuts[-2], 0.27))
        if cuts and (SFX / "ping.wav").exists():
            cues.append(("ping.wav", cuts[-1] + 0.25, 0.15))
        for amb in sorted((proj / "public" / "img").glob("[0-9][0-9].amb.wav")):
            i = int(amb.name[:2])
            if i < len(starts):
                cues.append((str(amb.resolve()), starts[i], 0.6))
        for n, (name, t, vol) in enumerate(cues, 1):
            inputs += ["-i", str(SFX / name)]
            filt.append(f"[{n}:a]volume={vol},adelay={int(t * 1000)}|{int(t * 1000)}[s{n}]")
            labels.append(f"[s{n}]")
        filt.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:dropout_transition=0:normalize=0[mix]")
    else:
        filt.append("[0:a]anull[mix]")
    # two-pass loudness normalisation to Instagram's playback level (-14 LUFS, true peak ≤ -1.5 dBTP)
    target = "I=-14:TP=-1.5:LRA=11"
    meas = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", *inputs, "-filter_complex",
                           ";".join(filt) + f";[mix]loudnorm={target}:print_format=json[m]", "-map", "[m]", "-f", "null", "-"],
                          cwd=proj, env=ENV, capture_output=True, text=True).stderr
    j = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", meas)
    if j:
        m = json.loads(j.group(0))
        norm = (f"loudnorm={target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
                f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    else:
        norm = f"loudnorm={target}"
    filt.append(f"[mix]{norm},aresample=48000[aout]")
    run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(filt), "-map", "0:v", "-map", "[aout]",
         "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-maxrate", "12M", "-bufsize", "24M", "-pix_fmt", "yuv420p",
         "-r", str(fps), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(dst)], proj)


def clean_cover(proj, cover, at=0.9):
    """Cover still without the karaoke captions or handle line (headline + picture only). False → caller falls back."""
    idx = proj / "index.html"
    orig = idx.read_text()
    snap = (proj / "snapshots" / "cover").resolve()
    try:
        idx.write_text(orig.replace("</head>", '<style>#el-captions,[id$="-handle"]{display:none!important}</style></head>', 1))
        r = run([plat.NPX, "hyperframes", "snapshot", ".", "--at", str(at), "--no-end", "-o", str(snap)], proj, check=False)
        png = next(snap.glob("frame-*.png"), None)
        if r.returncode != 0 or not png:
            return False
        r = run(["ffmpeg", "-v", "error", "-y", "-i", str(png), "-frames:v", "1", "-q:v", "2", str(cover)], proj, check=False)
        return r.returncode == 0 and cover.exists()
    finally:
        idx.write_text(orig)
        shutil.rmtree(snap, ignore_errors=True)


def sources_line(spec):
    """'📚 Sources: NASA · 2023 | Smithsonian' for the bottom of the post caption — the scenes' cite tags, else the
    source sites' domains. Cite tags with their own cite_tag (e.g. REAL LIFE) are labels, not sources."""
    seen, out = set(), []
    for s in spec.get("scenes", []):
        c = (s.get("cite") or "").strip()
        if c and not s.get("cite_tag") and c.lower() not in seen:
            seen.add(c.lower()); out.append(c)
    if not out:
        for u in spec.get("sources", []):
            d = re.sub(r"^www\.", "", (re.match(r"https?://([^/]+)", str(u)) or [None, ""])[1])
            if d and d not in seen:
                seen.add(d); out.append(d)
    return ("📚 Sources: " + " | ".join(out[:5])) if out else ""


def render(spec, proj):
    r = run([plat.NPX, "hyperframes", "check"], proj, check=False)
    errs = [l for l in r.stdout.splitlines() if "✗" in l]
    if r.returncode != 0:
        print("\n".join(errs[:20]))
        sys.exit(f"✗ check failed for {spec['slug']}")
    run([plat.NPX, "hyperframes", "render", "--skill=faceless-explainer", "--quality", "high", "--fps", str(fps_of(spec)),
         "--output", "renders/video.mp4", "--quiet"], proj)
    dst = ROOT / "output" / f"{spec['slug']}.mp4"
    master(proj, proj / "renders" / "video.mp4", dst, sfx=is_cinema(spec), fps=fps_of(spec))
    cover = dst.with_suffix(".cover.jpg")
    if not (is_cinema(spec) and clean_cover(proj, cover)):
        run(["ffmpeg", "-v", "error", "-y", "-ss", "0.9", "-i", str(dst), "-frames:v", "1", "-q:v", "2", str(cover)], proj)
    from layout_cinema import BRAND
    badge = ROOT / BRAND.get("badge", "assets/brand/badge.png")
    if is_cinema(spec) and badge.exists():
        # profile grid shows the centre 3:4 (y 240–1680) → keep the badge inside it, bottom-right
        run(["ffmpeg", "-v", "error", "-y", "-i", str(cover), "-i", str(badge), "-filter_complex",
             "[1]scale=230:230:flags=lanczos[b];[0][b]overlay=main_w-overlay_w-40:1425", "-frames:v", "1", "-q:v", "2",
             str(cover.with_suffix(".tmp.jpg"))], proj)
        cover.with_suffix(".tmp.jpg").replace(cover)
    d = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(dst)], proj).stdout.strip()
    if spec.get("caption") or spec.get("hashtags") or spec.get("sources"):
        cap = spec.get("caption", spec["title"]) + (f"\n{spec['share_line']}" if spec.get("share_line") else "")
        src_line = sources_line(spec)
        if src_line:
            cap += "\n\n" + src_line
        side = [cap, "", " ".join("#" + h.lstrip("#") for h in spec.get("hashtags", []))]
        beats = [s_["text"] for s_ in spec["scenes"][1:] if s_.get("text") and s_["text"].lower() != spec["title"].lower()]
        alt = spec.get("alt_text") or (f"Short fact video: {spec['title'].rstrip('?.!')}. Scenes show: "
                                       + ", ".join(beats)[:220].lower() + ".")
        side += ["", "Alt text:", alt]
        if spec.get("sources"):
            side += ["", "Sources:"] + [f"- {u}" for u in spec["sources"]]
        if spec.get("pinned_comment"):
            side += ["", "📌 Pin this comment after posting:", spec["pinned_comment"]]
        side += ["", "Posting: upload the .cover.jpg as the cover · use Trial Reel if available · 1–2 posts/day at a consistent time"]
        if spec.get("image_credits"):
            side += ["", "Image credits:"] + [f"- {c}" for c in spec["image_credits"]]
        dst.with_suffix(".txt").write_text("\n".join(side).strip() + "\n")
    print(f"✓ render {spec['slug']}: {dst} ({float(d):.1f}s)")


if __name__ == "__main__":
    cmd, sp = sys.argv[1], sys.argv[2]
    spec, proj = load(sp)
    {"prep": prep, "build": build, "render": render}[cmd](spec, proj)
