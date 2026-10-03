"""Publish to Instagram (only when the owner asks) — carousels today, via the Instagram API with Instagram Login.

  .venv/bin/python scripts/publish.py carousel <slug> --dry-run   # upload + build containers, DON'T publish
  .venv/bin/python scripts/publish.py carousel <slug>             # publish for real (owner-approved)

Instagram fetches media from public HTTPS URLs, so slides are uploaded to the owner's public GitHub repo MEDIA_REPO
(raw.githubusercontent.com URLs) and deleted again right after Instagram has fetched them (they are public on
Instagram anyway). Every publish is recorded in factory/state/published.jsonl.
"""
import base64, datetime, json, pathlib, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import insights  # noqa: E402  (token, API base)

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "output" / "factory"
LOG = ROOT / "factory" / "state" / "published.jsonl"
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


def _wait_ready(cid, tries=30):
    for _ in range(tries):
        st = insights._get(cid, fields="status_code,status").get("status_code")
        if st == "FINISHED":
            return
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"container {cid} {st}")
        time.sleep(4)
    raise RuntimeError(f"container {cid} not ready in time")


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
    if len(a) >= 2 and a[0] == "carousel":
        carousel(a[1], dry_run="--dry-run" in a)
    else:
        print(__doc__)
