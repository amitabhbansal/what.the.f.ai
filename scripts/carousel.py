#!/usr/bin/env python3
"""Build Instagram carousel slides from an existing reel spec and stills."""

from __future__ import annotations

import json
import math
import re
import sys
import textwrap
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps


W, H = 1080, 1350
MARGIN = 64
TOP_IMAGE_H = 830
CARD_Y = 772
JPEG_QUALITY = 92

ROOT = Path(__file__).resolve().parents[1]
BRAND_PATH = ROOT / "factory" / "brain" / "brand.json"


def _load_brand() -> dict:
    try:
        return json.loads(BRAND_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {
            "handle": "@what.the.f.ai",
            "accent": "#FFD400",
            "series_tag": "WTF FACT",
            "mark": "assets/brand/mark.png",
            "badge": "assets/brand/badge.png",
        }


def _hex(color: str, default: tuple[int, int, int] = (255, 212, 0)) -> tuple[int, int, int]:
    if not isinstance(color, str):
        return default
    color = color.strip().lstrip("#")
    if len(color) == 3:
        color = "".join(ch * 2 for ch in color)
    try:
        return tuple(int(color[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except Exception:
        return default


def _font_candidates(weight: str) -> list[Path]:
    montserrat = Path.home() / ".cache" / "hyperframes" / "fonts" / "montserrat"
    want = ["900", "black", "extrabold", "800"] if weight == "black" else ["700", "bold", "600"]
    found: list[Path] = []
    if montserrat.exists():
        for suffix in ("*.ttf", "*.otf"):
            found.extend(
                p
                for p in montserrat.rglob(suffix)
                if any(token in p.name.lower() for token in want)
            )
    fallbacks = [
        Path("/System/Library/Fonts/Supplemental/Arial Black.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        Path("/System/Library/Fonts/Helvetica.ttc"),
        Path("/Library/Fonts/Arial Black.ttf"),
    ]
    return found + [p for p in fallbacks if p.exists()]


def _font(size: int, weight: str = "bold") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _font_candidates(weight):
        try:
            return ImageFont.truetype(str(candidate), size=size)
        except Exception:
            continue
    return ImageFont.load_default(size=size)


def _bbox(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int, int, int]:
    return draw.textbbox((0, 0), text, font=font)


def _text_w(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    box = _bbox(draw, text, font)
    return box[2] - box[0]


def _text_h(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    box = _bbox(draw, text, font)
    return box[3] - box[1]


def _line_height(draw: ImageDraw.ImageDraw, font: ImageFont.ImageFont, spacing: int = 0) -> int:
    return _text_h(draw, "Ag", font) + spacing


def _safe_text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _norm(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _wrap_words(
    draw: ImageDraw.ImageDraw,
    words: list[str],
    font: ImageFont.ImageFont,
    max_width: int,
    max_lines: int | None = None,
) -> list[str]:
    lines: list[str] = []
    cur = ""
    for word in words:
        trial = word if not cur else f"{cur} {word}"
        if _text_w(draw, trial, font) <= max_width or not cur:
            cur = trial
            continue
        lines.append(cur)
        cur = word
        if max_lines and len(lines) >= max_lines:
            break
    if cur and (not max_lines or len(lines) < max_lines):
        lines.append(cur)
    if max_lines and len(lines) == max_lines and len(" ".join(words)) > len(" ".join(lines)):
        last = lines[-1]
        ell = "…"
        while last and _text_w(draw, last + ell, font) > max_width:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = (last.rstrip() + ell) if last else ell
    return lines


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
    max_lines: int | None = None,
) -> list[str]:
    return _wrap_words(draw, _safe_text(text).split(), font, max_width, max_lines)


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    max_height: int,
    start: int,
    minimum: int,
    weight: str = "bold",
    max_lines: int | None = None,
    spacing_ratio: float = 0.18,
) -> tuple[ImageFont.ImageFont, list[str], int]:
    for size in range(start, minimum - 1, -2):
        font = _font(size, weight)
        spacing = max(4, int(size * spacing_ratio))
        lines = _wrap_text(draw, text, font, max_width, max_lines)
        height = len(lines) * _line_height(draw, font, spacing) - spacing
        if lines and height <= max_height and not (max_lines and any("…" in line for line in lines) and size > minimum):
            return font, lines, spacing
    font = _font(minimum, weight)
    spacing = max(4, int(minimum * spacing_ratio))
    return font, _wrap_text(draw, text, font, max_width, max_lines), spacing


def _word_is_hi(word: str, hi: str) -> bool:
    if not hi:
        return False
    clean = _norm(word)
    hi_tokens = {_norm(part) for part in hi.split() if _norm(part)}
    hi_norm = _norm(hi)
    return bool(clean and (clean in hi_tokens or clean == hi_norm or (len(hi_norm) > 2 and hi_norm in clean)))


def _draw_highlight_lines(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    lines: Iterable[str],
    font: ImageFont.ImageFont,
    max_width: int,
    fill: tuple[int, int, int],
    accent: tuple[int, int, int],
    hi: str = "",
    spacing: int = 10,
    align: str = "left",
) -> int:
    x, y = xy
    line_height = _line_height(draw, font, spacing)
    for line in lines:
        words = line.split()
        widths = [_text_w(draw, w, font) for w in words]
        space_w = _text_w(draw, " ", font)
        line_w = sum(widths) + max(0, len(words) - 1) * space_w
        cx = x + (max_width - line_w) // 2 if align == "center" else x
        for word, width in zip(words, widths):
            color = accent if _word_is_hi(word, hi) else fill
            draw.text((cx, y), word, font=font, fill=color)
            cx += width + space_w
        y += line_height
    return y


def _draw_plain_lines(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    lines: Iterable[str],
    font: ImageFont.ImageFont,
    fill: tuple[int, int, int],
    spacing: int = 8,
    align: str = "left",
    max_width: int | None = None,
) -> int:
    x, y = xy
    line_height = _line_height(draw, font, spacing)
    for line in lines:
        lx = x
        if align == "center" and max_width is not None:
            lx = x + (max_width - _text_w(draw, line, font)) // 2
        draw.text((lx, y), line, font=font, fill=fill)
        y += line_height
    return y


def _rounded(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], radius: int, fill, outline=None, width: int = 1):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def _make_gradient(size: tuple[int, int], stops: list[tuple[float, tuple[int, int, int, int]]]) -> Image.Image:
    w, h = size
    img = Image.new("RGBA", size)
    pix = img.load()
    stops = sorted(stops, key=lambda item: item[0])
    for y in range(h):
        t = y / max(1, h - 1)
        lo, hi = stops[0], stops[-1]
        for i in range(len(stops) - 1):
            if stops[i][0] <= t <= stops[i + 1][0]:
                lo, hi = stops[i], stops[i + 1]
                break
        span = max(0.0001, hi[0] - lo[0])
        u = max(0.0, min(1.0, (t - lo[0]) / span))
        color = tuple(int(lo[1][j] + (hi[1][j] - lo[1][j]) * u) for j in range(4))
        for x in range(w):
            pix[x, y] = color
    return img


def _cover_crop(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    img = ImageOps.exif_transpose(img).convert("RGB")
    return ImageOps.fit(img, size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))


def _safe_open(path: Path) -> Image.Image | None:
    try:
        with Image.open(path) as im:
            return im.copy()
    except Exception as exc:
        print(f"[carousel] skipping unreadable image {path}: {exc}", file=sys.stderr)
        return None


def _find_scene_dir(gen_dir: Path, slug: str) -> Path:
    gen_dir = Path(gen_dir)
    if (gen_dir / "00.png").exists() or (gen_dir / "kit").exists():
        return gen_dir
    if (gen_dir / slug / "00.png").exists():
        return gen_dir / slug
    return gen_dir


def _scene_image_path(scene_dir: Path, index: int) -> Path:
    png = scene_dir / f"{index:02d}.png"
    kit = scene_dir / "kit" / f"{index:02d}.jpg"  # compressed stills kept 30 days after a reel is deleted
    return png if png.exists() or not kit.exists() else kit


def _load_logo(brand: dict, key: str, size: int) -> Image.Image | None:
    raw = brand.get(key)
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    im = _safe_open(path)
    if im is None:
        return None
    im = ImageOps.exif_transpose(im).convert("RGBA")
    im.thumbnail((size, size), Image.Resampling.LANCZOS)
    return im


def _paste_logo(base: Image.Image, logo: Image.Image | None, xy: tuple[int, int]) -> None:
    if logo is not None:
        base.alpha_composite(logo, xy)


def _pill(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, font: ImageFont.ImageFont, fill, text_fill, pad_x=22, pad_y=11):
    x, y = xy
    tw = _text_w(draw, text, font)
    th = _text_h(draw, text, font)
    box = (x, y, x + tw + pad_x * 2, y + th + pad_y * 2 + 2)
    _rounded(draw, box, (box[3] - box[1]) // 2, fill=fill)
    draw.text((x + pad_x, y + pad_y - 1), text, font=font, fill=text_fill)
    return box


def _draw_handle(draw: ImageDraw.ImageDraw, base: Image.Image, brand: dict, y: int, accent: tuple[int, int, int]) -> None:
    mark = _load_logo(brand, "mark", 54)
    _paste_logo(base, mark, (MARGIN, y))
    handle_font = _font(26, "bold")
    handle = _safe_text(brand.get("handle") or "@what.the.f.ai")
    draw.text((MARGIN + 70, y + 11), handle, font=handle_font, fill=(245, 245, 245))
    draw.ellipse((MARGIN + 42, y + 42, MARGIN + 52, y + 52), fill=accent)


def _draw_cover(
    scene_img: Image.Image,
    scene: dict,
    spec: dict,
    brand: dict,
    accent: tuple[int, int, int],
) -> Image.Image:
    base = _cover_crop(scene_img, (W, H)).convert("RGBA")
    base = ImageEnhance.Color(base).enhance(0.95)
    base = ImageEnhance.Contrast(base).enhance(1.05)
    scrim = Image.new("RGBA", (W, H), (0, 0, 0, 55))
    base.alpha_composite(scrim)
    base.alpha_composite(
        _make_gradient(
            (W, H),
            [
                (0.0, (0, 0, 0, 120)),
                (0.35, (0, 0, 0, 35)),
                (0.62, (0, 0, 0, 95)),
                (1.0, (0, 0, 0, 230)),
            ],
        )
    )

    draw = ImageDraw.Draw(base)
    chip_font = _font(26, "black")
    _pill(draw, (MARGIN, 72), _safe_text(brand.get("series_tag") or "WTF FACT"), chip_font, accent + (255,), (0, 0, 0))

    title = (_safe_text(scene.get("text")) or _safe_text(spec.get("title"))).upper()
    hi = _safe_text(scene.get("hi"))
    headline_font, lines, spacing = _fit_font(
        draw, title, W - MARGIN * 2, 470, 104, 58, "black", max_lines=5, spacing_ratio=0.08
    )
    y = 365 if len(lines) <= 3 else 300
    _draw_highlight_lines(
        draw,
        (MARGIN, y),
        lines,
        headline_font,
        W - MARGIN * 2,
        (255, 255, 255),
        accent,
        hi.upper(),
        spacing,
    )

    sub_font = _font(25, "bold")
    _pill(draw, (W - MARGIN - 166, 72), "SWIPE →", sub_font, (255, 255, 255, 235), (0, 0, 0), 24, 12)
    _draw_handle(draw, base, brand, H - 128, accent)
    return base


def _draw_counter(draw: ImageDraw.ImageDraw, n: int, total: int) -> None:
    font = _font(24, "bold")
    text = f"{n}/{total}"
    tw = _text_w(draw, text, font)
    _rounded(draw, (W - MARGIN - tw - 40, 48, W - MARGIN, 96), 24, fill=(0, 0, 0, 150))
    draw.text((W - MARGIN - tw - 20, 59), text, font=font, fill=(255, 255, 255))


def _draw_envelope(draw: ImageDraw.ImageDraw, x: int, y: int, size: int, color: tuple[int, int, int]) -> None:
    box = (x, y + size // 7, x + size, y + size * 5 // 6)
    draw.rounded_rectangle(box, radius=size // 9, outline=color, width=max(3, size // 12))
    draw.line((box[0] + 5, box[1] + 5, x + size // 2, y + size // 2, box[2] - 5, box[1] + 5), fill=color, width=max(3, size // 13))
    draw.line((box[0] + 5, box[3] - 5, x + size // 2, y + size // 2, box[2] - 5, box[3] - 5), fill=color, width=max(2, size // 16))


def _draw_fact_slide(
    scene_img: Image.Image,
    scene: dict,
    spec: dict,
    brand: dict,
    accent: tuple[int, int, int],
    slide_n: int,
    total: int,
) -> Image.Image:
    base = Image.new("RGBA", (W, H), (5, 6, 7, 255))
    top = _cover_crop(scene_img, (W, TOP_IMAGE_H)).convert("RGBA")
    top = ImageEnhance.Contrast(top).enhance(1.04)
    top = ImageEnhance.Color(top).enhance(0.95)
    base.alpha_composite(top, (0, 0))
    base.alpha_composite(
        _make_gradient(
            (W, TOP_IMAGE_H),
            [(0.0, (0, 0, 0, 32)), (0.68, (0, 0, 0, 0)), (1.0, (0, 0, 0, 170))],
        ),
        (0, 0),
    )

    draw = ImageDraw.Draw(base)
    _draw_counter(draw, slide_n, total)
    _rounded(draw, (-24, CARD_Y, W + 24, H + 40), 58, fill=(8, 9, 10, 255))
    draw.rounded_rectangle((MARGIN, CARD_Y + 38, MARGIN + 118, CARD_Y + 46), 4, fill=accent)

    chip_font = _font(20, "black")
    draw.text((MARGIN, CARD_Y + 66), _safe_text(brand.get("series_tag") or "WTF FACT"), font=chip_font, fill=accent)

    title = _safe_text(scene.get("text")).upper()
    hi = _safe_text(scene.get("hi")).upper()
    title_font, lines, spacing = _fit_font(
        draw, title, W - MARGIN * 2, 170, 66, 42, "black", max_lines=2, spacing_ratio=0.08
    )
    y = CARD_Y + 110
    y = _draw_highlight_lines(
        draw,
        (MARGIN, y),
        lines,
        title_font,
        W - MARGIN * 2,
        (255, 255, 255),
        accent,
        hi,
        spacing,
    )

    body = _safe_text(scene.get("vo") or spec.get("pitch"))
    body_font, body_lines, body_spacing = _fit_font(
        draw, body, W - MARGIN * 2, 116, 38, 28, "bold", max_lines=2, spacing_ratio=0.24
    )
    y += 26
    _draw_plain_lines(draw, (MARGIN, y), body_lines, body_font, (218, 221, 226), body_spacing)

    mark = _load_logo(brand, "mark", 42)
    bottom_y = H - 88
    _paste_logo(base, mark, (MARGIN, bottom_y))
    small = _font(22, "bold")
    draw.text((MARGIN + 54, bottom_y + 9), _safe_text(brand.get("handle") or "@what.the.f.ai"), font=small, fill=(178, 181, 188))
    return base


def _draw_final_slide(spec: dict, brand: dict, accent: tuple[int, int, int]) -> Image.Image:
    base = Image.new("RGBA", (W, H), (6, 7, 10, 255))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    for radius, alpha in [(460, 26), (330, 42), (210, 58)]:
        gdraw.ellipse(
            (W // 2 - radius, 120 - radius // 2, W // 2 + radius, 120 + radius * 3 // 2),
            fill=accent + (alpha,),
        )
    glow = glow.filter(ImageFilter.GaussianBlur(42))
    base.alpha_composite(glow)

    draw = ImageDraw.Draw(base)
    badge = _load_logo(brand, "badge", 250)
    if badge:
        _paste_logo(base, badge, ((W - badge.width) // 2, 138))

    cta_obj = spec.get("cta") if isinstance(spec.get("cta"), dict) else {}
    question = _safe_text(cta_obj.get("text") or spec.get("pinned_comment") or "Which fact surprised you most?")
    question_font, question_lines, q_spacing = _fit_font(
        draw, question.upper(), W - MARGIN * 2, 260, 78, 46, "black", max_lines=3, spacing_ratio=0.08
    )
    y = 470
    y = _draw_highlight_lines(
        draw,
        (MARGIN, y),
        question_lines,
        question_font,
        W - MARGIN * 2,
        (255, 255, 255),
        accent,
        "",
        q_spacing,
        align="center",
    )

    body_font = _font(38, "bold")
    # the reel's own "send this to…" line (emoji stripped — the font has no emoji glyphs; an envelope icon is drawn)
    body_1 = re.sub(r"[^\w\s'’,.!?&:-]", "", str(spec.get("share_line") or "")).strip() or "Send this to someone who needs to know"
    body_lines = _wrap_text(draw, body_1, body_font, W - MARGIN * 2, max_lines=2)
    y += 80
    if body_lines:
        line_height = _line_height(draw, body_font, 12)
        for idx, line in enumerate(body_lines):
            icon_gap = 16 if idx == len(body_lines) - 1 else 0
            icon_size = 34 if idx == len(body_lines) - 1 else 0
            line_w = _text_w(draw, line, body_font)
            x = MARGIN + (W - MARGIN * 2 - line_w - icon_gap - icon_size) // 2
            draw.text((x, y), line, font=body_font, fill=(230, 232, 238))
            if idx == len(body_lines) - 1:
                _draw_envelope(draw, x + line_w + icon_gap, y + 4, icon_size, accent)
            y += line_height
    follow_font = _font(32, "bold")
    follow = f"Follow {_safe_text(brand.get('handle') or '@what.the.f.ai')} for daily WTF facts"
    follow_lines = _wrap_text(draw, follow, follow_font, W - MARGIN * 2, max_lines=2)
    y += 42
    _draw_plain_lines(
        draw,
        (MARGIN, y),
        follow_lines,
        follow_font,
        accent,
        10,
        align="center",
        max_width=W - MARGIN * 2,
    )

    footer = _font(22, "bold")
    draw.text((MARGIN, H - 104), _safe_text(brand.get("series_tag") or "WTF FACT"), font=footer, fill=(255, 255, 255, 190))
    tw = _text_w(draw, "SAVE • SHARE • FOLLOW", footer)
    draw.text((W - MARGIN - tw, H - 104), "SAVE • SHARE • FOLLOW", font=footer, fill=(255, 255, 255, 190))
    return base


def _available_scenes(spec: dict, scene_dir: Path) -> list[tuple[int, dict, Path]]:
    scenes = spec.get("scenes") if isinstance(spec.get("scenes"), list) else []
    out: list[tuple[int, dict, Path]] = []
    seen: set[str] = set()
    for idx, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            continue
        if _safe_text(scene.get("layout")).lower() == "cta":
            continue
        text_key = _norm(scene.get("text"))
        if text_key and text_key in seen:
            continue
        path = _scene_image_path(scene_dir, idx)
        if not path.exists():
            continue
        out.append((idx, scene, path))
        if text_key:
            seen.add(text_key)
    return out


def _write_jpeg(path: Path, image: Image.Image) -> None:
    image.convert("RGB").save(path, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)


def _caption(spec: dict) -> str:
    first = _safe_text(spec.get("caption") or spec.get("title") or "A WTF fact you need to see.")
    first = first.splitlines()[0].strip()
    teaser = _safe_text(spec.get("pitch"))
    if teaser:
        teaser = textwrap.shorten(teaser, width=165, placeholder="…")
    else:
        teaser = _safe_text(spec.get("title"))

    tags = []
    for raw in spec.get("hashtags") or []:
        tag = re.sub(r"[^A-Za-z0-9_]", "", str(raw).lstrip("#"))
        if tag:
            tags.append("#" + tag)
        if len(tags) >= 5:
            break
    if len(tags) < 3:
        for tag in ("#didyouknow", "#facts", "#wtffacts"):
            if tag not in tags:
                tags.append(tag)
            if len(tags) >= 3:
                break

    lines = [
        first,
        "",
        "Swipe →",
        "",
        teaser,
        "",
        spec.get("share_line") or "Save this for later 🔖 · send it to a friend 📩",
        "",
        " ".join(tags[:5]),
    ]

    sources = spec.get("sources") or []
    if sources:
        lines.extend(["", "Sources:"])
        for source in sources:
            lines.append(f"- {_safe_text(source)}")

    credits = spec.get("image_credits")
    if credits:
        lines.extend(["", "Image credits:"])
        if isinstance(credits, list):
            for credit in credits:
                if isinstance(credit, dict):
                    label = _safe_text(credit.get("label") or credit.get("title") or credit.get("source") or credit)
                else:
                    label = _safe_text(credit)
                if label:
                    lines.append(f"- {label}")
        else:
            lines.append(f"- {_safe_text(credits)}")
    return "\n".join(lines).strip() + "\n"


def build(spec: dict, gen_dir: Path, out_dir: Path) -> list[Path]:
    """Render carousel JPEG slides and caption text.

    Args:
        spec: Loaded reel spec JSON.
        gen_dir: Either assets/gen/<slug> or assets/gen.
        out_dir: Directory that will receive <slug>.carousel and caption text.
    """
    brand = _load_brand()
    accent = _hex(brand.get("accent") or spec.get("accent") or "#FFD400")
    slug = _safe_text(spec.get("slug")) or _norm(spec.get("title")) or "carousel"
    scene_dir = _find_scene_dir(Path(gen_dir), slug)
    carousel_dir = Path(out_dir) / f"{slug}.carousel"
    carousel_dir.mkdir(parents=True, exist_ok=True)
    for stale in carousel_dir.glob("*.jpg"):
        try:
            stale.unlink()
        except Exception:
            pass

    available = _available_scenes(spec, scene_dir)
    slides: list[Image.Image] = []
    written: list[Path] = []

    cover_scene: dict | None = None
    cover_img: Image.Image | None = None
    if available:
        cover_idx, cover_scene, cover_path = available[0]
        if cover_idx != 0:
            scenes = spec.get("scenes") if isinstance(spec.get("scenes"), list) else []
            cover_scene = scenes[0] if scenes and isinstance(scenes[0], dict) else cover_scene
        cover_img = _safe_open(cover_path)

    if cover_img is not None and cover_scene is not None:
        slides.append(_draw_cover(cover_img, cover_scene, spec, brand, accent))

    fact_items = available[1:] if available and available[0][0] == 0 else available
    fact_items = fact_items[: max(0, 10 - len(slides) - 1)]
    usable_fact_images: list[tuple[Image.Image, dict]] = []
    for _, scene, path in fact_items:
        im = _safe_open(path)
        if im is not None:
            usable_fact_images.append((im, scene))

    total = len(slides) + len(usable_fact_images) + 1
    for i, (im, scene) in enumerate(usable_fact_images, start=len(slides) + 1):
        slides.append(_draw_fact_slide(im, scene, spec, brand, accent, i, total))
    slides.append(_draw_final_slide(spec, brand, accent))

    if len(slides) < 3:
        raise RuntimeError(f"Could only produce {len(slides)} carousel slides for {slug}; need at least 3.")

    for idx, slide in enumerate(slides[:10], start=1):
        path = carousel_dir / f"{idx:02d}.jpg"
        _write_jpeg(path, slide)
        written.append(path)

    (Path(out_dir) / f"{slug}.carousel.txt").write_text(_caption(spec), encoding="utf-8")
    return written


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2:
        print("Usage: python scripts/carousel.py <spec.json> <out_dir>", file=sys.stderr)
        return 2
    spec_path = Path(argv[0])
    out_dir = Path(argv[1])
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    slug = _safe_text(spec.get("slug")) or spec_path.stem
    gen_dir = ROOT / "assets" / "gen" / slug
    slides = build(spec, gen_dir, out_dir)
    for slide in slides:
        print(slide)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
