"""Publish to Instagram (only when the owner asks) — reels and carousels, via the Instagram API with Instagram Login.

  .venv/bin/python scripts/publish.py reel <slug> --dry-run       # upload + build the container, DON'T publish
  .venv/bin/python scripts/publish.py reel <slug>                 # publish for real (dashboard "📤 Post to Instagram")
  .venv/bin/python scripts/publish.py carousel <slug> --dry-run
  .venv/bin/python scripts/publish.py carousel <slug>

Reels: Instagram-Login tokens can't do resumable uploads, so the mp4 (and cover) go to MEDIA_REPO for ~1 minute too.
The caption + hashtags are exactly what "Copy caption" gives, the .cover.jpg becomes the cover, and the
"📌 Pin this comment" text is posted as the first comment (pin it by hand — the API can't pin).
Progress is written to factory/state/publishing/<slug>.json for the dashboard.

Instagram fetches media from public HTTPS URLs, so slides are uploaded to the owner's public GitHub repo MEDIA_REPO
(raw.githubusercontent.com URLs) and deleted again right after Instagram has fetched them (they are public on
Instagram anyway). Every publish is recorded in factory/state/published.jsonl.
"""
import base64, datetime, json, os, pathlib, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import insights  # noqa: E402  (token, API base)

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "factory"
LOG = ROOT / "factory" / "state" / "published.jsonl"
STATUS = ROOT / "factory" / "state" / "publishing"
MEDIA_REPO = "amitabhbansal/wtf-media"  # public, used only as a short-lived image host for publishing


def _cfg():
    return json.loads(insights.CFG.read_text())


def _post(path, **params):
    cfg = _cfg()
    params["access_token"] = cfg["access_token"]
    req = urllib.request.Request(f"{insights._base(cfg)}/{path}", data=urllib.parse.urlencode(params).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Instagram API {e.code}: {e.read().decode(errors='replace')[:400]}")


def _gh(*args, data=None):
    r = subprocess.run(["gh", "api", *args] + (["--input", "-"] if data else []), input=json.dumps(data) if data else None,
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh api {' '.join(args[:2])}: {(r.stderr or r.stdout)[:200]}")
    return json.loads(r.stdout or "{}")


def upload_public(path, key):
    """Put one file in the public media repo; returns (raw URL, sha for deletion)."""
    dest = f"{key}/{path.name}"
    res = _gh("-X", "PUT", f"repos/{MEDIA_REPO}/contents/{dest}",
              data={"message": f"tmp {dest}", "content": base64.b64encode(path.read_bytes()).decode()})
    url = f"https://raw.githubusercontent.com/{MEDIA_REPO}/main/{dest}"
    for _ in range(10):  # wait until GitHub's CDN serves it
        r = subprocess.run(["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", url], capture_output=True, text=True)
        if r.stdout.strip() == "200":
            break
        time.sleep(2)
    return url, (dest, res["content"]["sha"])


def cleanup(uploaded):
    for dest, sha in uploaded:
        try:
            _gh("-X", "DELETE", f"repos/{MEDIA_REPO}/contents/{dest}", data={"message": f"cleanup {dest}", "sha": sha})
        except RuntimeError as e:
            print(f"  (cleanup of {dest} failed: {e})")


def _wait_ready(cid, tries=30, every=4):
    for _ in range(tries):
        info = insights._get(cid, fields="status_code,status")
        st = info.get("status_code")
        if st == "FINISHED":
            return
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"container {cid} {st}: {info.get('status', '')}")
        time.sleep(every)
    raise RuntimeError(f"container {cid} not ready in time")


def parse_caption_parts(txt):
    """Split a reel's .txt into caption / hashtags / alt text / pinned comment (shared with the dashboard)."""
    if not txt.exists():
        return {"caption": "", "hashtags": "", "copy": "", "alt": "", "pinned": "", "body": ""}
    body = txt.read_text(errors="replace").strip()
    lines = body.splitlines()
    hash_i = next((i for i, line in enumerate(lines) if line.lstrip().startswith("#")), None)
    if hash_i is None:
        stop_i = next((i for i, line in enumerate(lines) if line.startswith(("Sources:", "📌 Pin this comment", "Posting:", "Image credits:", "Alt text:"))), len(lines))
        caption, hashtags = "\n".join(lines[:stop_i]).strip(), ""
    else:
        caption, hashtags = "\n".join(lines[:hash_i]).strip(), lines[hash_i].strip()
    copy = (caption + ("\n\n" + hashtags if hashtags else "")).strip()
    alt = pinned = ""
    for i, line in enumerate(lines):
        low = line.strip().lower()
        if low == "alt text:" or low.startswith("alt text:"):
            vals = [line.split(":", 1)[1].strip()] if ":" in line and line.split(":", 1)[1].strip() else []
            for nxt in lines[i + 1:]:
                if not nxt.strip(): break
                vals.append(nxt.strip())
            alt = "\n".join(vals).strip()
        if "Pin this comment" in line:
            vals = []
            tail = line.split(":", 1)[1].strip() if ":" in line else ""  # "📌 Pin this comment after posting: <text>"
            if tail: vals.append(tail)
            for nxt in lines[i + 1:]:
                if not nxt.strip(): break
                vals.append(nxt.strip())
            pinned = "\n".join(vals).strip()
    return {"caption": caption, "hashtags": hashtags, "copy": copy, "alt": alt, "pinned": pinned, "body": body}


def published(kind=None):
    """{slug: record} of everything this tool has published."""
    out = {}
    try:
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if kind is None or r.get("type") == kind:
                out[r["slug"]] = r
    except (OSError, ValueError):
        pass
    return out


def status(slug):
    try:
        return json.loads((STATUS / f"{slug}.json").read_text())
    except (OSError, ValueError):
        return {}


def _status(slug, state, msg, **extra):
    STATUS.mkdir(parents=True, exist_ok=True)
    rec = {"state": state, "msg": msg, "ts": datetime.datetime.now().isoformat(timespec="seconds"), "pid": os.getpid(), **extra}
    (STATUS / f"{slug}.json").write_text(json.dumps(rec))
    print(f"  [{state}] {msg}")


def reel(slug, dry_run=True):
    video = next(OUT.glob(f"*/{slug}.mp4"), None)
    if not video:
        raise SystemExit(f"no finished reel for {slug}")
    if not dry_run and slug in published("reel"):
        raise SystemExit(f"{slug} is already on Instagram: {published('reel')[slug].get('permalink')}")
    parts = parse_caption_parts(video.with_suffix(".txt"))
    caption = parts["copy"][:2200]
    if not caption:
        raise SystemExit("caption missing — refusing to post a reel without one")
    uid = _cfg()["ig_user_id"]
    _status(slug, "posting", "Uploading the video to Instagram…")
    params = {"media_type": "REELS", "caption": caption, "share_to_feed": "true"}
    uploaded = []
    key = f"{slug}-{int(time.time())}"
    try:
        cover = video.with_suffix(".cover.jpg")
        if cover.exists():
            url, ref = upload_public(cover, key)
            uploaded.append(ref)
            params["cover_url"] = url
        url, ref = upload_public(video, key)
        uploaded.append(ref)
        cid = _post(f"{uid}/media", video_url=url, **params)["id"]
        _status(slug, "posting", "Instagram is processing the video…")
        _wait_ready(cid, tries=120, every=5)
    finally:
        cleanup(uploaded)
    if dry_run:
        _status(slug, "dry-run", f"Dry run OK — container {cid} ready, NOT published")
        return None
    _status(slug, "posting", "Publishing…")
    media = _post(f"{uid}/media_publish", creation_id=cid)["id"]
    link = insights._get(media, fields="permalink").get("permalink")
    note = ""
    if parts["pinned"]:
        try:
            _post(f"{media}/comments", message=parts["pinned"][:2200])
            note = " · first comment added (pin it in the app)"
        except RuntimeError as e:
            note = f" · couldn't add the comment ({str(e)[:80]})"
    with LOG.open("a") as fh:
        fh.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"), "slug": slug, "type": "reel",
                             "media_id": media, "permalink": link}) + "\n")
    _status(slug, "done", f"Posted ✓{note}", link=link)
    print(f"  🚀 published: {link}")
    return link


def carousel(slug, dry_run=True):
    folder = next(OUT.glob(f"*/{slug}.carousel"), None)
    if not folder:
        raise SystemExit(f"no carousel for {slug} — make it first (dashboard 🎠 Make carousel)")
    slides = sorted(folder.glob("*.jpg"))[:10]
    if len(slides) < 2:
        raise SystemExit("a carousel needs 2–10 slides")
    cap_file = folder.with_name(f"{slug}.carousel.txt")
    caption = cap_file.read_text().split("\nSources:")[0].strip() if cap_file.exists() else ""
    uid = _cfg()["ig_user_id"]
    print(f"{'DRY RUN — ' if dry_run else ''}carousel {slug}: {len(slides)} slides · caption {len(caption)} chars")
    children, uploaded = [], []
    key = f"{slug}-{int(time.time())}"
    try:
        for s in slides:
            url, ref = upload_public(s, key)
            uploaded.append(ref)
            cid = _post(f"{uid}/media", image_url=url, is_carousel_item="true")["id"]
            children.append(cid)
            print(f"  slide {s.name} → container {cid}")
        for cid in children:
            _wait_ready(cid)
        parent = _post(f"{uid}/media", media_type="CAROUSEL", children=",".join(children), caption=caption)["id"]
        _wait_ready(parent)
        print(f"  carousel container {parent} ready")
    finally:
        cleanup(uploaded)  # Instagram has copied the images once the containers are FINISHED
    if dry_run:
        print("  ✅ dry run OK — everything is ready; NOT published (unpublished containers expire within 24 h)")
        return None
    media = _post(f"{uid}/media_publish", creation_id=parent)["id"]
    link = insights._get(media, fields="permalink").get("permalink")
    with LOG.open("a") as fh:
        fh.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"), "slug": slug, "type": "carousel",
                             "media_id": media, "permalink": link, "slides": len(slides)}) + "\n")
    print(f"  🚀 published: {link}")
    return link


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == "reel":
        try:
            reel(a[1], dry_run="--dry-run" in a)
        except BaseException as e:
            if not isinstance(e, SystemExit) or e.code not in (0, None):
                _status(a[1], "error", str(e).splitlines()[0][:300] if str(e) else type(e).__name__)
            raise
    elif len(a) >= 2 and a[0] == "carousel":
        carousel(a[1], dry_run="--dry-run" in a)
    else:
        print(__doc__)
