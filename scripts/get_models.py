"""Download the AI models + tools for this computer's tier (Windows / Linux / Mac). Safe to re-run: finished files are
skipped and broken downloads resume.

  python scripts/get_models.py                 # what this computer needs for its tier (see `--list`)
  python scripts/get_models.py --tier lite     # choose a tier (also saves it as the factory's profile)
  python scripts/get_models.py --check         # only report what is present / missing
  python scripts/get_models.py --list          # every model, its size and the tiers that use it

On Apple Silicon the default engine is MLX and ./setup.sh installs those models; this script covers the shared parts
(Art Director, AI music, clip sharpener) and the stable-diffusion.cpp engine used on Windows / Linux.
"""
import argparse, json, os, pathlib, platform, shutil, subprocess, sys, tempfile, time, urllib.request, zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import engines as E  # noqa: E402
import plat  # noqa: E402

ROOT = E.ROOT
SD_TAG, SD_SHA = "master-929-3f8527a", "3f8527a"
SD_URL = f"https://github.com/leejet/stable-diffusion.cpp/releases/download/{SD_TAG}/"
ESRGAN_URL = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-{os}.zip"
RIFE_URL = "https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-{os}.zip"
ACE_REPO, ACE_COMMIT = "https://github.com/ace-step/ACE-Step-1.5", "ca1e85fe9430179831e6bc6be790c332190a3866"
VLM_GB = {"qwen3-vl:4b-instruct": 3.3, "qwen3-vl:8b-instruct": 6.1}


def say(msg, mark="•"):
    print(f"  {mark} {msg}", flush=True)


def hf_token():
    t = os.environ.get("HF_TOKEN", "").strip()
    f = ROOT / "factory" / "state" / "hf.token"
    return t or (f.read_text().strip() if f.exists() else "")


def download(url, dest, token=None, label=None):
    """Resumable download with a progress line."""
    dest = pathlib.Path(dest)
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    for attempt in range(5):
        have = part.stat().st_size if part.exists() else 0
        req = urllib.request.Request(url, headers={"User-Agent": "wtf-factory/1"})
        if have:
            req.add_header("Range", f"bytes={have}-")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                if have and r.status != 206:  # server ignored the range: start over
                    have = 0
                    part.unlink(missing_ok=True)
                total = have + int(r.headers.get("Content-Length") or 0)
                t0, last = time.time(), 0
                with part.open("ab") as fh:
                    while True:
                        b = r.read(8 << 20)
                        if not b:
                            break
                        fh.write(b)
                        have += len(b)
                        if time.time() - last > 2:
                            last = time.time()
                            pct = f"{100 * have / total:.0f}%" if total else ""
                            mbps = (have / 1e6) / max(1, time.time() - t0)
                            print(f"\r    {label or dest.name}: {have / 1e9:.2f}/{total / 1e9:.2f} GB {pct} "
                                  f"({mbps:.0f} MB/s)   ", end="", flush=True)
            print()
            if total and have < total:
                raise IOError("connection dropped")
            part.replace(dest)
            return dest
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise SystemExit(f"\n✗ {url}\n  needs a Hugging Face token with access — see README → “Hugging Face token”.")
            if e.code == 416:  # already complete
                part.replace(dest)
                return dest
            err = e
        except Exception as e:  # network hiccup: resume
            err = e
        print(f"\n    retrying ({err})…")
        time.sleep(3 * (attempt + 1))
    raise SystemExit(f"✗ download failed: {url}")


def hf_file(repo, path):
    dest = E.local(path)
    if dest.exists():
        say(f"{dest.name} present", "✓")
        return
    token = hf_token()
    if repo in E.GATED and not token:
        raise SystemExit(f"✗ {repo} is gated: save a Hugging Face token in factory/state/hf.token (README) "
                         "or choose a tier without AI video.")
    download(f"https://huggingface.co/{repo}/resolve/main/{path}", dest, token=token if token else None)
    say(f"{dest.name} downloaded", "✓")


def _extract_tool(zip_path, exe_name, into):
    """Unzip, find the folder that holds `exe_name`, and copy that folder's contents to `into`."""
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(tmp)
        hit = next((p for p in tmp.rglob(exe_name) if p.is_file()), None)
        if not hit:
            raise SystemExit(f"✗ {exe_name} not found in {zip_path.name}")
        into.mkdir(parents=True, exist_ok=True)
        for p in hit.parent.iterdir():
            if p.suffix.lower() in (".jpg", ".png", ".mp4", ".gif"):
                continue
            (shutil.copytree(p, into / p.name, dirs_exist_ok=True) if p.is_dir() else shutil.copy2(p, into / p.name))
        if not plat.IS_WIN:
            for p in into.iterdir():
                if p.is_file() and not p.suffix:
                    p.chmod(0o755)
            if plat.IS_MAC:
                subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(into)], capture_output=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def sd_assets(backend):
    if plat.IS_WIN:
        b = {"cuda": "cuda12", "vulkan": "vulkan", "rocm": "rocm-7.14.0", "cpu": "cpu"}[backend]
        z = [f"sd-master-{SD_SHA}-bin-win-{b}-x64.zip"]
        if backend == "cuda":
            z.append("cudart-sd-bin-win-cu12-x64.zip")
        return z
    if plat.IS_MAC:
        return [f"sd-master-{SD_SHA}-bin-Darwin-macOS-26.6.2-arm64.zip"]
    suffix = {"vulkan": "-vulkan", "rocm": "-rocm-7.14.0"}.get(backend, "")
    return [f"sd-master-{SD_SHA}-bin-Linux-Ubuntu-24.04-x86_64{suffix}.zip"]


def auto_backend():
    k = plat.gpu()["kind"]
    if plat.IS_MAC:
        return "metal"
    return {"nvidia": "cuda", "amd": "vulkan", "intel": "vulkan"}.get(k, "cpu")


def install_sdcpp(backend):
    if E.sd_cli().exists():
        say("stable-diffusion.cpp present", "✓")
        return
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        for i, name in enumerate(sd_assets(backend)):
            z = download(SD_URL + name, tmp / name)
            if i == 0:
                _extract_tool(z, E.sd_cli().name, E.sd_cli().parent)
            else:  # CUDA runtime DLLs go next to sd-cli.exe
                with zipfile.ZipFile(z) as zz:
                    for m in zz.namelist():
                        if m.lower().endswith(".dll"):
                            (E.sd_cli().parent / pathlib.PurePosixPath(m).name).write_bytes(zz.read(m))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    say(f"stable-diffusion.cpp ({backend}) installed", "✓")


def install_enhancers():
    if E.esrgan().exists() and (E.TOOLS / "rife" / "rife-v4.6").exists():
        say("clip sharpener + smoother present", "✓")
        return
    osn = "windows" if plat.IS_WIN else "macos" if plat.IS_MAC else "ubuntu"
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        _extract_tool(download(ESRGAN_URL.format(os=osn), tmp / "esr.zip"), E.esrgan().name, E.esrgan().parent)
        _extract_tool(download(RIFE_URL.format(os=osn), tmp / "rife.zip"), E.rife().name, E.rife().parent)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    say("clip sharpener (Real-ESRGAN) + smoother (RIFE) installed", "✓")


def install_vlm(name):
    if not shutil.which("ollama"):
        say("Ollama is not installed — the Art Director can't run (install it, then re-run)", "✗")
        return
    have = subprocess.run(["ollama", "list"], capture_output=True, text=True).stdout
    if name in have:
        say(f"Art Director model {name} present", "✓")
        return
    say(f"downloading Art Director model {name} (~{VLM_GB.get(name, 5)} GB)…")
    subprocess.run(["ollama", "pull", name], check=True)


def install_ace():
    if E.music_ready() or (E.ace_python().exists() and
                           (E.TOOLS / "acestep" / "checkpoints" / "acestep-v15-turbo" / "model.safetensors").exists()):
        say("AI composer (ACE-Step) present", "✓")
        return
    uv = shutil.which("uv")
    if not uv or not shutil.which("git"):
        say("AI composer skipped (needs git + uv) — reels use the stock music beds", "•")
        return
    d = E.TOOLS / "acestep"
    try:
        if not (d / ".git").exists():
            subprocess.run(["git", "clone", "--quiet", ACE_REPO, str(d)], check=True)
        subprocess.run(["git", "fetch", "--quiet", "origin"], cwd=d, check=True)
        subprocess.run(["git", "checkout", "--quiet", ACE_COMMIT], cwd=d, check=True)
        subprocess.run([uv, "sync", "--quiet", "--python", "3.12"], cwd=d, check=True)
        subprocess.run([uv, "tool", "run", "--from", "huggingface_hub[hf_xet]", "hf", "download", "ACE-Step/Ace-Step1.5",
                        "--local-dir", str(d / "checkpoints"), "--exclude", "acestep-5Hz-lm-*/*"], check=True,
                       env=dict(os.environ, HF_HUB_DISABLE_XET="1"))
        say("AI composer (ACE-Step 1.5) installed", "✓")
    except subprocess.CalledProcessError as e:
        say(f"AI composer install failed ({e}) — reels fall back to stock music; re-run to retry", "✗")


def plan(tier, engine):
    """[(feature, what for, files[(repo, path, GB)])] this tier downloads on this engine."""
    t, out = E.TIERS[tier], []
    if engine == "sdcpp":
        for m in t["images"]:
            out.append((m, f"AI images ({E.LABELS[m]})", E.SD_FILES[m]))
        if "klein" not in t["images"]:
            out.append(("klein", "image edits (transformation shots)", E.SD_FILES["klein"]))
        out.append(("depth", "depth parallax (stills move like a camera shot)", E.SD_FILES["depth"]))
        if t["video"]:
            out.append(("video", "AI video clips (LTX-2.5)", E.SD_FILES["video"]))
    return out


def size_gb(tier, engine):
    t = E.TIERS[tier]
    gb = sum(f[2] for _, _, fs in plan(tier, engine) for f in fs) + VLM_GB.get(t["vlm"], 6)
    if engine == "mlx":
        gb += {"lite": 5.5, "standard": 11, "max": 39}[tier]  # mflux models (+ LTX-2.5 MLX)
    gb += 7.5 if t["music"] else 0  # ACE-Step
    return round(gb + 2, 1)  # + Python env, HyperFrames, render browser


def list_models():
    print("\nModel / tool                         used for                                  size     tiers")
    rows = [("Kokoro 82M (TTS, ONNX)", "narration voice", 0.35, "all"),
            ("qwen3-vl 4B (Ollama)", "Art Director — lite", 3.3, "lite"),
            ("qwen3-vl 8B (Ollama)", "Art Director — judges every image/clip", 6.1, "standard, max"),
            ("FLUX.2 Klein 4B (GGUF Q4 + Qwen3-4B + VAE)", "AI images + image edits", 5.3, "all"),
            ("Z-Image Turbo (GGUF Q4 + Qwen3-4B + VAE)", "AI images (most photographic)", 6.7, "standard, max"),
            ("Depth Anything V2 small (ONNX)", "depth parallax camera moves", 0.1, "all (Windows/Linux)"),
            ("ACE-Step 1.5 turbo", "original background music", 7.5, "standard, max"),
            ("LTX-2.5 22B distilled (GGUF Q4 + Gemma-4 encoder + VAEs)", "AI video clips", 32.9, "max"),
            ("Real-ESRGAN + RIFE (ncnn-vulkan)", "sharpen + smooth AI clips", 0.1, "max")]
    for n, u, s, t in rows:
        print(f"  {n[:36]:36} {u[:40]:40} {s:5.1f} GB  {t}")
    print("\nTotal download per tier (Windows/Linux):  " + "   ".join(
        f"{k}: ~{size_gb(k, 'sdcpp')} GB" for k in E.TIERS))


def check(tier, engine):
    ok = True
    print(f"\nTier {tier} · engine {engine}")
    for feat, what, files in plan(tier, engine):
        have = all(E.local(f).exists() for _, f, _ in files)
        say(f"{what}", "✓" if have else "✗")
        ok &= have
    if engine == "sdcpp":
        say("stable-diffusion.cpp", "✓" if E.sd_cli().exists() else "✗")
        ok &= E.sd_cli().exists()
    t = E.TIERS[tier]
    if t["enhance"]:
        say("clip sharpener + smoother", "✓" if E.esrgan().exists() else "✗")
    if t["music"]:
        say("AI composer (ACE-Step)", "✓" if E.ace_python().exists() else "✗")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tier", choices=list(E.TIERS))
    ap.add_argument("--engine", choices=["mlx", "sdcpp"])
    ap.add_argument("--backend", choices=["auto", "cuda", "vulkan", "rocm", "cpu"], default="auto")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--recommend", action="store_true", help="print the recommended tier and exit")
    ap.add_argument("--skip-vlm", action="store_true")
    a = ap.parse_args()
    rt, re_, why = E.recommend()
    if a.recommend:
        print(json.dumps({"tier": rt, "engine": re_, "why": why, "ram_gb": round(plat.ram_gb(), 1),
                          "gpu": plat.gpu(), "sizes_gb": {k: size_gb(k, re_) for k in E.TIERS}}))
        return
    if a.list:
        list_models()
        return
    tier, engine = a.tier or E.profile()["tier"], a.engine or E.profile()["engine"]
    backend = auto_backend() if a.backend == "auto" else a.backend
    print(f"Computer: {why}.  Recommended tier: {rt}.  Installing tier: {tier} ({engine}"
          f"{'' if engine == 'mlx' else ', ' + backend}) ~{size_gb(tier, engine)} GB")
    if a.check:
        sys.exit(0 if check(tier, engine) else 1)
    free = shutil.disk_usage(ROOT).free / 1e9
    if free < size_gb(tier, engine) * 0.6:
        print(f"⚠️  only {free:.0f} GB free disk — the {tier} tier needs up to ~{size_gb(tier, engine)} GB")
    E.save_profile(tier=tier, engine=engine, backend=backend if engine == "sdcpp" else "metal")
    if engine == "sdcpp":
        install_sdcpp(backend)
        for feat, what, files in plan(tier, engine):
            print(f"\n{what}")
            for repo, path, _ in files:
                hf_file(repo, path)
    t = E.TIERS[tier]
    if not a.skip_vlm:
        install_vlm(t["vlm"])
    if t["enhance"]:
        install_enhancers()
    if t["music"]:
        install_ace()
    check(tier, engine)
    print("\nDone.")


if __name__ == "__main__":
    main()
