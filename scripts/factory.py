"""Content factory — queue, worker and controls.

  .venv/bin/python scripts/factory.py status [--json]   # what's running, queue depth, recent output
  .venv/bin/python scripts/factory.py stop             # pause everything (current heavy step is killed + requeued)
  .venv/bin/python scripts/factory.py resume           # unpause and start the worker if needed
  .venv/bin/python scripts/factory.py doctor           # what this computer can do (tier, models, tools)
  .venv/bin/python scripts/factory.py brand ["Name" "@handle" [#RRGGBB] ["SERIES TAG"]]   # show / set YOUR page's brand
  .venv/bin/python scripts/factory.py requa SLUG…      # re-run the final QA on delivered reels (clears false alerts)
  .venv/bin/python scripts/factory.py profile [lite|standard|max]   # show / set the hardware tier
  (Windows: .venv\\Scripts\\python.exe instead of .venv/bin/python)
  .venv/bin/python scripts/factory.py validate FILE    # check a brain-written spec; good → queue/proposed, bad → queue/rejected
  .venv/bin/python scripts/factory.py chatgpt-prompt [N]   # prompt to paste into ChatGPT for N ideas (no Copilot needed)
  .venv/bin/python scripts/factory.py import FILE      # add ChatGPT's answer (FILE or - for stdin) → ideas awaiting approval
  .venv/bin/python scripts/factory.py proposals        # ideas waiting for your approval (full details: show SLUG)
  .venv/bin/python scripts/factory.py show SLUG        # one idea, every detail
  .venv/bin/python scripts/factory.py approve SLUG… | all      # approved ideas go to production (queue/ready)
  .venv/bin/python scripts/factory.py decline SLUG "reason"    # never made; reason teaches the brain
  .venv/bin/python scripts/factory.py revise SLUG "what to change"   # brain rewrites it on its next run
  .venv/bin/python scripts/factory.py feedback [N]     # your recent decisions (the brain learns from these)
  .venv/bin/python scripts/factory.py review           # videos waiting for image review
  .venv/bin/python scripts/factory.py images-ok SLUG   # approve all of a video's images (rest is easier on the dashboard)
  .venv/bin/python scripts/factory.py cancel SLUG "why"   # drop an approved video
  .venv/bin/python scripts/factory.py dashboard        # start the approval dashboard (http://127.0.0.1:8765)
  .venv/bin/python scripts/factory.py next-genres N    # least-recently-used genres (for the brain agent)
  .venv/bin/python scripts/factory.py history [N]      # recent topics (for de-duplication)
  .venv/bin/python scripts/factory.py music            # available CC0 music beds
  .venv/bin/python scripts/factory.py worker           # the production loop (started by `resume`)

Lifecycle: inbox → (validator) → proposed → (YOU approve idea) → ready → [voice + images] → review
          → (YOU approve every scene image: AI, free stock, or regenerate) → finishing → [clips, render] → done
                       ↘ rejected (fix + resubmit)   ↘ declined / revise (brain rewrites)
State (factory/state/): PAUSED, worker.pid, dashboard.pid, history.jsonl, feedback.jsonl, events.log.
Heavy work runs strictly one-at-a-time (FLUX, LTX, render) so a 16 GB Mac stays alive; light work
(voiceover for the next video) runs alongside it.
"""
import hashlib, io, json, os, re, signal, shutil, subprocess, sys, time, datetime, pathlib, threading, urllib.parse
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import engines, plat  # noqa: E402  which AI models this computer runs (tier) + OS helpers (macOS / Windows / Linux)

ROOT = pathlib.Path(__file__).resolve().parent.parent
F = ROOT / "factory"
Q = F / "queue"
ST = F / "state"
for d in ["inbox", "proposed", "revise", "declined", "ready", "producing", "review", "finishing", "jobs", "failed", "rejected", "done"]:
    (Q / d).mkdir(parents=True, exist_ok=True)
ST.mkdir(parents=True, exist_ok=True)
PAUSED = ST / "PAUSED"
PIDF = ST / "worker.pid"
HIST = ST / "history.jsonl"
LOG = ST / "events.log"
FEEDBACK = ST / "feedback.jsonl"
DASH_PIDF = ST / "dashboard.pid"
DASH_PORT = 8765
FORMATS = {"explainer", "myth-vs-fact", "x-explained-with-y", "quiz", "ranking", "story", "listicle", "comparison"}
MAX_PENDING = 6
OUT = ROOT / "output" / "factory"
MUSIC = ROOT / "assets" / "music" / "norm"
LTX = engines.MLX_LTX  # MLX paths (Apple Silicon engine); other engines: see engines.py
LTX_MODEL = engines.MLX_LTX_MODEL
MFLUX_BIN = engines.MLX_MFLUX / "bin"
# Image models, picked by the Oct-2026 bake-off on our own scene prompts (bakeoff/): Z-Image Turbo is the most
# photographic and follows prompts best; Klein 4B is ~4x faster and gives a genuinely different second take.
# (FLUX.1 schnell lost: fake signatures in corners, glossy AI look, ~160 s/image, peaked at 16 GB.)
# Which of them run (and on which engine — MLX on Apple Silicon, stable-diffusion.cpp elsewhere) is set by the
# computer's tier: engines.image_models() / `factory.py profile`.
GENRES = json.loads((F / "brain" / "genres.json").read_text()) if (F / "brain" / "genres.json").exists() else []
THEMES = {"pastel", "editorial", "warm", "dark"}
VOICES = {"af_heart", "af_nova", "af_sky", "am_adam", "am_michael", "bf_emma", "bf_isabella", "bm_george"}
LAYOUTS = {None, "hook", "photo", "video", "trio", "countdown", "answer", "letter"}
current = {"proc": None}
PY = str(plat.venv_python(ROOT / ".venv")) if plat.venv_python(ROOT / ".venv").exists() else sys.executable


def log(msg):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    with LOG.open("a") as fh:
        fh.write(line + "\n")


# ─────────── live progress (read by the dashboard) ───────────
# factory/state/progress.json  {slug: {phase, step, total, detail, started, phase_started, updated}}
# factory/state/phase_times.json  rolling average seconds per phase → ETA in the UI
PROG = ST / "progress.json"
PHASE_TIMES = ST / "phase_times.json"
PHASES = ["scout", "images", "review", "video", "clips", "build", "render"]
_plock = threading.Lock()


def _read_json(p, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def _write_json(p, d):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1))
    tmp.replace(p)


def progress(slug, phase=None, step=None, total=None, detail=None):
    """Record what a job is doing now. Only the given fields change; a new phase closes the previous one's timer."""
    now = time.time()
    with _plock:
        d = _read_json(PROG, {})
        p = d.setdefault(slug, {"started": now})
        if phase and phase != p.get("phase"):
            _close_phase(p, now)
            p.update(phase=phase, phase_started=now, step=0, total=0, detail="")
        if step is not None:
            p["step"] = step
        if total is not None:
            p["total"] = total
        if detail is not None:
            p["detail"] = str(detail)[:160]
        p["updated"] = now
        _write_json(PROG, d)


def note(slug, detail):
    progress(slug, detail=detail)


def _close_phase(p, now):
    ph, t0 = p.get("phase"), p.get("phase_started")
    if ph and t0:
        p.setdefault("durations", {})[ph] = round(p.get("durations", {}).get(ph, 0) + now - t0, 1)
    if not ph or not t0 or ph == "review" or now - t0 < 2:
        return
    avg = _read_json(PHASE_TIMES, {})
    old = avg.get(ph)
    avg[ph] = round(now - t0 if old is None else 0.7 * old + 0.3 * (now - t0), 1)
    _write_json(PHASE_TIMES, avg)


def progress_done(slug, outcome=None, **extra):
    """Close a job's live progress; with an outcome, append a run report to runs.jsonl (monitoring)."""
    now = time.time()
    with _plock:
        d = _read_json(PROG, {})
        p = d.pop(slug, None)
        if p:
            _close_phase(p, now)
            _write_json(PROG, d)
    if outcome:
        rep = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "slug": slug, "outcome": outcome,
               "minutes": round((now - p["started"]) / 60, 1) if p and p.get("started") else None,
               "phase_seconds": (p or {}).get("durations", {})}
        try:
            rep.update(visual_report(slug))
        except Exception as e:
            rep["report_error"] = str(e)[:200]
        rep.update(extra)
        with RUNS.open("a") as fh:
            fh.write(json.dumps(rep, ensure_ascii=False) + "\n")


RUNS = ST / "runs.jsonl"
ERRLOG = ST / "errors.log"


def log_error(where, exc=None):
    """Full traceback to errors.log (events.log keeps the one-line summary)."""
    import traceback
    with ERRLOG.open("a") as fh:
        fh.write(f"\n===== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} {where}\n")
        fh.write("".join(traceback.format_exception(exc)) if exc else traceback.format_exc())


def visual_report(slug):
    """Where each scene's visual came from + Art Director scores (for runs.jsonl and the quality gate)."""
    ch = choices(slug)
    scenes, providers = [], {}
    for key, c in sorted(ch.items()):
        i = int(key)
        lst = {x["id"]: x for x in cands(slug, i)}
        pick = lst.get(c.get("chosen")) or {}
        prov = pick.get("provider") or ("ai" if pick.get("kind") == "ai" else "?")
        providers[prov.split("/")[0]] = providers.get(prov.split("/")[0], 0) + 1
        g = gen_dir(slug)
        moving = (g / f"{key}.broll.mp4").exists() or (g / f"{key}.clip.mp4").exists()
        scenes.append({"i": i, "pick": c.get("chosen"), "kind": pick.get("kind"), "provider": prov,
                       "score": c.get("score"), "video": c.get("video"), "moving": moving,
                       "judge_errors": sum(x.get("judge_errors", 0) for x in lst.values())})
    sc = [x["score"] for x in scenes if x["score"] is not None]
    return {"scenes": len(scenes), "real": sum(1 for x in scenes if x["kind"] == "stock"),
            "ai": sum(1 for x in scenes if x["kind"] == "ai"), "moving": sum(1 for x in scenes if x["moving"]),
            "avg_score": round(sum(sc) / len(sc), 1) if sc else None, "min_score": min(sc) if sc else None,
            "providers": providers, "judge_errors": sum(x["judge_errors"] for x in scenes), "per_scene": scenes}


def _alive(pidfile, needle):
    """pid from the file if that process is alive AND is really ours (after a reboot the old pid can belong to an
    unrelated process, which used to make the factory think its worker was still running)."""
    try:
        pid = int(pidfile.read_text())
        return pid if needle in plat.pid_cmdline(pid) else None
    except Exception:
        return None


def worker_pid():
    return _alive(PIDF, "factory.py")


def history():
    if not HIST.exists():
        return []
    return [json.loads(l) for l in HIST.read_text().splitlines() if l.strip()]


# ─────────────────────────── spec validation ───────────────────────────
def words(s):
    return len(re.findall(r"[A-Za-z0-9']+", s))


def validate_spec(spec):
    errs = []
    need = ["slug", "title", "genre", "format", "pitch", "theme", "accent", "voice", "speed", "kicker", "music_file", "scenes",
            "sources", "caption", "hashtags"]
    for k in need:
        if k not in spec:
            errs.append(f"missing field: {k}")
    if errs:
        return errs
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", spec["slug"]):
        errs.append("slug must be kebab-case")
    if spec["format"] not in FORMATS:
        errs.append(f"format must be one of {sorted(FORMATS)}")
    if not (10 <= words(spec["pitch"]) <= 70):
        errs.append("pitch must be 10–70 words: why this will make people stop scrolling, who it's for")
    if spec["theme"] not in THEMES:
        errs.append(f"theme must be one of {sorted(THEMES)}")
    if not re.fullmatch(r"#[0-9A-Fa-f]{6}", spec["accent"]):
        errs.append("accent must be #RRGGBB")
    if spec["voice"] not in VOICES:
        errs.append(f"voice must be one of {sorted(VOICES)}")
    if not (0.85 <= float(spec["speed"]) <= 1.1):
        errs.append("speed must be 0.85–1.1")
    if not (MUSIC / f"{spec['music_file']}.mp3").exists():
        errs.append(f"music_file not found; choose from: {', '.join(p.stem for p in MUSIC.glob('*.mp3'))}")
    gl = genres()
    if gl and spec["genre"] not in [g["id"] for g in gl]:
        errs.append("genre must be an id from factory/brain/genres.json")
    elif any(g["id"] == spec["genre"] and g.get("enabled") is False for g in gl):
        errs.append(f"genre {spec['genre']} is switched OFF by the owner — pick an enabled genre (factory.py next-genres)")
    if len(spec["sources"]) < 2 or not all(str(u).startswith("http") for u in spec["sources"]):
        errs.append("need ≥2 source URLs (http…) backing the facts")
    sc = spec["scenes"]
    anim = bool(spec.get("world"))
    if anim:
        import anim_templates
        errs += anim_templates.check(spec)
    if not (6 <= len(sc) <= 10):
        errs.append("need 6–10 scenes (a new visual every 2–4 s)")
    total = 0
    clips = 0
    for i, s in enumerate(sc):
        lay = s.get("layout")
        if anim:
            lay = "anim"
            for k in ("img", "motion", "broll", "stock", "layout"):
                if s.get(k):
                    errs.append(f"scene {i}: animated reels draw everything from world.props — drop '{k}'")
            r = s.get("real")
            if r is not None and not (isinstance(r, dict) and 5 <= words(str(r.get("img", ""))) <= 40
                                      and 3 <= words(str(r.get("to", ""))) <= 30):
                errs.append(f"scene {i}: real needs {{'img': photoreal before-shot (5–40 words), 'to': the same shot "
                            "after the change (3–30 words), optional 'motion', 'label'}")
        elif lay not in LAYOUTS:
            errs.append(f"scene {i}: unknown layout {lay}")
        if words(s.get("text", "")) > 6 or not s.get("text"):
            errs.append(f"scene {i}: on-screen text must be 1–6 words")
        v = words(s.get("vo", ""))
        total += v
        if not (3 <= v <= 18):
            errs.append(f"scene {i}: voiceover must be 3–18 words (got {v}) — split long lines into two scenes")
        if lay in (None, "hook", "photo", "video") and not s.get("img"):
            errs.append(f"scene {i}: needs an img prompt")
        if s.get("visual") not in (None, "real", "concept"):
            errs.append(f"scene {i}: visual must be 'real' or 'concept'")
        if s.get("stock") is not None and not (1 <= words(str(s["stock"])) <= 8):
            errs.append(f"scene {i}: stock must be a 1–8 word photo search query")
        if s.get("img") and words(s["img"]) > 25:
            errs.append(f"scene {i}: img prompt has {words(s['img'])} words — keep it ≤ 25 (one subject, one action, one setting, style)")
        bad = [w for w in ("cutaway", "diagram", "infographic", "split image", "split-screen", "labeled", "labelled", "versus",
                           "side by side", "chart", "graph", "map of", "timeline") if s.get("img") and w in s["img"].lower()]
        if bad:
            errs.append(f"scene {i}: img prompt uses {bad} — FLUX can't draw diagrams/split layouts; show ONE concrete thing (use the scene's \"map\" / \"chart\" / \"scale\" field for those)")
        if s.get("img") and "no text" not in (s["img"] + " " + str(spec.get("art_style") or "")).lower():
            errs.append(f"scene {i}: img prompt must include 'no text'")
        if s.get("hi") and s["hi"].lower().strip("?.!,") not in s["text"].lower():
            errs.append(f"scene {i}: hi word must appear in text")
        pm = s.get("press_media")
        if pm is not None:
            import trends
            if anim:
                errs.append(f"scene {i}: press_media is for footage reels only")
            elif not isinstance(pm, list) or not 1 <= len(pm) <= 3 or not all(isinstance(u, str) and u.startswith("http") for u in pm):
                errs.append(f"scene {i}: press_media must be a list of 1–3 direct image/video URLs")
            else:
                for u in pm:
                    if not trends.press_ok(u):
                        errs.append(f"scene {i}: press_media {urllib.parse.urlparse(u).netloc} isn't an institution/press-release host "
                                    "(news outlets' photos aren't ours to reuse — use the original university/agency release; "
                                    "see scripts/trends.py PRESS_OK)")
        info = [k for k in INFO_KINDS if s.get(k)]
        if info and anim:
            errs.append(f"scene {i}: {info[0]} is for footage reels (animated reels draw their own world)")
        elif len(info) > 1:
            errs.append(f"scene {i}: one motion graphic per scene (got {info})")
        elif info:
            errs += [f"scene {i}: {e}" for e in check_info(info[0], s[info[0]])]
            if lay not in (None, "hook", "photo", "video"):
                errs.append(f"scene {i}: a {info[0]} scene needs layout hook/photo/video (it plays full-screen)")
        tr = s.get("transform")
        if tr is not None:
            if anim:
                errs.append(f"scene {i}: transform is for footage reels")
            elif not isinstance(tr, dict) or not isinstance(tr.get("to"), str) or not 4 <= words(tr["to"]) <= 30:
                errs.append(f"scene {i}: transform must be {{\"to\": \"<the SAME object in its after state, 4–30 words>\", "
                            "\"motion\": \"<how it changes>\"}")
            elif not s.get("img"):
                errs.append(f"scene {i}: transform needs an img (the BEFORE picture)")
        if s.get("state") is not None or s.get("hero_shot"):
            if anim or not spec.get("hero"):
                errs.append(f"scene {i}: state / hero_shot need a spec-level hero (footage reels only)")
            elif s.get("state") is not None and not (isinstance(s["state"], str) and 4 <= words(s["state"]) <= 40):
                errs.append(f"scene {i}: state must describe the hero's look in this scene, 4–40 words "
                            "(e.g. \"the kernel sliced in half showing the white starch and a drop of water inside\")")
            elif not s.get("img"):
                errs.append(f"scene {i}: hero scenes still need an img (the fallback picture)")
        lb = s.get("callouts")
        if lb is not None:
            if anim:
                errs.append(f"scene {i}: callouts are for footage reels")
            elif not isinstance(lb, list) or not 1 <= len(lb) <= 4 or not all(
                    isinstance(l, dict) and isinstance(l.get("text"), str) and 2 <= len(l["text"]) <= 26
                    and isinstance(l.get("at", ""), str) for l in lb):
                errs.append(f"scene {i}: callouts must be 1–4 of {{\"text\": \"<≤26 chars>\", \"at\": \"<the exact part to point at>\"}}")
            elif info or s.get("transform") or is_video_scene(s):
                errs.append(f"scene {i}: callouts need a still picture (not a map/chart/transform/video scene)")
        if s.get("robot") and (anim or not s.get("img")):
            errs.append(f"scene {i}: robot (cameo in a photo) needs a footage-reel scene with an img")
        if "cite" in s and not (isinstance(s["cite"], str) and 3 <= len(s["cite"]) <= 52):
            errs.append(f'scene {i}: cite must be a short source tag (3–52 chars), e.g. "NASA · 2023" or "Valmiki Ramayana · Sundara Kanda 1"')
        if s.get("robot") and spec.get("genre") == "mythology":
            errs.append(f"scene {i}: no robot cameos in mythology reels (respect — the deity is never staged next to a gag)")
        if s.get("motion"):
            clips += 1
            if not s.get("img"):
                errs.append(f"scene {i}: motion needs an img to animate")
    if spec.get("cta"):
        total += words(spec["cta"].get("vo", ""))
        if words(spec["cta"].get("text", "")) > 6:
            errs.append("cta text must be ≤6 words")
    hero = spec.get("hero")
    if hero is not None:
        if anim or not isinstance(hero, dict) or not isinstance(hero.get("img"), str) or not 8 <= words(hero["img"]) <= 70:
            errs.append("hero must be {\"subject\": \"<the one thing>\", \"img\": \"<studio shot prompt, 8–70 words, "
                        "dark seamless background, no text>\"} on a footage reel")
        elif sum(1 for s in spec["scenes"] if s.get("state") or s.get("hero_shot")) < 3:
            errs.append("a hero reel needs ≥3 scenes with state / hero_shot (otherwise drop hero)")
        elif sum(1 for s in spec["scenes"] if s.get("hero_shot")) > 1:
            errs.append("only one hero_shot scene (the others need a state — one picture per scene)")
    if spec.get("art_style") is not None and not (isinstance(spec["art_style"], str) and 3 <= words(spec["art_style"]) <= 20):
        errs.append("art_style must be a 3–20 word style phrase appended to every AI image prompt")
    if spec.get("art_rules") is not None and not (isinstance(spec["art_rules"], str) and 5 <= words(spec["art_rules"]) <= 60):
        errs.append("art_rules must be 5–60 words of depiction rules the Art Director enforces")
    if spec.get("genre") == "mythology" and not spec.get("art_rules"):
        errs.append("mythology reels need art_rules (the deity's iconography, so wrong-looking takes are rejected)")
    ac = spec.get("art_check")
    if ac is not None and not (isinstance(ac, dict) and isinstance(ac.get("when"), str) and isinstance(ac.get("ask"), str)
                               and isinstance(ac.get("options"), list) and len(ac["options"]) >= 2
                               and isinstance(ac.get("pass"), list) and ac["pass"] and set(ac["pass"]) <= set(ac["options"])):
        errs.append('art_check must be {"when": word in img, "ask": question, "options": [≥2 answers], "pass": [ok answers]}')
    say = spec.get("say")
    if say is not None and not (isinstance(say, dict) and all(isinstance(k, str) and isinstance(v, str) and k and v
                                                               for k, v in say.items())):
        errs.append('say must map script words to spoken respellings, e.g. {"Chiranjeevi": "Chirun-jeevee"}')
    if spec.get("music_lyrics") is not None and not (isinstance(spec["music_lyrics"], str)
                                                     and 10 <= len(spec["music_lyrics"]) <= 1200):
        errs.append("music_lyrics must be 10–1200 chars of public-domain verses ([verse]/[chorus] tags allowed)")
    if spec.get("music_lang") is not None and spec["music_lang"] not in ("hi", "sa", "en", "ta", "te", "bn", "mr"):
        errs.append("music_lang must be a language code like hi / en")
    if spec.get("genre") == "mythology":
        uncited = [i for i, s_ in enumerate(sc) if s_.get("vo", "").strip() and not s_.get("cite")]
        if len(uncited) > 1:
            errs.append(f"mythology: every claim scene needs a cite (scripture · book/chapter); missing on scenes {uncited}")
    if not (55 <= total <= 110):
        errs.append(f"total voiceover must be 55–110 words for a 25–40 s video (got {total})")
    vids = [i for i, s in enumerate(sc) if s.get("layout") == "video"]
    if not vids and not anim:
        errs.append('at least 1 scene must be a full-screen video scene: "layout": "video" + "broll" (stock footage search) and/or "motion"')
    if len(vids) > 3:
        errs.append("at most 3 scenes may force full-screen video (layout video); other real scenes still get stock footage via broll")
    for i in vids:
        if not sc[i].get("img"):
            errs.append(f"scene {i}: video scenes still need an img (fallback + source for the AI clip)")
    for i, s_ in enumerate(sc):
        if s_.get("broll") is not None and not (1 <= words(str(s_["broll"])) <= 6):
            errs.append(f"scene {i}: broll must be a 1–6 word stock-footage search")
    if clips > 4:
        errs.append("at most 4 scenes may have a motion clip (each takes ~2-3 min of the video model)")
    if not (3 <= len(spec["hashtags"]) <= 5):
        errs.append("3–5 hashtags (Instagram treats more as spam; they classify, not boost)")
    if len(spec.get("caption", "")) > 0 and len(spec["caption"].split("\n")[0]) > 160:
        errs.append("caption first line ≤ 160 chars — the hook must sit in the first ~55 characters")
    kw = spec.get("keywords") or []
    if not (isinstance(kw, list) and 3 <= len(kw) <= 6 and all(isinstance(k, str) and k.strip() for k in kw)):
        errs.append("keywords: 3–6 Instagram-search keywords (subject name first) are required")
    elif not any(k.lower().strip() in spec.get("caption", "").split("\n")[0].lower() for k in kw):
        errs.append("caption first line must contain at least one of the keywords verbatim (Instagram search indexes it)")
    sl = str(spec.get("share_line") or "")
    if not (3 <= words(sl) <= 14):
        errs.append('share_line (3–14 words) is required: a specific "send this to…" line for DM shares')
    seen = {h["slug"] for h in history()} | {p.stem for d in ["proposed", "declined", "ready", "producing", "review", "finishing", "done"]
                                              for p in (Q / d).glob("*.json")}
    if spec["slug"] in seen:
        errs.append("slug already used — pick a different topic/slug")
    fix_of = re.match(r"FIX of ([a-z0-9-]+)", spec["pitch"])
    for other in known_titles():
        if fix_of and other["slug"] == fix_of.group(1):
            continue  # a QA fix of an existing video is meant to share its topic
        if other["slug"] != spec["slug"] and too_similar(spec["title"], other["title"]):
            errs.append(f"topic too close to existing '{other['title']}' ({other['where']}) — pick a different topic")
            break
    return errs


STOP = set("""a an the and or of in on to for from by with without is are was were be do does did why how what when where who
which this that these those your you we our it its it's can could make makes made real really actually explained explain
fact facts truth secret secrets weird strange amazing things thing everyday world science nature history inside happens
happen before after animals animal people human humans body vs versus""".split())


def tokens(t):
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9']+", t.lower()) if len(w) >= 3 and w not in STOP}


def too_similar(a, b):
    import difflib
    ta, tb = tokens(a), tokens(b)
    if difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.72:
        return True
    if ta and tb and len(ta & tb) / len(ta | tb) >= 0.5:
        return True
    return any(len(w) >= 6 for w in ta & tb)


def known_titles():
    out = [dict(slug=h["slug"], title=h["title"], where="already made") for h in history()]
    for d, where in [("proposed", "awaiting approval"), ("ready", "approved"), ("producing", "in production"), ("review", "in image review"),
                     ("finishing", "in production"), ("declined", "you declined")]:
        for p in (Q / d).glob("*.json"):
            try:
                out.append(dict(slug=p.stem, title=json.loads(p.read_text())["title"], where=where))
            except Exception:
                pass
    return out


def validate_file(p):
    """Validate an inbox file and move it to proposed/ (→ (True, [])) or rejected/ (→ (False, errors))."""
    p = pathlib.Path(p)
    try:
        spec = json.loads(p.read_text())
    except Exception as e:
        return False, [f"not valid JSON: {e}"]
    try:
        errs = validate_spec(spec)
    except Exception as e:
        errs = [f"spec has a wrong value type ({type(e).__name__}: {e})"]
    if errs:
        dst = Q / "rejected" / p.name
        shutil.move(str(p), dst)
        (dst.with_suffix(".errors.txt")).write_text("\n".join(errs) + "\n")
        return False, errs
    shutil.move(str(p), Q / "proposed" / f"{spec['slug']}.json")
    for leftover in [Q / "revise" / f"{spec['slug']}.json", Q / "revise" / f"{spec['slug']}.note.txt",
                     Q / "rejected" / f"{spec['slug']}.json", Q / "rejected" / f"{spec['slug']}.errors.txt"]:
        leftover.unlink(missing_ok=True)
    log(f"💡 proposed {spec['slug']} [{spec['genre']}] — waiting for approval")
    return True, []


def cmd_validate(path):
    ok, errs = validate_file(path)
    if ok:
        print(f"✓ proposed {pathlib.Path(path).stem} (waiting for the user's approval)")
        return 0
    print("✗ rejected:\n- " + "\n- ".join(errs))
    return 1


# ─────────────────────────── approval ───────────────────────────
def feedback(slug, action, note=""):
    try:
        spec = json.loads(next(p for d in ["ready", "declined", "revise", "proposed"] for p in [Q / d / f"{slug}.json"] if p.exists()).read_text())
    except StopIteration:
        spec = {}
    with FEEDBACK.open("a") as fh:
        fh.write(json.dumps({"time": f"{datetime.datetime.now():%Y-%m-%d %H:%M}", "slug": slug, "action": action, "note": note,
                             "title": spec.get("title", ""), "genre": spec.get("genre", ""), "format": spec.get("format", "")}) + "\n")


def proposals():
    out = []
    for p in sorted((Q / "proposed").glob("*.json"), key=lambda p: p.stat().st_mtime):
        try:
            out.append(json.loads(p.read_text()))
        except Exception:
            pass
    return out


def approve(slugs):
    if slugs == ["all"]:
        slugs = [s["slug"] for s in proposals()]
    done = []
    for slug in slugs:
        src = Q / "proposed" / f"{slug}.json"
        if not src.exists():
            print(f"✗ {slug}: not awaiting approval")
            continue
        dst = Q / "ready" / src.name
        shutil.move(str(src), dst)
        os.utime(dst)  # production order = approval order
        feedback(slug, "approved")
        log(f"✅ approved {slug}")
        done.append(slug)
    return done


def decline(slug, reason=""):
    src = Q / "proposed" / f"{slug}.json"
    if not src.exists():
        return False
    shutil.move(str(src), Q / "declined" / src.name)
    (Q / "declined" / f"{slug}.reason.txt").write_text(reason + "\n")
    feedback(slug, "declined", reason)
    log(f"🚫 declined {slug}" + (f": {reason}" if reason else ""))
    return True


def request_revision(slug, note):
    src = Q / "proposed" / f"{slug}.json"
    if not src.exists() or not note.strip():
        return False
    shutil.move(str(src), Q / "revise" / src.name)
    (Q / "revise" / f"{slug}.note.txt").write_text(note.strip() + "\n")
    feedback(slug, "revise", note)
    log(f"✏️  revision requested for {slug}: {note[:120]}")
    return True


def est_seconds(spec):
    w = sum(words(s.get("vo", "")) for s in spec["scenes"]) + words((spec.get("cta") or {}).get("vo", ""))
    return round(w / 2.6 + 0.3 * (len(spec["scenes"]) + 1), 0)


def show(spec):
    print(f"\n━━ {spec['title']}  ({spec['slug']})")
    print(f"   genre {spec['genre']} · format {spec['format']} · ~{est_seconds(spec):.0f}s · voice {spec['voice']} · "
          f"theme {spec['theme']} {spec['accent']} · music {spec['music_file']}")
    print(f"   Pitch: {spec['pitch']}")
    for i, sc in enumerate(spec["scenes"]):
        print(f"   {i}. [{sc['text']}]  “{sc['vo']}”" + ("  🎬 motion" if sc.get("motion") else ""))
        if sc.get("img"):
            print(f"      img: {sc['img']}")
        if sc.get("motion"):
            print(f"      motion: {sc['motion']}")
    if spec.get("cta"):
        print(f"   CTA: [{spec['cta']['text']}]  “{spec['cta']['vo']}”")
    print(f"   Caption: {spec['caption']}  " + " ".join("#" + h.lstrip("#") for h in spec["hashtags"]))
    print("   Sources: " + "  ".join(spec["sources"]))


# ─────────────────────────── production ───────────────────────────
from heavylock import heavy_lock  # noqa: E402  one heavy GPU/RAM job at a time — shared with agents.py and bakeoff.py


def _caffeinate(pid):
    """No-sleep assertion for as long as `pid` lives (macOS caffeinate / Windows SetThreadExecutionState).
    Closing a MacBook lid still sleeps."""
    return plat.keep_awake(pid)


_awake = {"p": None}


def keep_awake(on):
    """Hold the no-sleep assertion while the factory has work queued; release it when paused or idle."""
    p = _awake["p"]
    if on and (p is None or p.poll() is not None):
        _awake["p"] = _caffeinate(os.getpid())
    elif not on and p is not None:
        if p.poll() is None:
            p.terminate()
        _awake["p"] = None


def run_heavy(cmd, cwd=ROOT, env=None, timeout=None, ignore_pause=False):
    """Run one heavy job; abort promptly if the factory gets paused (unless ignore_pause — manual one-off jobs)."""
    if PAUSED.exists() and not ignore_pause:
        raise InterruptedError
    with heavy_lock(pausable=not ignore_pause):
        return _run_heavy(cmd, cwd, env, timeout, ignore_pause)


def _run_heavy(cmd, cwd=ROOT, env=None, timeout=None, ignore_pause=False):
    try:
        import agents
        agents.unload()  # never share RAM between the vision model and FLUX / LTX / render
    except Exception:
        pass
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", **plat.detached())
    current["proc"] = p
    caff = _caffeinate(p.pid)
    # monotonic = mach_absolute_time on macOS, which stops while the Mac sleeps: timeouts count awake time only
    start, wall0 = time.monotonic(), time.time()
    out = []
    try:
        while True:
            try:
                o, _ = p.communicate(timeout=5)
                out.append(o or "")
                break
            except subprocess.TimeoutExpired:
                _beat()
                if PAUSED.exists() and not ignore_pause:
                    plat.kill_tree(p.pid)
                    p.wait()
                    raise InterruptedError
                if timeout and time.monotonic() - start > timeout:
                    plat.kill_tree(p.pid)
                    p.wait()
                    raise RuntimeError(f"timeout after {timeout}s: {' '.join(map(str, cmd[:3]))}")
    finally:
        current["proc"] = None
        if caff:
            caff.terminate()
        slept = (time.time() - wall0) - (time.monotonic() - start)
        if slept > 120:
            log(f"  💤 the Mac slept {slept / 60:.0f} min during {pathlib.Path(str(cmd[1] if len(cmd) > 1 else cmd[0])).name}"
                f" — the factory only works while the Mac is awake (lid open)")
    text = "".join(out)
    if p.returncode != 0:
        raise RuntimeError(f"{' '.join(map(str, cmd[:4]))} failed:\n{text[-1500:]}")
    return text


# ─────────── scene images: candidates (AI + free stock) → user review ───────────
# assets/gen/<slug>/cand/NN.json   candidate list (written by the worker only)
# assets/gen/<slug>/choices.json   {"NN": {"chosen": id, "approved": bool}} (written by the dashboard only)
# assets/gen/<slug>/NN.png         the chosen image (used by the video build)
def gen_dir(slug):
    return ROOT / "assets" / "gen" / slug


def review_scenes(spec):
    return [i for i, s in enumerate(spec["scenes"]) if s.get("img") or s.get("stock")]


def cands(slug, i):
    f = gen_dir(slug) / "cand" / ("%02d.json" % i)
    lst = json.loads(f.read_text()) if f.exists() else []
    return [c for c in lst if not _blocked(c)]


def _blocked(c):
    """Web images from a blocked source (paid stock, AI-art sites, scrapers…). Re-checked on every read, so images
    cached before a site was added to stock.BLOCKED can never be picked, judged or rendered."""
    if not str(c.get("provider", "")).startswith("web/"):
        return False
    import stock
    return bool(stock.BLOCKED.search(c.get("url") or "") or stock.BLOCKED.search(c.get("page") or ""))


def save_cands(slug, i, lst):
    d = gen_dir(slug) / "cand"
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / ("%02d.json.tmp" % i)
    tmp.write_text(json.dumps(lst, indent=1))
    tmp.replace(d / ("%02d.json" % i))


def choices(slug):
    f = gen_dir(slug) / "choices.json"
    return json.loads(f.read_text()) if f.exists() else {}


def _spec_of(slug):
    for f in sorted(Q.glob(f"*/{slug}.json")):
        try:
            return json.loads(f.read_text())
        except (OSError, ValueError):
            pass
    return None


def subject_crop(slug, i, path):
    """Pre-crop a still that is much wider/taller than the 9:16 frame to 9:16 around the narrated subject (located by
    the vision model). Every later step — parallax, LTX, layout's object-fit: cover — would otherwise centre-crop it and
    can slice the subject off (the mudskipper's eye). No-op if the picture is ~9:16 already or the subject isn't found."""
    from PIL import Image
    im = Image.open(path)
    w, h = im.size
    tw, th = (round(h * 9 / 16), h) if w / h > 9 / 16 else (w, round(w * 16 / 9))
    if abs(tw - w) < 0.06 * w and abs(th - h) < 0.06 * h:
        return False
    spec = _spec_of(slug)
    sc = (spec or {}).get("scenes", [])[i] if spec and i < len(spec.get("scenes", [])) else {}
    line = " — ".join(x for x in (sc.get("text"), sc.get("vo")) if x)
    try:
        import agents
        pos = agents.locate(path, line) if line and agents.available() else None
    except Exception:
        pos = None
    if not pos:
        return False

    def place(lo, hi, f, size, full):
        """Crop start on one axis: centre the subject box, but keep the focus point in the middle 30% of the crop."""
        start = (lo + hi) / 2 * full - size / 2
        start = min(max(start, f * full - 0.65 * size), f * full - 0.35 * size)
        return round(min(max(start, 0), full - size))
    (bx1, by1, bx2, by2), (fx, fy) = pos["bbox"], pos["focus"]
    x0, y0 = place(bx1, bx2, fx, tw, w), place(by1, by2, fy, th, h)
    if abs(x0 - (w - tw) / 2) < 0.03 * w and abs(y0 - (h - th) / 2) < 0.03 * h:
        return False  # the centre crop is already right
    im.convert("RGB").crop((x0, y0, x0 + tw, y0 + th)).save(path)
    note(slug, f"scene {i + 1}: cropped to 9:16 around the subject")
    return True


def use_still(slug, i, c):
    """Make candidate c the scene's still (NN.png). Photo candidates are stored as JPEG to save disk → convert.
    Wide/tall photos are then cropped to 9:16 around the narrated subject (subject_crop)."""
    src, out = gen_dir(slug) / "cand" / c["file"], gen_dir(slug) / ("%02d.png" % i)
    if src.suffix == ".png":
        shutil.copy(src, out)
    else:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-frames:v", "1", str(out)], check=True)
    if c.get("kind") != "ai":
        try:
            subject_crop(slug, i, out)
        except Exception as e:
            log(f"subject crop failed ({slug} scene {i + 1}): {e}")


def ensure_chosen(slug, i):
    """Make NN.png exist (defaults to the first still candidate until someone picks one)."""
    out = gen_dir(slug) / ("%02d.png" % i)
    lst = [c for c in cands(slug, i) if c["kind"] in ("ai", "stock")]
    if not out.exists() and lst:
        ch = choices(slug).get("%02d" % i, {}).get("chosen")
        use_still(slug, i, next((c for c in lst if c["id"] == ch), lst[0]))


def _chosen_blocked(slug, i):
    """True if the scene's picked still or clip comes from a now-blocked source (see _blocked)."""
    f = gen_dir(slug) / "cand" / ("%02d.json" % i)
    if not f.exists():
        return False
    c = choices(slug).get("%02d" % i, {})
    raw = {x["id"]: x for x in json.loads(f.read_text())}
    return any(_blocked(raw.get(k) or {}) for k in (c.get("chosen"), c.get("video")) if k)


def redo_scene(spec, i, why):
    """Throw away one scene's pick and run it through Scout + Art Director again from scratch (keeps only
    candidates that are allowed and still on disk — delivered reels have their spare files trimmed)."""
    slug, key, g = spec["slug"], "%02d" % i, gen_dir(spec["slug"])
    log(f"  ♻ {slug}/{key}: re-picking the visual — {why}")
    f = g / "cand" / f"{key}.json"
    raw = json.loads(f.read_text()) if f.exists() else []
    save_cands(slug, i, [c for c in raw if not _blocked(c) and (g / "cand" / c.get("file", "")).exists()])
    for ext in (".png", ".clip.mp4", ".broll.mp4"):
        (g / f"{key}{ext}").unlink(missing_ok=True)
    ch = choices(slug)
    ch.pop(key, None)
    _save_choices(slug, ch)
    cid, score, vid = direct_scene(spec, i)
    if not cid:
        raise RuntimeError(f"scene {i + 1}: no allowed visual found after re-picking ({why})")
    import agents
    ch = choices(slug)
    ch[key] = {"chosen": cid, "approved": score is None or score >= agents.GOOD_ENOUGH, "by": "agent", "score": score,
               "video": vid}
    _save_choices(slug, ch)
    use_still(slug, i, next(c for c in cands(slug, i) if c["id"] == cid))
    log(f"  🤖 {slug}/{key}: re-picked {cid} ({score}/10)" + (f" + b-roll {vid}" if vid else ""))


AI_VARIANTS = 2  # one take per image model (max 2; the tier decides — engines.image_models()); the Art Director picks


def add_ai_candidate(slug, i, prompt, seed, style=None):
    if style and style.lower() not in prompt.lower():  # spec "art_style": one consistent look across a series
        prompt = f"{prompt.rstrip(' .')}, {style}"
    cd = gen_dir(slug) / "cand"
    cd.mkdir(parents=True, exist_ok=True)
    t = time.monotonic()
    models = engines.image_models()
    if not models:
        raise RuntimeError("no AI image model installed for this computer's tier (run the installer / get_models.py)")
    note(slug, f"🎨 generating {len(models)} AI image take{'s' if len(models) > 1 else ''} for scene {i + 1} ("
               + " + ".join(m[1] for m in models) + ")")
    made_n = 0
    for k, (mid, label) in enumerate(models):
        s_ = seed + 1000 * k
        out = cd / ("%02d-ai-%d.png" % (i, s_))
        out.unlink(missing_ok=True)
        try:
            run_heavy(engines.image_cmd(mid, prompt, s_, 640, 1136, out), timeout=900 if engines.engine() == "mlx" else 2400)
        except InterruptedError:
            raise
        except Exception as e:  # one model failing must not cost the scene its other AI take
            log(f"  ⚠ {label} failed for {slug}/{'%02d' % i}: {str(e)[-300:]}")
        lst = [c for c in cands(slug, i) if c["id"] != f"ai-{s_}"]
        if out.exists():
            made_n += 1
            lst.append(dict(id=f"ai-{s_}", kind="ai", file=out.name, prompt=prompt, seed=s_, provider=f"ai/{mid}"))
        save_cands(slug, i, lst)
    if not made_n:
        raise RuntimeError(f"no AI image model produced scene {i + 1}")
    log(f"  AI image {slug}/{'%02d' % i}: {made_n} takes in {time.monotonic() - t:.0f}s")


def add_stock_candidates(slug, i, query, n=4, tier="licensed"):
    import stock
    lst = cands(slug, i)
    start = 1 + max([int(c["id"].split("-")[1]) for c in lst if c["kind"] == "stock"] or [0])
    note(slug, f"🔎 scene {i + 1}: searching {'the web' if tier == 'web' else 'free photo libraries'} for “{query}”")
    found = stock.search(query, gen_dir(slug) / "cand", "%02d" % i, n=n, start=start,
                         exclude={c.get("url") for c in lst if c.get("url")}, tier=tier)
    save_cands(slug, i, cands(slug, i) + found)
    log(f"  {'web' if tier == 'web' else 'stock'} {slug}/{'%02d' % i} “{query}”: {len(found)} photo(s)")
    return found


SETTINGS = ST / "settings.json"


def settings():
    d = {"image_review": "auto"}
    if SETTINGS.exists():
        try:
            d.update(json.loads(SETTINGS.read_text()))
        except Exception:
            pass
    return d


def set_setting(k, v):
    d = settings()
    d[k] = v
    SETTINGS.write_text(json.dumps(d, indent=1))


def is_video_scene(sc):
    return sc.get("layout") == "video"


def _too_dark(path):
    """True for footage that is basically black (e.g. night-Earth clips the 384 px judge thumbnail still scores well):
    in 3 frames (20/50/80 %) under 2 % of pixels are visibly lit."""
    from PIL import Image
    try:
        d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                 capture_output=True, text=True).stdout.strip() or 0)
    except ValueError:
        return False
    lit = []
    for k in (0.2, 0.5, 0.8):
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{d * k:.2f}", "-i", str(path), "-frames:v", "1", "-vf",
                            "scale=160:-1", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True)
        if r.stdout:
            h = Image.open(io.BytesIO(r.stdout)).convert("L").histogram()
            lit.append(sum(h[40:]) / max(1, sum(h)))
    return bool(lit) and max(lit) < 0.02


def _score_new(spec, i):
    """Art Director: score every candidate of scene i that hasn't been judged yet."""
    import agents
    lst = cands(spec["slug"], i)
    changed = False
    taken = _taken(spec["slug"], i)  # pictures another scene already uses don't count and aren't worth judging
    usable = [c for c in lst if not (_ident(spec["slug"], c) & taken)]

    def excellent():
        return any((c.get("score") or 0) >= 8.5 for c in usable if c["kind"] in ("ai", "stock"))
    if excellent() and not any(c["kind"] == "video" and c.get("score") is None for c in usable):
        return lst  # already have an excellent picture — don't spend time judging the rest
    judged = 0
    order = sorted(usable, key=lambda c: (c["kind"] != "video", c["kind"] != "stock", -(c.get("score") or 0)))
    for c in order:
        if c.get("score") is not None or c.get("judge_errors", 0) >= 2:
            continue
        if judged >= 4 or (c["kind"] != "video" and excellent()):
            continue
        if PAUSED.exists():
            raise InterruptedError
        path = gen_dir(spec["slug"]) / "cand" / c["file"]
        note(spec["slug"], f"🧐 scene {i + 1}: Art Director judging {c['kind']} {c['id']}")
        if c["kind"] == "video" and _too_dark(path):
            c.update(score=1, reason="clip is nearly black")
            c.pop("judge_errors", None)
            changed = True
            continue
        v = agents.judge(path, spec["scenes"][i], spec["title"], kind="video" if c["kind"] == "video" else "image",
                         rules=spec.get("art_rules"), check=spec.get("art_check"))
        if v.get("score") is None:
            c["judge_errors"] = c.get("judge_errors", 0) + 1
            c.pop("score", None)
            log(f"  ⚠️ {spec['slug']}/{'%02d' % i}: Art Director timed out on {c['id']}")
        else:
            c.update(v)
            c.pop("judge_errors", None)
        changed = True
        judged += 1
    if changed:
        save_cands(spec["slug"], i, lst)
    return lst


def _best(lst, kinds=("ai", "stock")):
    pool = [c for c in lst if c["kind"] in kinds and c.get("score") is not None]
    return max(pool, key=lambda c: c["score"]) if pool else None


def _ident(slug, c):
    """What makes two candidates 'the same picture/clip': source page/url and exact file content."""
    keys = {k for k in (c.get("page"), c.get("url")) if k and c.get("kind") != "ai"}
    f = gen_dir(slug) / "cand" / c.get("file", "")
    if c.get("file") and f.is_file():
        st = f.stat()
        ck = (str(f), st.st_mtime, st.st_size)
        if ck not in _MD5:
            _MD5[ck] = hashlib.md5(f.read_bytes()).hexdigest()
        keys.add(_MD5[ck])
    return keys


_MD5 = {}


def _taken(slug, i):
    """Identities of the stills/clips already picked for the reel's OTHER scenes — one picture per scene (the
    mudskipper reel showed the same Pixabay photo on two slides in a row)."""
    out = set()
    for key, ch in choices(slug).items():
        if key == "%02d" % i or not key.isdigit():
            continue
        by_id = {c["id"]: c for c in cands(slug, int(key))}
        for cid in (ch.get("chosen"), ch.get("video")):
            if cid in by_id:
                out |= _ident(slug, by_id[cid])
    return out


def scene_visual(sc):
    """'real' = an actual thing that exists (species, place, person, object, event) → real photos/footage first,
    AI only as the last resort. 'concept' = abstract/hypothetical/stylised → AI image first."""
    return sc.get("visual") or ("real" if (sc.get("stock") or sc.get("broll")) else "concept")


def is_hero_scene(spec, sc):
    """Hero/studio reels (popcorn-anatomy style): ONE subject, shot once in a dark studio, then shown in successive
    states (cut open, heated, popped…) — every scene is an edit of the same picture, so the reel feels designed."""
    return bool(spec.get("hero")) and bool(sc.get("state") or sc.get("hero_shot"))


def hero_path(slug):
    return gen_dir(slug) / "src" / "hero.png"


def ensure_hero(spec):
    """The master studio shot every hero scene is edited from (one take per model, the Art Director keeps the best)."""
    import agents
    slug, hero = spec["slug"], spec["hero"]
    out = hero_path(slug)
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    prompt = hero["img"]
    if spec.get("art_style") and spec["art_style"].lower() not in prompt.lower():
        prompt = f"{prompt.rstrip(' .')}, {spec['art_style']}"
    note(slug, f"🎬 shooting the hero studio picture of {hero.get('subject', 'the subject')}")
    takes = []
    for k, (mid, label) in enumerate(engines.image_models()):
        t = out.with_name(f"hero-{k}.png")
        try:
            run_heavy(engines.image_cmd(mid, prompt, 11 + 1000 * k, 640, 1136, t), timeout=900 if engines.engine() == "mlx" else 2400)
        except InterruptedError:
            raise
        except Exception as e:
            log(f"  ⚠ hero take {label} failed for {slug}: {str(e)[-200:]}")
        if t.exists():
            takes.append(t)
    if not takes:
        raise RuntimeError("no hero picture could be generated")
    best, top = takes[0], -1
    if agents.available() and len(takes) > 1:
        pseudo = {"text": hero.get("subject", ""), "vo": f"A clean studio close-up of {hero.get('subject', 'the subject')}."}
        for t in takes:
            s = agents.judge(t, pseudo, spec["title"]).get("score") or 0
            if s > top:
                best, top = t, s
    shutil.copy(best, out)
    log(f"  🎬 hero {slug}: {best.name}" + (f" ({top}/10)" if top >= 0 else ""))
    return out


def add_hero_candidate(spec, i, seed=None):
    """Scene i as an edit of the hero picture (its `state`), or the hero itself (`hero_shot`)."""
    import transform
    slug, sc = spec["slug"], spec["scenes"][i]
    src = ensure_hero(spec)
    cd = gen_dir(slug) / "cand"
    cd.mkdir(parents=True, exist_ok=True)
    seed = seed or 7 + i
    cid = f"hero-{seed}"
    out = cd / ("%02d-%s.png" % (i, cid))
    if sc.get("state"):
        note(slug, f"🎬 scene {i + 1}: editing the hero into “{sc['state'][:50]}”")
        try:
            transform.edit(src, sc["state"], out, seed=seed,
                           extra="Keep the same subject, studio background, lighting, camera angle and framing. "
                                 "Photorealistic macro photography, no text, no labels.")
        except InterruptedError:
            raise
        except Exception as e:
            log(f"  ⚠ hero edit failed for {slug}/{'%02d' % i}: {str(e)[-200:]}")
            return None
    else:
        shutil.copy(src, out)
    if not out.exists():
        return None
    lst = [c for c in cands(slug, i) if c["id"] != cid]
    lst.append(dict(id=cid, kind="ai", file=out.name, prompt=sc.get("state") or "hero shot", seed=seed,
                    provider="ai/hero-edit"))
    save_cands(slug, i, lst)
    return cid


def point_labels(spec, i):
    """Callout labels: find where each labelled part is in the chosen picture → gen/NN.labels.json (tied to the picture's
    mtime, so a new pick re-points). Labels whose part the vision model can't find are dropped (no arrow to nowhere)."""
    import agents
    slug, sc = spec["slug"], spec["scenes"][i]
    labels = sc.get("callouts") or []
    g = gen_dir(slug)
    img = next((p for p in (g / ("%02d.png" % i), g / ("%02d.jpg" % i)) if p.exists()), None)
    out = g / ("%02d.labels.json" % i)
    if not labels or not img:
        out.unlink(missing_ok=True)
        return []
    stamp = img.stat().st_mtime
    if out.exists():
        try:
            d = json.loads(out.read_text())
            if d.get("mtime") == stamp and len(d.get("labels", [])) <= len(labels):
                return d["labels"]
        except Exception:
            pass
    if not agents.available():
        return []
    note(slug, f"📍 scene {i + 1}: pointing the {len(labels)} callout label(s) at their parts")
    pts = agents.point_parts(img, [l.get("at") or l["text"] for l in labels])
    got = [dict(text=l["text"], x=round(p[0], 4), y=round(p[1], 4)) for l, p in zip(labels, pts) if p]
    out.write_text(json.dumps({"mtime": stamp, "labels": got}, indent=1))
    log(f"  📍 {slug}/{'%02d' % i}: {len(got)}/{len(labels)} labels placed")
    return got


def direct_scene(spec, i):
    """Asset Scout + Art Director + Fixer for one scene. Returns (chosen_id, score or None, video_id or None)."""
    import agents
    slug, sc = spec["slug"], spec["scenes"][i]
    agent = agents.available()
    if is_hero_scene(spec, sc):
        if not any(c["id"].startswith("hero-") for c in cands(slug, i)):
            add_hero_candidate(spec, i)
        lst = _score_new(spec, i) if agent else cands(slug, i)
        heroes = [c for c in lst if c["id"].startswith("hero-")]
        b = _best(heroes) if agent else None
        if agent and (not b or b["score"] < agents.ACCEPT) and sc.get("state") and len(heroes) < 2:
            add_hero_candidate(spec, i, seed=100 + 10 * i)  # one retry with another seed
            heroes = [c for c in _score_new(spec, i) if c["id"].startswith("hero-")]
            b = _best(heroes)
        if b and b["score"] >= agents.ACCEPT - 1 or heroes and not agent:
            pick = b or heroes[0]
            return pick["id"], (b["score"] if b else None), None
        log(f"  🎬 {slug}/{'%02d' % i}: hero edit too weak — normal search")
    real = scene_visual(sc) == "real"
    taken = _taken(slug, i)

    def pool():
        return [c for c in cands(slug, i) if not (_ident(slug, c) & taken)]

    def best():
        b = _best(pool())
        return b, (b["score"] if b else -1)

    def judge():
        return _score_new(spec, i) if agent else cands(slug, i)

    def good():
        return agent and best()[1] >= agents.ACCEPT

    query = sc.get("stock") or sc.get("broll")
    if real and not query and agent:
        fix = agents.rethink(sc, spec["title"], [])
        query = fix["stock_query"] if fix else None
    # 1) real topics: free-licence libraries → web images → Fixer (new search) → AI last
    if real and query:
        if not any(c["kind"] == "stock" for c in cands(slug, i)):
            add_stock_candidates(slug, i, query)
        judge()
        if agent and not good():
            if not _web_done(slug, i, query):  # the scout lane usually fetched these already
                add_stock_candidates(slug, i, query, n=3, tier="web")
            judge()
        if agent and not good():
            fix = agents.rethink(sc, spec["title"], _attempts(slug, i))
            if fix:
                log(f"  🔧 {slug}/{'%02d' % i}: new search “{fix['stock_query']}”")
                add_stock_candidates(slug, i, fix["stock_query"], n=3)
                if not good():
                    add_stock_candidates(slug, i, fix["stock_query"], n=2, tier="web")
                judge()
        if sc.get("img") and (not agent and not cands(slug, i) or agent and best()[1] < agents.GOOD_ENOUGH + 1) \
                and not any(c["kind"] == "ai" for c in cands(slug, i)):
            log(f"  🎨 {slug}/{'%02d' % i}: no good real image — AI as last resort")
            add_ai_candidate(slug, i, sc["img"], 7 + i, spec.get("art_style"))
            judge()
    # 2) concepts: AI first, stock as an alternative, Fixer retries
    else:
        if sc.get("img") and not any(c["kind"] == "ai" for c in cands(slug, i)):
            add_ai_candidate(slug, i, sc["img"], 7 + i, spec.get("art_style"))
        judge()
        if agent and not good() and query:
            add_stock_candidates(slug, i, query, n=3)
            judge()
        if agent and not good():
            fix = agents.rethink(sc, spec["title"], _attempts(slug, i))
            if fix:
                log(f"  🔧 {slug}/{'%02d' % i}: simpler prompt “{fix['ai_prompt'][:60]}…”")
                add_ai_candidate(slug, i, fix["ai_prompt"], 100 + 10 * i, spec.get("art_style"))
                judge()
    # stock footage: forced video scenes + every real scene (real motion beats a still with a slow zoom)
    video_id = None
    vq = sc.get("broll") or query
    if (is_video_scene(sc) or real) and vq:
        if not any(c["kind"] == "video" for c in cands(slug, i)):
            import stock
            note(slug, f"🎞 scene {i + 1}: searching stock footage “{vq}”")
            found = stock.search_videos(vq, gen_dir(slug) / "cand", "%02d" % i, n=3 if is_video_scene(sc) else 2)
            save_cands(slug, i, cands(slug, i) + found)
            log(f"  🎞 b-roll {slug}/{'%02d' % i} “{vq}”: {len(found)} clip(s)")
        if agent:
            judge()
            bv = _best(pool(), ("video",))
            bp = _best(pool())
            # real motion is worth ~2 points over a still: any clip the Art Director accepts (≥7) wins unless a
            # still is clearly better (forced video scenes take any accepted clip)
            need = agents.ACCEPT if is_video_scene(sc) else max(agents.ACCEPT, (bp["score"] if bp else 0) - 2.0)
            video_id = bv["id"] if bv and bv["score"] >= need else None
    lst = pool()
    b = _best(lst) if agent else None
    if b and real:  # real topics: an authentic photo beats a slightly higher-scored AI look-alike
        floor = max(b["score"] - 1.5, agents.ACCEPT - 1)
        reals = [c for c in lst if c["kind"] == "stock" and c.get("score") is not None and c["score"] >= floor]
        b = max(reals, key=lambda c: c["score"]) if reals else b
    pick = b or next((c for c in lst if c["kind"] in ("stock", "ai")), None)
    return (pick["id"] if pick else None), (b["score"] if b else None), video_id


def _attempts(slug, i):
    return [f'{c["kind"]} “{c.get("query") or c.get("prompt", "")[:80]}” → {c.get("score")}/10: {c.get("reason", "")}'
            for c in cands(slug, i) if c["kind"] in ("ai", "stock")]


def stage_images(spec):
    """Prepare every scene's visuals. Returns the list of scenes that need a human look (empty = all confident)."""
    import agents
    slug = spec["slug"]
    agent = agents.available()
    auto = agent and settings()["image_review"] == "auto"
    flagged = []
    ch = choices(slug)
    todo = review_scenes(spec)
    for k, i in enumerate(todo):
        progress(slug, "images", k, len(todo), f"scene {i + 1}: finding the best visual")
        while run_jobs():  # the user's review requests always jump the queue
            pass
        cid, score, vid = direct_scene(spec, i)
        key = "%02d" % i
        if cid and not ch.get(key, {}).get("by") == "user":
            ok = auto and score is not None and score >= agents.GOOD_ENOUGH
            ch[key] = {"chosen": cid, "approved": ok, "by": "agent", "score": score, "video": vid}
            _save_choices(slug, ch)
            use_still(slug, i, next(c for c in cands(slug, i) if c["id"] == cid))
            if agent:
                log(f"  🤖 {slug}/{key}: picked {cid} ({score}/10)" + (f" + b-roll {vid}" if vid else "") +
                    ("" if ok else " — needs your look"))
        ensure_chosen(slug, i)
        if not ch.get(key, {}).get("approved"):
            flagged.append(i)
    return flagged if auto else review_scenes(spec)


def run_jobs():
    """Regenerate / stock-search requests from the image review. Returns True if a job ran."""
    jobs = sorted((Q / "jobs").glob("*.json"), key=lambda p: p.stat().st_mtime)
    if not jobs:
        return False
    try:
        j = json.loads(jobs[0].read_text())
    except Exception as e:  # a corrupt request must not block every other job
        log(f"  dropped an unreadable review job {jobs[0].name}: {e}")
        jobs[0].unlink(missing_ok=True)
        return True
    try:
        if j["type"] == "ai":
            add_ai_candidate(j["slug"], j["idx"], j["prompt"], int(time.time()) % 100000)
        elif j["type"] == "stock":
            if not add_stock_candidates(j["slug"], j["idx"], j["query"]):
                log(f"  no free stock photos found for “{j['query']}”")
        ensure_chosen(j["slug"], j["idx"])
        import agents
        spec_p = next((Q / d / f"{j['slug']}.json" for d in ("review", "producing", "finishing", "ready") if (Q / d / f"{j['slug']}.json").exists()), None)
        if spec_p and agents.available():
            _score_new(json.loads(spec_p.read_text()), j["idx"])
    except InterruptedError:
        raise
    except Exception as e:
        log(f"  job failed ({j['type']} {j['slug']}/{j['idx']}): {str(e)[-200:]}")
    jobs[0].unlink(missing_ok=True)
    return True


MOTION_SHARE = 0.75  # aim for ~3 in 4 scenes to MOVE (stock footage first, then AI animation)
LTX_BUDGET = 4       # max AI-animated clips per reel — HQ 640×1088 takes ~7.5 min each (quality > speed: 1 post/day)
LTX_SIZE = ("1120", "640")  # -H, -W: ~2× the pixels of 448×768 → visibly sharper after upscaling to 1080×1920


def _ltx(img, prompt, out, sound=None):
    """sound: describe the scene's ambience → LTX generates it with the picture; saved as NN.amb.wav next to the clip
    (make_video mixes it quietly under that scene)."""
    tmp = out.with_name(out.stem + ".part.mp4")  # rename only when complete: a stopped worker never leaves a stub
    tmp.unlink(missing_ok=True)
    try:
        cmd, env, raw = engines.video_job(img, f"{prompt}. Sound: {sound}" if sound else prompt, tmp, 73,
                                          LTX_SIZE[0], LTX_SIZE[1], audio=bool(sound))
        run_heavy(cmd, env=env, timeout=3600 if engines.engine() == "mlx" else 7200)
        engines.finish_video(raw, tmp, audio=bool(sound))
        if not _clip_ok(tmp):
            raise RuntimeError("video model produced an unreadable clip")
        if sound:
            save_ambience(tmp, out.with_name(out.name[:2] + ".amb.wav"))
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)


def save_ambience(clip, wav):
    """The AI clip's own soundtrack → mono wav, faded in/out, -24 LUFS (a bed, never louder than the narrator)."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-vn", "-ac", "1", "-ar", "48000", "-af",
                        "afade=t=in:d=0.4,areverse,afade=t=in:d=0.6,areverse,loudnorm=I=-24:TP=-6", str(wav)],
                       capture_output=True, text=True)
    if r.returncode or not wav.exists():
        wav.unlink(missing_ok=True)


ESRGAN = ROOT / ".tools" / "realesrgan"
RIFE = ROOT / ".tools" / "rife"


def enhance_ready():
    return engines.enhance_ready()


def _width(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=20)
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        return 0


def enhance_clip(clip):
    """Sharpen + smooth an AI clip (bake-off winner, Oct 2026): RIFE v4.6 doubles the frames (24 → 48 fps, so the
    later slow-down to fit a long scene stays fluid instead of juddering), then Real-ESRGAN animevideov3 ×2 gives
    1280×2176 — sharper than the slow x4plus model and ~1.5 min per clip. Idempotent: already-wide clips are skipped.
    Any failure keeps the original clip."""
    if not enhance_ready() or _width(clip) >= 1000:
        return False
    work = clip.with_name(clip.stem + ".enh")
    shutil.rmtree(work, ignore_errors=True)
    src, mid, up = work / "src", work / "mid", work / "up"
    for d in (src, mid, up):
        d.mkdir(parents=True)
    tmp = clip.with_name(clip.stem + ".enh.mp4")
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), str(src / "%04d.png")], check=True, timeout=300)
        n = len(list(src.glob("*.png")))
        run_heavy([str(engines.rife()), "-i", str(src), "-o", str(mid), "-m", str(RIFE / "rife-v4.6"),
                   "-n", str(n * 2), "-f", "%04d.png"], timeout=900)
        run_heavy([str(engines.esrgan()), "-i", str(mid), "-o", str(up), "-m", str(ESRGAN / "models"),
                   "-n", "realesr-animevideov3", "-s", "2", "-f", "png"], timeout=1800)
        if len(list(up.glob("*.png"))) < n * 2 - 2:
            raise RuntimeError("upscaler wrote too few frames")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", "48", "-i", str(up / "%04d.png"), "-c:v", "libx264",
                        "-crf", "15", "-preset", "medium", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(tmp)],
                       check=True, timeout=600)
        if not _clip_ok(tmp):
            raise RuntimeError("enhanced clip unreadable")
        tmp.replace(clip)
        return True
    except InterruptedError:
        raise
    except Exception as e:
        log(f"  ⚠ enhance {clip.parent.name}/{clip.name} failed (original kept): {str(e)[-200:]}")
        return False
    finally:
        shutil.rmtree(work, ignore_errors=True)
        tmp.unlink(missing_ok=True)


ACE = ROOT / ".tools" / "acestep"


def music_ready():
    return engines.music_ready()


def gen_music(spec):
    """Score the reel with ACE-Step from its mood line (spec["music"]), cut to the narration's length. The track is
    rejected (stock bed stays) if generation fails or it has a dropout; else it's matched to the stock library's
    loudness so the bgm volume needs no change. Cached per reel in assets/gen/<slug>/score.mp3."""
    slug = spec["slug"]
    proj = ROOT / "projects" / slug
    meta = proj / "audio_meta.json"
    if spec.get("music_engine", "ai") != "ai" or not music_ready() or not meta.exists():
        return False
    secs = round(sum(v["duration_s"] for v in json.loads(meta.read_text())["voices"]) + 3, 1)
    cache = gen_dir(slug) / "score.mp3"
    if not (cache.exists() and float(_probe_dur(cache)) >= secs - 0.5):
        progress(slug, "build", 0, 1, "🎵 composing an original score")
        raw = gen_dir(slug) / "score.raw.wav"
        raw.parent.mkdir(parents=True, exist_ok=True)
        lyrics = (spec.get("music_lyrics") or "").strip()
        if lyrics:  # sung bed (e.g. a chant of public-domain verses) — kept low under the narrator
            caption = f"{spec.get('music', 'devotional chant')}, soft distant chorus, steady background bed under narration"
        else:
            caption = (f"{spec.get('music', 'curious documentary underscore')}, instrumental background score under a "
                       "narrated short documentary, steady and unobtrusive, no vocals")
        cmd = [str(engines.ace_python()), str(ROOT / "scripts" / "ace_music.py"), str(raw), caption,
               str(secs), str(sum(map(ord, slug)) % 100000)]
        if lyrics:
            (gen_dir(slug) / "lyrics.txt").write_text(lyrics + "\n")
            cmd += [str(gen_dir(slug) / "lyrics.txt"), spec.get("music_lang", "hi")]
        t = time.monotonic()
        try:
            run_heavy(cmd, timeout=900)
            gaps = subprocess.run(["ffmpeg", "-nostats", "-i", str(raw), "-af", "silencedetect=n=-45dB:d=1.2", "-f", "null",
                                   "-"], capture_output=True, text=True, timeout=120).stderr
            ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", gaps)]
            if any(e < secs - 3 for e in ends):
                raise RuntimeError("score has a dropout")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-af",
                            # a sung bed sits 4 dB lower and is carved around the voice band so words stay clear
                            ("highpass=f=90,equalizer=f=2500:t=q:w=1.2:g=-5,loudnorm=I=-18:TP=-1.5:LRA=11" if lyrics
                             else "loudnorm=I=-14:TP=-1.5:LRA=11"),
                            "-ar", "44100", "-b:a", "192k", str(cache)], check=True, timeout=300)
        except InterruptedError:
            raise
        except Exception as e:
            log(f"  ⚠ {slug}: AI score failed, keeping stock music ({str(e)[-160:]})")
            cache.unlink(missing_ok=True)
            return False
        finally:
            raw.unlink(missing_ok=True)
        log(f"  🎵 {slug}: original score composed ({secs:.0f}s) in {time.monotonic() - t:.0f}s")
    shutil.copy(cache, proj / "assets" / "music" / "bgm.mp3")
    return True


def _probe_dur(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, timeout=20)
    return r.stdout.strip() or 0


def _fresh(out, img):
    """A finished clip newer than its still. A broken/partial file (e.g. the worker was stopped mid-render) is deleted
    so the clip is simply made again instead of crashing the build."""
    if not (out.exists() and img.exists() and out.stat().st_mtime > img.stat().st_mtime):
        return False
    if _clip_ok(out):
        return True
    log(f"  ⚠ {out.parent.name}/{out.name} was broken (interrupted render?) — removed, will be remade")
    out.unlink(missing_ok=True)
    return False


def _clip_ok(path):
    try:
        if path.stat().st_size < 20_000:
            return False
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=20)
        return float(r.stdout.strip()) > 0.5
    except Exception:
        return False


def gen_motion(spec):
    """Make scenes move. 1) stock footage the Art Director chose (any scene) → full-screen; 2) forced video scenes with
    no footage → AI clip; 3) top up with AI animation until ~half the scenes move (hook first, then scenes with a
    motion prompt, then AI-image scenes — real photos are only animated when the brief asked for it, so real things
    don't get warped). Every AI clip is judged; a distorted / off-topic one is dropped and the still is used."""
    import agents
    if spec.get("world"):
        real_cutaways(spec)  # the composition itself moves; only REAL LIFE cutaways need a clip
        return
    slug = spec["slug"]
    gen = gen_dir(slug)
    ch = choices(slug)
    scenes = review_scenes(spec)
    moving = set()
    _optional(f"infographics {slug}", make_infographics, spec, gen, moving)
    _optional(f"robot cameos {slug}", robot_cameos, spec, gen)
    # callout-labelled scenes stay still: any camera or AI motion would slide the picture out from under its labels
    pinned = {i for i in scenes if spec["scenes"][i].get("callouts") and i not in moving}
    for i in pinned:
        _optional(f"labels {slug}/{i}", point_labels, spec, i)
        for f in ("%02d.clip.mp4", "%02d.broll.mp4"):
            (gen / (f % i)).unlink(missing_ok=True)
    progress(slug, "video", 0, len(scenes), "placing stock footage")
    used_urls = set()
    for k, i in enumerate(scenes):
        if i in moving or i in pinned:  # a map / chart / scale clip, or a labelled still
            continue
        out = gen / ("%02d.broll.mp4" % i)
        vid = ch.get("%02d" % i, {}).get("video")
        vids = [c for c in cands(slug, i) if c.get("kind") == "video"]
        c = next((c for c in vids if c["id"] == vid), None) if vid else None
        refinish = c and out.exists() and not (gen / "cand" / c["file"]).exists()  # spares trimmed: out = last time's pick
        if c and c.get("url") in used_urls and not refinish:  # same clip already used by an earlier scene → next-best unused one
            alt = sorted((v for v in vids if v.get("url") not in used_urls and (v.get("score") or 0) >= agents.GOOD_ENOUGH
                          and (gen / "cand" / v["file"]).exists()), key=lambda v: -(v.get("score") or 0))
            log(f"  ♻ {slug}/{'%02d' % i}: footage {vid} already used in another scene — "
                + (f"using {alt[0]['id']} instead" if alt else "no other good clip, using the still"))
            c = alt[0] if alt else None
            if not c:
                out.unlink(missing_ok=True)
        if c and not (gen / "cand" / c["file"]).exists() and not out.exists():
            log(f"  ⚠ {slug}/{'%02d' % i}: footage {c['id']} file is gone — using the still")
            c = None
        if c and _too_dark(gen / "cand" / c["file"] if (gen / "cand" / c["file"]).exists() else out):
            log(f"  🌑 {slug}/{'%02d' % i}: footage {c['id']} is nearly black — using the still")
            out.unlink(missing_ok=True)
            c = None
        if c:
            used_urls.add(c.get("url"))
            if (gen / "cand" / c["file"]).exists():
                shutil.copy(gen / "cand" / c["file"], out)
            # else: a delivered reel being re-finished — spare files were trimmed but NN.broll.mp4 is that same clip
            log(f"  🎞 {slug}/{'%02d' % i}: stock footage {c['id']}")
            moving.add(i)
        elif out.exists() and not is_video_scene(spec["scenes"][i]):
            out.unlink()  # footage chosen earlier but since replaced by a still
        elif _fresh(out, gen / ("%02d.png" % i)):
            moving.add(i)
        if _fresh(gen / ("%02d.clip.mp4" % i), gen / ("%02d.png" % i)):
            moving.add(i)
        progress(slug, step=k + 1)
    if not ltx_ready():
        log(f"  {slug}: video model not ready — {len(moving)}/{len(scenes)} scenes move (stock footage only)")
        return
    target = max(1, -(-len(scenes) * MOTION_SHARE // 1))
    kind = lambda i: (ch.get("%02d" % i, {}).get("chosen") or "").split("-")[0]
    # transformation shots first (the scene's whole point is the change), then forced video scenes
    forced = [i for i in scenes if spec["scenes"][i].get("transform") and i not in moving]
    forced += [i for i in scenes if is_video_scene(spec["scenes"][i]) and i not in moving and i not in forced]
    # AI images and scenes with a motion prompt first; then real photos with a camera-only move (the subject itself is
    # never changed, and the Art Director rejects any warped clip)
    forced = [i for i in forced if i not in pinned]
    extra = [i for i in scenes if i not in moving and i not in forced and i not in pinned]
    extra.sort(key=lambda i: (i != scenes[0], not spec["scenes"][i].get("motion"), kind(i) != "ai"))
    plan = forced + extra[:max(0, int(target) - len(moving) - len(forced))]
    plan = plan[:LTX_BUDGET]
    progress(slug, "clips", 0, len(plan), f"{len(moving)}/{len(scenes)} scenes move — animating {len(plan)} more")
    for k, i in enumerate(plan):
        sc = spec["scenes"][i]
        img = gen / ("%02d.png" % i)
        out = gen / ("%02d.broll.mp4" % i if is_video_scene(sc) else "%02d.clip.mp4" % i)
        if not img.exists():
            continue
        prompt = sc.get("motion")
        if not prompt and kind(i) == "stock":
            prompt = ("very slow cinematic camera push-in with subtle parallax; the subject and every object stay exactly "
                      "as in the photo, no new elements, no morphing")
        if not prompt and agents.available():
            note(slug, f"🎥 scene {i + 1}: writing a motion prompt from the image")
            prompt = agents.motion_prompt(img, sc)
        prompt = prompt or "subtle natural motion of what is visible, gentle slow camera push-in"
        progress(slug, step=k, detail=f"🎬 scene {i + 1}: HQ AI animation (~7-8 min) — “{prompt[:70]}”")
        t = time.monotonic()
        try:
            if sc.get("transform"):
                import transform
                tr = sc["transform"]
                after = gen / "src" / ("%02d.after.png" % i)
                after.parent.mkdir(exist_ok=True)
                if not (after.exists() and after.stat().st_mtime > img.stat().st_mtime):
                    progress(slug, step=k, detail=f"🔁 scene {i + 1}: drawing the AFTER state — “{tr['to'][:60]}”")
                    transform.edit(img, tr["to"], after)
                progress(slug, step=k, detail=f"🔁 scene {i + 1}: transformation shot (~8-10 min)")
                transform.morph(img, after, tr.get("motion") or tr["to"], out)
            else:
                _ltx(img, prompt, out, sc.get("sound"))
        except InterruptedError:
            raise
        except Exception as e:
            log(f"  AI clip FAILED {slug}/{'%02d' % i} (still used): {str(e)[-200:]}")
            out.unlink(missing_ok=True)
            continue
        verdict = agents.judge(out, sc, spec["title"], kind="video", rules=spec.get("art_rules"),
                               check=spec.get("art_check")) if agents.available() else {"score": None}
        intact = agents.clip_intact(out) if agents.available() and not sc.get("transform") else {"ok": True}
        if not intact["ok"]:  # e.g. the subject dissolves into sparks by the last frame
            verdict = {"score": 2, "reason": f"falls apart by the end: {intact.get('reason', '')}"}
        if verdict.get("score") is not None and verdict["score"] < agents.GOOD_ENOUGH:
            log(f"  AI clip {slug}/{'%02d' % i} rejected ({verdict['score']}/10: {verdict.get('reason', '')}) — still used")
            out.unlink(missing_ok=True)
            continue
        moving.add(i)
        progress(slug, step=k, detail=f"✨ scene {i + 1}: smoothing + sharpening the AI clip (~1.5 min)")
        enh = _optional(f"enhance {out.name}", enhance_clip, out)
        log(f"  🎬 AI clip {slug}/{'%02d' % i} {time.monotonic() - t:.0f}s ({verdict.get('score')}/10)"
            + (" · smoothed + sharpened" if enh else ""))
    progress(slug, step=len(plan), detail=f"{len(moving)}/{len(scenes)} scenes move")
    _optional(f"parallax {slug}", parallax_stills, spec, gen, [i for i in scenes if i not in moving and i not in pinned], moving)
    log(f"  🎥 {slug}: {len(moving)}/{len(scenes)} scenes move")


INFO_KINDS = ("map", "chart", "scale", "timeline")


def real_cutaways(spec):
    """Animated reels: a scene with "real" cuts to the actual thing on camera — a photoreal Z-Image still, FLUX.2-klein
    edits it into its after state, LTX morphs between the two (one continuous time-lapse) → NN.png + NN.broll.mp4,
    shown full screen with a REAL LIFE tag. Judged like any AI clip; on any failure the drawn scene stays."""
    import agents, anim_assets, transform
    slug, gen = spec["slug"], gen_dir(spec["slug"])
    todo = [i for i, sc in enumerate(spec["scenes"]) if sc.get("real")]
    if not todo or not ltx_ready():
        return
    anim_assets.MANUAL["on"] = False
    for k, i in enumerate(todo):
        sc, r = spec["scenes"][i], spec["scenes"][i]["real"]
        img, out = gen / ("%02d.png" % i), gen / ("%02d.broll.mp4" % i)
        if _fresh(out, img):
            enhance_clip(out)  # no-op once sharpened
            continue
        t = time.monotonic()
        try:
            progress(slug, "clips", k, len(todo), f"📷 scene {i + 1}: real-life cutaway — photographing the BEFORE shot")
            if not img.exists():
                anim_assets.zimage(f"{r['img']}. Photorealistic macro food photography, natural window light, shallow depth "
                                   "of field, vertical framing, no text, no people", img, 720, 1280, 11 + i)
            after = gen / "src" / ("%02d.after.png" % i)
            after.parent.mkdir(exist_ok=True)
            if not (after.exists() and after.stat().st_mtime > img.stat().st_mtime):
                progress(slug, "clips", k, len(todo), f"🔁 scene {i + 1}: drawing the AFTER state — “{r['to'][:60]}”")
                transform.edit(img, r["to"], after)
            progress(slug, "clips", k, len(todo), f"🔁 scene {i + 1}: real-life time-lapse (~8-10 min)")
            transform.morph(img, after, r.get("motion") or r["to"], out)
        except InterruptedError:
            raise
        except Exception as e:
            log(f"  real cutaway FAILED {slug}/{'%02d' % i} (drawn scene used): {str(e)[-200:]}")
            out.unlink(missing_ok=True)
            img.unlink(missing_ok=True)
            continue
        verdict = agents.judge(out, dict(sc, text=sc.get("text"), img=r["img"]), spec["title"], kind="video")
        if verdict.get("score") is not None and verdict["score"] < agents.GOOD_ENOUGH:
            log(f"  real cutaway {slug}/{'%02d' % i} rejected ({verdict['score']}/10: {verdict.get('reason', '')}) — drawn scene used")
            out.unlink(missing_ok=True)
            continue
        enh = _optional(f"enhance {out.name}", enhance_clip, out)
        log(f"  📷 real cutaway {slug}/{'%02d' % i} {time.monotonic() - t:.0f}s ({verdict.get('score')}/10)"
            + (" · smoothed + sharpened" if enh else ""))
PARALLAX = True  # remaining still photos get a 2.5D depth camera move (never repaints the photo)


def info_kind(sc):
    return next((k for k in INFO_KINDS if sc.get(k)), None)


def check_info(kind, d):
    import infographic
    return infographic.check(kind, d)


def scene_seconds(slug, i, default=4.0):
    """How long scene i is on screen (its voice line + the layout's 0.6 s tail)."""
    try:
        meta = json.loads((ROOT / "projects" / slug / "audio_meta.json").read_text())
        return float(next(v for v in meta["voices"] if v["frame"] == i + 1)["duration_s"]) + 0.6
    except (OSError, ValueError, StopIteration, KeyError):
        return default


def make_infographics(spec, gen, moving):
    """Scenes with "map" / "chart" / "scale" / "timeline" → a motion-graphic clip (gen/NN.broll.mp4) rendered by HyperFrames."""
    import infographic
    slug = spec["slug"]
    for i, sc in enumerate(spec["scenes"]):
        k = info_kind(sc)
        if not k:
            continue
        out, stamp = gen / ("%02d.broll.mp4" % i), gen / ("%02d.info.json" % i)
        secs = round(scene_seconds(slug, i), 1)
        d = dict(sc[k])
        prev = spec["scenes"][i - 1].get("map") if i else None
        if k == "map" and "from" not in d and isinstance(prev, dict) and prev.get("to"):
            d["from"] = prev["to"]  # map stories: the camera glides on from where the last map scene ended
        if k in ("chart", "scale", "timeline") and sc.get("text"):  # the clip owns the screen, so it carries the scene's headline
            d.setdefault("title", sc["text"])
        key = json.dumps([k, d, secs], sort_keys=True)
        if not (out.exists() and stamp.exists() and stamp.read_text() == key):
            note(slug, f"🗺 scene {i + 1}: rendering the {k}")
            try:
                infographic.render(k, d, out, secs)
            except (RuntimeError, OSError) as e:
                log(f"  ⚠ {slug}/{'%02d' % i}: {k} render failed — using the still: {str(e)[-300:]}")
                out.unlink(missing_ok=True)
                continue
            stamp.write_text(key)
        log(f"  🗺 {slug}/{'%02d' % i}: {k} clip")
        moving.add(i)


def robot_cameos(spec, gen):
    """Scenes with "robot": "<where>" get the page's robot edited into their picture. NN.robot.json holds the hash of
    the picture with the robot, so a re-run never stacks two robots but a newly chosen picture gets one."""
    import hashlib
    import transform
    from PIL import Image
    digest = lambda p: hashlib.sha1(p.read_bytes()).hexdigest()
    for i, sc in enumerate(spec["scenes"]):
        if not sc.get("robot"):
            continue
        img, stamp = gen / ("%02d.png" % i), gen / ("%02d.robot.json" % i)
        if not img.exists() or (stamp.exists() and stamp.read_text() == digest(img)):
            continue
        note(spec["slug"], f"🤖 scene {i + 1}: putting the robot into the picture")
        tmp = gen / ("%02d.robot.png" % i)
        try:
            transform.robot_in(img, sc["robot"] if isinstance(sc["robot"], str) else "", tmp)
            size = Image.open(img).size
            (gen / "src").mkdir(exist_ok=True)
            shutil.copy(img, gen / "src" / ("%02d.norobot.png" % i))
            Image.open(tmp).convert("RGB").resize(size, Image.LANCZOS).save(img)
            stamp.write_text(digest(img))
        except RuntimeError as e:
            log(f"  ⚠ {spec['slug']}/{'%02d' % i}: robot cameo failed — plain picture kept: {str(e)[-200:]}")
        finally:
            tmp.unlink(missing_ok=True)


def parallax_stills(spec, gen, still, moving):
    if not PARALLAX:
        return
    import parallax
    slug = spec["slug"]
    for n, i in enumerate(still):
        img, out = gen / ("%02d.png" % i), gen / ("%02d.clip.mp4" % i)
        if not img.exists() or _fresh(out, img):
            continue
        note(slug, f"🌄 scene {i + 1}: depth camera move")
        try:
            parallax.render(img, out, scene_seconds(slug, i), parallax.MOVES[(i + n) % len(parallax.MOVES)])
            moving.add(i)
        except (RuntimeError, OSError) as e:
            log(f"  ⚠ {slug}/{'%02d' % i}: parallax failed — plain still: {str(e)[-200:]}")
            out.unlink(missing_ok=True)


def ltx_ready():
    """AI video clips are on for this tier and the model is installed (MLX on Apple Silicon, sd.cpp elsewhere)."""
    return engines.video_ready()


def mv_cmd():
    return [PY, str(ROOT / "scripts" / "make_video.py")]


def stage(spec_path):
    """Phase 1: voiceover + scene image candidates → user's image review."""
    spec = json.loads(spec_path.read_text())
    slug = spec["slug"]
    if not any(is_video_scene(s) for s in spec["scenes"]):  # older specs: promote one scene to full-screen video
        i = next((k for k, s in enumerate(spec["scenes"]) if s.get("motion") and s.get("img") and not s.get("layout")),
                 0 if spec["scenes"][0].get("img") and not spec["scenes"][0].get("layout") else None)
        if i is not None:
            spec["scenes"][i]["layout"] = "video"
            if spec["scenes"][i].get("stock") and not spec["scenes"][i].get("broll"):
                spec["scenes"][i]["broll"] = spec["scenes"][i]["stock"]
            spec_path.write_text(json.dumps(spec, indent=1, ensure_ascii=False))
            log(f"  🎞 {slug}: scene {i} upgraded to a full-screen video scene")
    sp = ROOT / "specs" / f"{slug}.json"
    sp.write_text(json.dumps(spec, indent=1, ensure_ascii=False))
    log(f"▶ preparing {slug} [{spec['genre']}]")
    if spec.get("world"):
        return stage_anim(spec, sp)
    progress(slug, "images", 0, len(review_scenes(spec)), "recording the voiceover + finding visuals")
    voice_err = {}

    def voice():
        r = subprocess.run(mv_cmd() + ["prep", str(sp)], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            voice_err["e"] = (r.stdout + r.stderr)[-1500:]
    th = threading.Thread(target=voice)
    th.start()
    lock = gen_dir(slug) / ".scouting"
    for _ in range(120):  # the prefetch lane is still downloading this video's visuals
        if not lock.exists():
            break
        time.sleep(5)
    flagged = stage_images(spec)
    th.join()
    if voice_err:
        raise RuntimeError("voice/prep failed:\n" + voice_err["e"])
    why = quality_gate(spec)
    if why:
        drop_reel(spec_path, why)
        return "declined"
    if flagged:
        progress(slug, "review", detail=f"{len(flagged)} scene(s) need your look on the dashboard")
        log(f"🖼 {slug}: {len(flagged)} scene(s) need your review")
        return "review"
    progress(slug, "images", 1, 1, "all visuals approved — waiting for the render lane")
    log(f"🤖 {slug}: all visuals approved by the Art Director")
    return "finishing"


def stage_anim(spec, sp):
    """Animated explainer: voiceover (parallel, CPU) + Z-Image draws the world and props (cut-outs self-checked) →
    straight to the render lane. No stock search or image review: every visual is drawn to order."""
    import anim_assets
    slug = spec["slug"]
    progress(slug, "images", 0, 1 + len(spec["world"]["props"]), "recording the voiceover + drawing the world")
    voice_err = {}

    def voice():
        r = subprocess.run(mv_cmd() + ["prep", str(sp)], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            voice_err["e"] = (r.stdout + r.stderr)[-1500:]
    th = threading.Thread(target=voice)
    th.start()
    try:
        anim_assets.make(spec, manual=False)
    except RuntimeError as e:  # a prop never cut out cleanly after every redraw
        th.join()
        drop_reel(sp, str(e)[:300])
        return "declined"
    finally:
        th.join()
    if voice_err:
        raise RuntimeError("voice/prep failed:\n" + voice_err["e"])
    progress(slug, "images", 1, 1, "world + props drawn — waiting for the render lane")
    log(f"🎨 {slug}: animated world + {len(spec['world']['props'])} props drawn")
    return "finishing"


def qa_staging(spec, mp4, qa):
    """Animated reels: the placement checker (scripts/anim_check.py) — leftover geometry errors after its auto-repair,
    then the judge looks at every scene's settled frame. Any clearly odd scene marks the reel "check"."""
    import anim_check, make_video
    slug = spec["slug"]
    meta = json.loads((gen_dir(slug) / "world.json").read_text())
    geo = [f"scene {n} {k} {m}" for n, sev, k, m in anim_check.report(spec, make_video.frames_of(spec), meta) if sev == "error"]
    st = anim_check.vision(spec, mp4, ROOT / "projects" / slug) if __import__("agents").available() else []
    bad = [x for x in st if x.get("score") is not None and x["score"] < 7]
    qa["staging"] = st
    qa["issues"] = qa.get("issues", []) + geo + [f"scene {x['scene']} staging {x['score']}/10: {'; '.join(x['problems'])[:140]}" for x in bad]
    if geo or bad:
        qa["pass"] = False
    scored = [x["score"] for x in st if x.get("score") is not None]
    log(f"  📐 staging {slug}: {len(geo)} geometry error(s) · judge {min(scored, default='–')}–{max(scored, default='–')}/10"
        + (f" · odd: {', '.join(str(x['scene']) for x in bad)}" if bad else ""))


def qa_times(slug, dur, n=9):
    """Moments for the QA grid: spread over the reel but each just before a caption group finishes, so the judge sees
    settled captions (a word-by-word reveal sampled mid-way looks like broken text: "MINUTES A")."""
    fr = [0.03 + 0.94 * k / (n - 1) for k in range(n)]
    try:
        groups = json.loads((ROOT / "projects" / slug / "caption_groups.json").read_text())["groups"]
        ends = [g["end"] for g in groups if g.get("end")]
    except (OSError, ValueError, KeyError, TypeError):
        ends = []
    out = []
    for f in fr:
        t = f * dur
        if ends:
            t = min(ends, key=lambda e: abs(e - t)) - 0.05
        out.append(round(min(max(t, 0.1), dur - 0.1), 2))
    return sorted(set(out))


def qa_reel(slug, mp4, title):
    """Final QA of a finished reel: technical checks (black/frozen frames, silences, loudness, length) + the Art
    Director's look at 9 frames. Never blocks delivery — problems are logged, saved in runs.jsonl and raised as a
    health alert so they get fixed before posting."""
    import agents
    r = {"issues": []}
    def ff(vf=None, af=None):
        args = ["ffmpeg", "-nostdin", "-hide_banner", "-i", str(mp4)]
        args += (["-vf", vf, "-an"] if vf else ["-af", af, "-vn"]) + ["-f", "null", "-"]
        return subprocess.run(args, capture_output=True, text=True, timeout=600).stderr
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                               capture_output=True, text=True).stdout.strip() or 0)
    r["seconds"] = round(dur, 1)
    if not 20 <= dur <= 75:
        r["issues"].append(f"length {dur:.0f}s (aim 30–45 s)")
    black = [float(x) for x in re.findall(r"black_duration:([\d.]+)", ff(vf="blackdetect=d=0.6:pix_th=0.08"))]
    if black:
        r["issues"].append(f"{len(black)} black segment(s), longest {max(black):.1f}s")
    frozen = [float(x) for x in re.findall(r"freeze_duration: ([\d.]+)", ff(vf="freezedetect=n=0.001:d=2.5"))]
    if frozen:
        r["issues"].append(f"{len(frozen)} frozen stretch(es), longest {max(frozen):.1f}s")
    silence = [float(x) for x in re.findall(r"silence_duration: ([\d.]+)", ff(af="silencedetect=n=-45dB:d=1.2"))]
    if silence:
        r["issues"].append(f"{len(silence)} silent gap(s), longest {max(silence):.1f}s")
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", ff(af="ebur128"))
    if m:
        r["lufs"] = float(m[-1])
        if not -18 <= r["lufs"] <= -10:
            r["issues"].append(f"loudness {r['lufs']} LUFS (Instagram ≈ -14)")
    grid = mp4.with_suffix(".qa.jpg")
    sel = "+".join(f"eq(n\\,{int(t * 30)})" for t in qa_times(slug, dur))
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(mp4), "-vf",
                    f"fps=30,select='{sel}',scale=360:-2,tile=3x3:padding=6", "-frames:v", "1", "-q:v", "3", str(grid)],
                   capture_output=True, timeout=300)
    if grid.exists() and agents.available():
        v = agents.review_reel(grid, title)
        r.update(ai_score=v.get("score"), ai_problems=v.get("problems"), best_part=v.get("best_part"))
        agents.unload()
    grid.unlink(missing_ok=True)
    r["pass"] = not r["issues"] and (r.get("ai_score") is None or r["ai_score"] >= 7)
    log(f"  🔍 QA {slug}: {'✅ pass' if r['pass'] else '⚠️ check'} · AI {r.get('ai_score')}/10"
        + (f" · {'; '.join(r['issues'])}" if r["issues"] else "")
        + (f" · {'; '.join(r.get('ai_problems') or [])[:200]}" if not r["pass"] and r.get("ai_problems") else ""))
    return r


def requa(slug):
    """Re-run the final QA on a delivered reel and replace the qa block of its latest run report."""
    h = next((x for x in reversed(history()) if x["slug"] == slug), None)
    mp4 = ROOT / h["file"] if h else None
    if not mp4 or not mp4.exists():
        return {"error": "no delivered mp4 for this slug"}
    spec = ROOT / "specs" / f"{slug}.json"
    title = json.loads(spec.read_text()).get("title", slug) if spec.exists() else h.get("title", slug)
    qa = qa_reel(slug, mp4, title)
    with _plock:
        rows = [json.loads(l) for l in RUNS.read_text().splitlines() if l.strip()] if RUNS.exists() else []
        hit = [r for r in rows if r.get("slug") == slug and r.get("outcome") == "done"]
        if hit:
            hit[-1]["qa"] = qa
            tmp = RUNS.with_suffix(".tmp")
            tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
            tmp.replace(RUNS)
    return qa


def quality_gate(spec):
    """After every fallback (licensed photos → web → Fixer retry → AI image; footage → AI clip → still) decide if
    the reel is good enough to make. Returns a reason to DROP it, or None. Bad content hurts the page more than a
    missing post; the Brain learns from the dropped-idea feedback."""
    import agents
    if not agents.available() or settings()["image_review"] != "auto":
        return None  # manual mode: the human decides
    ch = choices(spec["slug"])
    scores = {int(k): v.get("score") for k, v in ch.items() if v.get("by") != "user"}
    known = {i: s for i, s in scores.items() if s is not None}
    if len(known) < max(3, len(scores) // 2):
        return None  # the Art Director couldn't judge enough scenes — let the human review instead
    weak = sorted(i for i, s in known.items() if s < agents.GOOD_ENOUGH)
    first = min(scores) if scores else 0
    if first in weak:
        return f"no good visual for the hook (scene 1 scored {known[first]}/10 after all fallbacks)"
    limit = max(2, -(-len(scores) // 4))  # ~25%+ weak scenes → drop; a single weak non-hook scene goes to review
    if len(weak) >= limit:
        return f"{len(weak)}/{len(scores)} scenes had no good visual after all fallbacks (scenes {', '.join(str(i + 1) for i in weak)})"
    return None


def drop_reel(spec_path, reason):
    """Quality gate said no: record why (the Brain reads it), free the disk, keep the topic out of history."""
    slug = spec_path.stem
    (Q / "declined" / f"{slug}.reason.txt").write_text(f"dropped by quality gate: {reason}\n")
    feedback(slug, "dropped", reason)
    log(f"🗑 dropped {slug}: {reason}")
    progress_done(slug, "dropped", reason=reason)
    for d in (gen_dir(slug), ROOT / "projects" / slug):
        shutil.rmtree(d, ignore_errors=True)


def credits(spec):
    out = []
    ch = choices(spec["slug"])
    for i in review_scenes(spec):
        sel = ch.get("%02d" % i, {}).get("chosen")
        lst = cands(spec["slug"], i)
        c = next((c for c in lst if c["id"] == sel), lst[0] if lst else None)
        if c and c["kind"] == "stock":
            out.append(f"Scene {i}: “{c['title']}” by {c['creator']} — {c['license']} — {c['page']}")
    return out


def _optional(what, fn, *a):
    """Run a nice-to-have step; any error is logged and the reel carries on without it (pause still pauses)."""
    try:
        return fn(*a)
    except InterruptedError:
        raise
    except Exception as e:
        log_error(what, e)
        log(f"⚠ {what} failed ({(str(e).splitlines() or [''])[0][:120]}) — continuing without it")


def finish(spec_path):
    """Phase 2 (after the user approved the images): motion clips → build → render → deliver."""
    spec = json.loads(spec_path.read_text())
    slug = spec["slug"]
    sp = ROOT / "specs" / f"{slug}.json"
    for i in review_scenes(spec):
        if _chosen_blocked(slug, i):  # e.g. a paid/watermarked web image cached before its site was blocked
            redo_scene(spec, i, "its image came from a blocked source")
        ensure_chosen(slug, i)
    spec["image_credits"] = credits(spec)
    spec.setdefault("episode", 1 + sum(1 for h in history() if h.get("genre")))
    sp.write_text(json.dumps(spec, indent=1, ensure_ascii=False))
    log(f"▶ finishing {slug}")
    if not (ROOT / "projects" / slug / "audio_meta.json").exists():
        run_heavy(mv_cmd() + ["prep", str(sp)], timeout=900)
    _optional(f"motion {slug}", gen_motion, spec)  # a broken motion/music step → the reel keeps its stills / stock bed
    _optional(f"music {slug}", gen_music, spec)
    progress(slug, "build", 0, 1, "assembling the composition")
    run_heavy(mv_cmd() + ["build", str(sp)], timeout=900)
    progress(slug, "render", 0, 1, "rendering frames + mixing sound")
    run_heavy(mv_cmd() + ["render", str(sp)], timeout=1800)
    day = OUT / f"{datetime.date.today():%Y-%m-%d}"
    day.mkdir(parents=True, exist_ok=True)
    for ext in (".mp4", ".txt", ".cover.jpg"):
        src = ROOT / "output" / f"{slug}{ext}"
        if src.exists():
            shutil.move(str(src), day / f"{slug}{ext}")
    contact = day / f"{slug}.sheet.jpg"
    progress(slug, "render", 1, 1, "🔍 final QA: checking frames, audio and the look")
    try:
        qa = qa_reel(slug, day / f"{slug}.mp4", spec["title"])
    except Exception as e:
        log_error(f"qa {slug}", e)
        qa = {"error": str(e)[:200]}
    if spec.get("world") and "error" not in qa:
        try:
            qa_staging(spec, day / f"{slug}.mp4", qa)
        except Exception as e:
            log_error(f"staging qa {slug}", e)
    # carousels are made on demand (dashboard button), mainly for proven top performers — not for every reel
    d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(day / f"{slug}.mp4")],
                             capture_output=True, text=True, timeout=60).stdout.strip() or 20)
    sel = "+".join(f"eq(n\\,{int(d * 30 * k)})" for k in (0.05, 0.2, 0.35, 0.5, 0.65, 0.8, 0.97))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(day / f"{slug}.mp4"), "-vf", f"fps=30,select='{sel}',scale=200:-1,tile=7x1",
                    "-frames:v", "1", str(contact)], capture_output=True, timeout=300)
    rows = [l for l in (HIST.read_text().splitlines() if HIST.exists() else [])
            if l.strip() and json.loads(l).get("slug") != slug]  # a re-render replaces the earlier delivery
    rows.append(json.dumps({"slug": slug, "title": spec["title"], "genre": spec["genre"], "date": f"{datetime.date.today()}",
                            "file": str((day / f"{slug}.mp4").relative_to(ROOT)), "seconds": round(d, 1)}))
    tmp = HIST.with_suffix(".tmp")
    tmp.write_text("\n".join(rows) + "\n")
    tmp.replace(HIST)
    for old in OUT.glob(f"*/{slug}.*"):  # same slug delivered on an earlier day (history already points at the new one)
        if old.parent != day:
            shutil.rmtree(old) if old.is_dir() else old.unlink()
    progress_done(slug, "done", seconds=round(d, 1), mb=round((day / f"{slug}.mp4").stat().st_size / 1e6, 1), qa=qa)
    log(f"✓ done {slug} → {day / (slug + '.mp4')} ({d:.1f}s) · trimmed {trim_done(slug) / 1e6:.0f} MB of working files")


# ─────────── janitor: delete a reel's mp4 → all its working data goes too ───────────
KIT_DAYS = 30


def keep_kit(slug):
    """Carousel kit: compressed stills (+ the spec, which stays in specs/) kept KIT_DAYS after a reel is deleted, so a
    carousel can still be made if the posted reel turns out to be a top performer."""
    g = gen_dir(slug)
    stills = sorted(g.glob("[0-9][0-9].png"))
    if not stills or not (ROOT / "specs" / f"{slug}.json").exists():
        return False
    kit = g / "kit"
    kit.mkdir(exist_ok=True)
    for f in stills:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(f), "-vf", "scale='min(1600,iw)':-2",
                        "-q:v", "3", str(kit / f"{f.stem}.jpg")], capture_output=True)
    (kit / "KEEP_UNTIL").write_text(str(datetime.date.today() + datetime.timedelta(days=KIT_DAYS)))
    for f in g.iterdir():
        if f.name != "kit":
            shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink()
    return True


def purge(slug):
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
        return []
    gone = []
    progress_done(slug)
    kit = keep_kit(slug)
    targets = [ROOT / "projects" / slug] + ([] if kit else [gen_dir(slug), ROOT / "specs" / f"{slug}.json"])
    targets += [Q / d / f"{slug}{ext}" for d in ("done", "failed") for ext in (".json", ".errors.txt")]
    targets += (list(OUT.glob(f"*/{slug}.txt")) + list(OUT.glob(f"*/{slug}.sheet.jpg")) + list(OUT.glob(f"*/{slug}.cover.jpg"))
                + list(OUT.glob(f"*/{slug}.carousel")) + list(OUT.glob(f"*/{slug}.carousel.txt"))
                + [ROOT / "output" / f"{slug}.txt", ROOT / "output" / f"{slug}.cover.jpg"])
    for t in targets:
        if t.is_dir():
            shutil.rmtree(t, ignore_errors=True)
            gone.append(t.name + "/")
        elif t.exists():
            t.unlink()
            gone.append(t.name)
    return gone


def trim_done(slug):
    """After a reel is delivered keep only what a re-render needs: the chosen stills/clips (assets/gen/<slug>/NN.*),
    the candidate metadata (credits) and the project's script/audio. Candidate media, render copies and the project's
    image copies (rebuilt from assets/gen by `make_video.py build`) are removed."""
    g = gen_dir(slug)
    freed = 0
    for f in (g / "cand").glob("*"):
        if f.suffix != ".json":
            freed += f.stat().st_size
            f.unlink()
    for d in (ROOT / "projects" / slug / "renders", ROOT / "projects" / slug / "snapshots", ROOT / "projects" / slug / "public"):
        if d.exists():
            freed += sum(x.stat().st_size for x in d.rglob("*") if x.is_file())
            shutil.rmtree(d, ignore_errors=True)
    for f in (g / ".prefetched", g / ".scouting"):
        f.unlink(missing_ok=True)
    return freed


def rotate_logs(limit=5_000_000, keep=3):
    for f in (LOG, ERRLOG, ST / "worker.out", ST / "dashboard.out"):
        if f.exists() and f.stat().st_size > limit:
            for k in range(keep - 1, 0, -1):
                a = f.with_name(f"{f.name}.{k}")
                if a.exists():
                    a.replace(f.with_name(f"{f.name}.{k + 1}"))
            f.replace(f.with_name(f"{f.name}.1"))
            f.touch()


def janitor():
    """For every finished reel whose .mp4 the user deleted, remove its project, images, clips and metadata.
    The history line stays (marked deleted) so the brain never repeats that topic."""
    rotate_logs()
    today = str(datetime.date.today())
    for keep in ROOT.glob("assets/gen/*/kit/KEEP_UNTIL"):
        if keep.read_text().strip() < today:
            slug = keep.parent.parent.name
            shutil.rmtree(keep.parent.parent, ignore_errors=True)
            (ROOT / "specs" / f"{slug}.json").unlink(missing_ok=True)
            log(f"🧹 {slug}: 30-day carousel kit expired → removed")
    if not HIST.exists():
        return 0
    rows = [json.loads(l) for l in HIST.read_text().splitlines() if l.strip()]
    n = 0
    for h in rows:
        if h.get("deleted") or not h.get("file"):
            continue
        f = pathlib.Path(h["file"])
        f = f if f.is_absolute() else ROOT / f
        if f.exists() or (OUT / str(h.get("date", "")) / f"{h['slug']}.mp4").exists():
            continue  # (second check keeps history portable when the project folder moves to another Mac)
        gone = purge(h["slug"])
        h["deleted"] = f"{datetime.date.today()}"
        n += 1
        log(f"🧹 {h['slug']}: reel deleted → removed {len(gone)} item(s) of working data")
    if n:
        tmp = HIST.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(h) + "\n" for h in rows))
        tmp.replace(HIST)
    return n


# user actions from the image review
def choose_image(slug, i, cid):
    lst = cands(slug, i)
    c = next((c for c in lst if c["id"] == cid), None)
    if not c:
        return False
    ch = choices(slug)
    prev = ch.get("%02d" % i, {})
    ch["%02d" % i] = {"chosen": cid, "approved": True, "by": "user", "video": prev.get("video")}
    _save_choices(slug, ch)
    use_still(slug, i, c)
    return True


def approve_image(slug, i, ok=True):
    ch = choices(slug)
    cur = ch.get("%02d" % i, {})
    if not cur.get("chosen"):
        lst = cands(slug, i)
        cur["chosen"] = lst[0]["id"] if lst else None
    cur["approved"] = ok
    cur["by"] = "user"
    ch["%02d" % i] = cur
    _save_choices(slug, ch)


def _save_choices(slug, ch):
    f = gen_dir(slug) / "choices.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(ch, indent=1))
    tmp.replace(f)


def request_image_job(slug, i, kind, text):
    if kind not in ("ai", "stock") or not text.strip():
        return False
    if kind in (pending_jobs(slug).get(int(i)) or []):
        return False  # same request already queued for this scene
    (Q / "jobs" / f"{int(time.time() * 1000)}-{slug}-{i}.json").write_text(
        json.dumps({"slug": slug, "idx": int(i), "type": kind, "prompt" if kind == "ai" else "query": text.strip()}))
    log(f"  🖼 {slug}/{'%02d' % int(i)}: {'new AI image' if kind == 'ai' else 'stock search'} requested")
    return True


def pending_jobs(slug):
    out = {}
    for p in (Q / "jobs").glob(f"*-{slug}-*.json"):
        try:
            j = json.loads(p.read_text())
            out.setdefault(j["idx"], []).append(j["type"])
        except Exception:
            pass
    return out


def images_done(slug, all_ok=False):
    src = Q / "review" / f"{slug}.json"
    if not src.exists():
        return False, "not in image review"
    spec = json.loads(src.read_text())
    if all_ok:
        for i in review_scenes(spec):
            if not choices(slug).get("%02d" % i, {}).get("approved"):
                approve_image(slug, i)
    missing = [i for i in review_scenes(spec) if not choices(slug).get("%02d" % i, {}).get("approved")]
    if missing:
        return False, f"scenes still to approve: {missing}"
    if pending_jobs(slug):
        return False, "wait for the requested images to finish"
    dst = Q / "finishing" / src.name
    shutil.move(str(src), dst)
    os.utime(dst)
    feedback(slug, "images-approved")
    log(f"✅ images approved for {slug} — making the video")
    return True, "ok"


def cancel_video(slug, reason=""):
    for d in ("review", "finishing", "ready"):
        src = Q / d / f"{slug}.json"
        if src.exists():
            shutil.move(str(src), Q / "declined" / src.name)
            (Q / "declined" / f"{slug}.reason.txt").write_text(f"cancelled at {d}: {reason}\n")
            feedback(slug, "cancelled", reason)
            log(f"🚫 cancelled {slug} ({d})")
            progress_done(slug, "cancelled", reason=reason)
            return True
    return False


SCOUT_AHEAD, SCOUT_THREADS = 4, 2


def _claim(lock):
    """Atomically claim a reel for one scout thread; a lock older than 30 min is stale (crashed scout)."""
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime > 1800:
            lock.unlink(missing_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        return False


def _web_done(slug, i, query):
    return any(c.get("provider", "").startswith("web/") and c.get("query") == query for c in cands(slug, i))


def scout(spec):
    """Network-only prep of one approved reel: licensed photos, web photos and stock footage for every real scene."""
    import stock
    slug, g = spec["slug"], gen_dir(spec["slug"])
    todo = review_scenes(spec)
    for k, i in enumerate(todo):
        if PAUSED.exists():
            return False
        progress(slug, "scout", k, len(todo), f"🛰 scene {i + 1}: fetching real photos + footage")
        sc = spec["scenes"][i]
        q = sc.get("stock") or sc.get("broll")
        real = scene_visual(sc) == "real"
        if sc.get("press_media") and not any(c.get("provider", "").startswith("press/") for c in cands(slug, i)):
            save_cands(slug, i, cands(slug, i) + stock.press_media(sc["press_media"], g / "cand", "%02d" % i,
                                                                  sc.get("text", "")))
        if q and real and not any(c["kind"] == "stock" and not c.get("provider", "").startswith("web/") for c in cands(slug, i)):
            add_stock_candidates(slug, i, q)
        if q and real and not _web_done(slug, i, q):
            add_stock_candidates(slug, i, q, n=3, tier="web")
        if (is_video_scene(sc) or real) and (sc.get("broll") or q) and not any(c["kind"] == "video" for c in cands(slug, i)):
            found = stock.search_videos(sc.get("broll") or q, g / "cand", "%02d" % i, n=3 if is_video_scene(sc) else 2)
            save_cands(slug, i, cands(slug, i) + found)
    (g / ".prefetched").write_text(time.strftime("%F %T"))
    progress(slug, step=len(todo), detail="real visuals ready — waiting for the studio lane")
    log(f"  🛰 prefetched real visuals for {slug}")
    return True


def prefetch_loop():
    """Scout lane (network only, SCOUT_THREADS in parallel): fetch real photos, web photos and stock footage for the
    next SCOUT_AHEAD approved reels while the studio lane (FLUX / vision model / LTX / render) works on the current
    one — so the GPU never waits for downloads."""
    while True:
        busy = False
        try:
            if PAUSED.exists():
                time.sleep(10)
                continue
            for p in sorted((Q / "ready").glob("*.json"), key=lambda p: p.stat().st_mtime)[:SCOUT_AHEAD]:
                g = gen_dir(p.stem)
                if (g / ".prefetched").exists():
                    continue
                g.mkdir(parents=True, exist_ok=True)
                if not _claim(g / ".scouting"):
                    continue
                busy = True
                try:
                    scout(json.loads(p.read_text()))
                except FileNotFoundError:
                    pass  # the studio lane took it meanwhile
                finally:
                    (g / ".scouting").unlink(missing_ok=True)
                break
        except Exception as e:
            log(f"prefetch error: {str(e)[:200]}")
            log_error("prefetch", e)
        time.sleep(2 if busy else 20)


def worker():
    PIDF.write_text(str(os.getpid()))
    log("worker started")
    for lock in ROOT.glob("assets/gen/*/.scouting"):  # scouts of a previous worker are gone
        lock.unlink(missing_ok=True)
    with _plock:  # studio-lane progress from a previous worker is stale (the job restarts and re-reports)
        _write_json(PROG, {k: v for k, v in _read_json(PROG, {}).items() if v.get("phase") in ("review",)
                           or (v.get("phase") == "scout" and (gen_dir(k) / ".prefetched").exists())})
    for _ in range(SCOUT_THREADS):
        threading.Thread(target=prefetch_loop, daemon=True).start()

    def bye(*_):
        if current["proc"]:
            try:
                plat.kill_tree(current["proc"].pid)
            except Exception:
                pass
        current["exiting"] = True  # keep producing/<slug>.phase so the next worker resumes the right phase
        log("worker stopped")
        PIDF.unlink(missing_ok=True)
        sys.exit(0)
    signal.signal(signal.SIGTERM, bye)
    for p in (Q / "producing").glob("*.json"):  # recover anything interrupted
        phase = (Q / "producing" / f"{p.stem}.phase")
        back = "finishing" if phase.exists() and phase.read_text().strip() == "finish" else "ready"
        phase.unlink(missing_ok=True)
        shutil.move(str(p), Q / back / p.name)
    oldest = lambda d: sorted((Q / d).glob("*.json"), key=lambda p: p.stat().st_mtime)
    timers = {"j": 0, "i": 0}  # last janitor / insights run
    code0, crashes = _code_sig(), 0
    while True:
        try:
            _beat()
            if _code_sig() != code0 and not any(ROOT.glob("assets/gen/*/.scouting")):
                _reexec()  # the code on disk changed → restart between jobs so old + new modules never mix
            _worker_step(oldest, timers)
            crashes = 0
        except SystemExit:
            raise
        except Exception as e:  # the loop itself must never die — worst case one reel is skipped
            crashes += 1
            log_error("worker loop", e)
            log(f"⚠ worker hiccup ({str(e)[:120]}) — carrying on")
            time.sleep(min(60, 5 * crashes))


def _code_sig():
    return max((f.stat().st_mtime for f in (ROOT / "scripts").glob("*.py")), default=0)


def _beat():
    (ST / "worker.beat").write_text(str(time.time()))


def _reexec():
    log("♻ code updated — worker restarting itself to load it")
    keep_awake(False)
    sys.stdout.flush()
    os.execv(sys.executable, [sys.executable, str(pathlib.Path(__file__).resolve()), "worker"])


def _worker_step(oldest, t):
    """One pass of the worker loop: housekeeping, then at most one review job or one reel phase."""
    if time.time() - t["i"] > 6 * 3600 and (ST / "instagram.json").exists():
        t["i"] = time.time()

        def _sync():
            try:
                import insights
                insights.sync()
            except Exception as e:
                log(f"insights sync error: {str(e)[:200]}")
        threading.Thread(target=_sync, daemon=True).start()  # network — never blocks the studio lane
    if time.time() - t["j"] > 60:
        try:
            janitor()
        except Exception as e:
            log(f"janitor error: {e}")
        t["j"] = time.time()
    if PAUSED.exists():
        keep_awake(False)
        time.sleep(5)
        return
    keep_awake(any(any((Q / d).glob("*.json")) for d in ("jobs", "finishing", "ready")))
    try:
        if run_jobs():  # 1) your image-review requests first
            return
    except InterruptedError:
        log("⏸ paused during an image job — it will rerun")
        return
    fin, rdy = oldest("finishing"), oldest("ready")
    if not fin and not rdy:
        time.sleep(10)
        return
    phase, src = ("finish", fin[0]) if fin else ("stage", rdy[0])  # 2) finish reviewed videos, 3) prepare new ones
    cur = Q / "producing" / src.name
    shutil.move(str(src), cur)
    (Q / "producing" / f"{cur.stem}.phase").write_text(phase)
    try:
        if phase == "stage":
            nxt = stage(cur)
            shutil.move(str(cur), Q / nxt / cur.name)
            os.utime(Q / nxt / cur.name)
        else:
            finish(cur)
            shutil.move(str(cur), Q / "done" / cur.name)
    except InterruptedError:
        shutil.move(str(cur), Q / ("finishing" if phase == "finish" else "ready") / cur.name)
        log(f"⏸ paused during {cur.stem} — will continue from where it left off")
    except Exception as e:
        log_error(f"{phase} {cur.stem}", e)
        tries = _read_json(ST / "retries.json", {})
        first = (str(e).splitlines() or [""])[0][:200]
        if tries.get(cur.stem, 0) < 1:  # transient trouble (network, timeout, memory) → one automatic retry
            tries[cur.stem] = tries.get(cur.stem, 0) + 1
            _write_json(ST / "retries.json", tries)
            back = Q / ("finishing" if phase == "finish" else "ready") / cur.name
            shutil.move(str(cur), back)
            os.utime(back)  # back of the queue: other reels go first, the retry comes later
            log(f"↻ {cur.stem} hit an error ({first}) — retrying once")
        else:
            shutil.move(str(cur), Q / "failed" / cur.name)
            (Q / "failed" / f"{cur.stem}.errors.txt").write_text(str(e)[-4000:])
            progress_done(cur.stem, "failed", phase=phase, error=first)
            log(f"✗ failed {cur.stem}: {first}")
    finally:
        if not current.get("exiting"):
            (Q / "producing" / f"{cur.stem}.phase").unlink(missing_ok=True)


# ─────────────────────────── controls ───────────────────────────
def start_worker():
    if worker_pid():
        return worker_pid()
    logf = open(ST / "worker.out", "a")
    p = subprocess.Popen([PY, str(pathlib.Path(__file__)), "worker"], cwd=ROOT, stdout=logf, stderr=logf,
                         stdin=subprocess.DEVNULL, **plat.detached())
    time.sleep(1.5)
    return p.pid


def status(as_json=False):
    q = {d: sorted(p.stem for p in (Q / d).glob("*.json"))
         for d in ["proposed", "revise", "declined", "ready", "producing", "review", "finishing", "failed", "rejected", "done"]}
    h = history()
    events = LOG.read_text().splitlines()[-8:] if LOG.exists() else []
    ltx = ltx_ready()
    s = {"paused": PAUSED.exists(), "worker_pid": worker_pid(), "queue": q, "videos_made": len(h),
         "recent": h[-5:], "ltx_ready": ltx, "events": events, "pending_ideas": len(q["proposed"]) + len(q["revise"]),
         "max_pending": MAX_PENDING, "dashboard": f"http://127.0.0.1:{DASH_PORT}" if dash_pid() else None}
    if as_json:
        print(json.dumps(s, indent=1))
        return
    print(f"State:  {'⏸ PAUSED' if s['paused'] else '▶ RUNNING'}   worker: {'pid ' + str(s['worker_pid']) if s['worker_pid'] else 'not running'}   video model: {'ready' if ltx else 'not installed yet'}")
    print(f"Ideas:  awaiting approval {len(q['proposed'])} · being revised {len(q['revise'])} · declined {len(q['declined'])}")
    print(f"Queue:  approved {len(q['ready'])} · producing {q['producing'] or '-'} · 🖼 image review {len(q['review'])} · finishing {len(q['finishing'])} · failed {len(q['failed'])} · done {len(q['done'])}")
    print(f"Dashboard: {s['dashboard'] or 'not running (.venv/bin/python scripts/factory.py dashboard)'}")
    print(f"Videos made: {len(h)}")
    for e in events:
        print("  " + e)


def _dir_mb(p):
    try:
        out = subprocess.run(["du", "-sk", str(p)], capture_output=True, text=True, timeout=30).stdout.split()
        return round(int(out[0]) / 1024) if out else 0
    except Exception:
        return None


def health(as_json=False, days=7, quiet=False):
    """Monitoring summary: outcomes, timings, visual sources/quality, motion, errors, stuck jobs, disk — + alerts.
    quiet=True just returns the dict (dashboard)."""
    now = time.time()
    since = datetime.datetime.now() - datetime.timedelta(days=days)
    runs = [json.loads(l) for l in RUNS.read_text().splitlines() if l.strip()] if RUNS.exists() else []
    runs = [r for r in runs if datetime.datetime.fromisoformat(r["ts"]) >= since]
    by = lambda o: [r for r in runs if r["outcome"] == o]
    done = by("done")
    avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None
    phase_avg = {}
    for r in done:
        for ph, sec in (r.get("phase_seconds") or {}).items():
            phase_avg.setdefault(ph, []).append(sec)
    events = LOG.read_text().splitlines()[-4000:] if LOG.exists() else []
    recent = [e for e in events if e[:19] >= since.strftime("%Y-%m-%d %H:%M:%S")]
    hits = {}
    for e in recent:
        m = re.search(r"\s(stock|web|b-roll) \S+ “[^”]*”: (\d+) (?:photo|clip)", e)
        if m:
            k = hits.setdefault(m.group(1), [0, 0])
            k[0] += 1
            k[1] += int(m.group(2)) > 0
    timeouts = sum("Art Director timed out" in e for e in recent)
    prog = _read_json(PROG, {})
    stuck = [s for s, p in prog.items() if p.get("phase") not in ("review", "scout") and now - p.get("updated", now) > 45 * 60
             and (Q / "producing" / f"{s}.json").exists()]
    q = {d: len(list((Q / d).glob("*.json"))) for d in ("proposed", "ready", "review", "finishing", "failed")}
    last_err = []
    if ERRLOG.exists():
        last_err = [l for l in ERRLOG.read_text().splitlines() if l.startswith("=====")][-5:]
    disk = {k: _dir_mb(ROOT / k) for k in ("output", "projects", "assets/gen", ".models")}
    free_gb = round(shutil.disk_usage(ROOT).free / 1e9)
    h = {"window_days": days, "worker": bool(worker_pid()), "paused": PAUSED.exists(),
         "outcomes": {o: len(by(o)) for o in ("done", "dropped", "failed", "cancelled")},
         "avg_minutes_per_reel": avg([r["minutes"] for r in done if r.get("minutes")]),
         "avg_phase_seconds": {k: avg(v) for k, v in phase_avg.items()},
         "avg_score": avg([r["avg_score"] for r in done if r.get("avg_score") is not None]),
         "real_share": avg([r["real"] / r["scenes"] for r in done if r.get("scenes")]),
         "moving_share": avg([r["moving"] / r["scenes"] for r in done if r.get("scenes")]),
         "source_hit_rate": {k: f"{v[1]}/{v[0]}" for k, v in hits.items()},
         "judge_timeouts": timeouts, "stuck": stuck, "queue": q, "recent_errors": last_err,
         "disk_mb": disk, "free_gb": free_gb,
         "drop_reasons": [r.get("reason") for r in by("dropped")][-5:]}
    alerts = []
    if not h["worker"] and not h["paused"]:
        alerts.append("worker is not running — run resume")
    if stuck:
        alerts.append(f"no progress for 45+ min: {', '.join(stuck)}")
    if q["failed"]:
        alerts.append(f"{q['failed']} reel(s) in failed/ — see errors.log")
    for k, v in hits.items():
        if v[0] >= 5 and v[1] == 0:
            alerts.append(f"{k} search returned nothing {v[0]} times in a row — source broken?")
    if timeouts >= 5:
        alerts.append(f"Art Director timed out {timeouts}× — Ollama overloaded?")
    if runs and len(by("dropped")) > max(2, len(runs) // 3):
        alerts.append("many reels dropped by the quality gate — ideas may be too hard to illustrate")
    latest = {r["slug"]: r for r in done}  # a re-render / requa supersedes older reports; deleted reels don't count
    live = {h["slug"] for h in history() if (ROOT / h.get("file", "-")).exists()}
    bad_qa = [s for s, r in latest.items() if s in live and (r.get("qa") or {}).get("pass") is False]
    if bad_qa:
        alerts.append(f"final QA flagged {len(bad_qa)} reel(s) — check before posting: {', '.join(bad_qa[-4:])}")
    if free_gb < 25:
        alerts.append(f"only {free_gb} GB disk free")
    if q["ready"] == 0 and q["proposed"] == 0:
        alerts.append("nothing approved or proposed — the Brain may not be running")
    h["alerts"] = alerts
    if quiet:
        return h
    if as_json:
        print(json.dumps(h, indent=1, ensure_ascii=False))
        return h
    print(f"Health (last {days} days)  worker: {'on' if h['worker'] else 'OFF'}{'  ⏸ paused' if h['paused'] else ''}")
    print(f"  reels: {h['outcomes']}  · avg {h['avg_minutes_per_reel']} min/reel · avg score {h['avg_score']}")
    print(f"  real-photo share {h['real_share']} · moving-scene share {h['moving_share']} · judge timeouts {timeouts}")
    print(f"  phase avg (s): {h['avg_phase_seconds']}")
    print(f"  source hit rate: {h['source_hit_rate']}")
    print(f"  queue: {q} · disk MB {disk} · free {free_gb} GB")
    for r in h["drop_reasons"]:
        print(f"  dropped: {r}")
    for e in last_err:
        print(f"  error: {e.strip('= ')}")
    print("  ✅ no alerts" if not alerts else "\n".join(f"  ⚠️ {a}" for a in alerts))
    return h


def stop():
    PAUSED.write_text(datetime.datetime.now().isoformat())
    log("⏸ STOP requested")
    print("⏸ Factory paused. Current heavy step is being stopped and its video will resume later.")


def dash_pid():
    return _alive(DASH_PIDF, "dashboard.py")


STALL_S = 3 * 3600  # no heartbeat this long = frozen (every heavy job beats every 5 s; the longest timeout is 2 h)


def _unstick(pid):
    """A frozen worker: kill it and skip the reel it was stuck on (second freeze) so the queue keeps moving."""
    try:
        plat.kill_tree(int(pid))
    except Exception:
        pass
    PIDF.unlink(missing_ok=True)
    tries = _read_json(ST / "retries.json", {})
    for p in list((Q / "producing").glob("*.json")):
        if tries.get(p.stem, 0) >= 1:
            (Q / "producing" / f"{p.stem}.phase").unlink(missing_ok=True)
            shutil.move(str(p), Q / "failed" / p.name)
            (Q / "failed" / f"{p.stem}.errors.txt").write_text("the worker froze on this reel twice — skipped")
            progress_done(p.stem, "failed", error="froze twice — skipped")
            log(f"✗ skipped {p.stem}: the worker froze on it twice")
        else:
            tries[p.stem] = tries.get(p.stem, 0) + 1
            log(f"🐕 worker froze on {p.stem} — restarting, it gets one more try")
    _write_json(ST / "retries.json", tries)


def watchdog():
    """Run every few minutes by launchd (`factory.py install-watchdog`): brings the dashboard, Ollama (Art Director)
    and the worker back after a crash, reboot or log-in, so the factory keeps producing for days unattended.
    It never un-pauses: a paused worker just idles (the PAUSED flag is only cleared by Resume)."""
    fixed = []
    if not dash_pid():
        start_dashboard()
        fixed.append("dashboard")
    try:
        import agents
        if not agents.available():
            start_ollama()
            for _ in range(12):
                time.sleep(5)
                if agents.available():
                    break
            fixed.append("ollama")
    except Exception as e:
        log(f"🐕 watchdog: Ollama check failed: {e}")
    pid, beat = worker_pid(), ST / "worker.beat"
    if pid and beat.exists() and time.time() - beat.stat().st_mtime > STALL_S:
        _unstick(pid)
        fixed.append("worker (was frozen)")
    if not worker_pid():
        start_worker()
        fixed.append("worker")
    if fixed:
        log(f"🐕 watchdog restarted: {', '.join(fixed)}" + (" (factory is paused — worker idles)" if PAUSED.exists() else ""))


def start_ollama():
    """Start the local Ollama server (the Art Director's model runtime) if it isn't running."""
    if plat.IS_MAC:
        subprocess.run(["open", "-ga", "Ollama"], capture_output=True, timeout=30)
        return
    exe = shutil.which("ollama")
    if plat.IS_WIN and not exe:
        exe = str(pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe")
    if exe and pathlib.Path(exe).exists():
        subprocess.Popen([exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         **plat.detached())


LAUNCH_LABEL = "ai.contentfactory.watchdog"
LEGACY_LABELS = ("ai.whatthef.factory-watchdog",)  # older installs — removed when the watchdog is (re)installed
WIN_TASK = "Content Factory Watchdog"


def install_watchdog():
    """Every 5 min (and after log-in): launchd on macOS, Task Scheduler on Windows, cron on Linux."""
    if plat.IS_WIN:
        pyw = plat.venv_bin(ROOT / ".venv", "pythonw")  # no console window flashing every 5 minutes
        cmd = f'"{pyw if pyw.exists() else PY}" "{pathlib.Path(__file__).resolve()}" watchdog'
        r = subprocess.run(["schtasks", "/Create", "/F", "/SC", "MINUTE", "/MO", "5", "/TN", WIN_TASK, "/TR", cmd],
                           capture_output=True, text=True)
        print(f"🐕 watchdog {'installed' if r.returncode == 0 else 'FAILED: ' + (r.stderr or r.stdout).strip()}"
              f" (Task Scheduler → “{WIN_TASK}”)")
        return
    if not plat.IS_MAC:
        line = f"*/5 * * * * cd '{ROOT}' && '{PY}' scripts/factory.py watchdog >> '{ST / 'watchdog.out'}' 2>&1"
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
        keep = [l for l in cur.splitlines() if "factory.py watchdog" not in l]
        r = subprocess.run(["crontab", "-"], input="\n".join(keep + [line]) + "\n", text=True, capture_output=True)
        print(f"🐕 watchdog {'installed (cron)' if r.returncode == 0 else 'FAILED: ' + r.stderr.strip()}")
        return
    plist = pathlib.Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_LABEL}.plist"
    path = ":".join(["/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin", str(pathlib.Path.home() / ".local/bin"),
                     "/usr/bin", "/bin", "/usr/sbin", "/sbin"])
    plist.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{LAUNCH_LABEL}</string>
  <key>ProgramArguments</key><array><string>{PY}</string><string>{pathlib.Path(__file__).resolve()}</string><string>watchdog</string></array>
  <key>WorkingDirectory</key><string>{ROOT}</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>{path}</string><key>LANG</key><string>en_US.UTF-8</string></dict>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>300</integer>
  <key>AbandonProcessGroup</key><true/>
  <key>StandardOutPath</key><string>{ST / "watchdog.out"}</string>
  <key>StandardErrorPath</key><string>{ST / "watchdog.out"}</string>
</dict></plist>
""")
    uid = os.getuid()
    for old in LEGACY_LABELS:
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{old}"], capture_output=True)
        (plist.parent / f"{old}.plist").unlink(missing_ok=True)
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LAUNCH_LABEL}"], capture_output=True)
    r = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist)], capture_output=True, text=True)
    print(f"🐕 watchdog {'installed' if r.returncode == 0 else 'FAILED: ' + r.stderr.strip()} ({plist})")


def uninstall_watchdog():
    if plat.IS_WIN:
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", WIN_TASK], capture_output=True)
        print("🐕 watchdog removed")
        return
    if not plat.IS_MAC:
        cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
        subprocess.run(["crontab", "-"], input="\n".join(l for l in cur.splitlines() if "factory.py watchdog" not in l)
                       + "\n", text=True)
        print("🐕 watchdog removed")
        return
    for label in (LAUNCH_LABEL,) + LEGACY_LABELS:
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{label}"], capture_output=True)
        (pathlib.Path.home() / "Library" / "LaunchAgents" / f"{label}.plist").unlink(missing_ok=True)
    print("🐕 watchdog removed")


def start_dashboard():
    if dash_pid():
        return dash_pid()
    logf = open(ST / "dashboard.out", "a")
    p = subprocess.Popen([PY, str(ROOT / "scripts" / "dashboard.py")], cwd=ROOT, stdout=logf, stderr=logf,
                         stdin=subprocess.DEVNULL, **plat.detached())
    time.sleep(1.5)
    return p.pid


def resume():
    PAUSED.unlink(missing_ok=True)
    start_dashboard()
    pid = start_worker()
    log("▶ RESUME requested")
    print(f"▶ Factory running (worker pid {pid}).")


GENRES_FILE = F / "brain" / "genres.json"
GENRE_IDEAS = F / "brain" / "GENRE_IDEAS.json"


def genres(enabled_only=False):
    """Live genre list (the owner can switch genres on/off on the dashboard)."""
    gl = _read_json(GENRES_FILE, [])
    return [g for g in gl if g.get("enabled", True)] if enabled_only else gl


def set_genre_enabled(gid, on):
    gl = genres()
    if not any(g["id"] == gid for g in gl):
        return False
    for g in gl:
        if g["id"] == gid:
            g["enabled"] = bool(on)
    if not any(g.get("enabled", True) for g in gl):
        return False  # never switch everything off
    _write_json(GENRES_FILE, gl)
    log(f"🎯 genre {gid} switched {'ON' if on else 'OFF'}")
    return True


def decide_genre_idea(idea_id, approve):
    """Owner approves a suggested genre → it joins genres.json (enabled); or rejects it."""
    d = _read_json(GENRE_IDEAS, {"ideas": []})
    idea = next((x for x in d.get("ideas", []) if x.get("id") == idea_id), None)
    if not idea or idea.get("status") not in (None, "suggested"):
        return False, "Idea not found or already decided"
    idea["status"] = "approved" if approve else "rejected"
    idea["decided"] = datetime.datetime.now().isoformat(timespec="seconds")
    if approve:
        gl = genres()
        if not any(g["id"] == idea_id for g in gl):
            gl.append({"id": idea_id, "name": idea.get("name", idea_id), "examples": idea.get("examples", ""),
                       "theme": idea.get("theme", "dark"), "pillar": idea.get("pillar", "wildcard"), "enabled": True})
            _write_json(GENRES_FILE, gl)
    _write_json(GENRE_IDEAS, d)
    log(f"🎯 genre idea {idea_id} {'approved → now an active genre' if approve else 'rejected'}")
    return True, ("Genre added — new ideas can use it now" if approve else "Genre idea rejected")


def make_carousel(slug):
    """On demand (owner's button / best performers): build the carousel twin of a finished reel."""
    import carousel
    mp4 = next(OUT.glob(f"*/{slug}.mp4"), None)
    h = next((x for x in reversed(history()) if x.get("slug") == slug), {})
    day = mp4.parent if mp4 else OUT / str(h.get("date", datetime.date.today()))
    sp = ROOT / "specs" / f"{slug}.json"
    if not sp.exists() or not gen_dir(slug).exists():
        return False, "No pictures/spec left for this reel (carousel kits are kept 30 days after deleting a reel)"
    day.mkdir(parents=True, exist_ok=True)
    slides = carousel.build(json.loads(sp.read_text()), gen_dir(slug), day)
    log(f"  🎠 {slug}: carousel with {len(slides)} slides (on demand)")
    return True, f"Carousel ready ({len(slides)} slides)"


def next_genres(n):
    print(json.dumps(genre_order(n), indent=1))


def _brand_name():
    import brandkit
    b = brandkit.load()
    return f"{b['name']} ({b['handle']})"


def genre_order(n):
    """Genres in the order the brand needs them: the pillar furthest below its target share (brand.json) first,
    then the least-recently-used genre inside it."""
    import brandkit
    brand = brandkit.load()
    targets = brand.get("pillars", {})
    recent = (history() + [json.loads(p.read_text()) for d in ["ready", "proposed", "revise", "review", "finishing"]
                           for p in (Q / d).glob("*.json")])[-20:]
    GENRES = genres(enabled_only=True)
    gid = {g["id"]: g for g in genres()}
    counts = {}
    for h in recent:
        pl = gid.get(h.get("genre"), {}).get("pillar", "wildcard")
        counts[pl] = counts.get(pl, 0) + 1
    total = max(1, len(recent))
    deficit = {pl: targets.get(pl, 0.1) - counts.get(pl, 0) / total for pl in set(g.get("pillar", "wildcard") for g in GENRES)}
    used = {h.get("genre"): k for k, h in enumerate(recent)}
    order = sorted(GENRES, key=lambda g: (-deficit.get(g.get("pillar", "wildcard"), 0), used.get(g["id"], -1)))
    return [dict(g, pillar_deficit=round(deficit.get(g.get("pillar", "wildcard"), 0), 2)) for g in order[:n]]


# ─────────────────── ideas from ChatGPT (or any chatbot) — works without Copilot ───────────────────
GPT_PROMPT = F / "state" / "chatgpt-prompt.txt"
GPT_REPORT = F / "state" / "chatgpt-import.txt"
_INTERNAL = {"image_credits", "episode", "origin"}


def _brain_section(prefix, stop_at=None):
    txt = (F / "brain" / "BRAIN.md").read_text()
    m = re.search(rf"^## {re.escape(prefix)}.*?(?=^## |\Z)", txt, re.S | re.M)
    out = m.group(0).strip() if m else ""
    return out.split(stop_at)[0].strip() if stop_at and stop_at in out else out


def _example_spec():
    """The newest finished footage-reel spec that has every field the validator wants (a real, current example)."""
    cands = [p for d in ["done", "ready", "proposed"]
             for p in sorted((Q / d).glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)]
    for p in cands:
        try:
            s = json.loads(p.read_text())
        except Exception:
            continue
        if s.get("keywords") and s.get("share_line") and not s.get("world") and s.get("genre") != "mythology" \
                and not any(k.startswith("_") for k in s):
            return {k: v for k, v in s.items() if k not in _INTERNAL}
    return json.loads((F / "brain" / "example-spec.json").read_text())


def chatgpt_prompt(n=10):
    """A self-contained prompt: paste into ChatGPT, paste its answer back with `factory.py import` or the dashboard."""
    n = max(1, min(int(n), 15))
    order = genre_order(60)
    gl = "\n".join(f"- {g['id']}: {g.get('name', '')} — e.g. {g.get('examples', '')}" for g in order)
    titles = [t["title"] for t in known_titles()][-200:]
    declined = []
    if FEEDBACK.exists():
        for l in FEEDBACK.read_text().splitlines()[-200:]:
            try:
                r = json.loads(l)
            except Exception:
                continue
            if r.get("action") == "declined" and r.get("note"):
                declined.append(f"- {r.get('title', r['slug'])}: {r['note']}")
    revs = []
    for p in sorted((Q / "revise").glob("*.json")):
        note = (Q / "revise" / f"{p.stem}.note.txt")
        revs.append(f"Owner's change request: {note.read_text().strip() if note.exists() else '(none)'}\n"
                    f"Current spec (keep the same slug):\n{p.read_text().strip()}")
    sections = [_brain_section("1. Showrunner"), _brain_section("2. Researcher"), _brain_section("3. Writer")]
    if any(g["id"] == "mythology" for g in order):
        sections.append(_brain_section("3a. Mythology"))
    sections.append(_brain_section("4. QA editor", stop_at="Then:"))
    playbook = "\n\n".join(s for s in sections if s)
    parts = [f"""You are the idea writer for "{_brand_name()}", a faceless Instagram Reels page of mind-blowing, TRUE fact videos
(25–40 seconds, real photos/footage + AI images, a narrator voice, on-screen text). A local program turns each idea you write
into a finished video automatically, so every idea must be a complete, valid JSON "spec" that follows the rules below exactly.

YOUR TASK
1. Use web search. Pick {n} fresh, different topics (spread them over the genres at the TOP of the genre list).
2. Verify every fact with at least 2 reputable sources (university, government, museum, encyclopedia, journal, serious
   science journalism) and put their real, working URLs in "sources". Never invent a URL, a number or a quote.
3. Write one spec per topic following the PLAYBOOK, the HARD LIMITS and the EXAMPLE.
4. Check every spec against the HARD LIMITS (count words!) before you answer.

ANSWER FORMAT — very important
Reply with ONE ```json code block that contains a JSON array of {n} spec objects, and nothing else
(no explanations before or after). Plain JSON: double quotes, no comments, no trailing commas.

HARD LIMITS (the program rejects a spec that breaks any of them)
- slug: lowercase-kebab-case, unique, describes the topic. title: short and hooky.
- genre: exactly one id from the GENRE LIST. format: one of {sorted(FORMATS)}.
- pitch: 10–70 words (why people will stop scrolling and share it). theme: one of {sorted(THEMES)}.
- accent: "#RRGGBB" colour. voice: "am_michael". speed: 0.95. kicker: 1–3 words in CAPS (e.g. "NATURE FACTS").
- music: a short mood prompt for an AI composer. music_file: one of {sorted(p.stem for p in MUSIC.glob('*.mp3'))}.
- scenes: 6–10 objects; scene 0 is the hook. Total of all "vo" + cta "vo" = 55–110 words.
  - text: 1–6 words shown on screen (Title Case). hi: ONE word that appears in text.
  - vo: 3–18 words the narrator says (spell numbers as words when natural).
  - img: an AI image prompt of at most 25 words that MUST end with "no text"; one clear subject; no diagrams, maps,
    charts, labels, split screens, logos, brands or real people's faces.
  - stock: optional 1–8 word stock-PHOTO search for real things (e.g. "greenland shark swimming").
  - broll: optional 1–6 word stock-FOOTAGE search, subject noun first (e.g. "flamingo walking in water").
  - layout: optional, one of hook, photo, video, trio, countdown, answer, letter. 1–3 scenes MUST have "layout": "video"
    (each with img + broll + "motion"). At most 4 scenes may have "motion" (subtle movement of what is in the image).
  - cite: optional short source tag shown on screen, 3–52 characters (e.g. "NASA · 2023").
  - At most ONE of map / chart / scale / timeline per scene, exactly as described in the PLAYBOOK; such scenes need layout
    hook/photo/video (or none). Chart bar labels ≤ 28 characters.
- cta (recommended): {{"text": "≤6 words", "vo": "a question that invites comments", "img": 0}}.
- caption: first line ≤ 125 characters, contains one of the keywords word-for-word, no hashtags.
- keywords: 3–6 Instagram search words (subject name first). share_line: 3–14 words, "Send this to …".
- hashtags: 3–5, without "#". sources: at least 2 http(s) URLs. alt_text: 1–2 plain sentences.
- Do NOT make animated/cartoon reels (no "world", "why_animated" or "props" fields), no "press_media", no "robot".
- Never reuse a topic from the ALREADY MADE list, even with a different title.

GENRE LIST (id: description) — the ones at the top are needed most right now
{gl}

ALREADY MADE OR WAITING (do not repeat these topics)
""" + "\n".join(f"- {t}" for t in titles)]
    if declined:
        parts.append("\nTHE OWNER DECLINED THESE IDEAS — learn from the reasons, avoid similar ones\n" + "\n".join(declined[-25:]))
    if revs:
        parts.append("\nALSO REWRITE THESE IDEAS the owner asked to change (include the rewritten specs in your array, "
                     "same slug):\n\n" + "\n\n".join(revs))
    parts.append("\nPLAYBOOK (written for our in-house AI — ignore shell commands and file paths in it, you cannot run them; "
                 "the lists you need are above)\n\n" + playbook)
    parts.append("\nEXAMPLE OF ONE VALID SPEC (a different topic — copy the structure, not the content)\n```json\n"
                 + json.dumps(_example_spec(), indent=1, ensure_ascii=False) + "\n```")
    parts.append(f"\nNow research and write {n} new specs. Remember: answer with only ONE ```json code block containing the array.")
    text = "\n".join(parts)
    GPT_PROMPT.write_text(text)
    return text


def _json_chunks(text):
    """Every JSON value in a chatbot answer: code blocks first, else the outermost [...] / {...}."""
    blocks = re.findall(r"```(?:json|JSON)?\s*(.*?)```", text, re.S) or [text]
    out = []
    for b in blocks:
        b = b.strip().replace("\u201c", '"').replace("\u201d", '"')
        try:
            out.append(json.loads(b))
            continue
        except Exception:
            pass
        dec = json.JSONDecoder()
        i = 0
        while i < len(b):
            j = min([k for k in (b.find("[", i), b.find("{", i)) if k >= 0], default=-1)
            if j < 0:
                break
            try:
                val, end = dec.raw_decode(b, j)
                out.append(val)
                i = end
            except Exception:
                i = j + 1
    return out


def import_ideas(text):
    """Add specs pasted from ChatGPT: each goes through the normal validator (→ proposed/ or rejected/).
    Returns (results, report) — results = [{slug, title, ok, errors}]."""
    specs = []
    for v in _json_chunks(text or ""):
        if isinstance(v, dict) and isinstance(v.get("ideas") or v.get("specs"), list):
            v = v.get("ideas") or v.get("specs")
        specs += [s for s in (v if isinstance(v, list) else [v]) if isinstance(s, dict)]
    results = []
    if not specs:
        report = ("✗ No ideas found in what you pasted. Paste ChatGPT's whole answer — it must contain a ```json block "
                  "with an array of ideas.")
        GPT_REPORT.write_text(report + "\n")
        return results, report
    (Q / "inbox").mkdir(parents=True, exist_ok=True)
    for s in specs:
        slug = str(s.get("slug") or "").strip().lower()
        if not slug and s.get("title"):
            slug = re.sub(r"[^a-z0-9]+", "-", str(s["title"]).lower()).strip("-")[:60]
        slug = slug or f"chatgpt-idea-{int(time.time())}"
        s["slug"] = slug
        s.setdefault("voice", "am_michael")
        s["origin"] = "chatgpt"
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug):
            results.append(dict(slug=slug, title=s.get("title", ""), ok=False, errors=["slug must be kebab-case"]))
            continue
        p = Q / "inbox" / f"{slug}.json"
        p.write_text(json.dumps(s, indent=1, ensure_ascii=False))
        ok, errs = validate_file(p)
        results.append(dict(slug=slug, title=s.get("title", ""), ok=ok, errors=errs))
    good = [r for r in results if r["ok"]]
    bad = [r for r in results if not r["ok"]]
    lines = [f"{len(good)} of {len(results)} idea(s) added to Ideas awaiting approval."]
    lines += [f"✓ {r['title'] or r['slug']}" for r in good]
    if bad:
        lines += ["", "Rejected — copy everything below and paste it back into ChatGPT:", "",
                  "Some specs broke the rules. Fix ONLY these (for 'topic too close' or 'slug already used' pick a "
                  "completely different topic) and reply again with one ```json code block containing the corrected array:"]
        for r in bad:
            lines.append(f"- {r['slug']}: " + "; ".join(r["errors"]))
    report = "\n".join(lines)
    GPT_REPORT.write_text(report + "\n")
    log(f"🤖 ChatGPT import: {len(good)} proposed, {len(bad)} rejected")
    return results, report


if __name__ == "__main__":
    a = sys.argv[1:] or ["status"]
    c = a[0]
    if c == "status":
        status("--json" in a)
    elif c == "stop":
        stop()
    elif c == "resume":
        resume()
    elif c == "watchdog":
        watchdog()
    elif c in ("profile", "doctor"):
        if c == "profile" and len(a) > 1:
            engines.save_profile(tier=a[1], engine=a[2] if len(a) > 2 else None)
            print(f"✓ hardware tier set to {a[1]} — download its models with: python scripts/get_models.py --tier {a[1]}")
        d = engines.describe()
        print(f"Tier: {d['tier']} ({d['label']}) · engine {d['engine']}{' · ' + d['backend'] if d.get('backend') else ''}"
              f"{'' if d['saved'] else ' (auto)'}\n  {d['about']}\n"
              f"Recommended for this computer: {d['recommended']} — {d['why']}\nArt Director model: {d['vlm']}")
        for k, v in d["features"].items():
            print(f"  {'✅' if v and v != 'none installed' else '❌'} {k}" + (f": {v}" if isinstance(v, str) else ""))
        if c == "doctor":
            for tool in ("ffmpeg", "node", plat.NPX, "ollama", "git"):
                print(f"  {'✅' if shutil.which(tool) else '❌'} {tool}")
            print("  missing models? run: python scripts/get_models.py --check")
    elif c == "install-watchdog":
        install_watchdog()
    elif c == "uninstall-watchdog":
        uninstall_watchdog()
    elif c == "validate":
        sys.exit(cmd_validate(a[1]))
    elif c == "next-genres":
        next_genres(int(a[1]) if len(a) > 1 else 2)
    elif c == "chatgpt-prompt":
        chatgpt_prompt(int(a[1]) if len(a) > 1 and a[1].isdigit() else 10)
        print(GPT_PROMPT.read_text())
        print(f"\n(saved to {GPT_PROMPT.relative_to(ROOT)} — paste it into ChatGPT, then: factory.py import <answer-file>)",
              file=sys.stderr)
    elif c == "import":
        src = a[1] if len(a) > 1 else "-"
        print(import_ideas(sys.stdin.read() if src == "-" else pathlib.Path(src).read_text())[1])
    elif c == "history":
        for h in history()[-int(a[1] if len(a) > 1 else 40):]:
            print(f"{h['date']}  [{h['genre']}]  {h['title']}")
    elif c == "music":
        for p in sorted(MUSIC.glob("*.mp3")):
            print(p.stem)
    elif c == "proposals":
        ps = proposals()
        print(f"{len(ps)} idea(s) awaiting approval" + (":" if ps else "."))
        for sp in ps:
            print(f"- {sp['slug']}: {sp['title']}  [{sp['genre']} · {sp['format']} · ~{est_seconds(sp):.0f}s]  — {sp['pitch']}")
        for p in sorted((Q / "revise").glob("*.json")):
            print(f"- (being revised) {p.stem}: {(Q / 'revise' / (p.stem + '.note.txt')).read_text().strip()}")
    elif c == "show":
        p = next((Q / d / f"{a[1]}.json" for d in ["proposed", "revise", "ready", "producing", "done", "declined"]
                  if (Q / d / f"{a[1]}.json").exists()), None)
        show(json.loads(p.read_text())) if p else print("not found")
    elif c == "approve":
        ok = approve(a[1:])
        print(f"✅ approved {len(ok)}: {', '.join(ok)}" if ok else "nothing approved")
        if ok and PAUSED.exists():
            print("ℹ️  Factory is paused — say resume to start production.")
    elif c == "decline":
        print("🚫 declined" if decline(a[1], " ".join(a[2:])) else "✗ not awaiting approval")
    elif c == "revise":
        print("✏️  sent back to the brain" if request_revision(a[1], " ".join(a[2:])) else "✗ not awaiting approval (or empty note)")
    elif c == "feedback":
        rows = [json.loads(l) for l in FEEDBACK.read_text().splitlines()] if FEEDBACK.exists() else []
        for r in rows[-int(a[1] if len(a) > 1 else 30):]:
            print(f"{r['time']}  {r['action']:<9} [{r['genre']}/{r['format']}] {r['title']}" + (f"  — {r['note']}" if r['note'] else ""))
    elif c == "review":
        for p in sorted((Q / "review").glob("*.json")):
            sp = json.loads(p.read_text())
            ch = choices(sp["slug"])
            ok = sum(1 for i in review_scenes(sp) if ch.get("%02d" % i, {}).get("approved"))
            print(f"- {sp['slug']}: {sp['title']} — {ok}/{len(review_scenes(sp))} images approved")
    elif c == "images-ok":
        ok, msg = images_done(a[1], all_ok=True)
        print("✅ images approved — the video will be made" if ok else f"✗ {msg}")
    elif c == "cancel":
        print("🚫 cancelled" if cancel_video(a[1], " ".join(a[2:])) else "✗ not found")
    elif c == "insights":
        import insights
        insights.report()
    elif c == "genres":
        for g in genres():
            print(f"{'ON ' if g.get('enabled', True) else 'OFF'} {g['id']:22} {g.get('pillar', ''):18} {g.get('name', '')}")
    elif c == "genre" and len(a) == 3 and a[1] in ("on", "off"):
        print("ok" if set_genre_enabled(a[2], a[1] == "on") else "unknown genre (or it would switch all off)")
    elif c == "carousel" and len(a) == 2:
        print(make_carousel(a[1])[1])
    elif c == "requa" and len(a) >= 2:
        for slug in a[1:]:
            print(slug, json.dumps(requa(slug), ensure_ascii=False))
    elif c == "health":
        health("--json" in a, int(next((x for x in a[1:] if x.isdigit()), 7)))
    elif c == "cleanup":
        print(f"🧹 cleaned {janitor()} deleted reel(s)")
    elif c == "brand":
        import brandkit
        if len(a) >= 3:
            b = brandkit.set_brand(a[1], a[2], a[3] if len(a) > 3 else None, a[4] if len(a) > 4 else None)
            print(f"✓ brand set: {b['name']} {b['handle']} · colour {b['accent']} · series tag “{b['series_tag']}”\n"
                  f"  initials logos drawn in assets/brand/ — replace mark.png / badge.png / logo.png with your own art")
        else:
            b = brandkit.load()
            print(json.dumps(b, indent=1, ensure_ascii=False))
            if brandkit.is_default():
                print('\n⚠ still the placeholder brand — run: factory.py brand "My Page" "@my.handle"')
    elif c == "set":
        set_setting(a[1], a[2])
        print(settings())
    elif c == "dashboard":
        pid = start_dashboard()
        print(f"Dashboard running (pid {pid}): http://127.0.0.1:{DASH_PORT}")
    elif c == "worker":
        worker()
    else:
        print(__doc__)
