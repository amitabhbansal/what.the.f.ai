"""Free stock-photo search for scene images — relevance-filtered.

Sources, best first (all free to use in videos without attribution, except where noted):
- Pexels   — huge, high-quality library. Needs a free key in factory/state/pexels.key  (pexels.com/api)
- Pixabay  — huge, good library.           Needs a free key in factory/state/pixabay.key (pixabay.com/api/docs)
- Wikimedia Commons — real/historic subjects (people, events, places, species); Public Domain & CC0 only.
- Openverse — CC0 / public-domain pool (small, noisy — kept as the last resort).
- Video b-roll: Pixabay first, then Coverr (free key in factory/state/coverr.key, coverr.co/developers; AI clips skipped),
  Wikimedia Commons, NASA, and Internet Archive public-domain/CC clips.

Every result must mention the query's key words in its title/tags/description, otherwise it is dropped (this is
what stops "emu running" from returning trains). Kept candidates are centre-cropped to 1024×1024 PNGs.
"""
import html, json, math, pathlib, re, subprocess, urllib.parse, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
ST = ROOT / "factory" / "state"
UA = "HiggsfieldLocalFactory/1.0 (personal content tool; contact: local user)"
FILLER = set("""close up closeup macro photo photograph image picture shot view detail of a an the with and in on at to
from for by glowing burning stack covering proud standing dramatic beautiful high quality hd 4k background vintage old
large small big tiny wide aerial top side front showing full over under near into across through about very""".split())


def _key(name):
    f = ST / f"{name}.key"
    return f.read_text().strip() if f.exists() else ""


def _get_json(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _strip_html(s):
    return html.unescape(re.sub("<[^>]+>", " ", str(s or ""))).strip()


def _license_ok(name="", url=""):
    lic = _strip_html(f"{name} {url}").lower()
    if re.search(r"\bnc\b|-nc|noncommercial|\bnd\b|-nd|no derivatives|all rights reserved", lic):
        return False
    return bool(re.search(r"public domain|\bpd\b|cc0|pdm|creativecommons\.org/publicdomain|"
                          r"\bcc[- ]by(?:[- ]sa)?\b|creativecommons\.org/licenses/by(?:-sa)?/", lic))


def _head_size(url, timeout=12):
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return int(r.headers.get("content-length") or 0)
    except Exception:
        return 0


def _stem(w):
    w = w.lower()
    for suf in ("ing", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


def core_words(query):
    words = re.findall(r"[A-Za-z0-9']+", query)
    return [w for w in words if w.lower() not in FILLER] or words


# words too generic to identify a subject on their own ("swimming closeup" must never stand in for "axolotl")
GENERIC = set("""swimming swim underwater water ocean sea lake river sky night day light dark people person man woman men women
kid kids child children crowd city street road building house room home pile heap group raw metal us usa uk modern
production facility factory running run flying fly walking walk moving falling jumping eating sleeping looking
slow fast motion timelapse time lapse scene nature animal animals wildlife background texture surface ground floor
field forest tree trees grass snow ice rock rocks stone sand beach mountain cloud clouds sun rain fire smoke
red blue green white black yellow orange purple pink gold silver brown grey gray""".split())


def anchor(query):
    """The subject word a result must contain: the first core word that isn't generic ('axolotl' in 'axolotl swimming
    closeup', 'pennies' in 'pile of US pennies', 'icicle' in 'icicle underwater antarctica')."""
    core = core_words(query)
    return next((w for w in core if w.lower() not in GENERIC and len(w) >= 3), core[0] if core else "")


def relevant(text, core, must=""):
    toks = {_stem(t) for t in re.findall(r"[A-Za-z0-9']+", text.lower())}
    need = [_stem(w) for w in core]
    hits = sum(1 for w in need if w in toks)
    if must and _stem(must.lower()) not in toks:
        return False, hits
    return hits >= max(1, math.ceil(len(need) * 0.6)), hits


def relaxed(query):
    """Full query first, then shorter keyword versions (long queries often match nothing). Every version keeps the
    subject (anchor) — dropping it is how "axolotl swimming" turned into videos of swimmers."""
    core = core_words(query)
    a = anchor(query)
    rest = [w for w in core if w.lower() != a.lower()]
    seen, out = set(), []
    for q in [query, " ".join(core), " ".join([a] + rest[:2]), " ".join([a] + rest[:1]), a]:
        q = q.strip()
        if q and q.lower() not in seen and (not a or a.lower() in q.lower()):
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
        lic_url = (md.get("LicenseUrl") or {}).get("value", "")
        if not _license_ok(lic, lic_url):
            continue
        if (ii.get("width") or 0) < 700 or (ii.get("height") or 0) < 500:
            continue
        desc = _strip_html((md.get("ImageDescription") or {}).get("value", ""))
        title = p.get("title", "").replace("File:", "").rsplit(".", 1)[0]
        artist = _strip_html((md.get("Artist") or {}).get("value", "unknown"))[:80]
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
                     r"pinterest|pinimg|facebook|fbcdn|instagram|tiktok|youtube|ytimg|wallpaper|lookaside|"
                     r"craiyon|lexica|nightcafe|openart|playground|civitai|midjourney|starryai|dreamstudio|leonardo\.ai|"
                     r"pngtree|vecteezy|freepik|artstation|deviantart|inspiredpencil|clipart|cartoon", re.I)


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
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(tmp), "-frames:v", "1", "-vf", vf,
                            "-q:v", "2", str(dst)],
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
                ok, hits = relevant(c.get("text") or c["title"], core, must=anchor(query))
                if ok and c["url"] not in urls:
                    urls.add(c["url"])
                    c["hits"] = hits  # keyword relevance only — "score" is reserved for the Art Director
                    pool.append(c)
        if len(pool) >= n * 2:
            break
    return pool


def search(query, out_dir, prefix, n=4, start=1, exclude=(), tier="licensed"):
    """Download up to n relevant photo candidates as <out_dir>/<prefix>-stock-<k>.jpg; returns their metadata."""
    out_dir.mkdir(parents=True, exist_ok=True)
    found, k = [], start
    for c in candidates(query, n, exclude, tier):
        if len(found) >= n:
            break
        dst = out_dir / f"{prefix}-stock-{k}.jpg"
        if _fetch_square(c["url"], dst):
            c.pop("text", None)
            c.update(id=f"stock-{k}", file=dst.name, query=query)
            found.append(c)
            k += 1
    return found


def press_media(urls, out_dir, prefix, query=""):
    """Images/video named in a spec's press_media (an institution's own press release — trends.PRESS_OK), credited
    to the host. Videos become 9:16 b-roll clips, images photo candidates; the Art Director still scores them."""
    out_dir.mkdir(parents=True, exist_ok=True)
    found = []
    for k, url in enumerate(urls, 90):  # numeric ids ≥90 stay clear of the library/web candidates' numbering
        host = urllib.parse.urlparse(url).netloc.replace("www.", "")
        meta = dict(provider=f"press/{host}", url=url, title=f"press release media ({host})", creator=host,
                    license="institution press-release media (credited)", page=url, query=query)
        if re.search(r"\.(mp4|mov|webm|m4v)(\?|$)", url, re.I):
            dst = out_dir / f"{prefix}-video-{k}.mp4"
            if _fetch_vertical_clip(url, dst, 6.0):
                found.append(dict(meta, kind="video", id=f"video-{k}", file=dst.name, poster=dst.with_suffix(".jpg").name))
        else:
            dst = out_dir / f"{prefix}-stock-{k}.jpg"
            if _fetch_square(url, dst):
                found.append(dict(meta, kind="stock", id=f"stock-{k}", file=dst.name))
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


def _coverr_videos(q, n):
    key = _key("coverr")
    if not key:
        return []
    try:
        d = _get_json(f"https://api.coverr.co/videos?query={urllib.parse.quote(q)}&page_size={max(6, n * 3)}&urls=true",
                      headers={"Authorization": f"Bearer {key}"})
    except Exception:
        return []
    out = []
    qwords = {w.lower() for w in core_words(q)}
    people = re.compile(r"\b(man|woman|men|women|person|people|girl|boy|couple|child|kid)\b", re.I)
    for h in d.get("hits", []):
        urls = h.get("urls") or {}
        url = urls.get("mp4_download") or urls.get("mp4")
        text = " ".join([h.get("title", ""), h.get("description", ""), " ".join(h.get("tags") or [])])
        title = h.get("title", "")
        if people.search(title) and not people.search(q):
            continue
        if (not url or h.get("is_ai_generated") or h.get("is_ai") or h.get("is_premium")
                or re.search(r"\bai[- ]generat|user-ai-generation", text + url, re.I)):
            continue
        try:
            dur = float(h.get("duration") or 0)
        except (TypeError, ValueError):
            dur = 0.0
        if dur < 4 or (h.get("max_height") or 0) < 720:
            continue
        out.append(dict(kind="video", provider="coverr-video", url=url, title=h.get("title", "")[:140], text=text,
                        creator="Coverr", license="Coverr License (free, commercial use, no attribution required)",
                        page=f"https://coverr.co/videos/{h.get('slug') or h.get('id', '')}", duration=dur,
                        ping=f"https://api.coverr.co/videos/{h.get('id')}/stats/downloads"))
    out.sort(key=lambda c: -sum(w in c["title"].lower() for w in qwords))
    return out


def _coverr_ping(url):
    try:
        req = urllib.request.Request(url, method="PATCH", headers={"User-Agent": UA, "Authorization": f"Bearer {_key('coverr')}"})
        urllib.request.urlopen(req, timeout=10).close()
    except Exception:
        pass


def _best_commons_video(ii, vi):
    duration = vi.get("duration") or ii.get("duration") or 0
    choices = []
    if ii.get("url"):
        choices.append(dict(src=ii.get("url"), width=ii.get("width") or vi.get("width") or 0,
                            height=ii.get("height") or vi.get("height") or 0, size=ii.get("size") or vi.get("size") or 0,
                            type=ii.get("mime") or vi.get("mime") or "", bandwidth=0, original=True))
    for d in vi.get("derivatives") or []:
        choices.append(dict(src=d.get("src"), width=d.get("width") or 0, height=d.get("height") or 0, size=0,
                            type=d.get("type") or "", bandwidth=d.get("bandwidth") or 0, original=False))
    good = []
    for c in choices:
        if not c.get("src") or c["width"] < 640 or c["height"] < 320:
            continue
        if c.get("size") and c["size"] > 220_000_000:
            continue
        br = c.get("bandwidth") or ((c.get("size") or 0) * 8 / max(1, duration))
        if br and br < 120_000:
            continue
        mime = c.get("type", "").lower()
        score = min(c["width"], 1280)
        if "mp4" in mime or "h.264" in mime or "mpeg4" in mime or "quicktime" in mime:
            score += 250
        if c.get("original"):
            score += 100
        if c["width"] > 1920 or c["height"] > 1080:
            score -= 200
        good.append((score, c))
    return max(good, key=lambda x: x[0], default=(0, None))[1]


def _commons_videos(q, n):
    url = ("https://commons.wikimedia.org/w/api.php?action=query&format=json&generator=search&gsrnamespace=6"
           f"&gsrsearch={urllib.parse.quote(q + ' filetype:video')}&gsrlimit={max(8, n * 5)}"
           "&prop=imageinfo|videoinfo&iiprop=url|size|extmetadata|mediatype|mime"
           "&viprop=derivatives|url|size|mediatype|mime")
    try:
        d = _get_json(url, timeout=15)
    except Exception:
        return []
    out = []
    for p in (d.get("query", {}).get("pages") or {}).values():
        ii = (p.get("imageinfo") or [{}])[0]
        vi = (p.get("videoinfo") or [ii])[0]
        md = ii.get("extmetadata") or {}
        lic = _strip_html((md.get("LicenseShortName") or {}).get("value", ""))
        lic_url = (md.get("LicenseUrl") or {}).get("value", "")
        if not _license_ok(lic, lic_url):
            continue
        duration = vi.get("duration") or ii.get("duration") or 0
        if duration and duration < 4:
            continue
        best = _best_commons_video(ii, vi)
        if not best:
            continue
        desc = _strip_html((md.get("ImageDescription") or {}).get("value", ""))
        cats = _strip_html((md.get("Categories") or {}).get("value", ""))
        title = p.get("title", "").replace("File:", "").rsplit(".", 1)[0]
        artist = _strip_html((md.get("Artist") or {}).get("value", "unknown"))[:80]
        out.append(dict(kind="video", provider="wikimedia-video", url=best["src"], title=title[:140],
                        text=f"{title} {desc[:600]} {cats[:300]}", creator=artist or "unknown",
                        license=lic or "Wikimedia Commons free license", page=ii.get("descriptionurl", ""),
                        duration=duration, width=best["width"], height=best["height"],
                        bitrate=best.get("bandwidth") or None))
    return out


def _nasa_video_url(manifest):
    try:
        assets = _get_json(manifest, timeout=15)
    except Exception:
        return None
    urls = [u.replace("http://", "https://") for u in assets if isinstance(u, str) and re.search(r"\.mp4($|\?)", u, re.I)]
    if not urls:
        return None
    order = ("~medium.mp4", "~large.mp4", "~mobile.mp4", "~orig.mp4", "~small.mp4", ".mp4")
    ranked = sorted(urls, key=lambda u: next((i for i, tag in enumerate(order) if tag in u.lower()), 99))
    for u in ranked:
        size = _head_size(u)
        if not size or size <= 200_000_000:
            return u
    return None


def _nasa_videos(q, n):
    """NASA Image and Video Library — public domain. No key needed."""
    try:
        d = _get_json(f"https://images-api.nasa.gov/search?q={urllib.parse.quote(q)}&media_type=video&page_size={max(6, n * 4)}",
                      timeout=15)
    except Exception:
        return []
    out = []
    for it in d.get("collection", {}).get("items", []):
        meta = (it.get("data") or [{}])[0]
        url = _nasa_video_url(it.get("href", ""))
        if not url:
            continue
        title = meta.get("title", "")
        out.append(dict(kind="video", provider="nasa-video", url=url, title=title[:140],
                        text=f"{title} {' '.join(meta.get('keywords') or [])} {meta.get('description', '')[:800]}",
                        creator=meta.get("center") or "NASA", license="NASA media (public domain, credit NASA)",
                        page=f"https://images.nasa.gov/details/{meta.get('nasa_id', '')}",
                        duration=None))
        if len(out) >= n * 3:
            break
    return out


def _archive_license(doc, md):
    lic = doc.get("licenseurl") or md.get("licenseurl") or ""
    collection = md.get("collection") or doc.get("collection") or []
    if isinstance(collection, str):
        collection = [collection]
    rights = md.get("rights") or md.get("license") or ""
    if any(str(c).lower() == "prelinger" for c in collection):
        return "Prelinger Archives (public domain)", True
    if _license_ok(lic, lic) or _license_ok(rights, lic):
        label = "Public domain" if re.search("publicdomain|public domain|cc0", f"{lic} {rights}", re.I) else "Creative Commons BY/BY-SA"
        return label, True
    return "", False


def _archive_file_url(identifier, name):
    return f"https://archive.org/download/{urllib.parse.quote(identifier, safe='')}/{urllib.parse.quote(name, safe='')}"


def _archive_videos(q, n):
    docs, seen = [], set()
    core = core_words(q)
    queries = [
        f"{q} AND mediatype:movies AND licenseurl:*publicdomain*",
        f"{q} AND mediatype:movies AND licenseurl:*creativecommons*",
        f"{q} AND mediatype:movies AND collection:prelinger",
    ]
    for query in queries:
        try:
            url = "https://archive.org/advancedsearch.php?" + urllib.parse.urlencode({
                "q": query, "fl[]": ["identifier", "title", "licenseurl", "description", "creator", "collection"],
                "rows": max(20, n * 8), "output": "json"}, doseq=True)
            data = _get_json(url, timeout=15)
        except Exception:
            continue
        for doc in data.get("response", {}).get("docs", []):
            ident = doc.get("identifier")
            if ident and ident not in seen:
                seen.add(ident)
                docs.append(doc)
    docs.sort(key=lambda d: relevant(f"{d.get('title', '')} {_strip_html(d.get('description', ''))}", core)[1], reverse=True)
    out = []
    for doc in docs:
        ident = doc.get("identifier")
        try:
            mdj = _get_json(f"https://archive.org/metadata/{urllib.parse.quote(ident)}", timeout=15)
        except Exception:
            continue
        md = mdj.get("metadata") or {}
        lic, ok = _archive_license(doc, md)
        if not ok:
            continue
        title = doc.get("title") or md.get("title") or ident
        creator = doc.get("creator") or md.get("creator") or "Internet Archive"
        if isinstance(creator, list):
            creator = ", ".join(str(c) for c in creator[:2])
        desc = _strip_html(doc.get("description") or md.get("description") or "")
        subject = md.get("subject") or ""
        if isinstance(subject, list):
            subject = " ".join(str(s) for s in subject)
        files = []
        for f in mdj.get("files", []):
            name = f.get("name") or ""
            fmt = (f.get("format") or "").lower()
            if not re.search(r"\.(mp4|m4v|mov)$", name, re.I) and "h.264" not in fmt and "mpeg4" not in fmt:
                continue
            size = int(float(f.get("size") or 0))
            duration = float(f.get("length") or f.get("duration") or 0)
            if size and size > 300_000_000:
                continue
            if duration and duration < 4:
                continue
            br = (size * 8 / duration) if size and duration else 0
            if br and br < 160_000:
                continue
            score = (200 if "h.264" in fmt or name.lower().endswith(".mp4") else 0) - (size / 1_000_000 if size else 80)
            files.append((score, name, duration, br, size))
        if not files:
            continue
        _, name, duration, br, size = max(files)
        start_at = None
        if duration:
            start_at = min(max(8.0, duration * 0.2), max(0.0, duration - 8.0))
        text = f"{title} {desc[:800]} {subject[:300]} {md.get('date', '')}"
        hits = relevant(text, core)[1]
        title_hits = relevant(str(title), core)[1]
        out.append(dict(kind="video", provider="internet-archive-video", url=_archive_file_url(ident, name),
                        title=str(title)[:140], text=text,
                        creator=str(creator)[:100], license=lic, page=f"https://archive.org/details/{ident}",
                        duration=duration or None, bitrate=br or None, size=size or None, start_at=start_at,
                        direct=True, _hits=hits, _title_hits=title_hits))
    out.sort(key=lambda c: (c.get("_title_hits", 0), c.get("_hits", 0), c.get("duration") or 0), reverse=True)
    for c in out:
        c.pop("_hits", None)
        c.pop("_title_hits", None)
    return out[: n * 3]


BAD_VIDEO_TEXT = re.compile(r"\bcartoon|comic|animation|animated|illustration|ai generated|3d render\b", re.I)


def _video_relevant(c, core, required_numbers=(), must=""):
    text = c.get("text") or c.get("title", "")
    if c.get("provider") in ("pixabay-video", "coverr-video") and BAD_VIDEO_TEXT.search(text):
        return False
    ok, _ = relevant(text, core, must=must)
    if not ok:
        return False
    low = text.lower()
    return all(num in low for num in required_numbers)


def _probe_video(path_or_url, timeout=20):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height,bit_rate,duration:format=duration,bit_rate,size",
                            "-of", "json", str(path_or_url)], capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            return {}
        d = json.loads(r.stdout or "{}")
        st = (d.get("streams") or [{}])[0]
        fmt = d.get("format") or {}
        dur = float(st.get("duration") or fmt.get("duration") or 0)
        br = int(float(st.get("bit_rate") or fmt.get("bit_rate") or 0))
        size = int(float(fmt.get("size") or 0))
        if not br and dur and size:
            br = int(size * 8 / dur)
        return dict(width=int(st.get("width") or 0), height=int(st.get("height") or 0), duration=dur, bitrate=br)
    except Exception:
        return {}


def _poster_blank(path):
    try:
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-frames:v", "1",
                            "-vf", "scale=32:32,format=gray", "-f", "rawvideo", "-"],
                           capture_output=True, timeout=10)
        pix = r.stdout
        if r.returncode != 0 or len(pix) < 100:
            return True
        vals = list(pix)
        mean = sum(vals) / len(vals)
        var = sum((v - mean) ** 2 for v in vals) / len(vals)
        return (mean < 6 or mean > 249) and var < 16
    except Exception:
        return True


def _fetch_vertical_clip(url, dst, seconds=6.0, duration=None, start_at=None, direct=False, max_bytes=220_000_000):
    tmp = dst.with_suffix(".dl")
    try:
        src = url
        if not direct:
            r = subprocess.run(["curl", "-sSL", "--max-time", "90", "--max-filesize", str(max_bytes), "-A", UA, "-o", str(tmp), url],
                               capture_output=True, timeout=95)
            if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 100000:
                return False
            probe = _probe_video(tmp)
            if probe and (probe.get("duration", 0) < seconds or probe.get("width", 0) < 640 or probe.get("bitrate", 1) < 120_000):
                return False
            src = str(tmp)
        start = str(start_at if start_at is not None else (1 if (duration or 10) >= seconds + 2 else 0))
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", start, "-i", src, "-t", str(seconds), "-an",
                            "-vf", "crop=ih*9/16:ih,scale=1080:1920:flags=lanczos,fps=30,format=yuv420p",
                            "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-movflags", "+faststart", str(dst)],
                           capture_output=True, timeout=90)
        if r.returncode != 0 or not dst.exists():
            return False
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(seconds / 2), "-i", str(dst), "-frames:v", "1",
                        "-vf", "scale=540:960", str(dst.with_suffix(".jpg"))], capture_output=True, timeout=20)
        out_probe = _probe_video(dst, timeout=10)
        if (not dst.with_suffix(".jpg").exists() or out_probe.get("duration", 0) < seconds * 0.85 or
                _poster_blank(dst.with_suffix(".jpg"))):
            dst.unlink(missing_ok=True)
            dst.with_suffix(".jpg").unlink(missing_ok=True)
            return False
        return True
    except Exception:
        return False
    finally:
        tmp.unlink(missing_ok=True)


def search_videos(query, out_dir, prefix, n=3, start=1, exclude=(), seconds=6.0):
    """Download up to n relevant b-roll clips as <prefix>-video-<k>.mp4 (1080×1920, muted) + .jpg poster frame."""
    out_dir.mkdir(parents=True, exist_ok=True)
    urls = set(exclude)
    found, k = [], start
    sources = (_pixabay_videos, _coverr_videos, _commons_videos, _nasa_videos, _archive_videos)
    query_core = core_words(query)
    required_numbers = tuple(w.lower() for w in query_core if re.search(r"\d", w))
    queries = relaxed(query)  # every version keeps the subject; a 1-word subject search ("axolotl") is the last try
    must = anchor(query)
    if required_numbers:
        seen, queries = set(), []
        for q in (query, " ".join(query_core)):
            q = q.strip()
            if q and q.lower() not in seen:
                seen.add(q.lower())
                queries.append(q)
    for q in queries:
        core = core_words(q)
        for src in sources:
            if len(found) >= n:
                break
            for c in src(q, max(n, 3)):
                if len(found) >= n:
                    break
                if c["url"] in urls:
                    continue
                if c.get("duration") and c["duration"] < seconds:
                    continue
                if c.get("width") and c["width"] < 640:
                    continue
                if c.get("bitrate") and c["bitrate"] < 120_000:
                    continue
                if not _video_relevant(c, core, required_numbers, must=must):
                    continue
                urls.add(c["url"])
                dst = out_dir / f"{prefix}-video-{k}.mp4"
                if _fetch_vertical_clip(c["url"], dst, seconds, c.get("duration"), c.get("start_at"),
                                        c.get("direct", False), c.get("size") or 220_000_000):
                    if c.get("ping"):
                        _coverr_ping(c.pop("ping"))
                    c.pop("text", None)
                    c.pop("direct", None)
                    c.pop("start_at", None)
                    c.update(id=f"video-{k}", file=dst.name, poster=dst.with_suffix(".jpg").name, query=query)
                    found.append(c)
                    k += 1
        if len(found) >= n:
            break
    return found


if __name__ == "__main__":
    import sys
    for c in candidates(" ".join(sys.argv[1:]) or "emu running", n=4)[:8]:
        print(f"{c['provider']:<22} {c['license'][:22]:<22} {c['title'][:70]}")
