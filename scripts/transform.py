"""'Watch it happen' transformation shots — one object visibly changing state in a single continuous clip.

  A  = the scene's chosen picture (the object BEFORE)
  B  = FLUX.2-klein edit of A: the SAME object, same framing and light, in its AFTER state
  clip = LTX-2.5 with both ends anchored (frame 0 = A, last frame = B) → a time-lapse of A turning into B

Because B is an edit of A (not a second, unrelated picture) the before/after always match — no "whole red apple
vs brown slice" mismatch. A spec scene opts in with  "transform": {"to": "<what changes>", "motion": "<how>"}.

  .venv/bin/python scripts/transform.py edit  <a.jpg> "<after-state prompt>" <b.jpg>
  .venv/bin/python scripts/transform.py morph <a.jpg> <b.jpg> "<motion prompt>" <out.mp4>
"""
import os, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import factory as fx  # noqa: E402

EDIT_CMD = [str(fx.MFLUX_BIN / "mflux-generate-flux2-edit"), "--model", str(fx.ROOT / ".models" / "klein4b-q4"),
            "--base-model", "flux2-klein-4b", "--steps", "4"]
KEEP = ("Keep everything else exactly the same: same object, same position, size, camera angle, framing, background, "
        "lighting and colours. Photorealistic, no text.")


def edit(src, after, out, refs=(), seed=7, ignore_pause=False, extra=KEEP):
    """FLUX.2-klein image edit: `after` describes the change; refs are extra reference images (e.g. the mascot)."""
    from PIL import Image
    w, h = Image.open(src).size
    k = min(1.0, 1280 / max(w, h))  # klein is fast and sharp up to ~1.3 MP; the video model downsizes anyway
    w, h = int(w * k), int(h * k)
    out = pathlib.Path(out)
    fx.run_heavy(EDIT_CMD + ["--image-paths", str(src), *map(str, refs), "--prompt", f"{after}. {extra}".strip(),
                             "--width", str(w - w % 16), "--height", str(h - h % 16), "--seed", str(seed),
                             "--output", str(out)], timeout=1800, ignore_pause=ignore_pause)
    if not out.exists():
        raise RuntimeError("image edit produced no file")
    return out


def morph(a, b, motion, out, frames=73, ignore_pause=False, audio=False):
    """LTX-2.5 clip anchored at both ends: starts exactly on A, ends exactly on B."""
    out = pathlib.Path(out)
    tmp = out.with_name(out.stem + ".part.mp4")
    tmp.unlink(missing_ok=True)
    prompt = (f"{motion}. Time-lapse of one continuous change; the camera stays perfectly still; the object keeps "
              f"its exact shape and position; realistic, no morphing artifacts, no text.")
    try:
        fx.run_heavy([str(fx.LTX), "generate", "--distilled", "--low-ram", "--model", str(fx.LTX_MODEL),
                      "--image", str(a), "0", "1.0", "--image", str(b), "last", "1.0", "-p", prompt,
                      "-H", fx.LTX_SIZE[0], "-W", fx.LTX_SIZE[1], "-f", str(frames), "--frame-rate", "24",
                      *([] if audio else ["--no-audio"]), "-o", str(tmp)],
                     env=dict(os.environ, HF_HUB_OFFLINE="1"), timeout=3600, ignore_pause=ignore_pause)
        if not fx._clip_ok(tmp):
            raise RuntimeError("video model produced an unreadable clip")
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    return out


ROBOT_REF = fx.ROOT / "assets" / "brand" / "robot.png"
ROBOT_PROMPT = ("Add the small white robot from the second image into this scene as a real glossy 3D toy-like robot: "
                "{where}. Keep its look exactly (white rounded head, black visor face with big white eyes, yellow antenna "
                "ball), naturally lit with a soft contact shadow, small enough not to cover the main subject")


def robot_ref():
    """The mascot rendered to a PNG once (brand reference for image edits)."""
    if not ROBOT_REF.exists():
        import subprocess
        import mascot
        svg = ROBOT_REF.with_suffix(".svg")
        body = mascot.svg("r", "#FFD400").replace('style="position:absolute;', 'style="', 1)
        svg.write_text(body.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1))
        subprocess.run(["node", "-e", f"require('sharp')('{svg}',{{density:300}}).flatten({{background:'#ffffff'}})"
                        f".resize(900).png().toFile('{ROBOT_REF}')"], cwd=fx.ROOT, check=True)
        svg.unlink(missing_ok=True)
    return ROBOT_REF


def robot_in(src, where, out, seed=7, ignore_pause=False):
    """Put the page's robot into a picture (a cameo in a real scene)."""
    return edit(src, ROBOT_PROMPT.format(where=where or "standing in the foreground, looking at the main subject"), out,
                refs=[robot_ref()], seed=seed, ignore_pause=ignore_pause,
                extra="Keep everything else exactly the same: framing, subject, lighting and colours. Photorealistic, no text.")


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 4 and a[0] == "edit":
        print(edit(a[1], a[2], a[3], ignore_pause=True))
    elif len(a) == 5 and a[0] == "morph":
        print(morph(a[1], a[2], a[3], a[4], ignore_pause=True))
    else:
        print(__doc__)
