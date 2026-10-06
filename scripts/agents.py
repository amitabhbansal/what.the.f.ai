"""Local agents for the content factory (run on this Mac via Ollama — free, private, no premium requests).

- Art Director  (`judge`)    — looks at a candidate image / video frame and scores how well it shows the scene's line.
- Fixer         (`rethink`)  — when nothing scores well, proposes a better stock search and a simpler AI prompt.

Model: qwen3-vl:8b (vision + text). It stays loaded for a few minutes while it judges a batch; every call takes the
machine-wide heavy lock and the worker calls `unload()` before every heavy job, so it never competes with
FLUX / LTX / the renderer for RAM.
"""
import base64, json, pathlib, subprocess, tempfile, urllib.request

from heavylock import heavy_lock
OLLAMA = "http://127.0.0.1:11434"
try:
    import engines
    MODEL = engines.vlm()  # by hardware tier: 8b (standard / max) or 4b (lite)
except Exception:
    MODEL = "qwen3-vl:8b-instruct"
ACCEPT = 7      # auto-accept a candidate at or above this score
GOOD_ENOUGH = 5  # below this the scene is flagged for the human


def available():
    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=5) as r:
            return any(m["name"] == MODEL for m in json.load(r).get("models", []))
    except Exception:
        return False


def _chat(prompt, image=None, schema=None, timeout=240):
    msg = {"role": "user", "content": prompt}
    if image:
        msg["images"] = [image]
    body = {"model": MODEL, "messages": [msg], "stream": False, "think": False, "keep_alive": "3m",
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 800}}
    if schema:
        body["format"] = schema
    req = urllib.request.Request(f"{OLLAMA}/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with heavy_lock(pausable=False), urllib.request.urlopen(req, timeout=timeout) as r:  # never alongside FLUX / LTX / render
        return json.load(r)["message"]["content"]


def unload():
    """Free the model's RAM right away (called before FLUX / LTX / render jobs)."""
    try:
        req = urllib.request.Request(f"{OLLAMA}/api/generate", data=json.dumps({"model": MODEL, "keep_alive": 0}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=20).read()
    except Exception:
        pass


THUMB = 384  # px the judge sees (long side for stills, height for video strips)


# reels show every picture/clip full-screen with a centre crop (object-fit: cover / ffmpeg crop=1080:1920), so the judge
# must see that same crop — a wide clip whose subject sits at the edge looked fine uncropped and lost it in the reel
VCROP = "crop='min(iw,ih*9/16)':'min(ih,iw*16/9)'"


def _thumb_b64(path, strip=False, vertical=True):
    """Downscale to a THUMB-px JPEG for a fast, cheap look. Videos: the frame at 1.5 s, or with strip=True three frames
    (start, middle, end) side by side so the judge also sees clips that melt or fall apart later on.
    vertical=True shows the 9:16 centre crop the reel will actually use."""
    crop = VCROP + "," if vertical else ""
    with tempfile.TemporaryDirectory() as td:
        out = pathlib.Path(td) / "t.jpg"
        src = str(path)
        if src.endswith(".mp4") and strip:
            try:
                d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src],
                                         capture_output=True, text=True).stdout.strip())
            except ValueError:
                d = 3.0
            from PIL import Image
            frames = []
            for k, t in enumerate((0.1, 0.5, 0.92)):
                f = pathlib.Path(td) / f"f{k}.png"
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{d * t:.2f}", "-i", src, "-frames:v", "1",
                                "-vf", f"{crop}scale=-2:{THUMB}", str(f)], capture_output=True)
                if f.exists():
                    frames.append(Image.open(f).convert("RGB"))
            if frames:
                sheet = Image.new("RGB", (sum(i.width for i in frames) + 8 * (len(frames) - 1), THUMB), "white")
                x = 0
                for i in frames:
                    sheet.paste(i, (x, 0))
                    x += i.width + 8
                sheet.save(out, quality=85)
        else:
            args = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
            if src.endswith(".mp4"):
                args += ["-ss", "1.5"]
            args += ["-i", src, "-frames:v", "1", "-vf", f"{crop}scale=-2:{THUMB}" if vertical else f"scale={THUMB}:-2",
                     "-q:v", "4", str(out)]
            subprocess.run(args, capture_output=True)
        return base64.b64encode(out.read_bytes()).decode() if out.exists() else None


LOCATE_SCHEMA = {"type": "object", "properties": {
    "found": {"type": "boolean"},
    "subject_bbox": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 1000}, "minItems": 4, "maxItems": 4},
    "focus_point": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 1000}, "minItems": 2, "maxItems": 2}},
    "required": ["found", "subject_bbox", "focus_point"]}


def locate(path, line):
    """Where in a picture is the thing the narration is about? → {"bbox": (x1, y1, x2, y2), "focus": (x, y)} as 0..1
    fractions, or None. focus = the exact detail the line talks about (the eyes, the claw…), which the 9:16 crop must keep.
    Used to crop wide photos around the subject instead of blindly through the middle (the mudskipper's eye was cut in
    half by a centre crop). Qwen-VL grounding coordinates are 0..1000 relative."""
    img = _thumb_b64(path, vertical=False)
    if not img:
        return None
    prompt = (f'This picture is used for a short-video scene whose narration is: "{line}".\n'
              "1) subject_bbox: bounding box [x1, y1, x2, y2] of the main subject of that line (the whole animal/person/"
              "object).\n2) focus_point: [x, y] of the exact detail the line talks about — e.g. the eyes if it is about "
              "eyes, the fins if about fins, the face for a person; if it is about the whole subject, its most "
              "recognisable part (the head/face).\nCoordinates are 0-1000 relative to the picture. found=false if the "
              "subject is not in the picture.")
    try:
        r = json.loads(_chat(prompt, img, LOCATE_SCHEMA, timeout=180))
    except Exception:
        return None
    b, p = r.get("subject_bbox") or [], r.get("focus_point") or []
    if not r.get("found") or len(b) != 4 or len(p) != 2 or b[2] <= b[0] or b[3] <= b[1]:
        return None
    return {"bbox": tuple(v / 1000 for v in b), "focus": (p[0] / 1000, p[1] / 1000)}


BOX_SCHEMA = {"type": "object", "properties": {"found": {"type": "boolean"},
    "bbox": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 1000}, "minItems": 4, "maxItems": 4}},
    "required": ["found", "bbox"]}
POINT_SCHEMA = {"type": "object", "properties": {"found": {"type": "boolean"},
    "point": {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 1000}, "minItems": 2, "maxItems": 2}},
    "required": ["found", "point"]}


def point_parts(path, parts):
    """Callout labels: where is each named part in the picture? parts = ["the hard orange outer shell", …] →
    [(x, y) as 0..1 fractions or None per part]. Two stages, because the vision model guesses when asked for
    several small parts at once: find the subject, zoom into it, then point at one part per question — the point
    must land ON the part so a label's leader line touches the right thing."""
    import io
    from PIL import Image
    global THUMB
    try:
        im = Image.open(path).convert("RGB")
    except Exception:
        return [None] * len(parts)
    W, H = im.size
    old, THUMB = THUMB, 768
    try:
        img = _thumb_b64(path, vertical=False)
    finally:
        THUMB = old
    x1, y1, x2, y2 = 0.0, 0.0, 1.0, 1.0
    if img:
        try:
            r = json.loads(_chat("Bounding box [x1, y1, x2, y2] (0-1000 relative) of the main subject — all of it, "
                                 "including small parts right next to it.", img, BOX_SCHEMA, timeout=180))
            b = r.get("bbox") or []
            if r.get("found") and len(b) == 4 and b[2] - b[0] > 40 and b[3] - b[1] > 40:
                x1, y1, x2, y2 = (v / 1000 for v in b)
                mx, my = (x2 - x1) * .12, (y2 - y1) * .12
                x1, y1, x2, y2 = max(0, x1 - mx), max(0, y1 - my), min(1, x2 + mx), min(1, y2 + my)
        except Exception:
            pass
    crop = im.crop((int(x1 * W), int(y1 * H), int(x2 * W), int(y2 * H)))
    crop = crop.resize((1024, max(1, int(1024 * crop.height / crop.width))))
    buf = io.BytesIO()
    crop.save(buf, "JPEG", quality=90)
    cimg = base64.b64encode(buf.getvalue()).decode()
    out = []
    for part in parts:
        prompt = (f"Point to {part} in this picture. Give ONE point [x, y] (0-1000 relative coordinates) that lies "
                  f"directly on pixels that belong to {part} — not on a hole, the background or a different part. "
                  "found=false if it is not clearly visible.")
        try:
            q = json.loads(_chat(prompt, cimg, POINT_SCHEMA, timeout=180))
            pt = q.get("point") or []
            out.append((x1 + (x2 - x1) * pt[0] / 1000, y1 + (y2 - y1) * pt[1] / 1000)
                       if q.get("found") and len(pt) == 2 else None)
        except Exception:
            out.append(None)
    return out


JUDGE_SCHEMA = {"type": "object", "properties": {
    "subject_shown": {"type": "string"},
    "wrong_main_subject": {"type": "boolean"},
    "matches_line": {"type": "integer", "minimum": 0, "maximum": 10},
    "visual_quality": {"type": "integer", "minimum": 0, "maximum": 10},
    "has_overlay_text_or_watermark": {"type": "boolean"},
    "distorted_or_wrong_anatomy": {"type": "boolean"},
    "reason": {"type": "string"}},
    "required": ["subject_shown", "wrong_main_subject", "matches_line", "visual_quality", "has_overlay_text_or_watermark", "distorted_or_wrong_anatomy", "reason"]}


VIDEO_GLITCH = """ — in ANY of the 3 frames,
  including the subject dissolving, exploding into particles or morphing by the end"""


def judge(path, scene, title, kind="image", rules=None, check=None):
    """Score 0–10: does this image/clip clearly show what the voiceover says, and is it clean and good-looking?"""
    img = _thumb_b64(path, strip=kind == "video")
    if not img:
        return {"score": 0, "reason": "could not read file"}  # unreadable file = genuinely unusable
    intent = scene.get("stock") or scene.get("broll") or ""
    prompt = f"""You are the art director of a short educational video called "{title}".
For ONE scene we need a {"video clip (you see 3 frames of it side by side: start, middle, end)" if kind == "video" else "picture"} that a viewer instantly connects to the narration.
You see it EXACTLY as it will appear full-screen in the vertical reel (already cropped). Judge only what is visible:
if the subject is cut off or pushed out of frame, it does not count as shown.

On-screen headline: "{scene.get('text', '')}"
Narration for this scene: "{scene.get('vo', '')}"
Intended visual: "{scene.get('img') or intent}"

Look at the image carefully. First say in a few words what it actually shows (subject_shown). Then:
- wrong_main_subject: true if the most prominent living thing / object in view is a DIFFERENT species, person or thing
  than the one this video and line are about (e.g. a crab beside a burrow in a video about a mudskipper fish, a dog in
  a video about wolves). A habitat shot with no animal at all is not "wrong" — rate it with matches_line instead.
Then rate:
- matches_line (0-10): does it clearly show the SPECIFIC subject the narration talks about? 0 = unrelated
  (e.g. a train when the line is about the bird "emu"), 5 = loosely related / generic, 8+ = a viewer immediately gets it.
  Judge the subject, not the exact moment: a real photo of the specific place, animal, object or event this video is
  about scores 8+ even if it does not show the literal action of the line. A generic look-alike that could be anywhere
  (any street, any bird, any old building) scores at most 5 when the video is about a specific named thing.
- visual_quality (0-10): sharp, well composed, attractive for social media.
- has_overlay_text_or_watermark: true ONLY for text ADDED ON TOP of the picture: captions, meme text, watermarks,
  stock-site or TV logos, collage labels, and anything that is not a clean camera image: screen recordings, software
  or app interfaces, scientific plots / spectrograms / graphs, split screens, picture-in-picture, black side panels.
  Text that is physically part of the scene (street signs, painted markings,
  labels on real objects, museum plaques) is NOT overlay text → false.
- distorted_or_wrong_anatomy: true for AI glitches (melted faces, extra limbs, warped objects) or nonsense objects{VIDEO_GLITCH if kind == "video" else ""}.
Give a short reason (max 15 words). Reply as JSON."""
    if rules:  # spec "art_rules": e.g. iconography a devotional audience will notice instantly
        prompt += f"\nThis video has strict depiction rules: {rules}\nIf the picture breaks any of them, set distorted_or_wrong_anatomy to true."
    r, err = None, ""
    for timeout in (420, 300):  # first call may include loading the model
        try:
            r = json.loads(_chat(prompt, img, JUDGE_SCHEMA, timeout=timeout))
            break
        except Exception as e:
            err = str(e)[:80]
    if r is None:
        return {"score": None, "reason": f"not judged ({err})"}
    score = 0.75 * r["matches_line"] + 0.25 * r["visual_quality"]
    if r["distorted_or_wrong_anatomy"]:
        score -= 3
    if r["matches_line"] <= 3:
        score = min(score, r["matches_line"])
    if r.get("wrong_main_subject"):  # the mudskipper reel's "lives in a mud burrow" slide showed a crab at 7.5/10
        score = min(score, 2.0)
    # a −2.5 penalty still let 8/10 stamped stills pass (bakeoff judge_wm), so a watermark is a hard reject
    if r["has_overlay_text_or_watermark"]:
        score = min(score, 2.0)
    reason = f'{r["subject_shown"][:60]} — {r["reason"][:90]}'
    verdict = art_check(img, scene, check)
    if verdict:  # one focused question beats general scoring for "is this depicted right" (2026-10 test: 6/6 vs 0/1)
        score, reason = min(score, 2.0), f"breaks the depiction rule: {verdict}"
    return {"score": round(max(0.0, min(10.0, score)), 1), "reason": reason, "detail": r}


def art_check(img_b64, scene, check):
    """Spec "art_check": {"when": "Hanuman", "ask": "...?", "options": [...], "pass": [...]}. Asked of every scene whose
    img prompt mentions `when`. Returns the failing answer, or "" when it passes / doesn't apply / can't be asked."""
    if not check or check.get("when", "").lower() not in (scene.get("img") or "").lower():
        return ""
    schema = {"type": "object", "properties": {"answer": {"type": "string", "enum": check["options"]}}, "required": ["answer"]}
    try:
        a = json.loads(_chat(check["ask"] + " Reply as JSON.", img_b64, schema, timeout=300))["answer"]
    except Exception:
        return ""
    return "" if a in check["pass"] else a


RETHINK_SCHEMA = {"type": "object", "properties": {
    "stock_query": {"type": "string"}, "ai_prompt": {"type": "string"}},
    "required": ["stock_query", "ai_prompt"]}


def rethink(scene, title, attempts):
    """Propose a better stock search (2–4 plain keywords) and a simpler AI prompt after weak results."""
    tried = "\n".join(f"- {a}" for a in attempts[-6:]) or "- (none)"
    prompt = f"""We are finding a picture for one scene of the short video "{title}".
Headline: "{scene.get('text', '')}"
Narration: "{scene.get('vo', '')}"
What we tried and why it failed:
{tried}

Suggest:
1. stock_query: 2-4 plain keywords a stock-photo site would match (a concrete, photographable subject; add a word to
   disambiguate, e.g. "emu bird" not "emu").
2. ai_prompt: a SIMPLE image prompt for a small image model, max 22 words, formula
   "<style>, <ONE main subject> <doing one thing>, <simple setting>, <lighting>, no text". No diagrams, no split
   images, no labels, no famous people, no niche named objects.
Reply as JSON."""
    try:
        r = json.loads(_chat(prompt, None, RETHINK_SCHEMA, timeout=180))
        q = " ".join(r["stock_query"].split()[:5])
        p = r["ai_prompt"].strip()
        if "no text" not in p.lower():
            p = p.rstrip(". ") + ", no text"
        return {"stock_query": q, "ai_prompt": " ".join(p.split()[:30])}
    except Exception:
        return None


INTACT_SCHEMA = {"type": "object", "properties": {
    "first_shows": {"type": "string"}, "last_shows": {"type": "string"},
    "same_subject_intact": {"type": "boolean"}, "reason": {"type": "string"}},
    "required": ["first_shows", "last_shows", "same_subject_intact", "reason"]}


def clip_intact(path):
    """Is an AI clip's LAST frame still the same, intact subject as its first? (LTX sometimes dissolves the subject
    into particles or morphs it by the end; the main judge, scoring content, misses that.) Unsure → ok."""
    with tempfile.TemporaryDirectory() as td:
        try:
            d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                                     capture_output=True, text=True).stdout.strip())
            from PIL import Image
            ims = []
            for k, t in enumerate((0.05, 0.95)):
                f = pathlib.Path(td) / f"{k}.png"
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{d * t:.2f}", "-i", str(path), "-frames:v", "1",
                                "-vf", "scale=-2:448", str(f)], capture_output=True)
                ims.append(Image.open(f).convert("RGB"))
            sheet = Image.new("RGB", (ims[0].width + ims[1].width + 10, 448), "white")
            sheet.paste(ims[0], (0, 0))
            sheet.paste(ims[1], (ims[0].width + 10, 0))
            sheet.save(pathlib.Path(td) / "s.jpg", quality=85)
            img = base64.b64encode((pathlib.Path(td) / "s.jpg").read_bytes()).decode()
            r = json.loads(_chat("""These are the FIRST (left) and LAST (right) frame of a 3-second AI-animated clip made from a photo.
Describe what each shows. Then: is the last frame still the same subject and scene as the first, intact and
photographically plausible? A camera move, zoom or small natural motion is fine (true). The subject dissolving into
particles/sparks, melting, morphing into something else, or the scene becoming abstract noise is NOT fine (false). JSON.""",
                                 img, INTACT_SCHEMA, timeout=300))
            return {"ok": bool(r["same_subject_intact"]), "reason": r["last_shows"][:80]}
        except Exception as e:
            return {"ok": True, "reason": f"not checked ({str(e)[:60]})"}


MOTION_SCHEMA = {"type": "object", "properties": {"motion": {"type": "string"}}, "required": ["motion"]}


def motion_prompt(path, scene):
    """Director of photography: look at the approved still and write a short image-to-video prompt for LTX."""
    img = _thumb_b64(path)
    if not img:
        return None
    prompt = f"""This still will be animated into a 3-second vertical video clip by an image-to-video model.
Narration over it: "{scene.get('vo', '')}"
Write ONE motion prompt (max 25 words) describing subtle, physically plausible motion of what is ALREADY visible
(e.g. water ripples, steam rises, leaves sway, the animal blinks and turns its head slightly, clouds drift, light flickers)
plus one gentle camera move (slow push-in, slow pan or slight orbit). No new objects or people, no text, no fast action,
no transformations, no sparkles, particles, glitter or twinkling (the video model turns those into explosions). Reply as JSON."""
    try:
        m = json.loads(_chat(prompt, img, MOTION_SCHEMA, timeout=300))["motion"].strip()
        return m[:220] or None
    except Exception:
        return None


REEL_SCHEMA = {"type": "object", "properties": {
    "score": {"type": "integer", "minimum": 0, "maximum": 10},
    "problems": {"type": "array", "items": {"type": "string"}},
    "best_part": {"type": "string"}},
    "required": ["score", "problems", "best_part"]}


def review_reel(grid_path, title):
    """Final QA: look at 9 frames of the finished reel (3×3 grid, in order) like a picky Instagram editor."""
    with open(grid_path, "rb") as fh:
        img = base64.b64encode(fh.read()).decode()
    prompt = f"""You are the final quality reviewer of a 30–40 s Instagram Reel called "{title}" for a fact page.
The image shows 9 frames of the finished video in order (left→right, top→bottom).
Judge it like a picky Instagram editor: would it stop a scroll and look professional?
List concrete problems only if you actually see them: unreadable or overlapping text, text cut off at the edges,
visuals that don't match the topic, AI glitches (warped faces/hands/objects), ugly/blurry/low-res frames, black or
empty frames, the same picture repeated too often, inconsistent style, frames where the headline's subject is missing
(e.g. "its eyes" over plain water), screen recordings / software panels / graphs / split screens instead of a clean
camera image. Any one such frame caps the score at 6. Score 0-10 (8+ = ready to post). Reply as JSON.
NOT problems (by design): the bottom captions show the spoken words 1–4 at a time, so a short fragment such as
"MINUTES A" or "IT" is normal; a headline may be caught mid fade/slide-in; a chart or map scene may have a dark
background. Only flag text that is really clipped by the frame edge or covered by other text."""
    try:
        r = json.loads(_chat(prompt, img, REEL_SCHEMA, timeout=420))
        return {"score": r["score"], "problems": [p[:140] for p in r["problems"]][:6], "best_part": r["best_part"][:140]}
    except Exception as e:
        return {"score": None, "problems": [], "best_part": "", "error": str(e)[:120]}
