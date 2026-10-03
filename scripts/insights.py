"""Instagram analytics → the brain learns what keeps people watching (read-only; posting stays manual).

Setup (once):  .venv/bin/python scripts/insights.py setup <ACCESS_TOKEN>
   Preferred: an "Instagram API with Instagram Login" token (starts with IG…, scopes instagram_business_basic +
   instagram_business_manage_insights) from a free Meta developer app — no Facebook Page needed; auto-renewed.
   Also accepted: a Facebook-Login user token (instagram_basic, instagram_manage_insights, pages_show_list,
   pages_read_engagement) for an Instagram account linked to a Facebook Page.
   The Instagram account must be Professional (Creator or Business).
Then:          .venv/bin/python scripts/insights.py sync      # fetch reels + metrics, match them to factory videos
               .venv/bin/python scripts/insights.py report    # what worked (used by the brain)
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
    for txt in (ROOT / "output").glob("**/*.txt"):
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
    media = _get(f"{owner}/media", fields="id,caption,media_product_type,timestamp,permalink,like_count,comments_count",
                 limit=50).get("data", [])
    captions, hist = _factory_videos()
    data = json.loads(DATA.read_text()) if DATA.exists() else {}
    n = 0
    for m in media:
        if m.get("media_product_type") != "REELS":
            continue
        cap = _norm(m.get("caption"))
        slug = next((s for s, c in captions.items() if c and cap.startswith(c[:60])), None) or f"ig-{m['id']}"
        met = _metrics(m["id"])
        h = hist.get(slug, {})
        data[slug] = {"media_id": m["id"], "permalink": m.get("permalink"), "posted": m.get("timestamp"),
                      "title": h.get("title", (m.get("caption") or "")[:80]), "genre": h.get("genre", "?"),
                      "seconds": h.get("seconds"), "metrics": met, "synced": time.strftime("%Y-%m-%d %H:%M")}
        n += 1
    DATA.write_text(json.dumps(data, indent=1))
    print(f"✓ synced {n} reel(s)")
    return n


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
