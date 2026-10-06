"""Assets for an animated reel (any spec with a "world"): one wide set + cut-out props in the reel's look
(world.look → anim_templates.LOOKS: flat, clay, storybook, retro, comic).

  .venv/bin/python scripts/anim_assets.py specs/<slug>.json [--redo NAME ...]     (NAME = world | a prop name)

spec["world"] = {"set": "<the place, with a long empty surface across the bottom third>",
                 "props": {"loaf": {"draw": "a fresh golden-brown bread loaf, side view", "size": "s|m|l"}, ...}}
Writes to assets/gen/<slug>/:
  world.jpg            the whole set, 2240 wide (Real-ESRGAN sharpened), foreground stretched down by `pad` px so the
                       surface can sit above the captions
  back.jpg / front.jpg parallax planes split at the surface's back edge (auto-detected) — the back moves slower
  world.json           {w, h, seam, surface, props: {name: {w, h, size}}} — what anim_templates places things with
  prop-<name>.png      transparent, trimmed. Drawn on magenta (green on retry) and chroma-keyed (the generic background remover is
                       tuned for people and shreds flat art); a cut that fails the checks is redrawn with a new seed.
Raw renders are cached in src/ so keys can be redone without redrawing. Heavy jobs share the factory's lock.
"""
import json, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import factory  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = factory.ROOT
ESRGAN = factory.engines.esrgan()
WORLD_W, WORLD_H, PAD = 2240, 1920, 800  # pad: room below the surface so wide shots can lift it above the captions
import anim_templates  # noqa: E402


def style(W):
    """The art direction: world.style overrides; else the look's prompt (anim_templates.LOOKS, default flat)."""
    return W.get("style") or _look(W)["style"]


def _look(W):
    return anim_templates.LOOKS.get(W.get("look", "flat"), anim_templates.LOOKS["flat"])


def lead(W):
    """Opens the prompt with the medium, so a detailed set/prop description can't drag the image back to photo-real."""
    return "" if W.get("style") else _look(W)["lead"] + " "
KEY_BG = "isolated on a plain flat solid magenta (#FF00FF) background, no shadow, nothing else in frame"
KEY_BG_ALT = "isolated on a plain flat solid bright green (#00FF00) background, no shadow, nothing else in frame"
REDO = set()
MANUAL = {"on": True}  # CLI one-offs run even while the factory is paused; factory jobs respect PAUSED


def zimage(prompt, out, w, h, seed):
    pathlib.Path(out).unlink(missing_ok=True)  # the CLI writes <name>_1.png instead of overwriting
    ids = [m for m, _ in factory.engines.image_models()]
    mid = "zimg" if "zimg" in ids else (ids[0] if ids else "zimg")
    factory.run_heavy(factory.engines.image_cmd(mid, prompt, seed, w, h, out),
                      timeout=1500 if factory.engines.engine() == "mlx" else 3000, ignore_pause=MANUAL["on"])


def prop_def(v):
    return {"draw": v, "size": "m"} if isinstance(v, str) else {"size": "m", **v}


def find_seam(im):
    """Row of the surface's back edge: the strongest long horizontal edge in the lower half. None if unsure."""
    import numpy as np
    g = np.asarray(im.convert("L")).astype(float)
    d = np.abs(g[3:] - g[:-3])
    cover, strength = (d > 10).mean(1), d.mean(1)
    lo, hi = int(len(g) * 0.5), int(len(g) * 0.85)
    score = cover[lo:hi] * strength[lo:hi]
    y = int(score.argmax()) + lo
    return y + 1 if cover[y] >= 0.35 else None


def world(spec, gen, seed):
    W = spec["world"]
    (gen / "src").mkdir(exist_ok=True)
    raw, up = gen / "src" / "world.png", gen / "src" / "world.up.png"
    if not raw.exists() or "world" in REDO:
        zimage(f"{lead(W)}{W.get('set') or W['bg']}. {style(W)}", raw, 1344, 1152, seed)  # 7:6 like 2240x1920
    src = raw
    if ESRGAN.exists():
        factory.run_heavy([str(ESRGAN), "-i", str(raw), "-o", str(up), "-m", str(ESRGAN.parent / "models"),
                           "-n", "realesr-animevideov3", "-s", "2", "-f", "png"], timeout=600, ignore_pause=MANUAL["on"])
        src = up
    im = Image.open(src).convert("RGB").resize((WORLD_W, WORLD_H), Image.LANCZOS)
    up.unlink(missing_ok=True)
    seam = find_seam(im)
    pad = int(W.get("pad", PAD))
    band = im.crop((0, WORLD_H - 160, WORLD_W, WORLD_H)).resize((WORLD_W, 160 + pad), Image.LANCZOS)
    full = Image.new("RGB", (WORLD_W, WORLD_H + pad))
    full.paste(im, (0, 0))
    full.paste(band, (0, WORLD_H - 160))
    full.save(gen / "world.jpg", quality=92)
    H = WORLD_H + pad
    meta = {"w": WORLD_W, "h": H, "seam": seam, "surface": (seam + 150) if seam else WORLD_H - 320}
    if seam:  # back plane: everything above the edge, the wall/cabinet band stretched down behind the front plane
        back = full.copy()
        fill = full.crop((0, seam - 90, WORLD_W, seam - 6)).resize((WORLD_W, H - seam + 6), Image.LANCZOS)
        back.paste(fill, (0, seam - 6))
        back.save(gen / "back.jpg", quality=92)
        full.crop((0, seam, WORLD_W, H)).save(gen / "front.jpg", quality=92)
    for p in ("back.jpg", "front.jpg"):
        if not seam:
            (gen / p).unlink(missing_ok=True)
    return meta


def chroma_key(im):
    """Cut a flat-art object off its solid backdrop: flood-fill the backdrop colour in from the borders (so inner
    areas of similar colour survive), soften the edge by colour distance, and pull backdrop spill out of the rim."""
    import numpy as np
    from PIL import ImageDraw, ImageFilter
    rgb = np.asarray(im.convert("RGB")).astype(np.float32)
    h, w, _ = rgb.shape
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.sqrt(((rgb - bg) ** 2).sum(-1))
    # tolerance follows how noisy the backdrop really is: the model often paints a soft pink instead of #FF00FF, and a
    # fixed wide tolerance then eats pale/pink parts of the object (white toothbrush, mushroom cap)
    thr = float(np.clip(np.percentile(np.sqrt(((border - bg) ** 2).sum(-1)), 99) * 1.5 + 12, 30, 90))
    near = Image.fromarray(((dist < thr) * 255).astype(np.uint8)).copy()  # own buffer: floodfill is a no-op on array-backed images
    for x, y in [(x, 0) for x in range(0, w, 8)] + [(x, h - 1) for x in range(0, w, 8)] + \
                [(0, y) for y in range(0, h, 8)] + [(w - 1, y) for y in range(0, h, 8)]:
        if near.getpixel((x, y)) == 255:
            ImageDraw.floodfill(near, (x, y), 128)
    outside = np.asarray(near) == 128
    soft = np.clip((dist - 0.45 * thr) / (0.8 * thr), 0, 1)  # partial alpha on anti-aliased rim pixels
    alpha = np.where(outside, 0.0, 1.0)
    rim = np.asarray(Image.fromarray((outside * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5))) > 0
    alpha = np.where(rim & ~outside, np.minimum(alpha, soft), alpha)
    a = np.clip(alpha, 0, 1)[..., None]
    fg = np.where(a > 0, (rgb - (1 - a) * bg) / np.maximum(a, 1e-3), rgb)  # un-premultiply the backdrop colour
    if bg[1] > max(bg[0], bg[2]):  # green backdrop: green seen through glass/plastic
        spill = np.clip(fg[..., 1] - np.maximum(fg[..., 0], fg[..., 2]), 0, None)[..., None]
        fg = fg - spill * np.array([0, 1, 0])
    else:  # magenta
        spill = np.clip(np.minimum(fg[..., 0], fg[..., 2]) - fg[..., 1], 0, None)[..., None]
        fg = fg - spill * np.array([1, 0, 1])
    out = np.dstack([np.clip(fg, 0, 255), a[..., 0] * 255]).astype(np.uint8)
    res = Image.fromarray(out, "RGBA")
    res.putalpha(res.getchannel("A").filter(ImageFilter.MinFilter(3)).point(lambda v: 0 if v < 20 else v))
    return res


def cut_ok(im):
    """A clean cut-out is one solid object: 4–85% of the canvas, ≥85% of it in one connected piece, not the whole frame."""
    import numpy as np
    a = np.asarray(im.getchannel("A").resize((96, 96))) > 128
    frac = a.mean()
    if not 0.04 <= frac <= 0.85:
        return False, f"object covers {frac:.0%} of the canvas"
    seen, best = np.zeros_like(a), 0
    for sy, sx in zip(*np.nonzero(a)):
        if seen[sy, sx]:
            continue
        stack, n = [(sy, sx)], 0
        seen[sy, sx] = True
        while stack:
            y, x = stack.pop()
            n += 1
            for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= ny < 96 and 0 <= nx < 96 and a[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        best = max(best, n)
    if best < 0.85 * a.sum():
        return False, f"cut is in pieces (largest part {best / a.sum():.0%})"
    return True, ""


def prop(spec, gen, name, seed, tries=3):
    W = spec["world"]
    d = prop_def(W["props"][name])
    (gen / "src").mkdir(exist_ok=True)
    raw = gen / "src" / f"{name}.png"
    desc = d["draw"].split(", isolated on")[0]
    why = ""
    for k in range(tries):
        if k or not raw.exists() or name in REDO:
            # a failed magenta cut usually means pink/purple/white parts melted into the backdrop: retry on green
            zimage(f"{lead(W)}{desc}, {KEY_BG_ALT if k % 2 else KEY_BG}. {style(W)}", raw, 896, 896, seed + 7919 * k)
        im = chroma_key(Image.open(raw))
        ok, why = cut_ok(im)
        if ok:
            im.crop(im.getchannel("A").getbbox()).save(gen / f"prop-{name}.png")
            return
        factory.log(f"  ✂ {spec['slug']}/{name}: {why} — redrawing")
    raise RuntimeError(f"prop {name}: no clean cut-out after {tries} drawings ({why})")


def make(spec, redo=(), manual=True):
    """Draw whatever is missing (or named in redo). Returns world.json's dict."""
    MANUAL["on"] = manual
    REDO.clear()
    REDO.update(redo)
    gen = factory.gen_dir(spec["slug"])
    gen.mkdir(parents=True, exist_ok=True)
    seed = sum(map(ord, spec["slug"])) % 100000
    mp = gen / "world.json"
    meta = json.loads(mp.read_text()) if mp.exists() else None
    if "world" in REDO or not meta or not (gen / "world.jpg").exists():
        factory.progress(spec["slug"], "images", 0, 1 + len(spec["world"]["props"]), "🎨 drawing the world")
        meta = world(spec, gen, seed + (7 if "world" in REDO else 0))
    for k, name in enumerate(spec["world"]["props"]):
        if name in REDO or not (gen / f"prop-{name}.png").exists():
            factory.progress(spec["slug"], "images", k + 1, 1 + len(spec["world"]["props"]), f"🎨 drawing {name}")
            prop(spec, gen, name, seed + 101 * (k + 1) + (13 if name in REDO else 0))
    meta["props"] = {}
    for name, v in spec["world"]["props"].items():
        with Image.open(gen / f"prop-{name}.png") as im:
            meta["props"][name] = {"w": im.width, "h": im.height, "size": prop_def(v)["size"]}
    mp.write_text(json.dumps(meta, indent=1))
    return meta


def main():
    sp = pathlib.Path(sys.argv[1])
    redo = sys.argv[sys.argv.index("--redo") + 1:] if "--redo" in sys.argv else []
    meta = make(json.loads(sp.read_text()), redo)
    print("✓ assets", json.dumps({k: v for k, v in meta.items() if k != "props"}), "props:", ", ".join(meta["props"]))


if __name__ == "__main__":
    main()
