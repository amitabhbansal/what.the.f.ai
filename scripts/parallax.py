"""2.5D depth parallax — makes a still photo move like a real camera shot (foreground slides past background).

A depth map (Apple Depth Pro via mflux, ~20 s) tells which pixels are near; each frame the near pixels shift and
scale more than the far ones (backward remap, so no holes), with a gentle push-in. No AI repainting → the photo's
content is never changed, which makes it safe for real photos where an AI video model would risk inventing things.

  .venv/bin/python scripts/parallax.py <image> <out.mp4> [seconds] [move]     move: push | pan | rise | orbit
"""
import pathlib, subprocess, sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import factory as fx  # noqa: E402

W, H, FPS = 1080, 1920, 30
MOVES = ("push", "pan", "rise", "orbit")


def depth_map(img, ignore_pause=False):
    """Depth image for `img` (near = bright), cached in a depth/ folder beside it (kept out of the reel's own pictures)."""
    img = pathlib.Path(img)
    out = img.parent / "depth" / f"{img.stem}.png"
    if out.exists() and out.stat().st_mtime >= img.stat().st_mtime:
        return out
    if fx.engines.engine() != "mlx":  # Windows / Linux: Depth Anything V2 (ONNX) instead of Apple's Depth Pro
        from heavylock import heavy_lock
        out.parent.mkdir(exist_ok=True)
        with heavy_lock(pausable=not ignore_pause):
            fx.engines.depth_onnx(img, out)
        return out
    made = img.with_name(f"{img.stem}_depth.png")  # where mflux-save-depth writes it
    made.unlink(missing_ok=True)
    fx.run_heavy([str(fx.MFLUX_BIN / "mflux-save-depth"), "--image-path", str(img)], cwd=img.parent, timeout=1800,
                 ignore_pause=ignore_pause)
    if not made.exists():
        raise RuntimeError("depth model produced no map")
    out.parent.mkdir(exist_ok=True)
    made.replace(out)
    return out


def _fit(a, interp):
    import cv2
    h, w = a.shape[:2]
    s = max(W / w, H / h) * 1.10  # 10% margin so edges never show
    a = cv2.resize(a, (int(w * s + 0.5), int(h * s + 0.5)), interpolation=interp)
    y, x = (a.shape[0] - H) // 2, (a.shape[1] - W) // 2
    return a[y:y + H, x:x + W]


def render(img, out, seconds=4.0, move="push", strength=1.0, depth=None, ignore_pause=False):
    import cv2
    depth = depth or depth_map(img, ignore_pause=ignore_pause)
    rgb = _fit(cv2.imread(str(img), cv2.IMREAD_COLOR), cv2.INTER_LANCZOS4)
    d = _fit(cv2.imread(str(depth), cv2.IMREAD_GRAYSCALE).astype(np.float32), cv2.INTER_LINEAR)
    d = (d - np.percentile(d, 2)) / max(1e-6, np.percentile(d, 98) - np.percentile(d, 2))
    d = np.clip(d, 0, 1)
    # soften depth edges (avoids tearing at object outlines); dilate near regions so the halo falls on the background
    d = cv2.GaussianBlur(cv2.dilate(d, np.ones((9, 9), np.uint8)), (0, 0), 6)
    n = max(2, int(seconds * FPS))
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    cx, cy = W / 2, H * 0.48
    amp = 0.035 * W * strength  # max near-pixel travel ≈ 38 px — reads as camera movement, not as a warp
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "17", "-preset", "medium",
                             "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    for k in range(n):
        t = k / (n - 1)
        e = t * t * (3 - 2 * t)  # smoothstep
        dx = dy = 0.0
        zoom = 0.06 * e * strength  # whole-frame push-in
        if move == "pan":
            dx = (e - 0.5) * 2 * amp
        elif move == "rise":
            dy = (0.5 - e) * 2 * amp
        elif move == "orbit":
            dx, dy = np.sin(e * np.pi * 0.9) * amp, (0.5 - e) * amp * 0.6
        s = 1 + zoom * (0.35 + 0.65 * d)  # near pixels scale more → depth during the push
        mx = (cx + (xs - cx) / s - dx * d).astype(np.float32)
        my = (cy + (ys - cy) / s - dy * d).astype(np.float32)
        frame = cv2.remap(rgb, mx, my, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed while writing the parallax clip")
    return pathlib.Path(out)


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 2:
        print(render(a[0], a[1], float(a[2]) if len(a) > 2 else 4.0, a[3] if len(a) > 3 else "push", ignore_pause=True))
    else:
        print(__doc__)
