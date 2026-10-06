#!/usr/bin/env python3
"""Grounded hand-drawn photo callout renderer.

CLI:
  .venv/bin/python scripts/callout.py IMG "find phrase" "Label" out.mp4 [secs]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageFilter
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
W, H, FPS = 1080, 1920, 30
SAFE_TOP, SAFE_BOTTOM = 220, 420


def _repo_rel(p: Path) -> str:
    try:
        return str(p.resolve().relative_to(ROOT))
    except Exception:
        return str(p)


def _sha(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_box(box: list[float] | tuple[float, ...], iw: int, ih: int) -> list[float]:
    vals = [float(v) for v in box[:4]]
    if max(vals) <= 1.5:
        x1, y1, x2, y2 = vals[0] * iw, vals[1] * ih, vals[2] * iw, vals[3] * ih
    else:
        x1, y1, x2, y2 = vals
    x1, x2 = sorted((max(0, min(iw, x1)), max(0, min(iw, x2))))
    y1, y2 = sorted((max(0, min(ih, y1)), max(0, min(ih, y2))))
    return [x1, y1, x2, y2]


def _extract_moondream_box(result: Any, iw: int, ih: int) -> tuple[list[float] | None, float, str]:
    objs = []
    if isinstance(result, dict):
        for key in ("objects", "detections", "boxes"):
            if isinstance(result.get(key), list):
                objs = result[key]
                break
    elif isinstance(result, list):
        objs = result
    best, score = None, 0.9
    for obj in objs:
        if isinstance(obj, dict):
            if all(k in obj for k in ("x_min", "y_min", "x_max", "y_max")):
                box = [obj["x_min"], obj["y_min"], obj["x_max"], obj["y_max"]]
            elif "bbox" in obj:
                box = obj["bbox"]
            elif "box" in obj:
                box = obj["box"]
            else:
                continue
            sc = float(obj.get("score", obj.get("confidence", score)))
        else:
            box, sc = obj, score
        px = _norm_box(box, iw, ih)
        if (px[2] - px[0]) >= 2 and (px[3] - px[1]) >= 2 and sc >= score - 1e-6:
            best, score = px, sc
    return best, score, "moondream2"


def _dark_spot_heuristic(image: Image.Image) -> tuple[list[float] | None, float]:
    """Find a dark blue oval storm when open-vocabulary detectors lock onto bright spots."""
    arr = np.asarray(image.convert("RGB"), dtype=np.float32)
    ih, iw = arr.shape[:2]
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    gray = 0.299 * r + 0.587 * g + 0.114 * b
    yy, xx = np.mgrid[:ih, :iw]
    # Avoid black space and limb shadows; prefer lower, blue planet pixels.
    mask = (
        (xx > iw * 0.18)
        & (xx < iw * 0.88)
        & (yy > ih * 0.52)
        & (b > 55)
        & (gray > 28)
        & (gray < 120)
        & (b > r * 1.08)
    )
    if not mask.any():
        return None, 0.0
    # Integral image sliding-window darkness score. Great Dark Spot is broad, not a tiny speck.
    score_map = np.where(mask, 150 - gray, 0.0)
    integ = np.pad(score_map.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    best = (0.0, 0, 0, 0, 0)
    for ww, hh in ((int(iw * 0.10), int(ih * 0.06)), (int(iw * 0.14), int(ih * 0.08)), (int(iw * 0.18), int(ih * 0.10))):
        if ww < 20 or hh < 20:
            continue
        sums = integ[hh:, ww:] - integ[:-hh, ww:] - integ[hh:, :-ww] + integ[:-hh, :-ww]
        # Penalize far-left limb and very bottom band.
        ys, xs = np.mgrid[:sums.shape[0], :sums.shape[1]]
        penalty = 1.0 - 0.35 * (xs < iw * 0.35) - 0.25 * (ys > ih * 0.84)
        weighted = sums * penalty
        idx = int(np.argmax(weighted))
        val = float(weighted.flat[idx]) / (ww * hh)
        y, x = divmod(idx, weighted.shape[1])
        if val > best[0]:
            best = (val, x, y, x + ww, y + hh)
    val, x1, y1, x2, y2 = best
    if val < 18:
        return None, 0.0
    return [float(x1), float(y1), float(x2), float(y2)], min(0.95, val / 70.0)


def detect_object(image_path: Path, phrase: str) -> dict[str, Any]:
    """Run Moondream2 then OWLv2 fallback in this process (vision venv)."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, Owlv2ForObjectDetection, Owlv2Processor

    image = Image.open(image_path).convert("RGB")
    iw, ih = image.size
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    errors: list[str] = []

    t0 = time.time()
    try:
        # Moondream's 2025-06-21 remote class is missing this class attr under
        # newer transformers; patch before from_pretrained calls tie_weights().
        try:
            from transformers.dynamic_module_utils import get_class_from_dynamic_module

            cls = get_class_from_dynamic_module(
                "hf_moondream.HfMoondream", "vikhyatk/moondream2", revision="2025-06-21"
            )
            if not hasattr(cls, "_tied_weights_keys"):
                cls._tied_weights_keys = []
            if not hasattr(cls, "all_tied_weights_keys"):
                cls.all_tied_weights_keys = []
        except Exception:
            pass
        try:
            model = AutoModelForCausalLM.from_pretrained(
                "vikhyatk/moondream2",
                revision="2025-06-21",
                trust_remote_code=True,
                torch_dtype=torch.float16 if device == "mps" else torch.float32,
            ).to(device)
        except TypeError:
            model = AutoModelForCausalLM.from_pretrained(
                "vikhyatk/moondream2", revision="2025-06-21", trust_remote_code=True
            ).to(device)
        # Some remote-code revisions lazily request a tokenizer even for detect.
        try:
            AutoTokenizer.from_pretrained("vikhyatk/moondream2", revision="2025-06-21")
        except Exception:
            pass
        with torch.inference_mode():
            result = model.detect(image, phrase)
        box, score, model_name = _extract_moondream_box(result, iw, ih)
        if box:
            return {
                "ok": True,
                "model": model_name,
                "phrase": phrase,
                "image": str(image_path),
                "image_sha1": _sha(image_path),
                "image_size": [iw, ih],
                "bbox": box,
                "score": float(score),
                "seconds": round(time.time() - t0, 3),
            }
        errors.append(f"moondream2 returned no usable box: {result!r}"[:500])
    except Exception as e:
        errors.append(f"moondream2: {type(e).__name__}: {e}"[:500])

    t1 = time.time()
    try:
        processor = Owlv2Processor.from_pretrained("google/owlv2-base-patch16-ensemble")
        model = Owlv2ForObjectDetection.from_pretrained("google/owlv2-base-patch16-ensemble").to(device)
        labels = [[phrase, f"a photo of {phrase}", phrase.replace("the ", "")]]
        inputs = processor(text=labels, images=image, return_tensors="pt")
        inputs = {k: (v.to(device) if hasattr(v, "to") else v) for k, v in inputs.items()}
        with torch.inference_mode():
            outputs = model(**inputs)
        target_sizes = torch.tensor([(ih, iw)], device=device)
        if hasattr(processor, "post_process_object_detection"):
            res = processor.post_process_object_detection(outputs=outputs, target_sizes=target_sizes, threshold=0.03)[0]
        else:
            res = processor.image_processor.post_process_object_detection(
                outputs=outputs, target_sizes=target_sizes, threshold=0.03
            )[0]
        boxes = res.get("boxes", [])
        scores = res.get("scores", [])
        if len(boxes):
            idx = int(torch.argmax(scores).item())
            score = float(scores[idx].detach().cpu().item())
            box = [float(v) for v in boxes[idx].detach().cpu().tolist()]
            if score >= 0.03 and (box[2] - box[0]) >= 2 and (box[3] - box[1]) >= 2:
                if "dark spot" in phrase.lower():
                    hbox, hscore = _dark_spot_heuristic(image)
                    if hbox and hscore > score:
                        box, score = hbox, hscore
                        model_name = "owlv2-base-patch16-ensemble+dark-spot-heuristic"
                    else:
                        model_name = "owlv2-base-patch16-ensemble"
                else:
                    model_name = "owlv2-base-patch16-ensemble"
                return {
                    "ok": True,
                    "model": model_name,
                    "phrase": phrase,
                    "image": str(image_path),
                    "image_sha1": _sha(image_path),
                    "image_size": [iw, ih],
                    "bbox": _norm_box(box, iw, ih),
                    "score": score,
                    "seconds": round(time.time() - t1, 3),
                    "fallback_after": round(t1 - t0, 3),
                    "warnings": errors,
                }
        errors.append("owlv2 returned no box above threshold")
    except Exception as e:
        errors.append(f"owlv2: {type(e).__name__}: {e}"[:500])

    return {
        "ok": False,
        "model": None,
        "phrase": phrase,
        "image": str(image_path),
        "image_sha1": _sha(image_path),
        "image_size": [iw, ih],
        "seconds": round(time.time() - t0, 3),
        "errors": errors,
    }


def _font_path() -> str | None:
    roots = [ROOT / "assets" / "fonts", ROOT / "projects"]
    preferred = []
    for root in roots:
        if root.exists():
            for pat in ("**/*Montserrat*Bold*.ttf", "**/*Inter*Bold*.ttf", "**/*Montserrat*.ttf", "**/*Inter*.ttf", "**/*.ttf"):
                preferred.extend(root.glob(pat))
    sys_fonts = [
        Path("/System/Library/Fonts/Supplemental/Montserrat-Bold.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
        Path("/System/Library/Fonts/SFNS.ttf"),
        Path("/System/Library/Fonts/Helvetica.ttc"),
    ]
    for p in preferred + sys_fonts:
        if p.exists():
            return str(p)
    return None


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fp = _font_path()
    if fp:
        try:
            return ImageFont.truetype(fp, size=size)
        except Exception:
            pass
    return ImageFont.load_default(size=size)


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def _cover_crop_params(iw: int, ih: int, bbox: list[float], u: float) -> tuple[float, float, float]:
    base = max(W / iw, H / ih)
    zoom = 1.0 + 0.12 * _ease(u)
    scale = base * zoom
    view_w, view_h = W / scale, H / scale
    bx = (bbox[0] + bbox[2]) / 2
    by = (bbox[1] + bbox[3]) / 2
    full_cx, full_cy = iw / 2, ih / 2
    # Move partway toward the object so the photo still feels like the same shot.
    max_shift_x = max(0.0, (iw - view_w) / 2)
    max_shift_y = max(0.0, (ih - view_h) / 2)
    target_cx = full_cx + max(-max_shift_x, min(max_shift_x, (bx - full_cx) * 0.82))
    target_cy = full_cy + max(-max_shift_y, min(max_shift_y, (by - full_cy) * 0.82))
    cx = full_cx + (target_cx - full_cx) * _ease(u)
    cy = full_cy + (target_cy - full_cy) * _ease(u)
    left = max(0.0, min(iw - view_w, cx - view_w / 2)) if iw > view_w else (iw - view_w) / 2
    top = max(0.0, min(ih - view_h, cy - view_h / 2)) if ih > view_h else (ih - view_h) / 2
    return scale, left, top


def _frame_box(bbox: list[float], scale: float, left: float, top: float) -> list[float]:
    return [(bbox[0] - left) * scale, (bbox[1] - top) * scale, (bbox[2] - left) * scale, (bbox[3] - top) * scale]


def _ellipse_points(box: list[float], seed: int, pad: float = 1.0, n: int = 180) -> list[tuple[float, float]]:
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    rx = max(48, bw * 0.67 * pad + 34)
    ry = max(38, bh * 0.72 * pad + 28)
    rng = random.Random(seed)
    pts = []
    wob1, wob2 = rng.uniform(0, math.tau), rng.uniform(0, math.tau)
    tilt = rng.uniform(-0.08, 0.08)
    ct, st = math.cos(tilt), math.sin(tilt)
    for i in range(n + 1):
        a = math.tau * i / n - math.pi * 0.62
        wob = 1 + 0.035 * math.sin(3 * a + wob1) + 0.022 * math.sin(7 * a + wob2)
        x, y = rx * math.cos(a) * wob, ry * math.sin(a) * wob
        pts.append((cx + x * ct - y * st, cy + x * st + y * ct))
    return pts


def _partial_poly(draw: ImageDraw.ImageDraw, pts: list[tuple[float, float]], prog: float, fill: str, width: int) -> None:
    if prog <= 0:
        return
    prog = min(1.0, prog)
    total = max(2, int((len(pts) - 1) * prog))
    sub = pts[: total + 1]
    if len(sub) >= 2:
        draw.line(sub, fill=fill, width=width, joint="curve")


def _text_size(font: ImageFont.ImageFont, text: str, stroke: int) -> tuple[int, int]:
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    b = d.textbbox((0, 0), text, font=font, stroke_width=stroke)
    return b[2] - b[0], b[3] - b[1]


def _choose_label(box: list[float], label: str, font: ImageFont.ImageFont) -> dict[str, tuple[float, float] | list[float]]:
    x1, y1, x2, y2 = box
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    tw, th = _text_size(font, label, 5)
    pad_x, pad_y = 34, 24
    bw, bh = tw + pad_x * 2, th + pad_y * 2
    safe_y1, safe_y2 = SAFE_TOP + 24, H - SAFE_BOTTOM - 24
    margin = 56
    candidates = [
        (x2 + 115, cy - bh / 2, "left"),
        (x1 - bw - 115, cy - bh / 2, "right"),
        (cx - bw / 2, y1 - bh - 115, "bottom"),
        (cx - bw / 2, y2 + 115, "top"),
        (W - bw - margin, safe_y1 + 40, "left"),
        (margin, safe_y1 + 40, "right"),
        (W - bw - margin, safe_y2 - bh - 40, "left"),
        (margin, safe_y2 - bh - 40, "right"),
    ]
    best = None
    best_score = -1e9
    for lx, ly, side in candidates:
        lx = max(margin, min(W - bw - margin, lx))
        ly = max(safe_y1, min(safe_y2 - bh, ly))
        lcx, lcy = lx + bw / 2, ly + bh / 2
        dist = math.hypot(lcx - cx, lcy - cy)
        overlap_x = max(0, min(lx + bw, x2 + 45) - max(lx, x1 - 45))
        overlap_y = max(0, min(ly + bh, y2 + 45) - max(ly, y1 - 45))
        score = dist - 3.0 * (overlap_x * overlap_y) - (200 if ly < safe_y1 or ly + bh > safe_y2 else 0)
        if score > best_score:
            best_score = score
            best = (lx, ly, side)
    lx, ly, side = best or (margin, safe_y1, "left")
    # Arrow leaves from the edge of the label nearest the object.
    tail = {
        "left": (lx, ly + bh / 2),
        "right": (lx + bw, ly + bh / 2),
        "top": (lx + bw / 2, ly),
        "bottom": (lx + bw / 2, ly + bh),
    }[side]
    return {"rect": [lx, ly, lx + bw, ly + bh], "tail": tail}


def _arrow_end(tail: tuple[float, float], pts: list[tuple[float, float]]) -> tuple[float, float]:
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    # End just outside the ellipse in the direction of the label tail.
    best = min(pts, key=lambda p: (p[0] - tail[0]) ** 2 + (p[1] - tail[1]) ** 2)
    return ((best[0] * 0.93 + cx * 0.07), (best[1] * 0.93 + cy * 0.07))


def _jitter_line(a: tuple[float, float], b: tuple[float, float], seed: int, n: int = 24) -> list[tuple[float, float]]:
    rng = random.Random(seed)
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    ln = max(1, math.hypot(dx, dy))
    nx, ny = -dy / ln, dx / ln
    pts = []
    for i in range(n + 1):
        t = i / n
        bow = math.sin(math.pi * t) * rng.uniform(-18, 18)
        wig = math.sin(t * math.tau * 2 + rng.random()) * 2.5
        pts.append((ax + dx * t + nx * (bow + wig), ay + dy * t + ny * (bow + wig)))
    return pts


def _draw_callout(base: Image.Image, fbox: list[float], label: str, accent: str, t: float, seed: int) -> Image.Image:
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    circle_prog = _ease((t - 0.25) / 1.15)
    arrow_prog = _ease((t - 1.15) / 0.8)
    label_prog = _ease((t - 1.75) / 0.28)

    epts1 = _ellipse_points(fbox, seed, 1.0)
    epts2 = _ellipse_points(fbox, seed + 17, 1.03)
    # subtle shadow/marker body
    if circle_prog > 0:
        _partial_poly(draw, [(x + 3, y + 4) for x, y in epts1], circle_prog, (0, 0, 0, 95), 18)
        _partial_poly(draw, epts1, circle_prog, accent, 13)
        _partial_poly(draw, epts2, min(1, circle_prog * 0.94), accent, 5)

    font = _load_font(60)
    label_layout = _choose_label(fbox, label, font)
    rect = label_layout["rect"]  # type: ignore[assignment]
    tail = label_layout["tail"]  # type: ignore[assignment]
    end = _arrow_end(tail, epts1)  # type: ignore[arg-type]
    line = _jitter_line(tail, end, seed + 99)  # type: ignore[arg-type]
    if arrow_prog > 0:
        _partial_poly(draw, [(x + 3, y + 4) for x, y in line], arrow_prog, (0, 0, 0, 105), 13)
        _partial_poly(draw, line, arrow_prog, accent, 9)
        if arrow_prog > 0.92:
            # Arrow head.
            p0, p1 = line[-4], line[-1]
            ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
            for off in (2.55, -2.55):
                q = (p1[0] - 38 * math.cos(ang + off), p1[1] - 38 * math.sin(ang + off))
                draw.line([p1, q], fill=(0, 0, 0, 105), width=13)
                draw.line([p1, q], fill=accent, width=9)

    if label_prog > 0:
        lx1, ly1, lx2, ly2 = rect  # type: ignore[misc]
        cx, cy = (lx1 + lx2) / 2, (ly1 + ly2) / 2
        s = 0.86 + 0.14 * label_prog
        rr = [cx + (lx1 - cx) * s, cy + (ly1 - cy) * s, cx + (lx2 - cx) * s, cy + (ly2 - cy) * s]
        # Dark translucent sticker improves readability over real photos.
        draw.rounded_rectangle([rr[0] + 4, rr[1] + 5, rr[2] + 4, rr[3] + 5], radius=24, fill=(0, 0, 0, int(120 * label_prog)))
        draw.rounded_rectangle(rr, radius=24, fill=(18, 18, 18, int(185 * label_prog)), outline=accent, width=4)
        tw, th = _text_size(font, label, 5)
        tx = cx - tw / 2
        ty = cy - th / 2 - 5
        draw.text((tx, ty), label, font=font, fill=(255, 255, 255, int(255 * label_prog)), stroke_width=5, stroke_fill=(0, 0, 0, int(230 * label_prog)))

    return Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")


def _render_video(image_path: Path, detection: dict[str, Any], label: str, out: Path, seconds: float, accent: str) -> None:
    img = Image.open(image_path).convert("RGB")
    iw, ih = img.size
    bbox = [float(v) for v in detection["bbox"]]
    if max(bbox) <= 1.5:
        bbox = _norm_box(bbox, iw, ih)
    if (bbox[2] - bbox[0]) < 2 or (bbox[3] - bbox[1]) < 2:
        raise RuntimeError(f"Object bbox is too small: {bbox}")
    total = max(1, int(round(seconds * FPS)))
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264",
        "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium", "-movflags", "+faststart", str(out),
    ]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    seed = int(hashlib.sha1((str(image_path) + label).encode()).hexdigest()[:8], 16)
    try:
        for i in range(total):
            t = i / FPS
            u = i / max(1, total - 1)
            scale, left, top = _cover_crop_params(iw, ih, bbox, u)
            crop = (left, top, left + W / scale, top + H / scale)
            frame = img.crop(crop).resize((W, H), Image.Resampling.LANCZOS)
            # Slight vignette/depth to mimic documentary callout treatment.
            if i == 0:
                pass
            fbox = _frame_box(bbox, scale, left, top)
            frame = _draw_callout(frame, fbox, label, accent, t, seed)
            assert p.stdin is not None
            p.stdin.write(np.asarray(frame, dtype=np.uint8).tobytes())
        assert p.stdin is not None
        p.stdin.close()
        err = p.stderr.read().decode("utf-8", "replace") if p.stderr else ""
        code = p.wait()
    finally:
        if p.poll() is None:
            p.kill()
    if code != 0:
        raise RuntimeError(f"ffmpeg failed while writing {out}:\n{err[-1200:]}")


def _cache_valid(cache: Path, image: Path, phrase: str) -> dict[str, Any] | None:
    try:
        data = json.loads(cache.read_text())
    except Exception:
        return None
    if data.get("ok") and data.get("phrase") == phrase and data.get("image_sha1") == _sha(image):
        return data
    return None


def _detect_via_heavy(image: Path, phrase: str, cache: Path) -> dict[str, Any]:
    cached = _cache_valid(cache, image, phrase)
    if cached:
        cached["cached"] = True
        return cached
    sys.path.insert(0, str(ROOT / "scripts"))
    import plat  # type: ignore
    vision_py = plat.venv_python(Path.home() / ".venvs" / "vision")
    if not vision_py.exists():
        raise RuntimeError(f"Vision venv not found at {vision_py}")
    sys.path.insert(0, str(ROOT / "scripts"))
    import factory  # type: ignore

    cmd = [str(vision_py), str(Path(__file__).resolve()), "--detect", str(image), phrase, str(cache)]
    out = factory.run_heavy(cmd, timeout=1200, ignore_pause=True)
    try:
        data = json.loads(cache.read_text())
    except Exception as e:
        raise RuntimeError(f"Detector did not write valid cache {cache}: {e}\n{out[-1000:]}") from e
    if not data.get("ok"):
        raise RuntimeError("Object not found: " + json.dumps(data.get("errors", data), ensure_ascii=False)[:900])
    return data


def render(img: str | Path, find: str, label: str, out: str | Path, seconds: float = 4.0, accent: str = "#FFD400") -> Path:
    image = Path(img).expanduser().resolve()
    out_path = Path(out).expanduser().resolve()
    if not image.exists():
        raise RuntimeError(f"Image not found: {image}")
    cache = out_path.with_suffix(".callout.json")
    det = _detect_via_heavy(image, find, cache)
    score = float(det.get("score", 0.0))
    if det.get("model", "").startswith("owl") and score < 0.04:
        raise RuntimeError(f"Object not found with reasonable confidence ({score:.3f})")
    _render_video(image, det, label, out_path, float(seconds), accent)
    meta = dict(det)
    meta.update({"rendered": str(out_path), "seconds_requested": seconds, "accent": accent})
    cache.write_text(json.dumps(meta, indent=2))
    return out_path


def _main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("args", nargs="*")
    ap.add_argument("--detect", action="store_true", help=argparse.SUPPRESS)
    ns = ap.parse_args()
    if ns.detect:
        if len(ns.args) != 3:
            raise SystemExit("--detect IMG PHRASE CACHE_JSON")
        image, phrase, cache = Path(ns.args[0]), ns.args[1], Path(ns.args[2])
        data = detect_object(image, phrase)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data, indent=2))
        print(json.dumps(data))
        return 0 if data.get("ok") else 2
    if len(ns.args) not in (4, 5):
        raise SystemExit('Usage: .venv/bin/python scripts/callout.py IMG "find phrase" "Label" out.mp4 [secs]')
    img, find, label, out = ns.args[:4]
    secs = float(ns.args[4]) if len(ns.args) == 5 else 4.0
    p = render(img, find, label, out, secs)
    print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
