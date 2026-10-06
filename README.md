# Local AI content factory 🤖🎬

A free, fully local machine that **researches, writes, illustrates, voices and renders Instagram Reels** for
**your own** fact page — weird animals, space and history facts, 30–40 seconds each.

> **Your brand, not ours.** This project was built for the Instagram page @what.the.f.ai. That name, handle, logo and
> robot mascot artwork are **not** part of this repo and are not licensed for reuse — see
> [Your brand](#-your-brand-name-handle-logo). The installer asks for **your** page name and @handle.

- **You only do 3 things:** approve ideas, (optionally) glance at images, post the finished reels.
- **Costs nothing.** Everything runs on your own computer (**Mac or Windows**). Ideas come from a scheduled GitHub
  Copilot agent **or** from ChatGPT (free account works) — see [Ideas from ChatGPT](#-ideas-from-chatgpt-no-copilot-needed).
- **Brain:** an AI researches topics on the web and writes fact-checked scripts (you approve every idea).
- **Factory:** your computer finds real photos + stock footage, makes AI images/clips when needed, judges every
  visual with a local vision AI, records the voiceover and renders a branded 1080×1920 reel.
- **Stuck?** Paste [AI_ASSISTANT_PROMPT.md](AI_ASSISTANT_PROMPT.md) into ChatGPT, Claude (Claude Code), Gemini or
  Copilot — it explains this whole project to the AI so it can help you step by step.

---

## ✅ What you need

| | Mac | Windows |
|---|---|---|
| Computer | Apple Silicon (M1–M5) | Windows 10/11, 64-bit |
| Memory | 8 GB works (Lite) · **16 GB recommended** | 8 GB works (Lite) · 16 GB + 6 GB GPU (Standard) · 32 GB + 12 GB NVIDIA GPU (Max) |
| Disk free | 15 GB (Lite) · 35 GB (Standard) · 65 GB (Max) | 15 GB (Lite) · 35 GB (Standard) · 70 GB (Max) |
| Free keys | Pixabay API key (2 min, strongly recommended) · Hugging Face token (Max only) · Instagram token (optional, analytics) | same |
| Time | ~10 min of clicks + 30–120 min of downloads (runs by itself) | same |

Intel Macs are not supported (the AI models need Apple Silicon). Linux works like Windows (`get_models.py`), without an installer.

### 🎚 Pick a tier — the installer recommends one for your computer

| Tier | Good for | What you get | Download |
|---|---|---|---|
| **Lite** | 8 GB laptops, no graphics card | AI pictures (FLUX.2 Klein), real photos + stock footage, moving-photo camera moves, voice, stock music, small Art Director | ~11 GB |
| **Standard** | 12–16 GB Mac · PC with 16 GB RAM + 6 GB GPU | + the most photographic AI pictures (Z-Image), original AI music, full-size Art Director | ~27–30 GB |
| **Max** | 16 GB+ Mac · PC with 32 GB RAM + 12 GB NVIDIA GPU | + moving AI video clips (LTX-2.5) with 48 fps smoothing + sharpening | ~55–60 GB |

All tiers make complete reels — lower tiers just lean more on real stock footage. Change it any time:
dashboard → **System** → *Hardware tier*, or `factory.py profile standard` then re-run the installer to download
what's missing. `factory.py doctor` shows your computer, your tier and which features are ready.

### 📦 Models that get downloaded

| Model | Used for | Size | Tier | Minimum |
|---|---|---|---|---|
| Kokoro 82M (ONNX) | narration voice | 0.3 GB | all | any CPU |
| FLUX.2 Klein 4B (4-bit) | AI pictures + picture edits (before/after, robot) | ~5 GB | all | 8 GB RAM; GPU optional (slow on CPU) |
| Qwen3-VL 4B (Ollama) | Art Director (judges every image/clip) | 3.3 GB | lite | 8 GB RAM |
| Qwen3-VL 8B (Ollama) | Art Director, sharper judgement | 6.1 GB | standard, max | 12 GB RAM |
| Z-Image Turbo (4-bit) | most photographic AI pictures | ~6–7 GB | standard, max | 12 GB RAM / 6 GB VRAM |
| ACE-Step 1.5 turbo | original background music | ~7 GB | standard, max | 12 GB RAM / 6 GB VRAM |
| LTX-2.5 22B distilled (4-bit) | AI video clips | 28 GB (Mac) · 33 GB (Win) | max | 16 GB Apple Silicon · 12 GB NVIDIA VRAM + 32 GB RAM |
| Real-ESRGAN + RIFE | sharpen + smooth AI clips | 0.1 GB | max | any GPU (Vulkan) |
| Depth Pro (Mac) / Depth Anything V2 (Win) | 3D camera moves on photos | bundled / 0.1 GB | all | any |
| Chatterbox Turbo (Mac only, optional) | cloned "signature" voice | 1 GB | standard, max | Apple Silicon |

On Mac the models run with Apple's MLX; on Windows/Linux with [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp)
(NVIDIA CUDA, AMD/Intel Vulkan, or CPU — picked automatically). Full list on your machine: `get_models.py --list`.

> ⚠️ **Windows honesty note:** the Windows installer and engines are new and have **not yet been tested on a real
> Windows PC**. Everything is designed to fall back gracefully (stock footage, stock music), and the AI video
> clips through stable-diffusion.cpp are the least proven part. If something breaks, paste the red error plus
> [AI_ASSISTANT_PROMPT.md](AI_ASSISTANT_PROMPT.md) into an AI chat.

---

## 🍎 Install on Mac — no Terminal skills needed

1. On GitHub (logged in — the repo is private) open this repo → green **Code** button → **Download ZIP**. Double-click the ZIP in *Downloads* to
   unpack it, and move the folder somewhere permanent (e.g. your *Documents* folder).
2. Open the folder and **double-click `Install.command`**.
   - If macOS says it *"cannot be opened because it is from an unidentified developer"*: **right-click** it →
     **Open** → **Open**. (Only needed once per file.)
   - A black Terminal window opens and guides you: it shows the **recommended tier** for your Mac (type 1, 2 or 3
     — or just press Enter), may ask for your **Mac password** (typing shows nothing — that's normal), a
     **Hugging Face token** (Max only; press Enter to install Standard instead) and a **Pixabay key** (press
     Enter to skip; see [Free keys](#-free-keys)). Then it downloads everything by itself — 30–90 minutes.
   - If it stops with a red error line, fix that one thing and double-click `Install.command` again; it carries
     on where it stopped.
3. When it says **✓ Installed and running**, the dashboard opens in your browser: **http://127.0.0.1:8765**
   (bookmark it).
4. Get your first ideas: Dashboard → **💡 Ideas** → **🤖 Get ideas from ChatGPT** (steps below).

Afterwards: **`Start Factory.command`** starts it again (e.g. after a restart) and opens the dashboard,
**`Stop Factory.command`** pauses it. Everything else happens in the dashboard.

---

## 🪟 Install on Windows — no command-line skills needed

1. On GitHub (logged in) open this repo → green **Code** button → **Download ZIP**. In *Downloads*, right-click
   the ZIP → **Extract All…** → choose a short path such as `C:\content-factory` (avoid OneDrive-synced folders —
   the models are big).
2. Open the folder and **double-click `Install.bat`**.
   - If Windows shows *"Windows protected your PC"*: click **More info** → **Run anyway**.
   - A blue/black window opens. It installs Git, FFmpeg, Node.js, uv and Ollama with **winget** (click **Yes**
     if Windows asks for permission), then shows your PC's **recommended tier** — type 1, 2 or 3 or press Enter.
   - **Max** asks for a free **Hugging Face token** (see [Free keys](#-free-keys)); press Enter to install
     Standard instead. It also asks for an optional **Pixabay key**.
   - Downloads take 30–120 minutes. If it stops with a red error, run `Install.bat` again — it resumes.
   - "winget is missing"? Install **App Installer** from the Microsoft Store, then try again.
3. When it says **Done!**, the dashboard opens in your browser: **http://127.0.0.1:8765** (bookmark it).
4. Power settings: **Settings → System → Power** → *When plugged in, put my device to sleep after* → **Never**
   (the factory works overnight).
5. Get your first ideas: Dashboard → **💡 Ideas** → **🤖 Get ideas from ChatGPT**.

Afterwards: **`Start Factory.bat`** starts it again and opens the dashboard, **`Stop Factory.bat`** pauses it.
A Windows scheduled task ("WhatTheFAI Factory Watchdog") restarts it automatically after a reboot or crash.
Check the install any time: `powershell -ExecutionPolicy Bypass -File setup.ps1 -Check`.
On Windows, commands in this README that start with `.venv/bin/python` become `.venv\Scripts\python.exe`.

---

## 🤖 Ideas from ChatGPT (no Copilot needed)

The factory only makes videos from ideas you approved. ChatGPT can write those ideas for you:

1. Dashboard → **💡 Ideas** → open **🤖 Get ideas from ChatGPT** → choose how many (5 / 10 / 15) →
   **📋 Copy prompt for ChatGPT**. The prompt is long on purpose: it contains every rule the factory checks,
   the genres it needs most right now, the music it has, a real example, and every topic already made (so
   nothing repeats). It's rebuilt fresh each time you click.
2. Open **https://chatgpt.com**, start a **new chat**, turn on **Search** (🌐) — or pick a thinking/reasoning
   model — so it checks facts and finds real source links. Paste (⌘V) and send.
3. Wait until it finishes (a few minutes), then click ChatGPT's **copy button** under its answer.
4. Back in the dashboard, paste the whole answer into the big box → **➕ Add these ideas**.
5. Every idea is checked automatically. Good ones appear under **Ideas awaiting approval** — approve, change or
   decline them as usual. If some were rejected, the panel shows why and a **📋 Copy the fix-up message**
   button: paste that into the **same** ChatGPT chat, then paste its new answer into the box again.

Tips: you don't need to understand the answer — it's JSON (computer text) on purpose. If ChatGPT stops halfway,
type `continue` and paste both parts together. Other chatbots (Claude, Gemini) work the same way.
Terminal alternative: `.venv/bin/python scripts/factory.py chatgpt-prompt 10` prints the prompt (also saved in
`factory/state/chatgpt-prompt.txt`); save the answer to a file and run `.venv/bin/python scripts/factory.py import answer.txt`.

### What works with / without a Copilot subscription

| Part | Without Copilot | With Copilot |
|---|---|---|
| Making reels (images, footage, voice, music, render, quality checks) | ✅ | ✅ |
| Dashboard, approvals, image review, 📤 Post to Instagram, analytics | ✅ | ✅ |
| New ideas | ✅ via ChatGPT (above) | ✅ automatic, hourly (Brain automation) |
| "✏️ Change" on an idea | ✅ the next ChatGPT prompt includes your change requests — paste its answer back | ✅ automatic |
| Daily strategy from analytics (Strategist), chat commands like "status" | — | ✅ |

---

## 🚀 Install on Mac with Terminal (copy–paste, one step at a time)

Prefer the [double-click install](#-install-on-mac--no-terminal-skills-needed) above. This is the same thing by hand.
Open the **Terminal** app and paste each block.

**1. Install Homebrew** (skip if `brew --version` already works):
```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```
When it finishes, run the 2 lines it prints under **"Next steps"** (they add `brew` to your PATH).

**2. Download this project** (the repo is private, so log in to GitHub once):
```bash
brew install gh
gh auth login            # choose: GitHub.com → HTTPS → Login with a web browser
gh repo clone amitabhbansal/what.the.f.ai ~/content-factory
cd ~/content-factory
```

**3. Give it your Hugging Face token** (the AI video model, LTX-2.5, is free but gated) — see
[Hugging Face](#hugging-face-ai-video-model--3-minutes). Skip if you'll use `--no-video-model`.

**4. Install everything** (tools, AI models, voice, renderer — safe to re-run if your Wi-Fi drops):
```bash
./setup.sh
```
- It picks the tier for your Mac automatically (choose one with `./setup.sh --tier lite|standard|max`).
- Takes 30–90 minutes, mostly downloading AI models (~12–55 GB by tier). You can leave it running.
- At the end it asks for your **page name + @handle** ([Your brand](#-your-brand-name-handle-logo)) and your **Pixabay key** — see [Free keys](#-free-keys) (or press Enter and add it later).
- Short on disk or RAM? Use `./setup.sh --tier standard` (no AI video clips) or `--tier lite`.
- Check what's installed any time: `./setup.sh --check`

**5. Start the factory:**
```bash
.venv/bin/python scripts/factory.py resume
```
Open the dashboard: **http://127.0.0.1:8765**

**6. Turn on the brain** (the agents that write ideas) — **no Copilot?** use
[Ideas from ChatGPT](#-ideas-from-chatgpt-no-copilot-needed) instead and skip this step.
Open the `~/content-factory` folder in **VS Code**, open **Copilot Chat** and type:
> set up the automations

Copilot creates two scheduled automations: **Content Factory Brain** (hourly, proposes new ideas) and
**Content Factory Strategist** (daily 08:30, studies your Instagram analytics and steers topics).

🎉 Done. New ideas appear on the dashboard within the hour.

---

## 🔑 Free keys

### Pixabay (real photos + stock footage) — 2 minutes
1. Create a free account at **https://pixabay.com** → open **https://pixabay.com/api/docs/**.
2. Your key is shown in green under **"Parameters → key"**. Copy it.
3. Paste it when `./setup.sh` asks, or save it yourself:
   ```bash
   printf '%s' 'YOUR_KEY' > factory/state/pixabay.key
   ```

### Hugging Face (AI video model, Max tier only) — 3 minutes
1. Create a free account at **https://huggingface.co** and open **https://huggingface.co/dgrauet/ltx-2.5-mlx-q4**
   (Mac) or **https://huggingface.co/Lightricks/LTX-2.5** (Windows) → click **Agree and access repository**
   (accepts the LTX-2.5 licence; approval is instant).
2. **https://huggingface.co/settings/tokens** → **Create new token** → type **Read** → **Create** → copy it (`hf_…`).
3. The installers ask for it and save it. By hand (it stays on your computer, never in git) — on Windows just put the
   token in a text file `factory\state\hf.token`:
   ```bash
   printf '%s' 'hf_YOUR_TOKEN' > factory/state/hf.token && chmod 600 factory/state/hf.token
   ```

### Coverr (more real stock footage, optional) — 2 minutes
1. Sign up free at **https://coverr.co/developers** → **Get API Key** (instant, 50 searches/hour).
2. Save it:
   ```bash
   printf '%s' 'YOUR_KEY' > factory/state/coverr.key
   ```
   Without it the factory simply skips Coverr. Coverr's AI-generated clips are filtered out.

### Instagram analytics (optional, read-only) — 10 minutes
Lets the Strategist learn from real watch-time. The account must be a **Creator/Business** account.
1. **developers.facebook.com** → log in → **My Apps → Create app** → use case **"Manage messaging & content on
   Instagram"** → create.
2. In the app: **Use cases → Customize → API setup with Instagram login → 2. Generate access tokens →
   Add account** → log in as your Instagram account → **Generate token** → tick *I understand* → **Copy**
   (starts with `IGAA…`).
   - If it says you're not a tester: **App roles → Roles → Add people → Instagram Tester**, then accept on
     instagram.com → Settings → Apps and websites → Tester invites.
3. Connect it:
   ```bash
   .venv/bin/python scripts/insights.py setup 'IGAA…your token…'
   ```
   The token renews itself. Revoke any time in Instagram → Settings → Apps and websites.

---

## 📅 Daily use

| You want to… | Do this |
|---|---|
| See what's happening | Dashboard **http://127.0.0.1:8765** → *Overview* (live progress of the reel being made) |
| Approve new ideas | Dashboard → *Ideas* → ✅ Approve / ✏️ Change / 🚫 Decline |
| Get new ideas without Copilot | Dashboard → *Ideas* → **🤖 Get ideas from ChatGPT** ([how](#-ideas-from-chatgpt-no-copilot-needed)) |
| Check images (only when asked) | Dashboard → *Review* — pick another image, regenerate, or approve |
| Post a reel | Dashboard → *Library* → **Copy caption** → upload the `.mp4` + `.cover.jpg` from `output/factory/<date>/` to Instagram, paste the caption, then **Copy pinned** and pin it as the first comment |
| Post a reel to Instagram | Ready to post → **📤 Post to Instagram** (confirm) → posts with caption, hashtags, cover and the pinned-comment text as first comment in ~1 min; the card then links to the post. Pin the comment and add the AI label in the app. Hidden for reels already on Instagram |
| Make / post a carousel | Ready to post → **🎠 Make carousel** (best for ⭐ top performers) → download slides + **Copy carousel caption**, or ask Copilot "post the carousel for <reel>" (it publishes via the API after a dry run) |
| Choose topics | 🎯 **Genres** — see reels made + analytics per genre, switch genres ON/OFF, approve new genre ideas |
| Is anything broken? | Dashboard → *Health* (alerts, timings, sources, errors) or `.venv/bin/python scripts/factory.py health` |
| Pause / resume everything | Double-click **Stop Factory.command** / **Start Factory.command**, the Pause button on the dashboard, or type **stop** / **resume** in Copilot Chat |
| Status in chat | Type **status** in Copilot Chat |
| Delete a reel | 🗑 in the Library (or delete the `.mp4`) — its working files are cleaned up automatically |

**Posting tips:** 1 reel a day, same time (6–9 pm local works well). Always paste the caption **exactly** — its
first line is how analytics match Instagram posts to reels.

---

## 🧠 How it works

```
Copilot Brain (hourly)  ──►  ideas  ──►  YOU approve  ──►  queue
                                                            │
             ┌──────────── your Mac (all local, free) ──────┘
             ▼
  Animated explainers (only when footage can't show the payoff): Z-Image draws a world + props in a rotating look
  (flat, clay, storybook, retro, comic), a robot mascot narrates (60 fps)
  Scout: real photos + stock footage (Pixabay, Coverr, Wikimedia, NASA, Openverse, web)  ← runs in parallel
  Art Director (local vision AI): scores every photo / clip / AI image 0–10, retries weak scenes
  AI images (Z-Image Turbo + FLUX.2 Klein, one take each): only when no real photo fits
  Motion: ~half the scenes move — stock footage first, then LTX AI clips (smoothed with RIFE + sharpened with Real-ESRGAN)
  Visual power-ups: transformation shots (FLUX.2 edit → LTX two-anchor time-lapse), maps / charts / true-scale
  comparisons (D3 + HyperFrames), robot cameos inside real photos, depth-parallax camera moves on every other still
  Quality gate: if visuals stay weak after every fallback, the reel is DROPPED (the Brain learns why)
  One narrator (Kokoro am_michael) · original AI score (ACE-Step, stock fallback)
  captions · brand · sound design · Instagram-ready render + clean cover + carousel twin
             ▼
  output/factory/<date>/<reel>.mp4 + .cover.jpg + .txt (caption, share line, hashtags, pinned comment, sources)
                         + <reel>.carousel/ (1080×1350 slides) + .carousel.txt
             ▼
Copilot Strategist (daily) reads Instagram analytics → steers the next ideas
```

### Folder map
| Path | What |
|---|---|
| `scripts/factory.py` | the factory: queue, validator, worker, agents pipeline, CLI |
| `scripts/make_video.py`, `layout_cinema.py` | spec → rendered reel (layout, captions, sound, cover) |
| `scripts/anim_assets.py`, `anim_templates.py`, `layout_anim.py`, `mascot.py` | animated explainers: draw world + props → scene templates → camera/props/fx → robot mascot |
| `scripts/transform.py`, `parallax.py`, `infographic.py` | visual power-ups: before→after time-lapse shots + robot cameos, 2.5D depth camera moves, map / chart / scale clips |
| `scripts/agents.py` | Art Director / Fixer / motion-prompt agents (local Ollama vision model) |
| `scripts/stock.py` | free photo + footage search |
| `scripts/dashboard.py` | the dashboard |
| `scripts/trends.py` | trend radar: fresh discoveries from 13 science/history feeds for the Brain (press-release media allowed, credited) |
| `scripts/insights.py` | Instagram analytics (posts matched to videos by cover frame, tagged live/animated) |
| `scripts/carousel.py` | turns a finished reel into an Instagram carousel |
| `factory/state/runs.jsonl`, `errors.log`, `events.log` | monitoring: one report per reel, full tracebacks, event log (not in git) |
| `factory/brain/` | the agents' playbooks, strategy, brand, genres, automation definitions |
| `assets/` | brand logo, music beds, sound effects (all free-licensed, see SOURCES.md files) |
| `vendor/agents-skills/` | pinned HyperFrames skills (Apache-2.0) installed by setup.sh |
| `output/`, `projects/`, `specs/`, `assets/gen/`, `factory/queue/`, `factory/state/` | generated — not in git |

### Useful commands
```bash
.venv/bin/python scripts/factory.py status        # what's going on
.venv/bin/python scripts/factory.py stop          # pause (current step resumes later)
.venv/bin/python scripts/factory.py resume        # start worker + dashboard
.venv/bin/python scripts/factory.py install-watchdog  # auto-restart worker/dashboard/Ollama after crash or reboot
.venv/bin/python scripts/factory.py dashboard     # (re)start only the dashboard
.venv/bin/python scripts/factory.py proposals     # list ideas waiting for you
.venv/bin/python scripts/factory.py approve all   # approve every waiting idea
.venv/bin/python scripts/factory.py chatgpt-prompt 10  # prompt for ChatGPT (10 ideas) → factory/state/chatgpt-prompt.txt
.venv/bin/python scripts/factory.py import answer.txt  # add ChatGPT's answer (checked → ideas awaiting approval)
.venv/bin/python scripts/insights.py report       # Instagram performance table + live vs animated comparison
.venv/bin/python scripts/factory.py health        # monitoring: outcomes, timings, sources, errors, alerts
.venv/bin/python scripts/factory.py doctor        # your computer, tier, engine and which features are ready
.venv/bin/python scripts/factory.py profile max   # switch tier (lite|standard|max), then re-run the installer
.venv/bin/python scripts/get_models.py --list     # every model, its size and tier
```

---

## 🧳 Moving from your old Mac (optional)

Fresh installs start with an empty history. To keep it (so old topics aren't repeated and analytics continue),
copy these from the old Mac's project folder to the new one **before** step 5:
```
factory/state/history.jsonl   factory/state/feedback.jsonl   factory/state/insights.json
factory/state/pixabay.key     factory/state/instagram.json   factory/state/hf.token
factory/state/coverr.key      output/            (finished reels, optional)
```

---

## 🛠 Troubleshooting

| Problem | Fix |
|---|---|
| Not sure what to do | Paste [AI_ASSISTANT_PROMPT.md](AI_ASSISTANT_PROMPT.md) into ChatGPT / Claude / Gemini, then describe the problem |
| Computer too slow / out of memory | Pick a lower tier: dashboard → System → *Hardware tier*, or `factory.py profile lite` |
| Windows: a step failed | Run `Install.bat` again (it resumes); open a **new** window if a tool was "not found" right after installing it |
| Anything looks wrong | `factory.py doctor` · `./setup.sh --check` — then re-run `./setup.sh` or double-click `Install.command` (it only installs what's missing) |
| "Install.command can't be opened" | Right-click it → **Open** → **Open** (macOS asks once for downloaded files) |
| ChatGPT ideas all rejected | Use the **📋 Copy the fix-up message** button and paste it into the same ChatGPT chat; make sure Search is on so sources are real |
| Dashboard won't open | `.venv/bin/python scripts/factory.py dashboard` |
| Nothing is being made | Is it paused? `factory.py status`. Are ideas approved? Dashboard → Ideas |
| "Art Director" missing | Open the **Ollama** app (or `brew services start ollama`) |
| A reel failed | Dashboard → *Failed* → **Retry** (the error is shown there) |
| No real photos found | Add the Pixabay key (see above) |
| Reels marked "dropped" | The quality gate found no good visuals even after every fallback — working as intended; the Brain avoids such topics next time |
| Mac feels slow | Normal while the image / video models / rendering run; they run one at a time. Pause from the dashboard |
| Factory stops overnight / jobs take hours | Keep the Mac plugged in and the **lid open** (the display may turn off). The factory keeps the Mac awake itself, but closing a MacBook lid always sleeps it; look for “💤 the Mac slept” in the log |

---

## 🎨 Your brand (name, handle, logo)

Every reel carries a small watermark (your mark + @handle), a series tag on the hook and your badge on the cover.
They come from `factory/brain/brand.json` and `assets/brand/` — both are **git-ignored**, so they stay on your
computer and are never uploaded.

1. Set your page once (the installer asks too):
   ```bash
   .venv/bin/python scripts/factory.py brand "Space Facts Daily" "@space.facts.daily" "#3AA0FF" "SPACE FACT"
   ```
   (Windows: `.venv\Scripts\python.exe` instead of `.venv/bin/python`.) Colour and series tag are optional.
   Run `factory.py brand` with no arguments to see the current brand.
2. Simple initials logos are drawn for you. Replace them with your own art whenever you like (same file names):
   `assets/brand/mark.png` (square, ~256 px — watermark + dashboard icon), `badge.png` (round, ~512 px — covers),
   `logo.png` (square, ~768 px).
3. `factory/brain/STRATEGY.md` (your content strategy) starts from `STRATEGY.example.md`; the Strategist agent
   rewrites it from your analytics.

**Trademark notice:** "what.the.f.ai", "WTF AI", the @what.the.f.ai handle, its logos, badge and robot mascot artwork
belong to the original author and are not covered by any licence of this repository. Don't publish content under
that name or with that artwork — use your own brand.

## 📜 Credits & licences
Renderer and skills: [HyperFrames](https://github.com/heygen-com/hyperframes) (Apache-2.0, vendored in
`vendor/agents-skills`). Models: Z-Image Turbo and FLUX.2 Klein 4B via [mflux](https://github.com/filipstrand/mflux) (both Apache-2.0), LTX-2.5 via
[ltx-2-mlx](https://github.com/dgrauet/ltx-2-mlx), Qwen3-VL via Ollama, Kokoro-82M voice, signature voice cloned with
[Chatterbox Turbo](https://github.com/resemble-ai/chatterbox) (MIT) from a reference designed with Qwen3-TTS (Apache-2.0), original scores by
[ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5) (MIT), AI clip clean-up with
[Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) (BSD-3) and [RIFE ncnn](https://github.com/nihui/rife-ncnn-vulkan) (MIT). Stock media from
Pixabay, Wikimedia Commons, NASA and Openverse under their free licences, credited in each reel's `.txt`.
Music and sound effects: see `assets/music/SOURCES.md` and `assets/sfx/SOURCES.md`.
