"""Trend radar: fresh discoveries and science/history news for the Brain to pitch while they're new.

  .venv/bin/python scripts/trends.py [days=10] [top=40] [--json]

Reads RSS from reputable science/history outlets, keeps items from the last N days, adds each article's lead image
(media tag or og:image), skips topics we've already made, and caches to factory/state/trends.json.

Media rule (press_media in a spec): news outlets only tell us WHAT is new — their photos are usually agency/staff
photos we may not reuse. Pictures/video for a reel must come from the ORIGINAL press release or institution
(university, NASA/ESA/ESO/NOAA, museum…), which publish them for media use with credit. PRESS_OK lists those hosts.
"""
import json, pathlib, re, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / "factory" / "state" / "trends.json"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) content-factory trend radar"

FEEDS = {
    "ScienceDaily": "https://www.sciencedaily.com/rss/top/science.xml",
    "Phys.org": "https://phys.org/rss-feed/",
    "NASA": "https://www.nasa.gov/news-release/feed/",
    "ESA": "https://www.esa.int/rssfeed/Our_Activities/Space_Science",
    "ESO": "https://www.eso.org/public/news/feed/",
    "NOAA": "https://www.noaa.gov/rss.xml",
    "Smithsonian (science)": "https://www.smithsonianmag.com/rss/science-nature/",
    "Smithsonian (history)": "https://www.smithsonianmag.com/rss/history/",
    "Live Science": "https://www.livescience.com/feeds/all",
    "Science News": "https://www.sciencenews.org/feed",
    "BBC Science": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
    "Nature": "https://www.nature.com/nature.rss",
    "Atlas Obscura": "https://www.atlasobscura.com/feeds/latest",
}

# hosts whose own images/video may be used in a reel (credited): public agencies, universities, museums, observatories
PRESS_OK = re.compile(r"(\.gov|\.mil|\.edu|\.ac\.[a-z]{2}|\.edu\.[a-z]{2})$|(^|\.)(esa\.int|eso\.org|noirlab\.edu|nasa\.gov|"
                      r"noaa\.gov|si\.edu|nhm\.ac\.uk|mpg\.de|cnrs\.fr|csiro\.au|ox\.ac\.uk|cam\.ac\.uk|ethz\.ch|epfl\.ch|"
                      r"eurekalert\.org|stsci\.edu|jpl\.nasa\.gov|cern|cern\.ch|kew\.org|mbari\.org|whoi\.edu|nationalparks\.|"
                      r"europa\.eu|ucl\.ac\.uk|uni-[a-z-]+\.de|tum\.de|kuleuven\.be|uu\.nl|ku\.dk|helsinki\.fi)$", re.I)

# off-brand for a fun facts page (STRATEGY.md: no politics, tragedies, medical/financial advice, living people)
SKIP = re.compile(r"\b(election|president|minister|trump|biden|war|killed|dies|died|death toll|shooting|cancer drug|"
                  r"clinical trial|stocks?|shares|earnings|lawsuit|court|policy|funding|budget|tariff|obituary)\b", re.I)


# "WTF-ness" (surprise words) + our pillars (animals/nature 50%, space 25%, history 25%) → ranking score
WOW = re.compile(r"\b(first|oldest|largest|biggest|smallest|giant|tiny|strange|weird|bizarre|mysterious|mystery|surpris\w*|"
                 r"secret|hidden|never|unexpected|ancient|lost|discover\w*|found|reveal\w*|record|impossible|shock\w*|"
                 r"rare|unknown|extinct|bizarre|glow\w*|zombie|monster|alien|baffl\w*|puzzl\w*|million|billion)\b", re.I)
PILLAR = re.compile(r"\b(animal|species|fish|shark|whale|octopus|bird|insect|spider|snake|frog|ant|bee|dinosaur|fossil|"
                    r"fungus|plant|tree|ocean|deep.sea|cave|volcano|planet|moon|mars|jupiter|saturn|star|galaxy|comet|"
                    r"asteroid|black hole|telescope|nasa|webb|ancient|roman|egypt\w*|tomb|mummy|archaeolog\w*|medieval|"
                    r"viking|shipwreck|skeleton|pyramid|empire|treasure)\b", re.I)
DRY = re.compile(r"\b(protein|gene|genome|cell|cells|molecul\w*|nano\w*|catalyst|algorithm|policy|economic|survey|"
                 r"review finds|students|career|workplace|patients|therapy|treatment|polymer|semiconductor|battery)\b", re.I)


def score(it):
    t = it["title"] + " " + it.get("summary", "")
    return (2 * len(set(m.lower() for m in WOW.findall(it["title"]))) + len(set(m.lower() for m in WOW.findall(t)))
            + 2 * min(2, len(set(m.lower() for m in PILLAR.findall(t)))) - 2 * min(2, len(set(DRY.findall(t))))
            + (1 if it.get("image") else 0))


def press_ok(url):
    host = urllib.parse.urlparse(url).netloc.lower().split(":")[0]
    return bool(host and PRESS_OK.search(host))


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _og_image(link):
    try:
        html = _get(link, 12)[:400_000].decode("utf-8", "ignore")
    except Exception:
        return ""
    m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)', html) or \
        re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image', html)
    return m.group(1) if m else ""


def _feed(name, url, since):
    import feedparser
    try:
        d = feedparser.parse(_get(url))
    except Exception as e:
        print(f"  ⚠ {name}: {str(e)[:80]}", file=sys.stderr)
        return []
    out = []
    for e in d.entries:
        t = e.get("published_parsed") or e.get("updated_parsed")
        ts = time.mktime(t) if t else time.time()
        title = re.sub(r"\s+", " ", e.get("title", "")).strip()
        if ts < since or not title or SKIP.search(title):
            continue
        summary = re.sub(r"<[^>]+>", " ", e.get("summary", ""))
        summary = re.sub(r"\s+", " ", summary).strip()[:300]
        img = ""
        for m in (e.get("media_content") or []) + (e.get("media_thumbnail") or []):
            img = img or m.get("url", "")
        for l in e.get("links", []):
            if not img and l.get("type", "").startswith("image"):
                img = l.get("href", "")
        out.append({"source": name, "title": title, "date": time.strftime("%Y-%m-%d", time.localtime(ts)),
                    "link": e.get("link", ""), "summary": summary, "image": img})
    return out


def _made():
    """Words of every title already made or queued — so the radar doesn't re-pitch a done topic."""
    titles = []
    hist = ROOT / "factory" / "state" / "history.jsonl"
    if hist.exists():
        titles += [json.loads(l).get("title", "") for l in hist.read_text().splitlines() if l.strip()]
    for p in (ROOT / "factory" / "queue").glob("*/*.json"):
        try:
            titles.append(json.loads(p.read_text()).get("title", ""))
        except Exception:
            pass
    return [set(re.findall(r"[a-z]{4,}", t.lower())) for t in titles if t]


def scan(days=10):
    since = time.time() - days * 86400
    with ThreadPoolExecutor(8) as ex:
        items = [x for lst in ex.map(lambda kv: _feed(*kv, since), FEEDS.items()) for x in lst]
    made, seen, uniq = _made(), set(), []
    for it in sorted(items, key=lambda x: x["date"], reverse=True):
        key = " ".join(sorted(set(re.findall(r"[a-z]{4,}", it["title"].lower())))[:6])
        w = set(re.findall(r"[a-z]{4,}", it["title"].lower()))
        if key in seen or any(len(w & m) >= max(3, 0.6 * len(w)) for m in made):
            continue
        seen.add(key)
        uniq.append(it)
    with ThreadPoolExecutor(8) as ex:  # lead image for items whose feed has none
        imgs = list(ex.map(lambda it: it["image"] or _og_image(it["link"]), uniq))
    for it, im in zip(uniq, imgs):
        it["image"] = im
        it["media_ok"] = press_ok(it["link"])  # the article itself is an institution's own release
        it["score"] = score(it)
    uniq.sort(key=lambda x: (-x["score"], x["date"]))
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps({"scanned": time.strftime("%F %T"), "days": days, "items": uniq}, indent=1))
    return uniq


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    items = scan(int(a[0]) if a else 10)[:int(a[1]) if len(a) > 1 else 40]
    if "--json" in sys.argv:
        print(json.dumps(items, indent=1))
        return
    print(f"Top {len(items)} fresh stories (most surprising + on-pillar first). ✅ = the page is the institution's own release (its media may be "
          f"used, credited); otherwise find the original press release before using any picture.\n")
    for it in items:
        print(f"- {it['date']} [{it['source']}] ({it['score']}) {'✅ ' if it['media_ok'] else ''}{it['title']}\n    {it['link']}"
              + (f"\n    {it['summary'][:200]}" if it["summary"] else ""))


if __name__ == "__main__":
    main()
