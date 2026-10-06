#!/usr/bin/env bash
# Content factory — one-command setup for a Mac with Apple Silicon.
#   ./setup.sh                   install for this Mac's recommended tier (safe to re-run; skips what is already there)
#   ./setup.sh --tier lite       8 GB Macs: 1 image model, small Art Director, no AI video / music   (~12 GB disk)
#   ./setup.sh --tier standard   12 GB+: both image models, AI music, no AI video clips             (~30 GB disk)
#   ./setup.sh --tier max        16 GB+: everything incl. AI video clips (needs a free HF token)    (~60 GB disk)
#   ./setup.sh --no-video-model  same as --tier standard (if the recommendation was max)
#   ./setup.sh --check           only report what is installed / missing
# Windows: double-click Install.bat instead (see README → Windows).
set -uo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"

ram_gb=$(( $(sysctl -n hw.memsize 2>/dev/null || echo 17179869184) / 1073741824 ))
if [ "$ram_gb" -ge 15 ]; then TIER=max; elif [ "$ram_gb" -ge 12 ]; then TIER=standard; else TIER=lite; fi
[ -f factory/state/profile.json ] && saved=$(sed -n 's/.*"tier": *"\([a-z]*\)".*/\1/p' factory/state/profile.json) && [ -n "$saved" ] && TIER=$saved
CHECK_ONLY=0; NEXT_TIER=0
for a in "$@"; do
  if [ "$NEXT_TIER" = 1 ]; then TIER="$a"; NEXT_TIER=0; continue; fi
  case "$a" in
    --tier) NEXT_TIER=1 ;;
    --tier=*) TIER="${a#--tier=}" ;;
    --no-video-model) [ "$TIER" = max ] && TIER=standard ;;
    --check) CHECK_ONLY=1 ;;
    -h|--help) sed -n 2,9p "$0"; exit 0 ;;
    *) echo "unknown option: $a"; exit 1 ;;
  esac
done
case "$TIER" in lite|standard|max) ;; *) echo "tier must be lite, standard or max"; exit 1 ;; esac
VIDEO_MODEL=$([ "$TIER" = max ] && echo 1 || echo 0)

LTX_REPO="https://github.com/dgrauet/ltx-2-mlx.git"
LTX_COMMIT="b2b813df18a58dcd11c7d38df399cb92cdc7f395"
VLM=$([ "$TIER" = lite ] && echo "qwen3-vl:4b-instruct" || echo "qwen3-vl:8b-instruct")
MFLUX_VENV="$HOME/.venvs/mflux"
AUDIO_VENV="$HOME/.venvs/mlx-audio"
ACE_REPO="https://github.com/ace-step/ACE-Step-1.5"; ACE_COMMIT="ca1e85fe9430179831e6bc6be790c332190a3866"
MFLUX_VER="0.21.0"
ESRGAN_ZIP="https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-macos.zip"
RIFE_ZIP="https://github.com/nihui/rife-ncnn-vulkan/releases/download/20221029/rife-ncnn-vulkan-20221029-macos.zip"

bold() { printf "\n\033[1m%s\033[0m\n" "$*"; }
ok()   { printf "  \033[32m✓\033[0m %s\n" "$*"; }
miss() { printf "  \033[33m•\033[0m %s\n" "$*"; }
die()  { printf "\n\033[31m✗ %s\033[0m\n" "$*"; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
hf()   { uvx --quiet --from "huggingface_hub[hf_xet]" hf "$@"; }
ollama_up() { curl -s --max-time 3 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; }
vlm_ok() { ollama list 2>/dev/null | grep -F "$VLM" >/dev/null; }

check() {
  bold "Status"
  local all=0
  [ "$(uname -s)/$(uname -m)" = "Darwin/arm64" ] && ok "macOS on Apple Silicon" || { miss "needs macOS on Apple Silicon (M1–M5)"; all=1; }
  for t in brew ffmpeg node uv ollama; do have "$t" && ok "$t" || { miss "$t missing"; all=1; }; done
  [ -x .venv/bin/python ] && .venv/bin/python -c "import kokoro_onnx, ddgs, PIL" 2>/dev/null && ok "python env (.venv)" || { miss "python env (.venv)"; all=1; }
  [ -d node_modules/hyperframes ] && ok "HyperFrames (node_modules)" || { miss "HyperFrames (npm install)"; all=1; }
  [ -f "$HOME/.agents/skills/faceless-explainer/SKILL.md" ] && ok "HyperFrames skills (~/.agents/skills)" || { miss "HyperFrames skills"; all=1; }
  [ -x "$MFLUX_VENV/bin/mflux-generate-z-image-turbo" ] && ok "AI image generator (mflux $MFLUX_VER)" || { miss "mflux $MFLUX_VER"; all=1; }
  bold "Tier: $TIER"
  if [ "$TIER" != lite ]; then
    ls .models/zimage-4bit/transformer/*.safetensors >/dev/null 2>&1 && ok "Z-Image Turbo model (.models/zimage-4bit)" || { miss "Z-Image Turbo model"; all=1; }
  fi
  ls .models/klein4b-q4/transformer/*.safetensors >/dev/null 2>&1 && ok "FLUX.2 Klein 4B model (.models/klein4b-q4)" || { miss "FLUX.2 Klein 4B model"; all=1; }
  ollama_up && vlm_ok && ok "Art Director model ($VLM)" || { miss "Art Director model ($VLM) or Ollama not running"; all=1; }
  if [ -x .tools/ltx-2-mlx/.venv/bin/ltx-2-mlx ] && [ -f .models/ltx-2.5-q4/transformer-distilled.safetensors ] && [ -f .models/ltx-2.5-q4/text_encoder.safetensors ]; then
    ok "AI video model (LTX-2.5)"
    [ -x .tools/realesrgan/realesrgan-ncnn-vulkan ] && [ -d .tools/rife/rife-v4.6 ] && ok "clip sharpener + smoother (Real-ESRGAN, RIFE)" \
      || miss "clip sharpener + smoother (optional — re-run ./setup.sh)"
  else
    miss "AI video model (optional — reels still work with stock footage + stills)"
  fi
  [ -x "$AUDIO_VENV/bin/python" ] && "$AUDIO_VENV/bin/python" -c "import mlx_audio" 2>/dev/null && ok "signature voice (Chatterbox Turbo)" \
    || miss "signature voice (optional — falls back to Kokoro; re-run ./setup.sh)"
  [ -x .tools/acestep/.venv/bin/python ] && [ -f .tools/acestep/checkpoints/acestep-v15-turbo/model.safetensors ] && ok "AI composer (ACE-Step 1.5)" \
    || miss "AI composer (optional — falls back to stock music; re-run ./setup.sh)"
  [ -s factory/state/pixabay.key ] && ok "Pixabay key (stock photos + footage)" || miss "Pixabay key (optional but strongly recommended — see README)"
  [ -f factory/state/instagram.json ] && ok "Instagram analytics connected" || miss "Instagram analytics (optional — see README)"
  return $all
}

if [ "$CHECK_ONLY" = 1 ]; then check; exit $?; fi

[ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ] || die "This factory needs a Mac with Apple Silicon (M1–M5)."
free_gb=$(df -g "$ROOT" | awk 'NR==2{print $4}')
need_gb=14; [ "$TIER" = standard ] && need_gb=32; [ "$TIER" = max ] && need_gb=62
bold "Content factory setup — tier: $TIER  (RAM ${ram_gb} GB · free disk ${free_gb} GB · needs ~${need_gb} GB)"
[ "$TIER" = max ] && [ "$ram_gb" -lt 16 ] && echo "  ⚠️  Less than 16 GB RAM: the max tier will be very slow; consider --tier standard."
[ "$free_gb" -lt "$need_gb" ] && die "Not enough free disk space (${free_gb} GB free, ~${need_gb} GB needed)."

# ── 1. system tools ──────────────────────────────────────────────────────────
bold "1/8  System tools (Homebrew: ffmpeg, node, uv, ollama)"
if ! have brew; then
  die 'Homebrew is missing. Install it first (paste this in Terminal, then re-run ./setup.sh):
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
fi
for t in ffmpeg node uv; do have "$t" && ok "$t" || { echo "  installing $t…"; brew install "$t" || die "brew install $t failed"; }; done
if ! have ollama; then echo "  installing ollama…"; brew install ollama || die "brew install ollama failed"; fi
if ! ollama_up; then
  brew services start ollama >/dev/null 2>&1 || (nohup ollama serve >/dev/null 2>&1 &)
  for _ in $(seq 1 20); do ollama_up && break; sleep 1; done
fi
ollama_up && ok "ollama running" || die "Ollama is installed but not running — open the Ollama app (or run: ollama serve) and re-run."

# ── 2. python env ────────────────────────────────────────────────────────────
bold "2/8  Python environment (.venv: voice, web search, images)"
[ -x .venv/bin/python ] || uv venv --quiet --python 3.13 .venv || die "could not create .venv"
uv pip install --quiet --python .venv/bin/python -r requirements.txt || die "pip install failed"
ok ".venv ready"
.venv/bin/python -c "import sys; sys.path.insert(0, 'scripts'); import engines; engines.save_profile(tier='$TIER', engine='mlx')" \
  && ok "hardware tier saved: $TIER (change later: factory.py profile lite|standard|max)"

# ── 3. HyperFrames (renderer) + skills ───────────────────────────────────────
bold "3/8  HyperFrames renderer + skills"
npm install --silent --no-fund --no-audit || die "npm install failed"
mkdir -p "$HOME/.agents/skills"
rsync -a --exclude LICENSE --exclude NOTICE.md --exclude .skill-lock.json vendor/agents-skills/ "$HOME/.agents/skills/"
[ -f "$HOME/.agents/.skill-lock.json" ] || cp vendor/agents-skills/.skill-lock.json "$HOME/.agents/.skill-lock.json"
npx --yes hyperframes browser ensure >/dev/null 2>&1 && ok "render browser ready" || miss "render browser will download on the first render"
ok "skills installed to ~/.agents/skills"

# ── 4. image generator ───────────────────────────────────────────────────────
bold "4/8  AI image generators ($([ "$TIER" = lite ] && echo "FLUX.2 Klein 4B q4 ~5 GB" || echo "Z-Image Turbo 4-bit ~6 GB + FLUX.2 Klein 4B q4 ~5 GB"))"
"$MFLUX_VENV/bin/python" -c "import importlib.metadata as m, sys; sys.exit(m.version('mflux') != '$MFLUX_VER')" 2>/dev/null || {
  { [ -x "$MFLUX_VENV/bin/python" ] || uv venv --quiet --python 3.12 "$MFLUX_VENV"; } \
    && uv pip install --quiet --python "$MFLUX_VENV/bin/python" "mflux==$MFLUX_VER"
} || die "mflux install failed"
if [ "$TIER" = lite ]; then ok "Z-Image Turbo skipped (lite tier)"
elif ls .models/zimage-4bit/transformer/*.safetensors >/dev/null 2>&1; then ok "Z-Image Turbo present"
else hf download filipstrand/Z-Image-Turbo-mflux-4bit --local-dir .models/zimage-4bit || die "Z-Image download failed (re-run to resume)"; fi
if ls .models/klein4b-q4/transformer/*.safetensors >/dev/null 2>&1; then ok "FLUX.2 Klein 4B present"
else hf download mflux-community/flux2-klein-4b-mflux-q4 --local-dir .models/klein4b-q4 || die "Klein download failed (re-run to resume)"; fi
ok "image generators ready"

# ── 5. Art Director (vision model) ───────────────────────────────────────────
bold "5/8  Art Director vision model ($VLM, $([ "$TIER" = lite ] && echo "~3 GB" || echo "~6 GB"))"
vlm_ok || ollama pull "$VLM" || die "ollama pull failed (re-run to resume)"
ok "Art Director ready"

# ── 6. video model (optional) ────────────────────────────────────────────────
bold "6/8  AI video model (LTX-2.5 q4 incl. its text encoder, ~28 GB — needs a Hugging Face token, see README)"
if [ "$VIDEO_MODEL" = 1 ]; then
  if [ ! -d .tools/ltx-2-mlx/.git ]; then
    mkdir -p .tools && git clone --quiet "$LTX_REPO" .tools/ltx-2-mlx || die "git clone ltx-2-mlx failed"
  fi
  (cd .tools/ltx-2-mlx && git fetch --quiet origin && git checkout --quiet "$LTX_COMMIT" && uv sync --quiet --python 3.11 --all-packages) \
    || die "ltx-2-mlx install failed"
  [ -s factory/state/hf.token ] && export HF_TOKEN="$(cat factory/state/hf.token)"
  [ -n "${HF_TOKEN:-}" ] || die "LTX-2.5 is gated: save your Hugging Face token in factory/state/hf.token (see README), or re-run with --no-video-model"
  [ -f .models/ltx-2.5-q4/transformer-distilled.safetensors ] && [ -f .models/ltx-2.5-q4/text_encoder.safetensors ] || \
    HF_HUB_DISABLE_XET=1 hf download dgrauet/ltx-2.5-mlx-q4 --local-dir .models/ltx-2.5-q4 \
      --exclude "transformer-dev.safetensors" "*lora*" || die "LTX-2.5 download failed (accepted the model terms on huggingface.co? re-run to resume)"
  ok "video model ready"
  if [ -x .tools/realesrgan/realesrgan-ncnn-vulkan ] && [ -d .tools/rife/rife-v4.6 ]; then ok "clip sharpener + smoother present"
  else
    tmp="$(mktemp -d)"
    curl -fsSL -o "$tmp/esr.zip" "$ESRGAN_ZIP" && curl -fsSL -o "$tmp/rife.zip" "$RIFE_ZIP" || die "Real-ESRGAN / RIFE download failed (re-run)"
    rm -rf .tools/realesrgan .tools/rife && mkdir -p .tools/realesrgan .tools/rife
    unzip -q "$tmp/esr.zip" -d .tools/realesrgan && rm -rf .tools/realesrgan/*.jpg .tools/realesrgan/*.png .tools/realesrgan/*.mp4
    unzip -q "$tmp/rife.zip" -d "$tmp/r" && cp -R "$tmp"/r/*/rife-ncnn-vulkan "$tmp"/r/*/rife-v4.6 .tools/rife/
    chmod +x .tools/realesrgan/realesrgan-ncnn-vulkan .tools/rife/rife-ncnn-vulkan
    xattr -dr com.apple.quarantine .tools/realesrgan .tools/rife 2>/dev/null || true
    rm -rf "$tmp"
    ok "clip sharpener (Real-ESRGAN) + smoother (RIFE) installed"
  fi
else
  miss "skipped ($TIER tier — reels use stock footage + moving stills)"
fi

# ── 7. signature voice + AI composer (optional, both fall back) ──────────────
bold "7/8  Signature voice (Chatterbox Turbo ~1 GB) + AI composer (ACE-Step 1.5 ~6 GB)"
if [ "$TIER" = lite ]; then miss "skipped (lite tier — Kokoro voice + stock music)"; else
{ [ -x "$AUDIO_VENV/bin/python" ] || uv venv --quiet --python 3.12 "$AUDIO_VENV"; } \
  && uv pip install --quiet --python "$AUDIO_VENV/bin/python" "mlx-audio==0.5.7" \
  && hf download mlx-community/chatterbox-turbo-8bit >/dev/null \
  && ok "signature voice ready" || miss "signature voice install failed (reels fall back to Kokoro; re-run to retry)"
if [ ! -d .tools/acestep/.git ]; then mkdir -p .tools && git clone --quiet "$ACE_REPO" .tools/acestep; fi
if (cd .tools/acestep && git fetch --quiet origin && git checkout --quiet "$ACE_COMMIT" && uv sync --quiet --python 3.12) \
   && { [ -f .tools/acestep/checkpoints/acestep-v15-turbo/model.safetensors ] || \
        HF_HUB_DISABLE_XET=1 hf download ACE-Step/Ace-Step1.5 --local-dir .tools/acestep/checkpoints --exclude "acestep-5Hz-lm-*/*"; }; then
  ok "AI composer ready"
else miss "AI composer install failed (reels fall back to stock music; re-run to retry)"; fi
fi

# ── 8. warm-up + keys ────────────────────────────────────────────────────────
bold "8/8  Voice warm-up + keys"
mkdir -p factory/state
HYPERFRAMES_PYTHON="$ROOT/.venv/bin/python" npx hyperframes tts "Setup check." --voice af_heart --output "$ROOT/factory/state/setup-check.wav" >/dev/null 2>&1 \
  && ok "voice (Kokoro) works" || miss "voice model will download on the first video"
rm -f factory/state/setup-check.wav
if [ ! -s factory/state/pixabay.key ] && [ -t 0 ]; then
  echo "  Paste your free Pixabay API key (pixabay.com/api/docs — gives real photos + stock footage), or press Enter to skip:"
  read -r key || true
  [ -n "${key:-}" ] && { printf "%s" "$key" > factory/state/pixabay.key; chmod 600 factory/state/pixabay.key; ok "Pixabay key saved"; }
fi
if [ ! -s factory/brain/brand.json ] && [ -t 0 ]; then
  echo "  Your page's name (e.g. Space Facts Daily) — press Enter to set it later:"
  read -r bname || true
  if [ -n "${bname:-}" ]; then
    echo "  Your Instagram @handle (e.g. @space.facts.daily):"
    read -r bhandle || true
    .venv/bin/python scripts/factory.py brand "$bname" "${bhandle:-@your.handle}" | sed 's/^/  /'
  fi
fi
.venv/bin/python -c "import sys; sys.path.insert(0, 'scripts'); import brandkit; brandkit.ensure()" 2>/dev/null || true
grep -q '"@your.handle"' factory/brain/brand.json 2>/dev/null \
  && miss "brand not set yet — run: .venv/bin/python scripts/factory.py brand \"My Page\" \"@my.handle\""

check
bold "Done. Start the factory with:   .venv/bin/python scripts/factory.py resume"
echo "Then open the dashboard: http://127.0.0.1:8765"
