"""Which AI models this computer runs, and the command line for each job on each engine.

Engines
  mlx    — Apple Silicon (mflux + ltx-2-mlx + Depth Pro). The tuned original stack.
  sdcpp  — Windows / Linux / any Mac: stable-diffusion.cpp (CUDA, Vulkan, ROCm or CPU) runs the SAME models as GGUF
           files (Z-Image Turbo, FLUX.2 Klein 4B incl. image edit, LTX-2.5) + Depth Anything V2 (ONNX) for parallax.

Tiers (factory/state/profile.json — `factory.py profile [lite|standard|max]`, or the dashboard)
  lite      8 GB RAM / no big GPU: 1 image model (Klein 4B), small Art Director (qwen3-vl 4B), stock music, no AI video.
  standard  16 GB RAM or a 6–8 GB GPU: 2 image models, full Art Director (qwen3-vl 8B), AI music (ACE-Step).
  max       16 GB+ Apple Silicon, or NVIDIA 12 GB+ VRAM with 32 GB RAM: + AI video clips (LTX-2.5) + clip sharpening.
Everything a tier switches off has a built-in fallback (stock photos/footage, depth-parallax stills, stock music).
"""
import functools, json, os, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import plat  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODELS = ROOT / ".models"
GGUF = MODELS / "gguf"
TOOLS = ROOT / ".tools"
PROFILE_F = ROOT / "factory" / "state" / "profile.json"

TIERS = {
    "lite": {"label": "Lite", "images": ["klein"], "vlm": "qwen3-vl:4b-instruct", "video": False, "music": False,
             "enhance": False, "about": "8 GB RAM, no big GPU — 1 image model, small Art Director, no AI video/music"},
    "standard": {"label": "Standard", "images": ["zimg", "klein"], "vlm": "qwen3-vl:8b-instruct", "video": False,
                 "music": True, "enhance": False, "about": "16 GB RAM or a 6–8 GB GPU — 2 image models + AI music"},
    "max": {"label": "Max", "images": ["zimg", "klein"], "vlm": "qwen3-vl:8b-instruct", "video": True, "music": True,
            "enhance": True, "about": "16 GB+ Apple Silicon or NVIDIA 12 GB+ / 32 GB RAM — + AI video clips"},
}
LABELS = {"zimg": "Z-Image Turbo", "klein": "FLUX.2 Klein 4B"}

# ── model catalogue: (engine/feature, what for, Hugging Face repo, file, local name, GB) ──
MLX_MFLUX = pathlib.Path.home() / ".venvs" / "mflux"
MLX_LTX = TOOLS / "ltx-2-mlx" / ".venv" / "bin" / "ltx-2-mlx"
MLX_LTX_MODEL = MODELS / "ltx-2.5-q4"
SD_FILES = {  # stable-diffusion.cpp weights, all saved flat in .models/gguf/
    "zimg": [("leejet/Z-Image-Turbo-GGUF", "z_image_turbo-Q4_K.gguf", 3.86),
             ("unsloth/Qwen3-4B-Instruct-2507-GGUF", "Qwen3-4B-Instruct-2507-Q4_K_M.gguf", 2.50),
             ("Comfy-Org/z_image_turbo", "split_files/vae/ae.safetensors", 0.34)],
    "klein": [("leejet/FLUX.2-klein-4B-GGUF", "flux-2-klein-4b-Q4_0.gguf", 2.46),
              ("unsloth/Qwen3-4B-GGUF", "Qwen3-4B-Q4_K_M.gguf", 2.50),
              ("Comfy-Org/flux2-dev", "split_files/vae/flux2-vae.safetensors", 0.34)],
    "video": [("vantagewithai/LTX-2.5-GGUF", "distilled/ltx-2.5-22b-distilled-transformer-Q4_K_M.gguf", 15.69),
              ("Lightricks/LTX-2.5", "text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors", 15.37),
              ("Lightricks/LTX-2.5", "vae/ltx-2.5-video-vae-conv-bf16.safetensors", 1.45),
              ("Lightricks/LTX-2.5", "vae/ltx-2.5-audio-vae-bf16.safetensors", 0.36)],
    "depth": [("onnx-community/depth-anything-v2-small", "onnx/model.onnx", 0.10)],
}
GATED = {"Lightricks/LTX-2.5"}  # needs a free Hugging Face token + "Agree" on the model page


def local(repo_file):
    name = pathlib.PurePosixPath(repo_file).name
    return GGUF / ("depth-anything-v2-small.onnx" if name == "model.onnx" else name)


def _f(feature, i):
    return local(SD_FILES[feature][i][1])


# ─────────────────────────── profile ───────────────────────────
@functools.lru_cache(maxsize=1)  # GPU probing runs a subprocess — once per process is enough
def recommend():
    """(tier, engine, why) for this computer."""
    ram, g = plat.ram_gb(), plat.gpu()
    if g["kind"] == "apple":
        tier = "max" if ram >= 15 else "standard" if ram >= 12 else "lite"
        return tier, "mlx", f"Apple Silicon with {ram:.0f} GB unified memory"
    v = g["vram_gb"]
    if g["kind"] == "nvidia":
        tier = "max" if v >= 11.5 and ram >= 30 else "standard" if v >= 6 and ram >= 15 else "lite"
        return tier, "sdcpp", f"NVIDIA {g['name']} ({v:.0f} GB VRAM), {ram:.0f} GB RAM"
    if g["kind"] in ("amd", "intel"):
        tier = "standard" if ram >= 15 else "lite"
        return tier, "sdcpp", f"{g['name']} (Vulkan), {ram:.0f} GB RAM — AI video needs an NVIDIA GPU"
    return "lite", "sdcpp", f"no supported GPU found, {ram:.0f} GB RAM — images run on the CPU (slow)"


def profile():
    """{'tier', 'engine', 'backend'} — saved choice, else the recommendation. Keys can be overridden individually."""
    tier, engine, _ = recommend()
    p = {"tier": tier, "engine": engine, "backend": "metal" if engine == "mlx" else "auto"}
    try:
        p.update({k: v for k, v in json.loads(PROFILE_F.read_text()).items() if v})
    except Exception:
        pass
    if p["tier"] not in TIERS:
        p["tier"] = tier
    if p["engine"] == "mlx" and not plat.IS_APPLE_SILICON:
        p["engine"] = "sdcpp"
    return p


def save_profile(tier=None, engine=None, backend=None):
    p = {}
    try:
        p = json.loads(PROFILE_F.read_text())
    except Exception:
        pass
    for k, v in (("tier", tier), ("engine", engine), ("backend", backend)):
        if v:
            p[k] = v
    if p.get("tier") and p["tier"] not in TIERS:
        raise ValueError(f"tier must be one of {', '.join(TIERS)}")
    if p.get("engine") and p["engine"] not in ("mlx", "sdcpp"):
        raise ValueError("engine must be mlx or sdcpp")
    PROFILE_F.parent.mkdir(parents=True, exist_ok=True)
    PROFILE_F.write_text(json.dumps(p, indent=1) + "\n")
    return profile()


def tier():
    return TIERS[profile()["tier"]]


def engine():
    return profile()["engine"]


def vlm():
    return profile().get("vlm") or tier()["vlm"]


# ─────────────────────────── tools ───────────────────────────
def sd_cli():
    return TOOLS / "sdcpp" / f"sd-cli{plat.EXE}"


def esrgan():
    return TOOLS / "realesrgan" / f"realesrgan-ncnn-vulkan{plat.EXE}"


def rife():
    return TOOLS / "rife" / f"rife-ncnn-vulkan{plat.EXE}"


def ace_python():
    return plat.venv_python(TOOLS / "acestep" / ".venv")


# ─────────────────────────── readiness ───────────────────────────
def image_installed(mid, eng=None):
    if (eng or engine()) == "mlx":
        d = MODELS / ("zimage-4bit" if mid == "zimg" else "klein4b-q4")
        exe = "mflux-generate-z-image-turbo" if mid == "zimg" else "mflux-generate-flux2"
        return plat.venv_bin(MLX_MFLUX, exe).exists() and any((d / "transformer").glob("*.safetensors"))
    return sd_cli().exists() and all(local(f).exists() for _, f, _ in SD_FILES[mid])


def image_models():
    """[(id, label)] the current tier uses AND that are installed — one AI take each per scene."""
    return [(m, LABELS[m]) for m in tier()["images"] if image_installed(m)]


def video_installed(eng=None):
    if (eng or engine()) == "mlx":
        return MLX_LTX.exists() and all((MLX_LTX_MODEL / f).exists() for f in
                                        ("transformer-distilled.safetensors", "text_encoder.safetensors",
                                         "connector.safetensors"))
    return sd_cli().exists() and all(local(f).exists() for _, f, _ in SD_FILES["video"])


def video_ready():
    return tier()["video"] and video_installed()


def edit_ready():
    return image_installed("klein")


def enhance_ready():
    return tier()["enhance"] and esrgan().exists() and (TOOLS / "rife" / "rife-v4.6").exists()


def music_ready():
    return (tier()["music"] and ace_python().exists()
            and (TOOLS / "acestep" / "checkpoints" / "acestep-v15-turbo" / "model.safetensors").exists())


def depth_ready():
    if engine() == "mlx":
        return plat.venv_bin(MLX_MFLUX, "mflux-save-depth").exists()
    return _f("depth", 0).exists()


# ─────────────────────────── commands ───────────────────────────
def _sd_common():
    return ["--cfg-scale", "1.0", "--offload-to-cpu", "--diffusion-fa"]


def image_cmd(mid, prompt, seed, w, h, out):
    """Text → image. Output is a PNG at `out` (w, h multiples of 16)."""
    if engine() == "mlx":
        if mid == "zimg":
            base = [str(plat.venv_bin(MLX_MFLUX, "mflux-generate-z-image-turbo")), "--model",
                    str(MODELS / "zimage-4bit"), "--steps", "9"]
        else:
            base = [str(plat.venv_bin(MLX_MFLUX, "mflux-generate-flux2")), "--model", str(MODELS / "klein4b-q4"),
                    "--base-model", "flux2-klein-4b", "--steps", "4"]
        return [*base, "--seed", str(seed), "--width", str(w), "--height", str(h), "--low-ram",
                "--prompt", prompt, "--output", str(out)]
    steps = "8" if mid == "zimg" else "4"
    return [str(sd_cli()), "--diffusion-model", str(_f(mid, 0)), "--llm", str(_f(mid, 1)), "--vae", str(_f(mid, 2)),
            *_sd_common(), "--steps", steps, "-W", str(w), "-H", str(h), "--seed", str(seed), "-p", prompt,
            "-o", str(out)]


def edit_cmd(images, prompt, seed, w, h, out):
    """FLUX.2 Klein image edit: the first image is edited, the others are references (e.g. the mascot)."""
    images = [str(i) for i in images]
    if engine() == "mlx":
        return [str(plat.venv_bin(MLX_MFLUX, "mflux-generate-flux2-edit")), "--model", str(MODELS / "klein4b-q4"),
                "--base-model", "flux2-klein-4b", "--steps", "4", "--image-paths", *images, "--prompt", prompt,
                "--width", str(w), "--height", str(h), "--seed", str(seed), "--output", str(out)]
    refs = [a for i in images for a in ("-r", i)]
    return [str(sd_cli()), "--diffusion-model", str(_f("klein", 0)), "--llm", str(_f("klein", 1)),
            "--vae", str(_f("klein", 2)), *_sd_common(), "--sampling-method", "euler", "--steps", "4", *refs,
            *(["--increase-ref-index"] if len(images) > 1 else []), "-W", str(w), "-H", str(h),
            "--seed", str(seed), "-p", prompt, "-o", str(out)]


def video_job(img, prompt, out, frames, h, w, audio=False, end_img=None):
    """Image → video (LTX-2.5 distilled). Returns (cmd, env, raw_out): run cmd, then if raw_out != out convert it to
    mp4 with `finish_video`. end_img anchors the last frame (transformation shots)."""
    if engine() == "mlx":
        imgs = ["--image", str(img), "0", "1.0", "--image", str(end_img), "last", "1.0"] if end_img else \
            ["--image", str(img)]
        cmd = [str(MLX_LTX), "generate", "--distilled", "--low-ram", "--model", str(MLX_LTX_MODEL), *imgs,
               "-p", prompt, "-H", str(h), "-W", str(w), "-f", str(frames), "--frame-rate", "24",
               *([] if audio else ["--no-audio"]), "-o", str(out)]
        return cmd, dict(os.environ, HF_HUB_OFFLINE="1"), out
    raw = pathlib.Path(out).with_suffix(".webm")
    cmd = [str(sd_cli()), "-M", "vid_gen", "--diffusion-model", str(_f("video", 0)), "--llm", str(_f("video", 1)),
           "--vae", str(_f("video", 2)), "--audio-vae", str(_f("video", 3)), *_sd_common(),
           "--sampling-method", "euler", "--steps", "8", "-W", str(w), "-H", str(h), "--video-frames", str(frames),
           "--fps", "24", "-i", str(img), *(["--end-img", str(end_img)] if end_img else []),
           "--seed", "42", "-p", prompt, "-o", str(raw)]
    return cmd, None, raw


def finish_video(raw, out, audio=False):
    """sd.cpp writes .webm — re-encode to the H.264 mp4 the rest of the pipeline expects."""
    import subprocess
    raw, out = pathlib.Path(raw), pathlib.Path(out)
    if raw == out:
        return
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-c:v", "libx264", "-crf", "15",
                        "-pix_fmt", "yuv420p", *(["-c:a", "aac"] if audio else ["-an"]), str(out)],
                       check=True, timeout=600)
    finally:
        raw.unlink(missing_ok=True)


def depth_onnx(img, out):
    """Depth Anything V2 small (ONNX, ~25M params, CPU is fine): near = bright, saved as an 8-bit PNG like Depth Pro."""
    import numpy as np
    import onnxruntime as ort
    from PIL import Image
    im = Image.open(img).convert("RGB")
    W0, H0 = im.size
    s = 518 / max(W0, H0)  # ViT-S/14: sides must be multiples of 14
    w, h = max(14, round(W0 * s / 14) * 14), max(14, round(H0 * s / 14) * 14)
    x = (np.asarray(im.resize((w, h), Image.BICUBIC), np.float32) / 255 - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    sess = ort.InferenceSession(str(_f("depth", 0)), providers=["CPUExecutionProvider"])
    d = sess.run(None, {sess.get_inputs()[0].name: x})[0].squeeze()  # relative inverse depth: larger = nearer
    d = (d - d.min()) / max(1e-6, float(d.max() - d.min()))
    Image.fromarray((d * 255).astype(np.uint8)).resize((W0, H0), Image.BICUBIC).save(out)
    return pathlib.Path(out)


def describe():
    """Human summary for `factory.py profile` / the dashboard."""
    p, t = profile(), tier()
    rt, re_, why = recommend()
    return {"tier": p["tier"], "engine": p["engine"], "backend": p.get("backend"), "label": t["label"],
            "about": t["about"], "vlm": vlm(), "recommended": rt, "recommended_engine": re_, "why": why,
            "saved": PROFILE_F.exists(),
            "features": {"image models": ", ".join(l for _, l in image_models()) or "none installed",
                         "AI video clips": video_ready(), "transformation edits": edit_ready(),
                         "AI music": music_ready(), "clip sharpening": enhance_ready(), "depth parallax": depth_ready()}}
