"""Your page's brand: name, @handle, colour, series tag and logo files.

The repo ships only a neutral example (factory/brain/brand.example.json). Your own brand.json and the logo files in
assets/brand/ are git-ignored, so they stay on your machine. Set yours with:

    .venv/bin/python scripts/factory.py brand "My Page" "@my.handle" [#RRGGBB] ["SERIES TAG"]

Then replace assets/brand/mark.png (square, watermark + dashboard icon), badge.png (round sticker for covers) and
logo.png with your own artwork whenever you like — simple initials logos are drawn until you do.
"""
import json
import pathlib
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
BRAIN = ROOT / "factory" / "brain"
FILE = BRAIN / "brand.json"
EXAMPLE = BRAIN / "brand.example.json"
ASSETS = ROOT / "assets" / "brand"
STRATEGY, STRATEGY_EXAMPLE = BRAIN / "STRATEGY.md", BRAIN / "STRATEGY.example.md"
DEFAULT = {"handle": "@your.handle", "name": "Your Page", "accent": "#FFD400", "series_tag": "FACT",
           "mark": "assets/brand/mark.png", "badge": "assets/brand/badge.png"}


def _hex(c):
    c = str(c or "#FFD400").lstrip("#")
    c = "".join(ch * 2 for ch in c) if len(c) == 3 else c
    try:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (255, 212, 0)


def initials(name):
    words = [w for w in "".join(ch if ch.isalnum() else " " for ch in name or "").split() if w]
    return ("".join(w[0] for w in words[:2]) or "AI").upper()


def draw_logos(b, force=False):
    """Simple initials logos in the brand colour for any logo file that is missing (or all of them with force)."""
    from PIL import Image, ImageDraw, ImageFont
    ASSETS.mkdir(parents=True, exist_ok=True)
    acc, txt = _hex(b.get("accent")), initials(b.get("name"))
    font_path = next((p for p in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
                                  "C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
                      if pathlib.Path(p).exists()), None)
    for name, size, round_ in (("mark.png", 256, False), ("badge.png", 512, True), ("logo.png", 768, False)):
        out = ASSETS / name
        if out.exists() and not force:
            continue
        im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        box = (0, 0, size - 1, size - 1)
        d.ellipse(box, fill=acc + (255,)) if round_ else d.rounded_rectangle(box, radius=size // 5, fill=acc + (255,))
        fs = int(size * (0.5 if len(txt) < 2 else 0.4))
        font = ImageFont.truetype(font_path, fs) if font_path else ImageFont.load_default()
        dark = sum(acc) / 3 > 140
        d.text((size / 2, size / 2), txt, font=font, fill=(10, 10, 12, 255) if dark else (255, 255, 255, 255), anchor="mm")
        im.save(out)


def ensure():
    """First run on a fresh clone: brand.json from the example, initials logos, a starter STRATEGY.md."""
    if not FILE.exists():
        shutil.copy(EXAMPLE, FILE) if EXAMPLE.exists() else FILE.write_text(json.dumps(DEFAULT, indent=2))
    if not STRATEGY.exists() and STRATEGY_EXAMPLE.exists():
        shutil.copy(STRATEGY_EXAMPLE, STRATEGY)
    if not all((ASSETS / n).exists() for n in ("mark.png", "badge.png", "logo.png")):
        try:
            draw_logos(load(ensure_files=False))
        except Exception:
            pass  # Pillow missing (before setup) — the video build simply skips a missing watermark


def load(ensure_files=True):
    if ensure_files:
        ensure()
    try:
        return {**DEFAULT, **json.loads(FILE.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return dict(DEFAULT)


def handle():
    return load().get("handle") or DEFAULT["handle"]


def name():
    return load().get("name") or DEFAULT["name"]


def is_default():
    return load().get("handle") == DEFAULT["handle"]


def set_brand(new_name, new_handle, accent=None, series_tag=None):
    b = load()
    b["name"], b["handle"] = new_name.strip(), "@" + new_handle.strip().lstrip("@")
    if accent:
        b["accent"] = accent if accent.startswith("#") else "#" + accent
    if series_tag:
        b["series_tag"] = series_tag.strip().upper()
    FILE.write_text(json.dumps(b, indent=2, ensure_ascii=False) + "\n")
    draw_logos(b, force=True)
    return b
