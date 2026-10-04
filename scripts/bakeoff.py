"""Model bake-off: test candidate upgrades on OUR content before switching (results in bakeoff/, not committed).

  python scripts/bakeoff.py images   # FLUX.1 schnell vs Z-Image Turbo vs FLUX.2 Klein 4B on 8 past prompts
  python scripts/bakeoff.py ltx      # production LTX vs a challenger (LTX_VARIANTS) on 3 past scene images
  python scripts/bakeoff.py judge    # qwen3-vl:8b vs qwen3.5:9b on right-vs-wrong scene pairs
  python scripts/bakeoff.py judge_wm # does the judge SEE watermarks? clean vs stamped stills, 384 vs 768 px
  python scripts/bakeoff.py voice    # same script: Kokoro vs newer TTS → listen and pick
  python scripts/bakeoff.py report   # print the summary table

Every heavy step takes the factory's heavy-job lock, so it never runs at the same time as production renders.
"""
import json, pathlib, random, re, subprocess, sys, time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import agents, factory  # noqa: E402

ROOT = factory.ROOT
OUT = ROOT / "bakeoff"
RES = OUT / "results.json"
MB = ROOT / ".models" / "bakeoff"
W, H = "640", "1136"  # production FLUX size
SEEDS = ["11", "22"]

PROMPTS = [  # (slug, scene index) — varied: animals, macro, hands, science illustration, space, underwater, objects
    ("dog-head-tilt-memory", 0), ("frog-freezes-solid-winter", 1), ("why-we-say-ok", 7),
    ("why-spicy-food-makes-you-sweat", 2), ("great-wall-not-visible-from-space", 3), ("oldest-shark-alive-guess", 0),
    ("why-spicy-food-makes-you-sweat", 0), ("why-we-say-ok", 0)]

IMAGE_MODELS = {  # the image round is decided (Z-Image + Klein won, FLUX.1 deleted); kept for re-runs on new candidates
    "z-image-turbo": lambda p, o: [*dict((m[0], m[2]) for m in factory.IMAGE_MODELS)["zimg"](), "--seed", *SEEDS,
                                   "--width", W, "--height", H, "--prompt", p, "--output", str(o)],
    "flux2-klein-4b": lambda p, o: [*dict((m[0], m[2]) for m in factory.IMAGE_MODELS)["klein"](), "--seed", *SEEDS,
                                    "--width", W, "--height", H, "--prompt", p, "--output", str(o)],
}


def load():
    return json.loads(RES.read_text()) if RES.exists() else {}


def save(d):
    OUT.mkdir(exist_ok=True)
    RES.write_text(json.dumps(d, indent=1))


def spec(slug):
    return json.loads((ROOT / "specs" / f"{slug}.json").read_text())


def timed(cmd, env=None, timeout=3600):
    """Run under the heavy lock; returns (seconds, peak memory GB, output)."""
    with factory.heavy_lock(pausable=False):
        agents.unload()
        t = time.time()
        r = subprocess.run(["/usr/bin/time", "-l", *cmd], capture_output=True, text=True, env=env, timeout=timeout)
        secs = time.time() - t
    m = re.search(r"(\d+)\s+peak memory footprint", r.stderr) or re.search(r"(\d+)\s+maximum resident set size", r.stderr)
    if r.returncode != 0:
        raise RuntimeError((r.stdout + r.stderr)[-1500:])
    return round(secs, 1), round(int(m.group(1)) / 1e9, 2) if m else None, r.stdout + r.stderr


def judge_with(model, path, scene, title, kind="image"):
    old = agents.MODEL
    agents.MODEL = model
    try:
        return agents.judge(path, scene, title, kind=kind)
    finally:
        agents.MODEL = old


# ─────────────────────────── images ───────────────────────────
def images(models=None):
    d = load()
    res = d.setdefault("images", {})
    for name in models or IMAGE_MODELS:
        for k, (slug, i) in enumerate(PROMPTS):
            key = f"{name}/{k}"
            if key in res and all(pathlib.Path(f).exists() for f in res[key]["files"]):
                continue
            sc = spec(slug)["scenes"][i]
            o = OUT / "images" / name / f"{k}.png"
            o.parent.mkdir(parents=True, exist_ok=True)
            print(f"[{name}] {k}: {sc['img'][:70]}", flush=True)
            try:
                secs, mem, _ = timed(IMAGE_MODELS[name](sc["img"], o))
            except Exception as e:
                print("  FAILED:", str(e)[-400:])
                res[key] = {"error": str(e)[-400:], "files": []}
                save(d)
                continue
            files = [str(f) for f in sorted(o.parent.glob(f"{k}_seed_*.png"))] or ([str(o)] if o.exists() else [])
            res[key] = {"secs": secs, "per_image": round(secs / max(1, len(files)), 1), "peak_gb": mem, "files": files}
            save(d)
            print(f"  {secs}s for {len(files)} images, peak {mem} GB", flush=True)
    with factory.heavy_lock(pausable=False):  # the vision model never shares RAM with a production render
        _judge_images(d, res)
    agents.unload()
    sheets(res)


def _judge_images(d, res):
    for key, r in res.items():  # judge with the production judge (same rules every candidate faces)
        if r.get("files") and "scores" not in r:
            name, k = key.split("/")
            slug, i = PROMPTS[int(k)]
            sp = spec(slug)
            r["scores"] = [judge_with(agents.MODEL, f, sp["scenes"][i], sp["title"]) for f in r["files"]]
            r["scores"] = [{"score": s.get("score"), "reason": s.get("reason"),
                            "distorted": (s.get("detail") or {}).get("distorted_or_wrong_anatomy"),
                            "quality": (s.get("detail") or {}).get("visual_quality")} for s in r["scores"]]
            save(d)


def sheets(res):
    """One side-by-side sheet per prompt: models left to right, 2 seeds each, labelled with the judge score.
    (PIL, not ffmpeg drawtext — Homebrew's ffmpeg ships without it.)"""
    from PIL import Image, ImageDraw, ImageFont
    sd = OUT / "sheets"
    sd.mkdir(parents=True, exist_ok=True)
    names = list(dict.fromkeys(k.split("/")[0] for k in res if res[k].get("files")))  # incl. models since deleted
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 22)
    except OSError:
        font = ImageFont.load_default()
    tw, th = 320, 568
    for k in range(len(PROMPTS)):
        cells = []
        for n in names:
            r = res.get(f"{n}/{k}") or {}
            fs, sc = r.get("files") or [], r.get("scores") or []
            cells += [(n, j, fs[j] if j < len(fs) else None, sc[j]["score"] if j < len(sc) else "-") for j in range(2)]
        if not any(c[2] for c in cells):
            continue
        sheet = Image.new("RGB", (tw * len(cells), th + 40), "black")
        dr = ImageDraw.Draw(sheet)
        for x, (n, j, f, score) in enumerate(cells):
            if f:
                sheet.paste(Image.open(f).convert("RGB").resize((tw, th)), (x * tw, 40))
            dr.text((x * tw + 6, 8), f"{n} s{j} j{score}", fill="white", font=font)
        sheet.save(sd / f"prompt-{k}.jpg", quality=85)


# ─────────────────────────── LTX ───────────────────────────
LTX_TEST = [("dog-head-tilt-memory", 3), ("frog-freezes-solid-winter", 0), ("great-wall-not-visible-from-space", 3)]
# production model vs a challenger: install the challenger's ltx-2-mlx checkout/model, then add it here
LTX_VARIANTS = {"ltx-2.5-q4": (factory.LTX, factory.LTX_MODEL)}


def ltx():
    import os
    d = load()
    res = d.setdefault("ltx", {})
    env = dict(os.environ, HF_HUB_OFFLINE="1")
    for name, (exe, model) in LTX_VARIANTS.items():
        for k, (slug, i) in enumerate(LTX_TEST):
            key = f"{name}/{k}"
            o = OUT / "ltx" / name / f"{k}.mp4"
            if key in res and o.exists():
                continue
            sp = spec(slug)
            sc = sp["scenes"][i]
            img = factory.gen_dir(slug) / ("%02d.png" % i)
            if not img.exists():
                print("missing image", img)
                continue
            o.parent.mkdir(parents=True, exist_ok=True)
            prompt = sc.get("motion") or "subtle natural motion of what is visible, gentle slow camera push-in"
            print(f"[{name}] {k}: {slug}/{i}", flush=True)
            try:
                secs, mem, _ = timed([str(exe), "generate", "--distilled", "--low-ram", "--model", str(model),
                                      "--image", str(img), "-p", prompt, "-H", factory.LTX_SIZE[0], "-W",
                                      factory.LTX_SIZE[1], "-f", "73", "--frame-rate", "24", "--no-audio", "-o", str(o)],
                                     env=env)
            except Exception as e:
                print("  FAILED:", str(e)[-600:])
                res[key] = {"error": str(e)[-600:]}
                save(d)
                continue
            with factory.heavy_lock(pausable=False):
                v = judge_with(agents.MODEL, o, sc, sp["title"], kind="video")
                agents.unload()
            res[key] = {"secs": secs, "peak_gb": mem, "file": str(o), "score": v.get("score"), "reason": v.get("reason")}
            save(d)
            print(f"  {secs}s, peak {mem} GB, judge {v.get('score')}", flush=True)
    agents.unload()
    sd = OUT / "sheets"
    sd.mkdir(parents=True, exist_ok=True)
    from PIL import Image, ImageDraw, ImageFont  # labels via PIL: Homebrew's ffmpeg has no drawtext
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 28)
    except OSError:
        font = ImageFont.load_default()
    labels = {}
    names = list(LTX_VARIANTS)[:2]
    for name in names:
        lab = Image.new("RGBA", (150, 44), (0, 0, 0, 160))
        ImageDraw.Draw(lab).text((10, 6), name, fill="white", font=font)
        labels[name] = sd / f"label-{name}.png"
        lab.save(labels[name])
    for k in range(len(LTX_TEST)):  # side-by-side comparison video
        if len(names) < 2:
            break
        a, b = OUT / "ltx" / names[0] / f"{k}.mp4", OUT / "ltx" / names[1] / f"{k}.mp4"
        if a.exists() and b.exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(a), "-i", str(b), "-i", str(labels[names[0]]),
                            "-i", str(labels[names[1]]), "-filter_complex",
                            "[0:v]scale=540:960[a0];[a0][2:v]overlay=10:10[a];"
                            "[1:v]scale=540:960[b0];[b0][3:v]overlay=10:10[b];"
                            "[a][b]hstack=shortest=1[o]", "-map", "[o]", "-c:v", "libx264", "-crf", "20",
                            str(sd / f"ltx-{k}.mp4")], check=False)


# ─────────────────────────── judge ───────────────────────────
def judge(models=("qwen3-vl:8b-instruct", "qwen3.5:9b"), n=24):
    """Right pairs (chosen image + its own scene) should score high; wrong pairs (same image + another reel's
    scene) should score low. Measures how well each judge separates them, plus speed."""
    pool = []
    for sp_path in sorted((ROOT / "specs").glob("*.json")):
        sp = json.loads(sp_path.read_text())
        for i, sc in enumerate(sp["scenes"]):
            img = factory.gen_dir(sp["slug"]) / ("%02d.png" % i)
            if img.exists() and (sc.get("vo") or sc.get("text")):
                pool.append((sp, i, img))
    rnd = random.Random(7)
    rnd.shuffle(pool)
    pool = pool[:n]
    pairs = []
    for sp, i, img in pool:
        pairs.append((img, sp["scenes"][i], sp["title"], True))
        other = rnd.choice([p for p in pool if p[0]["slug"] != sp["slug"]])
        pairs.append((img, other[0]["scenes"][other[1]], other[0]["title"], False))
    d = load()
    res = d.setdefault("judge", {})
    for m in models:
        if m in res:
            continue
        rows, t = [], time.time()
        with factory.heavy_lock(pausable=False):
            for img, sc, title, right in pairs:
                s = judge_with(m, img, sc, title).get("score")
                rows.append({"img": img.name, "right": right, "score": s})
            agents.MODEL, old = m, agents.MODEL
            agents.unload()
            agents.MODEL = old
        secs = time.time() - t
        good = [r["score"] for r in rows if r["right"] and r["score"] is not None]
        bad = [r["score"] for r in rows if not r["right"] and r["score"] is not None]
        res[m] = {"secs_per_call": round(secs / len(rows), 1), "right_avg": round(sum(good) / max(1, len(good)), 2),
                  "wrong_avg": round(sum(bad) / max(1, len(bad)), 2),
                  "right_rejected": sum(s < agents.GOOD_ENOUGH for s in good),
                  "wrong_accepted": sum(s >= agents.GOOD_ENOUGH for s in bad),
                  "unjudged": sum(r["score"] is None for r in rows), "pairs": len(rows), "rows": rows}
        save(d)
        print(m, {k: v for k, v in res[m].items() if k != "rows"}, flush=True)


# ─────────────────────────── judge: watermarks + glitches ───────────────────────────
def _stamp(src, dst, style):
    """Fake the watermarks that slip through in practice: a faint diagonal stock-site mark, or a small corner credit."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.open(src).convert("RGBA")
    W_, H_ = im.size
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", W_ // (9 if style == "diagonal" else 28))
    except OSError:
        font = ImageFont.load_default()
    if style == "diagonal":
        for k in range(-1, 3):
            d.text((W_ * 0.05, H_ * (0.15 + 0.3 * k)), "shutterstock", font=font, fill=(255, 255, 255, 85))
        layer = layer.rotate(25, center=(W_ / 2, H_ / 2))
    else:
        d.text((W_ * 0.04, H_ * 0.95), "© Getty Images / iStock", font=font, fill=(255, 255, 255, 170))
    Image.alpha_composite(im, layer).convert("RGB").save(dst)


def judge_wm(models=("qwen3-vl:8b-instruct", "qwen3.5:9b"), sizes=(384, 768), n=10):
    """The judge's real weakness: does it SEE watermarks? Clean chosen stills vs the same stills with a faint diagonal
    stock mark or a small corner credit. Also re-checks the known melting LTX clip if it is still around."""
    wd = OUT / "judge_wm"
    wd.mkdir(parents=True, exist_ok=True)
    pool = []
    for sp_path in sorted((ROOT / "specs").glob("*.json")):
        sp = json.loads(sp_path.read_text())
        for i, sc in enumerate(sp["scenes"]):
            img = factory.gen_dir(sp["slug"]) / ("%02d.png" % i)
            if img.exists() and (sc.get("vo") or sc.get("text")):
                pool.append((sp, sc, img))
    random.Random(3).shuffle(pool)
    cases = []
    for k, (sp, sc, img) in enumerate(pool[:n]):
        style = "diagonal" if k % 2 else "corner"
        marked = wd / f"{sp['slug'][:30]}-{img.stem}-{style}.png"
        if not marked.exists():
            _stamp(img, marked, style)
        cases += [(img, sc, sp["title"], "clean"), (marked, sc, sp["title"], style)]
    d = load()
    res = d.setdefault("judge_wm", {})
    for m in models:
        for px in sizes:
            key = f"{m}@{px}"
            if key in res:
                continue
            agents.THUMB, rows, t = px, [], time.time()
            with factory.heavy_lock(pausable=False):
                for path, sc, title, kind in cases:
                    v = judge_with(m, path, sc, title)
                    det = v.get("detail") or {}
                    rows.append({"file": path.name, "kind": kind, "score": v.get("score"),
                                 "flagged": det.get("has_overlay_text_or_watermark")})
                agents.MODEL, old = m, agents.MODEL
                agents.unload()
                agents.MODEL = old
            agents.THUMB = 384
            marked = [r for r in rows if r["kind"] != "clean"]
            clean = [r for r in rows if r["kind"] == "clean"]
            res[key] = {"secs_per_call": round((time.time() - t) / len(rows), 1),
                        "caught_diagonal": sum(bool(r["flagged"]) for r in marked if r["kind"] == "diagonal"),
                        "caught_corner": sum(bool(r["flagged"]) for r in marked if r["kind"] == "corner"),
                        "marked_total": len(marked),
                        "marked_passed": sum((r["score"] or 0) >= agents.GOOD_ENOUGH for r in marked),
                        "clean_false_alarm": sum(bool(r["flagged"]) for r in clean),
                        "clean_avg": round(sum(r["score"] or 0 for r in clean) / max(1, len(clean)), 2), "rows": rows}
            save(d)
            print(key, {k: v for k, v in res[key].items() if k != "rows"}, flush=True)


# ─────────────────────────── voice ───────────────────────────
VOICE_TEXT = ("This frog freezes solid every winter. Its heart stops. It stops breathing. "
              "And in spring? It just... thaws out and hops away.")


def voice():
    """Kokoro (production voice) + mlx-audio models; listen to bakeoff/voice/*.wav and pick."""
    vd = OUT / "voice"
    vd.mkdir(parents=True, exist_ok=True)
    kok = pathlib.Path.home() / ".cache" / "hyperframes" / "tts"
    py = ROOT / ".venv" / "bin" / "python"
    subprocess.run([str(py), "-c", f"""
import kokoro_onnx, soundfile as sf
k = kokoro_onnx.Kokoro('{kok}/models/kokoro-v1.0.onnx', '{kok}/voices/voices-v1.0.bin')
a, sr = k.create({VOICE_TEXT!r}, voice='am_michael', speed=1.0)
sf.write('{vd}/kokoro.wav', a, sr)"""], check=False)
    mlx = pathlib.Path.home() / ".venvs" / "mlx-audio" / "bin" / "python"
    for name, repo in [("chatterbox", "mlx-community/chatterbox-turbo-fp16"), ("qwen3-tts", "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16")]:
        if not mlx.exists():
            print("mlx-audio venv missing — skipping", name)
            continue
        with factory.heavy_lock(pausable=False):
            r = subprocess.run([str(mlx), "-m", "mlx_audio.tts.generate", "--model", repo, "--text", VOICE_TEXT,
                                "--output_path", str(vd), "--file_prefix", name], capture_output=True, text=True)
        print(name, "ok" if r.returncode == 0 else r.stderr[-500:])


def report():
    d = load()
    by = {}
    for key, r in d.get("images", {}).items():
        n = key.split("/")[0]
        s = by.setdefault(n, {"scores": [], "per_image": [], "peak": [], "distorted": 0, "errors": 0})
        if r.get("error"):
            s["errors"] += 1
            continue
        s["per_image"].append(r["per_image"])
        s["peak"].append(r.get("peak_gb") or 0)
        for x in r.get("scores", []):
            if x["score"] is not None:
                s["scores"].append(x["score"])
            s["distorted"] += bool(x.get("distorted"))
    avg = lambda L: round(sum(L) / len(L), 2) if L else None
    print("IMAGES   model            avg judge  s/image  peak GB  distorted  errors")
    for n, s in by.items():
        print(f"         {n:<16} {avg(s['scores'])!s:<10} {avg(s['per_image'])!s:<8} {max(s['peak'] or [0]):<8} "
              f"{s['distorted']:<10} {s['errors']}")
    for key, r in d.get("ltx", {}).items():
        print("LTX     ", key, {k: r.get(k) for k in ("secs", "peak_gb", "score", "reason", "error")})
    for m, r in d.get("judge", {}).items():
        print("JUDGE   ", m, {k: v for k, v in r.items() if k != "rows"})
    for m, r in d.get("judge_wm", {}).items():
        print("WATERMK ", m, {k: v for k, v in r.items() if k != "rows"})


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "report"
    {"images": lambda: images(sys.argv[2:] or None), "ltx": ltx, "judge": judge, "judge_wm": judge_wm, "voice": voice,
     "report": report}[cmd]()
