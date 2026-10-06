"""Instagram analytics → the brain learns what keeps people watching (read-only; posting lives in publish.py).

Setup (once):  .venv/bin/python scripts/insights.py setup <ACCESS_TOKEN>
   Preferred: an "Instagram API with Instagram Login" token (starts with IG…, scopes instagram_business_basic +
   instagram_business_manage_insights) from a free Meta developer app — no Facebook Page needed; auto-renewed.
   Also accepted: a Facebook-Login user token (instagram_basic, instagram_manage_insights, pages_show_list,
   pages_read_engagement) for an Instagram account linked to a Facebook Page.
   The Instagram account must be Professional (Creator or Business).
Then:          .venv/bin/python scripts/insights.py sync      # fetch reels + metrics, match them to factory videos
               .venv/bin/python scripts/insights.py report    # what worked (used by the brain)
Posts are matched one-to-one to factory videos: posted from the dashboard → caption → cover frame (strict) → title
words, never to a video newer than the post (unmatched posts stay "ig-<id>" with their own caption), and
tagged "live" or "animated" so the two formats can be compared.
The worker runs `sync` automatically every 6 hours when configured. The token is stored only on this Mac
(factory/state/instagram.json, chmod 600).
"""
import json, os, pathlib, re, sys, time, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
ST = ROOT / "factory" / "state"
CFG = ST / "instagram.json"
DATA = ST / "insights.json"
GRAPH = "https://graph.facebook.com/v23.0"
METRICS = ["views", "reach", "ig_reels_avg_watch_time", "ig_reels_video_view_total_time", "saved", "shares", "comments",
           "likes", "total_interactions", "reels_skip_rate"]


IG_GRAPH = "https://graph.instagram.com/v23.0"


def _base(cfg):
    # Instagram-Login tokens (start with "IG") use graph.instagram.com; Facebook-Login tokens use graph.facebook.com
    return IG_GRAPH if cfg.get("mode") == "instagram" or cfg["access_token"].startswith("IG") else GRAPH


def _get(path, **params):
    cfg = json.loads(CFG.read_text())
    params["access_token"] = cfg["access_token"]
    url = f"{_base(cfg)}/{path}?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=40) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:400]
        raise RuntimeError(f"Graph API {e.code}: {body}")


def _save(d):
    CFG.write_text(json.dumps(d))
    os.chmod(CFG, 0o600)


def setup(token):
    token = token.strip()
    if token.startswith("IG"):  # Instagram API with Instagram Login — no Facebook Page needed
        _save({"access_token": token, "mode": "instagram"})
        me = _get("me", fields="user_id,username,account_type")
        _save({"access_token": token, "mode": "instagram", "ig_user_id": me.get("user_id") or me.get("id"),
               "username": me.get("username"), "refreshed": time.strftime("%Y-%m-%d")})
        refresh(force=True)
        print(f"✓ connected to @{me.get('username')} ({me.get('account_type', '?')}) — read-only analytics")
        return
    _save({"access_token": token})
    pages = _get("me/accounts", fields="name,instagram_business_account{id,username}").get("data", [])
    acct = next((p["instagram_business_account"] for p in pages if p.get("instagram_business_account")), None)
    if not acct:
        CFG.unlink(missing_ok=True)
        sys.exit("✗ No Instagram Creator/Business account linked to a Facebook Page was found for this token.")
    CFG.write_text(json.dumps({"access_token": token.strip(), "ig_user_id": acct["id"], "username": acct.get("username")}))
    os.chmod(CFG, 0o600)
    print(f"✓ connected to @{acct.get('username')} (id {acct['id']}) — read-only analytics")


def refresh(force=False):
    """Instagram-Login tokens last 60 days — renew them every ~20 days (free, automatic)."""
    if not CFG.exists():
        return
    cfg = json.loads(CFG.read_text())
    if cfg.get("mode") != "instagram":
        return
    last = cfg.get("refreshed", "1970-01-01")
    if not force and time.time() - time.mktime(time.strptime(last, "%Y-%m-%d")) < 20 * 86400:
        return
    url = f"https://graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token&access_token={cfg['access_token']}"
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            d = json.load(r)
        cfg.update(access_token=d["access_token"], refreshed=time.strftime("%Y-%m-%d"))
        _save(cfg)
    except Exception as e:
        print(f"token refresh failed (still valid until it expires): {e}")


def _norm(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def _factory_videos():
    out = {}
    for txt in (ROOT / "output" / "factory").glob("*/*.txt"):
        if txt.name.endswith(".carousel.txt"):
            continue
        first = txt.read_text(errors="replace").strip().splitlines()[:1]
        if first:
            out[txt.stem] = _norm(first[0])
    hist = {}
    hf = ST / "history.jsonl"
    if hf.exists():
        for l in hf.read_text().splitlines():
            if l.strip():
                h = json.loads(l)
                hist[h["slug"]] = h
    return out, hist


FRAME_HASHES = ST / "frame_hashes.json"
ANIM_START = "2026-10-05T12:00"  # posts before the animated format existed are all live footage


def _dhash(img):
    from PIL import Image
    g = img.convert("L").resize((9, 8), Image.LANCZOS)
    px = list(g.tobytes())
    return sum(1 << i for i in range(64) if px[(i // 8) * 9 + i % 8] > px[(i // 8) * 9 + i % 8 + 1])


def _video_hashes():
    """dhash of one frame per second of every finished factory video (cached; captions are hand-written, so posts
    are matched to videos by their cover frame instead)."""
    import subprocess, tempfile
    from PIL import Image
    cache = json.loads(FRAME_HASHES.read_text()) if FRAME_HASHES.exists() else {}
    vids = {}
    for mp4 in sorted((ROOT / "output" / "factory").glob("*/*.mp4"), key=lambda p: p.stat().st_mtime):
        if not mp4.name.endswith(".broll.mp4"):
            vids[mp4.stem] = mp4
    for slug, mp4 in vids.items():
        key = f"{mp4.stat().st_size}:{int(mp4.stat().st_mtime)}"
        if cache.get(slug, {}).get("key") == key:
            continue
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(mp4), "-vf", "fps=2,scale=90:160",
                            f"{td}/%03d.png"], capture_output=True)
            hs = [_dhash(Image.open(p)) for p in sorted(pathlib.Path(td).glob("*.png"))]
            hs = [h for h in hs if 12 <= bin(h).count("1") <= 52]  # flat / dark frames match anything — skip them
        cover = mp4.with_suffix(".cover.jpg")
        if cover.exists():
            hs.append(_dhash(Image.open(cover)))
        cache[slug] = {"key": key, "h": hs}
    FRAME_HASHES.write_text(json.dumps(cache))
    _, hist = _factory_videos()
    return {s: v["h"] for s, v in cache.items() if s in vids or s in hist}  # deleted reels stay matchable


def _match_thumb(url, hashes):
    """(slug, distance) of the one reel whose frames clearly match the post's cover, else (None, 99)."""
    import io
    from PIL import Image
    try:
        with urllib.request.urlopen(url, timeout=40) as r:
            h = _dhash(Image.open(io.BytesIO(r.read())))
    except Exception:
        return None, 99
    if not 12 <= bin(h).count("1") <= 52:
        return None, 99
    ranked = sorted((min(bin(h ^ x).count("1") for x in hs), s) for s, hs in hashes.items() if hs)
    if not ranked or ranked[0][0] > 6 or (len(ranked) > 1 and ranked[1][0] - ranked[0][0] < 3):
        return None, 99  # too far, or two reels look alike → don't guess
    return ranked[0][1], ranked[0][0]


STOP = set("the a an and or of to in on at for is are was were be it its this that these those with from by as you your "
           "my our we they he she his her their what why how when who which not no yes can did does do just so than "
           "into out up down over under one two send friend tag wait watch part about more most very really still".split())


def _words(t):
    return {w[:-1] if len(w) > 4 and w.endswith("s") else w for w in _norm(t).split() if len(w) >= 4 and w not in STOP}


def _made_at(slug, hist):
    """Earliest moment the reel can have been posted (start of the day it was finished, local time) — a post older
    than its video can't be that video."""
    import datetime
    d = (hist.get(slug) or {}).get("date")
    if not d:
        return None
    try:
        return datetime.datetime.fromisoformat(d).astimezone(datetime.timezone.utc)
    except ValueError:
        return None


def _posted_ok(slug, m, hist):
    import datetime
    made = _made_at(slug, hist)
    try:
        when = datetime.datetime.strptime(m.get("timestamp", ""), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return True
    return made is None or when >= made


def _match_words(cap, hist, taken):
    """Unique factory reel sharing ≥2 meaningful words (title + slug) with the caption."""
    cw = _words(cap)
    if not cw:
        return None
    shared = sorted(((cw & (_words(h.get("title", "")) | _words(s.replace("-", " "))), s)
                     for s, h in hist.items() if s not in taken), key=lambda x: len(x[0]), reverse=True)
    if not shared or not shared[0][0] or (len(shared) > 1 and len(shared[0][0]) <= len(shared[1][0])):
        return None
    best, slug = shared[0]
    # two shared words, or one long distinctive word (e.g. "goosebump") that no other reel shares
    return slug if len(best) >= 2 or max(map(len, best)) >= 8 else None


def kind_of(slug):
    """'animated' (flat-vector world) or 'live' (footage/AI clips) — for comparing the two formats."""
    sp = ROOT / "specs" / f"{slug}.json"
    try:
        return "animated" if json.loads(sp.read_text()).get("world") else "live"
    except Exception:
        return "?"


def _metrics(media_id):
    try:
        d = _get(f"{media_id}/insights", metric=",".join(METRICS))
        return {m["name"]: (m.get("values") or [{}])[0].get("value", m.get("total_value", {}).get("value")) for m in d.get("data", [])}
    except RuntimeError:
        res = {}
        for m in METRICS:  # some metrics aren't available on every account/version — fetch what works
            try:
                d = _get(f"{media_id}/insights", metric=m)
                for x in d.get("data", []):
                    res[x["name"]] = (x.get("values") or [{}])[0].get("value")
            except RuntimeError:
                pass
        return res


def sync():
    if not CFG.exists():
        print("Instagram analytics not configured (.venv/bin/python scripts/insights.py setup <TOKEN>)")
        return 0
    refresh()
    cfg = json.loads(CFG.read_text())
    owner = "me" if cfg.get("mode") == "instagram" else cfg["ig_user_id"]
    media = _get(f"{owner}/media", fields="id,caption,media_product_type,timestamp,permalink,like_count,comments_count,thumbnail_url",
                 limit=50).get("data", [])
    captions, hist = _factory_videos()
    data = json.loads(DATA.read_text()) if DATA.exists() else {}
    prev = {d.get("media_id"): s.removesuffix(".carousel") for s, d in data.items()
            if not s.startswith("ig-") and d.get("match") in ("posted", "caption", "cover", "words")}
    exact = {}
    try:  # reels posted from the dashboard are matched exactly
        for line in (ST / "published.jsonl").read_text().splitlines():
            r = json.loads(line)
            if r.get("type") == "reel" and r.get("media_id"):
                exact[r["media_id"]] = r["slug"]
    except (OSError, ValueError):
        pass
    reels = [m for m in media if m.get("media_product_type") == "REELS"]
    # One post ↔ one reel. Strongest evidence first: posted from the dashboard → caption → previous checked match →
    # cover frame → title words; and never a post that went up before its video existed.
    match, taken = {}, set()

    def claim(m, slug, how):
        if slug and slug not in taken and m["id"] not in match and _posted_ok(slug, m, hist):
            match[m["id"]] = (slug, how)
            taken.add(slug)

    for m in reels:
        claim(m, exact.get(m["id"]), "posted")
    for m in reels:
        cap = _norm(m.get("caption"))
        claim(m, next((s for s, c in captions.items() if c and cap.startswith(c[:60])), None), "caption")
    for m in reels:
        p = prev.get(m["id"])
        if p and (_words(m.get("caption")) & (_words((hist.get(p) or {}).get("title", "")) | _words(p.replace("-", " ")))
                  or data.get(p, {}).get("match") == "cover"):
            claim(m, p, data.get(p, {}).get("match"))
    hashes = None
    for m in sorted(reels, key=lambda m: m.get("timestamp", "")):
        if m["id"] not in match and m.get("thumbnail_url"):
            hashes = hashes if hashes is not None else _video_hashes()
            slug, _ = _match_thumb(m["thumbnail_url"], {k: v for k, v in hashes.items() if k not in taken})
            claim(m, slug, "cover")
    for m in reels:
        if m["id"] not in match:
            claim(m, _match_words(m.get("caption"), hist, taken), "words")
    data = {s: d for s, d in data.items() if s.startswith("ig-") or d.get("media_id") not in {r["id"] for r in reels}}
    n = 0
    for m in reels:
        slug, how = match.get(m["id"], (f"ig-{m['id']}", None))
        if not slug.startswith("ig-"):
            data.pop(f"ig-{m['id']}", None)
        met = _metrics(m["id"])
        h = hist.get(slug, {})
        if not h.get("seconds") and not slug.startswith("ig-"):
            mp4 = next(iter(sorted((ROOT / "output").glob(f"**/{slug}.mp4"))), None)
            if mp4:
                import subprocess
                dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)],
                                     capture_output=True, text=True).stdout.strip()
                h = {**h, "seconds": round(float(dur), 1)} if dur else h
        spec_genre = "?"
        if not h.get("genre") and not slug.startswith("ig-"):
            try:
                spec_genre = json.loads((ROOT / "specs" / f"{slug}.json").read_text()).get("genre") or "?"
            except Exception:
                pass
        data[slug] = {"media_id": m["id"], "permalink": m.get("permalink"), "posted": m.get("timestamp"),
                      "title": h.get("title", (m.get("caption") or "")[:80]), "genre": h.get("genre", spec_genre),
                      "kind": kind_of(slug) if not slug.startswith("ig-") else ("live" if (m.get("timestamp") or "") < ANIM_START else "?"),
                      "seconds": h.get("seconds"), "metrics": met, "synced": time.strftime("%Y-%m-%d %H:%M"),
                      "match": how, "caption": (m.get("caption") or "")[:160], "thumb": m.get("thumbnail_url")}
        n += 1
    DATA.write_text(json.dumps(data, indent=1))
    _snapshot(data)
    print(f"✓ synced {n} reel(s)")
    return n


def _snapshot(data):
    """Append one compact views snapshot per sync (kept ~30 days) so the dashboard can show growth."""
    hist = ST / "insights_history.jsonl"
    now = time.time()
    line = {"ts": int(now), "v": {d["media_id"]: (d.get("metrics") or {}).get("views") or 0 for d in data.values() if d.get("media_id")}}
    try:
        keep = [l for l in hist.read_text().splitlines() if l.strip() and json.loads(l).get("ts", 0) > now - 30 * 86400]
    except (OSError, ValueError):
        keep = []
    hist.write_text("\n".join(keep + [json.dumps(line)]) + "\n")


def report(top=8):
    if not DATA.exists():
        print("No Instagram analytics yet.")
        return
    rows = []
    for slug, d in json.loads(DATA.read_text()).items():
        m = d["metrics"]
        awt = (m.get("ig_reels_avg_watch_time") or 0) / 1000  # ms → s
        dur = d.get("seconds") or 0
        rows.append(dict(slug=slug, title=d["title"], genre=d["genre"], views=m.get("views") or 0, avg_watch=round(awt, 1),
                         watch_pct=round(100 * awt / dur) if dur else None, skip=m.get("reels_skip_rate"),
                         shares=m.get("shares") or 0, saves=m.get("saved") or 0))
    rows.sort(key=lambda r: (r["watch_pct"] or 0, r["views"]), reverse=True)
    kinds = {}
    for slug, d in json.loads(DATA.read_text()).items():
        kinds.setdefault(d.get("kind", "?"), []).append(d["metrics"])
    if set(kinds) - {"?"}:
        print("Format comparison (🎥 footage reels vs ✏️ animated reels):")
        for k, ms in sorted(kinds.items()):
            if k == "?":
                continue
            av = lambda f: sum((m.get(f) or 0) for m in ms) / len(ms)
            print(f"  {({'live': 'footage'}).get(k, k):9s} {len(ms):3d} reels · {av('views'):.0f} views · {av('ig_reels_avg_watch_time') / 1000:.1f}s avg watch · "
                  f"skip {av('reels_skip_rate'):.0f}% · {av('shares'):.1f} shares · {av('saved'):.1f} saves")
    print("Reels ranked by % watched (avg watch time ÷ length). Do more of the top, less of the bottom.")
    show = rows[:top] + [None] + rows[-top:] if len(rows) > 2 * top else rows
    for r in show:
        if r is None:
            print("  …")
            continue
        print(f"  {str(r['watch_pct']) + '%' if r['watch_pct'] is not None else '  ?'} watched · {r['avg_watch']}s avg · "
              f"{r['views']} views · skip {r['skip'] if r['skip'] is not None else '?'} · {r['shares']} shares · "
              f"{r['saves']} saves · [{r['genre']}] {r['title']}")


if __name__ == "__main__":
    a = sys.argv[1:] or ["report"]
    {"setup": lambda: setup(a[1]), "sync": sync, "report": report}[a[0]]()
