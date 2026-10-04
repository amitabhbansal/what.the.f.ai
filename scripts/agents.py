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


def _thumb_b64(path):
    """Downscale to 512px JPEG for a fast, cheap look (works for images and for video files — first good frame)."""
    with tempfile.TemporaryDirectory() as td:
        out = pathlib.Path(td) / "t.jpg"
        src = str(path)
        args = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
        if str(path).endswith(".mp4"):
            args += ["-ss", "1.5"]
        args += ["-i", src, "-frames:v", "1", "-vf", "scale=384:-2", "-q:v", "4", str(out)]
        subprocess.run(args, capture_output=True)
        return base64.b64encode(out.read_bytes()).decode() if out.exists() else None


JUDGE_SCHEMA = {"type": "object", "properties": {
    "subject_shown": {"type": "string"},
    "matches_line": {"type": "integer", "minimum": 0, "maximum": 10},
    "visual_quality": {"type": "integer", "minimum": 0, "maximum": 10},
    "has_overlay_text_or_watermark": {"type": "boolean"},
    "distorted_or_wrong_anatomy": {"type": "boolean"},
    "reason": {"type": "string"}},
    "required": ["subject_shown", "matches_line", "visual_quality", "has_overlay_text_or_watermark", "distorted_or_wrong_anatomy", "reason"]}


def judge(path, scene, title, kind="image"):
    """Score 0–10: does this image/clip clearly show what the voiceover says, and is it clean and good-looking?"""
    img = _thumb_b64(path)
    if not img:
        return {"score": 0, "reason": "could not read file"}  # unreadable file = genuinely unusable
    intent = scene.get("stock") or scene.get("broll") or ""
    prompt = f"""You are the art director of a short educational video called "{title}".
For ONE scene we need a {"video clip (this is a frame from it)" if kind == "video" else "picture"} that a viewer instantly connects to the narration.

On-screen headline: "{scene.get('text', '')}"
Narration for this scene: "{scene.get('vo', '')}"
Intended visual: "{scene.get('img') or intent}"

Look at the image carefully. First say in a few words what it actually shows (subject_shown). Then rate:
- matches_line (0-10): does it clearly show the SPECIFIC subject the narration talks about? 0 = unrelated
  (e.g. a train when the line is about the bird "emu"), 5 = loosely related / generic, 8+ = a viewer immediately gets it.
  Judge the subject, not the exact moment: a real photo of the specific place, animal, object or event this video is
  about scores 8+ even if it does not show the literal action of the line. A generic look-alike that could be anywhere
  (any street, any bird, any old building) scores at most 5 when the video is about a specific named thing.
- visual_quality (0-10): sharp, well composed, attractive for social media.
- has_overlay_text_or_watermark: true ONLY for text ADDED ON TOP of the picture: captions, meme text, watermarks,
  stock-site or TV logos, collage labels. Text that is physically part of the scene (street signs, painted markings,
  labels on real objects, museum plaques) is NOT overlay text → false.
- distorted_or_wrong_anatomy: true for AI glitches (melted faces, extra limbs, warped objects) or nonsense objects.
Give a short reason (max 15 words). Reply as JSON."""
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
    if r["has_overlay_text_or_watermark"]:
        score -= 2.5
    if r["distorted_or_wrong_anatomy"]:
        score -= 3
    if r["matches_line"] <= 3:
        score = min(score, r["matches_line"])
    return {"score": round(max(0.0, min(10.0, score)), 1), "reason": f'{r["subject_shown"][:60]} — {r["reason"][:90]}',
            "detail": r}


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
no transformations. Reply as JSON."""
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
empty frames, the same picture repeated too often, inconsistent style. Score 0-10 (8+ = ready to post). Reply as JSON."""
    try:
        r = json.loads(_chat(prompt, img, REEL_SCHEMA, timeout=420))
        return {"score": r["score"], "problems": [p[:140] for p in r["problems"]][:6], "best_part": r["best_part"][:140]}
    except Exception as e:
        return {"score": None, "problems": [], "best_part": "", "error": str(e)[:120]}
