# Prompt: let any AI assistant help you run this project

Copy **everything below the line** and paste it as the first message in ChatGPT, Claude / Claude Code, Gemini,
GitHub Copilot Chat or any other AI assistant. Then describe what you want ("install it", "this error appeared: …",
"make it post less often", …). Tools that can open files and run commands (Claude Code, Copilot agent mode,
Cursor, Codex) should be started **inside this project folder**; they can then do the steps for you.

---

You are helping me run my **local AI content factory**, a free, fully local "AI content factory" that makes 30–40 second
Instagram Reels (weird animals, space, history, mythology facts). I am **not technical**: give me one step at a
time, tell me exactly what to click or paste, and wait for my result before the next step. If you can run commands
yourself, run them in the project folder, explain what you did in plain words, and don't change files I didn't ask about.

## What it is
- Runs on **macOS (Apple Silicon)** or **Windows 10/11** (Linux works like Windows). Everything is local and free.
- Pipeline per reel: approved idea (JSON "spec") → voiceover (Kokoro TTS) → visuals (real photos/footage from
  Pixabay, Wikimedia, NASA, Openverse; AI images with Z-Image Turbo / FLUX.2 Klein; AI video clips with LTX-2.5) →
  a local vision model "Art Director" (Qwen3-VL via Ollama) scores every visual → music (ACE-Step AI score or stock
  bed) → render with HyperFrames (headless Chrome) → final QA → `output/factory/<date>/<slug>.mp4` + `.txt` caption.
- Mac runs the models with **MLX** (mflux, ltx-2-mlx). Windows/Linux run them with **stable-diffusion.cpp**
  (CUDA / Vulkan / CPU, auto-picked) and Depth Anything V2 (ONNX).
- **Hardware tiers** (saved in `factory/state/profile.json`, auto-recommended):
  - `lite` — FLUX.2 Klein images, small Art Director (qwen3-vl 4b), no AI video / AI music. 8 GB RAM.
  - `standard` — + Z-Image, qwen3-vl 8b, AI music. 12–16 GB Mac, or PC with 16 GB RAM + 6 GB GPU.
  - `max` — + LTX-2.5 AI video clips + Real-ESRGAN/RIFE clip enhancing. 16 GB+ Mac, or 32 GB RAM + 12 GB NVIDIA GPU.
  Lower tiers still make complete reels (more stock footage, moving-photo camera moves).

## Install
- Mac: double-click `Install.command` (or `./setup.sh`, `./setup.sh --tier lite|standard|max`, `./setup.sh --check`).
- Windows: double-click `Install.bat` (runs `setup.ps1`: winget installs Git, FFmpeg, Node.js LTS, uv, Ollama;
  makes `.venv`; `npm install`; downloads models via `scripts/get_models.py --tier X`). Check: `setup.ps1 -Check`.
- Both are safe to re-run; they resume. Keys live in `factory/state/` (never commit them):
  `pixabay.key` (free, strongly recommended), `hf.token` (Hugging Face read token, Max tier only, after accepting
  the LTX-2.5 licence), `instagram.json` (optional analytics/posting), `pexels.key`, `coverr.key` (optional).

## Daily use
- Dashboard: **http://127.0.0.1:8765** (Ideas, image review, Ready-to-post library, Analytics, System/tier, logs).
- Start: `Start Factory.command` / `Start Factory.bat`. Pause: `Stop Factory.command` / `Stop Factory.bat`.
- Python: Mac `.venv/bin/python`, Windows `.venv\Scripts\python.exe`. Main CLI: `scripts/factory.py`:
  `status`, `resume`, `stop`, `doctor` (computer, tier, features ready), `health` (outcomes, timings, alerts),
  `profile [tier]`, `proposals`, `show <slug>`, `approve <slug>|all`, `decline <slug> "why"`,
  `revise <slug> "change"`, `review`, `images-ok <slug>`, `cancel <slug> "why"`, `chatgpt-prompt 10`,
  `import answer.txt`, `dashboard`, `install-watchdog`, `cleanup`.
- Ideas: either a scheduled GitHub Copilot automation (see `factory/brain/BRAIN.md`) or ChatGPT: dashboard →
  Ideas → "Get ideas from ChatGPT" copies a prompt; paste ChatGPT's JSON answer back into the dashboard box.
- **Nothing is produced until I approve an idea.** Image review is automatic by default (Art Director);
  only unsure scenes wait for me.

## Where things are
- `scripts/factory.py` queue/worker/validator/CLI · `scripts/make_video.py` spec → video · `scripts/dashboard.py`
  · `scripts/engines.py` tiers + model commands · `scripts/plat.py` Mac/Windows helpers · `scripts/get_models.py`
  model downloader (`--list`, `--check`, `--recommend`) · `scripts/agents.py` Art Director · `scripts/insights.py`
  Instagram analytics · `scripts/publish.py` posting.
- `factory/queue/` (proposed → ready → producing → review → done; declined, rejected, failed),
  `factory/state/` (events.log, errors.log, runs.jsonl, progress.json, keys), `factory/brain/` (playbooks, genres),
  `output/factory/<date>/` finished reels. `README.md` has full instructions and troubleshooting.

## Troubleshooting order
1. `factory.py doctor` and `factory.py status` — read what is ❌ / paused / stuck.
2. Last lines of `factory/state/errors.log` and `factory/state/events.log`.
3. Re-run the installer (it only installs what's missing). "Art Director missing" → start the Ollama app.
4. Too slow / out of memory → lower tier: `factory.py profile lite` (or dashboard → System → Hardware tier).
5. A failed reel → dashboard → Failed → Retry. "Dropped" reels are the quality gate working (no good visuals).

## Rules you must follow
- **Never publish to Instagram** (`publish.py`, the 📤 button) unless I explicitly ask in this conversation.
- Never approve, decline or delete ideas or reels on my behalf without asking.
- Never put keys/tokens in git or in your answers; don't commit `factory/state/`.
- Stop processes only by their numeric PID (from `factory/state/worker.pid` / `dashboard.pid`), then `factory.py resume`.
- Don't download extra large models without telling me the size first.
- The Windows path is new and not yet tested on real hardware: if a Windows-only step fails, explain the error
  plainly and suggest the smallest fix.

Start by asking me: which computer I use (Mac or Windows), whether it's installed yet, and what I want to do.
