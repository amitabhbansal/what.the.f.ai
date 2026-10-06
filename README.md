# what.the.f.ai — AI content factory 🤖🎬

A free, fully local machine that **researches, writes, illustrates, voices and renders Instagram Reels** for
[@what.the.f.ai](https://instagram.com/what.the.f.ai) — weird animals, space and history facts, 30–40 seconds each.

- **You only do 3 things:** approve ideas, (optionally) glance at images, post the finished reels.
- **Costs nothing.** Everything runs on your Mac. Ideas come from a scheduled GitHub Copilot agent **or** from
  ChatGPT (free account works) — see [Ideas from ChatGPT](#-ideas-from-chatgpt-no-copilot-needed).
- **Brain:** an AI researches topics on the web and writes fact-checked scripts (you approve every idea).
- **Factory:** your Mac finds real photos + stock footage, makes AI images/clips when needed, judges every
  visual with a local vision AI, records the voiceover and renders a branded 1080×1920 reel.

---

## ✅ What you need

| | |
|---|---|
| Computer | Mac with **Apple Silicon** (M1–M5), **16 GB RAM** recommended |
| Disk | **~50 GB free** (or ~22 GB without the AI video model) |
| Accounts | GitHub (Copilot optional — [ChatGPT can write the ideas](#-ideas-from-chatgpt-no-copilot-needed)), VS Code + Copilot extension only if you use Copilot |
| Free keys | Pixabay API key (2 min, strongly recommended) · Instagram token (optional, for analytics) |
| Time | ~10 min of clicks + 30–90 min of downloads (runs by itself) |

---

## 👶 Easiest install — no Terminal skills needed

1. On GitHub (logged in — the repo is private) open this repo → green **Code** button → **Download ZIP**. Double-click the ZIP in *Downloads* to
   unpack it, and move the folder somewhere permanent (e.g. your *Documents* folder).
2. Open the folder and **double-click `Install.command`**.
   - If macOS says it *"cannot be opened because it is from an unidentified developer"*: **right-click** it →
     **Open** → **Open**. (Only needed once per file.)
   - A black Terminal window opens and guides you: it may ask for your **Mac password** (typing shows nothing —
     that's normal), a **Hugging Face token** (press Enter to skip) and a **Pixabay key** (press Enter to skip;
     see [Free keys](#-free-keys) for both). Then it downloads everything by itself — 30–90 minutes.
   - If it stops with a red error line, fix that one thing and double-click `Install.command` again; it carries
     on where it stopped.
3. When it says **✓ Installed and running**, the dashboard opens in your browser: **http://127.0.0.1:8765**
   (bookmark it).
4. Get your first ideas: Dashboard → **💡 Ideas** → **🤖 Get ideas from ChatGPT** (steps below).

Afterwards: **`Start Factory.command`** starts it again (e.g. after a restart) and opens the dashboard,
**`Stop Factory.command`** pauses it. Everything else happens in the dashboard.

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

## 🚀 Install on a new Mac with Terminal (copy–paste, one step at a time)

Prefer the [double-click install](#-easiest-install--no-terminal-skills-needed) above. This is the same thing by hand.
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
gh repo clone amitabhbansal/what.the.f.ai ~/what.the.f.ai
cd ~/what.the.f.ai
```

**3. Give it your Hugging Face token** (the AI video model, LTX-2.5, is free but gated) — see
[Hugging Face](#hugging-face-ai-video-model--3-minutes). Skip if you'll use `--no-video-model`.

**4. Install everything** (tools, AI models, voice, renderer — safe to re-run if your Wi-Fi drops):
```bash
./setup.sh
```
- Takes 30–90 minutes, mostly downloading ~45 GB of AI models. You can leave it running.
- At the end it asks for your **Pixabay key** — see [Free keys](#-free-keys) (or press Enter and add it later).
- Short on disk or RAM? Use `./setup.sh --no-video-model` (reels then use stock footage + photos only).
- Check what's installed any time: `./setup.sh --check`

**5. Start the factory:**
```bash
.venv/bin/python scripts/factory.py resume
```
Open the dashboard: **http://127.0.0.1:8765**

**6. Turn on the brain** (the agents that write ideas) — **no Copilot?** use
[Ideas from ChatGPT](#-ideas-from-chatgpt-no-copilot-needed) instead and skip this step.
Open the `~/what.the.f.ai` folder in **VS Code**, open **Copilot Chat** and type:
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

### Hugging Face (AI video model) — 3 minutes
1. Create a free account at **https://huggingface.co** and open **https://huggingface.co/dgrauet/ltx-2.5-mlx-q4**
   → click **Agree and access repository** (accepts the LTX-2.5 licence; approval is instant).
2. **https://huggingface.co/settings/tokens** → **Create new token** → type **Read** → **Create** → copy it (`hf_…`).
3. Save it (it stays on your Mac, never in git):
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
| Anything looks wrong | `./setup.sh --check` — then re-run `./setup.sh` or double-click `Install.command` (it only installs what's missing) |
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

## 📜 Credits & licences
Renderer and skills: [HyperFrames](https://github.com/heygen-com/hyperframes) (Apache-2.0, vendored in
`vendor/agents-skills`). Models: Z-Image Turbo and FLUX.2 Klein 4B via [mflux](https://github.com/filipstrand/mflux) (both Apache-2.0), LTX-2.5 via
[ltx-2-mlx](https://github.com/dgrauet/ltx-2-mlx), Qwen3-VL via Ollama, Kokoro-82M voice, signature voice cloned with
[Chatterbox Turbo](https://github.com/resemble-ai/chatterbox) (MIT) from a reference designed with Qwen3-TTS (Apache-2.0), original scores by
[ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5) (MIT), AI clip clean-up with
[Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) (BSD-3) and [RIFE ncnn](https://github.com/nihui/rife-ncnn-vulkan) (MIT). Stock media from
Pixabay, Wikimedia Commons, NASA and Openverse under their free licences, credited in each reel's `.txt`.
Music and sound effects: see `assets/music/SOURCES.md` and `assets/sfx/SOURCES.md`.
