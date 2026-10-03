"""Free stock-photo search for scene images — relevance-filtered.

Sources, best first (all free to use in videos without attribution, except where noted):
- Pexels   — huge, high-quality library. Needs a free key in factory/state/pexels.key  (pexels.com/api)
- Pixabay  — huge, good library.           Needs a free key in factory/state/pixabay.key (pixabay.com/api/docs)
- Wikimedia Commons — real/historic subjects (people, events, places, species); Public Domain & CC0 only.
- Openverse — CC0 / public-domain pool (small, noisy — kept as the last resort).

Every result must mention the query's key words in its title/tags/description, otherwise it is dropped (this is
what stops "emu running" from returning trains). Kept candidates are centre-cropped to 1024×1024 PNGs.
"""
import html, json, math, pathlib, re, subprocess, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
ST = ROOT / "factory" / "state"
UA = "HiggsfieldLocalFactory/1.0 (personal content tool; contact: local user)"
FILLER = set("""close up closeup macro photo photograph image picture shot view detail of a an the with and in on at to
from for by glowing burning stack covering proud standing dramatic beautiful high quality hd 4k background vintage old
large small big tiny wide aerial top side front showing""".split())


def _key(name):
    f = ST / f"{name}.key"
    return f.read_text().strip() if f.exists() else ""


def _get_json(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _stem(w):
    w = w.lower()
    for suf in ("ing", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def core_words(query):
    words = re.findall(r"[A-Za-z0-9']+", query)
    return [w for w in words if w.lower() not in FILLER] or words


def relevant(text, core):
    toks = {_stem(t) for t in re.findall(r"[A-Za-z0-9']+", text.lower())}
    need = [_stem(w) for w in core]
    hits = sum(1 for w in need if w in toks)
    return hits >= max(1, math.ceil(len(need) * 0.6)), hits


def relaxed(query):
    """Full query first, then shorter keyword versions (long queries often match nothing)."""
    core = core_words(query)
    seen, out = set(), []
    tail = [w for w in core if len(w) >= 4]
    for q in [query, " ".join(core), " ".join(core[:3]), " ".join(core[-2:]), " ".join(core[:2]),
              tail[-1] if tail else ""]:
        q = q.strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    return out


def _pexels(q, n):
    key = _key("pexels")
    if not key:
        return []
    try:
        d = _get_json(f"https://api.pexels.com/v1/search?query={urllib.parse.quote(q)}&per_page={n * 2}", headers={"Authorization": key})
    except Exception:
        return []
    return [dict(kind="stock", provider="pexels", url=p["src"]["large2x"], title=(p.get("alt") or "")[:140],
                 text=p.get("alt") or "", creator=p.get("photographer", "unknown"),
                 license="Pexels License (free, no attribution required)", page=p.get("url", "")) for p in d.get("photos", [])]


def _pixabay(q, n):
    key = _key("pixabay")
    if not key:
        return []
    try:
        d = _get_json(f"https://pixabay.com/api/?key={urllib.parse.quote(key)}&q={urllib.parse.quote(q)}&image_type=photo"
                      f"&safesearch=true&per_page={max(3, n * 2)}")
    except Exception:
        return []
    return [dict(kind="stock", provider="pixabay", url=h["largeImageURL"], title=h.get("tags", "")[:140], text=h.get("tags", ""),
                 creator=h.get("user", "unknown"), license="Pixabay Content License (free, no attribution required)",
                 page=h.get("pageURL", "")) for h in d.get("hits", [])]


def _commons(q, n):
    url = ("https://commons.wikimedia.org/w/api.php?action=query&format=json&generator=search&gsrnamespace=6"
           f"&gsrsearch={urllib.parse.quote(q + ' filetype:bitmap')}&gsrlimit={n * 4}&prop=imageinfo"
           "&iiprop=url|size|extmetadata&iiurlwidth=2400")
    try:
        d = _get_json(url)
    except Exception:
        return []
    out = []
    for p in (d.get("query", {}).get("pages") or {}).values():
        ii = (p.get("imageinfo") or [{}])[0]
        md = ii.get("extmetadata") or {}
        lic = re.sub("<[^>]+>", "", (md.get("LicenseShortName") or {}).get("value", ""))
        if not re.search(r"public domain|\bpd\b|cc0|cc by(-sa)?\b|cc-by", lic, re.I) or re.search(r"\bnc\b|-nc|nd\b", lic, re.I):
            continue
        if (ii.get("width") or 0) < 700 or (ii.get("height") or 0) < 500:
            continue
        desc = html.unescape(re.sub("<[^>]+>", " ", (md.get("ImageDescription") or {}).get("value", "")))
        title = p.get("title", "").replace("File:", "").rsplit(".", 1)[0]
        artist = re.sub("<[^>]+>", "", (md.get("Artist") or {}).get("value", "unknown"))[:80]
        out.append(dict(kind="stock", provider="wikimedia", url=ii.get("thumburl") or ii.get("url"), title=title[:140],
                        text=f"{title} {desc[:400]}", creator=artist.strip() or "unknown", license=lic,
                        page=ii.get("descriptionurl", "")))
    return out


def _nasa(q, n):
    """NASA Image and Video Library — public domain (space, Earth, aviation). No key needed."""
    try:
        d = _get_json(f"https://images-api.nasa.gov/search?q={urllib.parse.quote(q)}&media_type=image&page_size={n * 3}")
    except Exception:
        return []
    out = []
    for it in d.get("collection", {}).get("items", [])[: n * 3]:
        meta = (it.get("data") or [{}])[0]
        link = next((l["href"] for l in it.get("links", []) if l.get("render") == "image"), None)
        if not link:
            continue
        out.append(dict(kind="stock", provider="nasa", url=link.replace("~thumb.", "~large."), title=meta.get("title", "")[:140],
                        text=f"{meta.get('title', '')} {' '.join(meta.get('keywords') or [])} {meta.get('description', '')[:300]}",
                        creator=meta.get("center") or "NASA", license="NASA media (public domain, credit NASA)",
                        page=f"https://images.nasa.gov/details/{meta.get('nasa_id', '')}"))
    return out


def _openverse(q, n):
    out = []
    for extra in ("&category=photograph", ""):
        try:
            d = _get_json(f"https://api.openverse.org/v1/images/?q={urllib.parse.quote(q)}&license=cc0,pdm,by,by-sa&page_size=20{extra}")
        except Exception:
            continue
        for r in d.get("results", []):
            w, h = r.get("width") or 0, r.get("height") or 0
            if w < 700 or h < 500 or max(w, h) / max(1, min(w, h)) > 2.2:
                continue
            tags = " ".join(t.get("name", "") for t in (r.get("tags") or []))
            out.append(dict(kind="stock", provider="openverse/" + (r.get("source") or "?"), url=r["url"],
                            title=(r.get("title") or "")[:140], text=f"{r.get('title') or ''} {tags}",
                            creator=(r.get("creator") or "unknown")[:80],
                            license=f"{r.get('license', '').upper()} {r.get('license_version') or ''}".strip(),
                            page=r.get("foreign_landing_url") or r["url"]))
        if len(out) >= n * 2:
            break
    return out


BLOCKED = re.compile(r"gettyimages|shutterstock|alamy|istockphoto|dreamstime|depositphotos|123rf|stock\.adobe|agefotostock|"
                     r"pinterest|pinimg|facebook|fbcdn|instagram|tiktok|youtube|ytimg|wallpaper|lookaside", re.I)


def _web(q, n):
    """General web image search (DuckDuckGo, no key). Last resort for REAL photos when the free libraries have
    nothing good. Rights are unknown → stock-agency/social sites are skipped and the source is credited."""
    try:
        from ddgs import DDGS
        res = DDGS().images(q, max_results=n * 6, size="Large", type_image="photo", safesearch="moderate")
    except Exception:
        return []
    out = []
    for r in res:
        url, page = r.get("image", ""), r.get("url", "")
        if not url or BLOCKED.search(url) or BLOCKED.search(page) or int(r.get("width") or 0) < 800:
            continue
        host = urllib.parse.urlparse(page).netloc.replace("www.", "")
        out.append(dict(kind="stock", provider=f"web/{host}", url=url, title=(r.get("title") or "")[:140],
                        text=r.get("title") or "", creator=host or "unknown", license="web image (rights unknown — credited)",
                        page=page))
    return out


LICENSED = [_pexels, _pixabay, _nasa, _commons, _openverse]
SOURCES = LICENSED


def _fetch_square(url, dst, size=1024):
    tmp = dst.with_suffix(".dl")
    try:
        r = subprocess.run(["curl", "-sSL", "--max-time", "60", "--max-filesize", "25000000", "-A", UA, "-o", str(tmp), url],
                           capture_output=True)
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 15000:
            return False
        # keep the picture's own shape (Reels layout pans across wide photos): fill 1920 tall (or 1080 wide for
        # very tall images), cap very wide panoramas at 2400 px around the centre
        vf = ("scale='if(gt(a,9/16),-2,1080)':'if(gt(a,9/16),1920,-2)':flags=lanczos,"
              "crop='min(iw,2400)':ih:'(iw-min(iw,2400))/2':0")
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(tmp), "-frames:v", "1", "-vf", vf, str(dst)],
                           capture_output=True)
        return r.returncode == 0 and dst.exists()
    finally:
        tmp.unlink(missing_ok=True)


def candidates(query, n=4, exclude=(), tier="licensed"):
    """Relevant results, best source first; tries shorter versions of the query if needed.
    tier="licensed": free-licence libraries only · tier="web": general web image search."""
    pool, urls = [], set(exclude)
    for q in relaxed(query):
        core = core_words(q)
        for src in (LICENSED if tier == "licensed" else [_web]):
            for c in src(q, n):
                ok, hits = relevant(c.get("text") or c["title"], core)
                if ok and c["url"] not in urls:
                    urls.add(c["url"])
                    c["hits"] = hits  # keyword relevance only — "score" is reserved for the Art Director
                    pool.append(c)
        if len(pool) >= n * 2:
            break
    return pool


def search(query, out_dir, prefix, n=4, start=1, exclude=(), tier="licensed"):
    """Download up to n relevant square candidates as <out_dir>/<prefix>-stock-<k>.png; returns their metadata."""
    out_dir.mkdir(parents=True, exist_ok=True)
    found, k = [], start
    for c in candidates(query, n, exclude, tier):
        if len(found) >= n:
            break
        dst = out_dir / f"{prefix}-stock-{k}.png"
        if _fetch_square(c["url"], dst):
            c.pop("text", None)
            c.update(id=f"stock-{k}", file=dst.name, query=query)
            found.append(c)
            k += 1
    return found


# ───────────── stock VIDEO (b-roll) — full-screen 9:16 clips ─────────────
def _pixabay_videos(q, n):
    key = _key("pixabay")
    if not key:
        return []
    try:
        d = _get_json(f"https://pixabay.com/api/videos/?key={urllib.parse.quote(key)}&q={urllib.parse.quote(q)}"
                      f"&safesearch=true&per_page={max(3, n * 3)}")
    except Exception:
        return []
    out = []
    for h in d.get("hits", []):
        vs = [v for v in h.get("videos", {}).values() if v.get("url") and v.get("height", 0) >= 720]
        if not vs or h.get("duration", 0) < 4:
            continue
        hd = [v for v in vs if v["height"] >= 1080 and v.get("size", 0) <= 30e6]
        v = min(hd or vs, key=lambda v: v.get("size", 1e12))
        if v.get("size", 0) > 60e6:
            continue
        out.append(dict(kind="video", provider="pixabay-video", url=v["url"], title=h.get("tags", "")[:140], text=h.get("tags", ""),
                        creator=h.get("user", "unknown"), license="Pixabay Content License (free, no attribution required)",
                        page=h.get("pageURL", ""), duration=h.get("duration")))
    return out


def _fetch_vertical_clip(url, dst, seconds=6.0, duration=None):
    tmp = dst.with_suffix(".dl")
    try:
        r = subprocess.run(["curl", "-sSL", "--max-time", "420", "-A", UA, "-o", str(tmp), url], capture_output=True)
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 100000:
            return False
        start = "1" if (duration or 10) >= seconds + 2 else "0"
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", start, "-i", str(tmp), "-t", str(seconds), "-an",
                            "-vf", "crop=ih*9/16:ih,scale=1080:1920:flags=lanczos,fps=30,format=yuv420p",
                            "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-movflags", "+faststart", str(dst)],
                           capture_output=True)
        if r.returncode != 0 or not dst.exists():
            return False
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(seconds / 2), "-i", str(dst), "-frames:v", "1",
                        "-vf", "scale=540:960", str(dst.with_suffix(".jpg"))], capture_output=True)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def search_videos(query, out_dir, prefix, n=3, start=1, exclude=(), seconds=6.0):
    """Download up to n relevant b-roll clips as <prefix>-video-<k>.mp4 (1080×1920, muted) + .jpg poster frame."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pool, urls = [], set(exclude)
    for q in relaxed(query):
        for c in _pixabay_videos(q, n):
            if relevant(c["text"], core_words(q))[0] and c["url"] not in urls:
                urls.add(c["url"])
                pool.append(c)
        if len(pool) >= n * 2:
            break
    found, k = [], start
    for c in pool:
        if len(found) >= n:
            break
        dst = out_dir / f"{prefix}-video-{k}.mp4"
        if _fetch_vertical_clip(c["url"], dst, seconds, c.get("duration")):
            c.pop("text", None)
            c.update(id=f"video-{k}", file=dst.name, poster=dst.with_suffix(".jpg").name, query=query)
            found.append(c)
            k += 1
    return found


if __name__ == "__main__":
    import sys
    for c in candidates(" ".join(sys.argv[1:]) or "emu running", n=4)[:8]:
        print(f"{c['provider']:<22} {c['license'][:22]:<22} {c['title'][:70]}")
