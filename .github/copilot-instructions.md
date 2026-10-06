# Local content factory

The page's name, @handle, colour and logos are the owner's own brand: `factory/brain/brand.json` + `assets/brand/`
(git-ignored; set with `factory.py brand "Name" "@handle"`, module `scripts/brandkit.py`). Never hard-code a page
name or handle in code or docs — read it from brand.json.

This folder runs an autonomous short-video factory (free, local stack: HyperFrames + Kokoro TTS + Z-Image Turbo /
FLUX.2 Klein images + LTX-2.5 motion clips, ideas/research by a scheduled Copilot agent). Install with `./setup.sh`
(see README.md); `./setup.sh --check` shows what is missing.

## Platforms, tiers, onboarding

- Runs on macOS Apple Silicon (MLX: mflux, ltx-2-mlx) and Windows/Linux (stable-diffusion.cpp GGUF + Depth Anything
  V2 ONNX). `scripts/plat.py` = OS helpers (venv paths, `NPX`, detached spawn, kill_tree, RAM/GPU, keep-awake);
  `scripts/engines.py` = tiers (`lite`/`standard`/`max`, saved in `factory/state/profile.json`) + per-engine model
  commands; `scripts/get_models.py` = cross-platform downloader (`--list`, `--check`, `--recommend`, `--tier`).
  Installers: Mac `Install.command`/`setup.sh --tier`, Windows `Install.bat` → `setup.ps1` (winget). The Windows
  path is untested on real hardware. `factory.py doctor` = computer/tier/features; `factory.py profile <tier>`.
- `AI_ASSISTANT_PROMPT.md` is the paste-in onboarding prompt for any LLM — keep it current when commands change.
- Analytics matching (`insights.py sync`): one-to-one, priority published.jsonl → caption → previous match →
  strict cover hash → title words; a post can't predate its video.

## When the user says "set up the automations" (fresh machine)

Read `factory/brain/automations.json` and, for each entry, check `listAutomations` first (skip names that already
exist), then `configureAutomation` with that `name`, `prompt` and `schedule`, target = this workspace folder,
`sessionTemplate.config` = `{"mode": "autopilot", "autoApprove": "autoApprove"}`, `enabled: true`. Then run the
Brain once (runAutomation) and confirm both are listed.

## Unattended running (watchdog)

A launchd agent (`ai.contentfactory.watchdog`, installed with `factory.py install-watchdog`, removed with
`uninstall-watchdog`) runs `factory.py watchdog` at login and every 5 min: it restarts the dashboard, Ollama and the
worker if they died (crash, reboot). It never un-pauses — Pause/Resume on the dashboard stays in charge.

## When the user says "stop" / "pause"

1. `.venv/bin/python scripts/factory.py stop` (worker pauses; the current heavy step is killed and the
   video resumes later from where it stopped).
2. Disable the scheduled automations **"Content Factory Brain"** and **"Content Factory Strategist"**
   (listAutomations → configureAutomation with `enabled: false`).
3. Confirm with `.venv/bin/python scripts/factory.py status`.

## When the user says "resume" / "start"

1. `.venv/bin/python scripts/factory.py resume` (starts the worker if it isn't running).
2. Enable the **"Content Factory Brain"** and **"Content Factory Strategist"** automations (`enabled: true`) and run
   the Brain once now (runAutomation) so the queue fills immediately.
3. Confirm with `.venv/bin/python scripts/factory.py status`.

## Ideas need the user's approval

The brain only *proposes* ideas (`factory/queue/proposed/`). Nothing is produced until the user approves it.
The user reviews on the dashboard **http://127.0.0.1:8765** (start it with `.venv/bin/python scripts/factory.py dashboard`
if it isn't running) or in chat:

- "show ideas" / "what's pending" → `.venv/bin/python scripts/factory.py proposals`, and `show <slug>` for full details
  (present title, pitch, every scene's on-screen text + voiceover + image prompt, sources, caption).
- "approve X" / "approve all" → `.venv/bin/python scripts/factory.py approve <slug…>|all`
- "decline X (because …)" → `.venv/bin/python scripts/factory.py decline <slug> "<reason>"`
- "change X: …" → `.venv/bin/python scripts/factory.py revise <slug> "<what to change>"` (the brain rewrites it next run;
  if the factory is running you may trigger the automation once so it happens now)
- Never approve on the user's behalf.
- Ideas without Copilot: dashboard → Ideas → "🤖 Get ideas from ChatGPT" (copy prompt → ChatGPT → paste answer → Add),
  or `factory.py chatgpt-prompt [N]` / `factory.py import <file|->`. The prompt (`factory.chatgpt_prompt`) is built
  live from BRAIN.md §1–4, the enabled genres, music, history and pending change requests — keep BRAIN.md current and
  it stays current. Imports go through the normal validator (rejections come with a fix-up message for ChatGPT).

## Images need the user's approval too

After an idea is approved the worker makes the voiceover and scene images (AI, or free CC0/public-domain stock
photos when the spec has a `stock` query), then the video waits in `factory/queue/review/`. The user checks every
scene image on the dashboard: pick another candidate, regenerate the AI image with an edited prompt, search stock
photos, or approve. Motion clips + render happen only after "✅ All images good". Chat equivalents:
`.venv/bin/python scripts/factory.py review`, `images-ok <slug>`, `cancel <slug> "<why>"`. Optional: a free Pexels API key in
`factory/state/pexels.key` adds Pexels photos to stock searches.

Animated explainer reels (spec has a `world` + `why_animated`, see BRAIN.md §3b; the validator rejects ones that look
like a recent animated reel or whose picture doesn't match the line) skip that review: the worker draws the world + props with
Z-Image (`scripts/anim_assets.py`, cut-outs self-checked and redrawn), then goes straight to music → build → render at
60 fps. Scene templates live in `scripts/anim_templates.py`, the renderer in `scripts/layout_anim.py`, the robot in
`scripts/mascot.py`; action SFX in `assets/sfx/act/` (`scripts/make_sfx.py`). Redraw one piece by hand with
`.venv/bin/python scripts/anim_assets.py specs/<slug>.json --redo world|<prop>`.

## Agents, video scenes, analytics, cleanup

- Image review is done by a local Art Director agent (`scripts/agents.py`, Ollama qwen3-vl) — it scores every
  candidate image / stock photo / stock video (any watermark/overlay text, screen recording, app UI, graph or
  split-screen = hard reject), a Fixer retries weak scenes, and only uncertain scenes reach the
  user. The judge sees the exact 9:16 crop the reel uses; wide/tall stock photos are pre-cropped to 9:16 around the
  narrated subject's focus point (`factory.subject_crop` + `agents.locate`), and no photo/clip is reused across scenes
  of one reel (`factory._taken`). Toggle with the dashboard header button or `.venv/bin/python scripts/factory.py set image_review auto|manual`.
- Motion: ~half of every reel's scenes move — Pixabay stock footage first (any real scene, when the Art Director
  rates it as relevant as the photo), then up to 3 LTX AI clips (hook first; motion prompts written by the vision
  model; distorted clips are rejected; up to 4 HQ 640×1088 AI clips, ~7.5 min each; every accepted clip is then
  RIFE-doubled to 48 fps + Real-ESRGAN animevideov3 ×2 sharpened, ~1 min, `factory.enhance_clip`). Every finished reel gets a
  final QA (black/frozen frames, silences, -14 LUFS loudness, length + the Art Director's look) shown on its
  Ready-to-post card and in runs.jsonl. Quality > speed: 30–60 min per reel is expected. Live per-reel progress:
  `factory/state/progress.json`.
- Visual power-ups (`factory.gen_motion`, spec fields documented in BRAIN.md §3): `"transform"` → FLUX.2-klein edit of
  the scene's own picture into its AFTER state + LTX clip anchored on both ends (`scripts/transform.py`, ~10 min);
  `"map"` / `"chart"` / `"scale"` → D3 / HyperFrames motion-graphic clip as `NN.broll.mp4` (`scripts/infographic.py`,
  ~1 min; scale cut-outs cached in `assets/gen/_scale/`); `"robot"` → the mascot edited into the photo as a 3D toy
  (`transform.robot_in`, reference `assets/brand/robot.png`); every remaining still gets a depth-parallax camera move
  (`scripts/parallax.py`, Depth Pro via mflux, `factory.PARALLAX`). Animated reels: the mascot lip-syncs with
  phoneme visemes (`mascot.visemes`). Before/after demos: dashboard → From your admin → 🧪 Lab (`output/lab/compare/`).
- Reference-quality formats: **hero/studio reels** (spec `hero` + scene `state` / `hero_shot` / `callouts`) — one
  studio shot edited per scene (`factory.ensure_hero` / `add_hero_candidate`), callout points from
  `agents.point_parts` → `gen/NN.labels.json`, drawn by `layout_cinema.callouts` (labelled scenes get no AI motion /
  parallax). **Map stories** — maps on most scenes, camera continues from the previous map; overlays `heat` / `flow`
  / `icons` / `count` in `infographic.py` MAP.
- Sleep: the worker holds a `caffeinate` no-sleep assertion while work is queued and during every heavy job; job
  timeouts and logged durations use awake time (`time.monotonic`), and a "💤 the Mac slept" event is logged when a job
  spans a sleep. Closing the MacBook lid still sleeps the Mac (macOS rule) — the factory then only crawls along in
  Power Nap wake-ups, so keep the lid open (the display may sleep).
- Layout: "cinema" (`scripts/layout_cinema.py`) — full-screen media, Instagram-safe captions, SFX (riser, 5 rotating
  whooshes peaking on cuts, bass hit on the payoff scene, ping on the CTA) + IG master.
- Voice: every reel is narrated by Kokoro `am_michael` (`make_video.PAGE_VOICE`, the user's pick after a blind voice
  test — the spec's `voice` is overridden). Opt-in alternative: spec `"voice_engine": "signature"` re-speaks all lines
  with a Chatterbox clone of `assets/voice/signature.wav`, Whisper-checked, all-or-nothing (the user disliked it as the
  default). prep aborts if any narrated frame lost its voice line (the TTS engine can drop one silently).
- Music: `factory.gen_music` composes an original instrumental score from the spec's `music` mood line with ACE-Step 1.5
  (`.tools/acestep`, `scripts/ace_music.py`, ~2–3 min), cut to the narration length, dropout-checked and normalised to
  -14 LUFS; cached in `assets/gen/<slug>/score.mp3`. On any failure the stock bed (`music_file`) stays. Opt out with spec
  `"music_engine": "stock"`.
- Instagram analytics (read-only): `.venv/bin/python scripts/insights.py setup <TOKEN>` once, then `factory.py insights`.
- Deleting a reel's .mp4 from output/ (or 🗑 on the dashboard) removes all its working data within a minute
  (`factory.py cleanup` runs it now). The topic stays in history so it isn't repeated.

## Monitoring ("health", "is anything broken?") — check this proactively when you work on the factory

- `.venv/bin/python scripts/factory.py health [--json] [days]` — outcomes (done/dropped/failed), avg time per phase,
  Art Director scores, real-photo and moving-scene share, source hit rates, judge timeouts, stuck jobs, disk, alerts.
- `factory/state/runs.jsonl` — one report per reel (timings, providers, scores, outcome, reason/error).
- `factory/state/errors.log` — full tracebacks; `events.log` — one line per event (rotated at 5 MB, 3 kept).
- Reliability: the worker loop never dies (errors are logged, it backs off and continues), re-execs itself between jobs
  when `scripts/*.py` change, and writes a heartbeat (`factory/state/worker.beat`); the watchdog kills a worker frozen
  >3 h — the reel gets one more try, a second freeze skips it. Optional steps (music, motion, infographics, parallax,
  enhance) degrade to the plain version instead of failing the reel. `factory.py requa <slug…>` re-runs the final QA.
- Failed jobs are retried once automatically (sent to the back of the queue); the quality gate drops reels whose visuals stay weak after every
  fallback (reason in `factory/queue/declined/<slug>.reason.txt`, the Brain learns from it).
- When an alert shows a real bug, fix the code, restart the worker (numeric pid from `factory/state/worker.pid`,
  then `factory.py resume`), and commit/push to GitHub.

## Roadmap ("From your admin" tab)

`factory/brain/ROADMAP.json` is the admin's list of suggested improvements (formats, genres, growth, quality);
the owner votes 👍/⏸/👎 on the dashboard → `factory/state/roadmap_votes.json`. When working on the factory: read
the votes, build 👍 items (set `status` to `in-progress` → `done`), drop 👎 ones, keep the file current, and add
new well-researched suggestions with an honest `my_take`.

## Publishing to Instagram — ONLY when the owner explicitly asks

The Instagram token can publish (quota 100/day). Never post on your own initiative. When the owner asks to post a
carousel: `.venv/bin/python scripts/publish.py carousel <slug> --dry-run` first, then without `--dry-run`. Slides
are hosted briefly in the public repo `amitabhbansal/wtf-media` and deleted after Instagram copies them. Records go
to `factory/state/published.jsonl`. Reels: the owner clicks **📤 Post to Instagram** on a Ready-to-post card (runs
`scripts/publish.py reel <slug>` in the background: caption + hashtags + cover, pinned-comment text as first comment;
status in `factory/state/publishing/<slug>.json`). Same rule: never trigger it yourself unless asked. The API can't
set the "AI info" label or pin comments — the owner does those in the app.

## Genres

`factory/brain/genres.json` has an `enabled` flag per genre (dashboard 🎯 Genres switches, or
`factory.py genre on|off <id>`); the validator rejects ideas in switched-off genres. New genre ideas live in
`factory/brain/GENRE_IDEAS.json` (status suggested → the owner approves on the dashboard → added to genres.json).
Carousels are made on demand (`factory.py carousel <slug>` or the dashboard button), mainly for top performers.

## When the user says "status"

Run `.venv/bin/python scripts/factory.py status`, summarise: running/paused, ideas awaiting approval, production queue,
videos made, latest events, the dashboard link, and list
the newest files in `output/factory/<date>/` (each video has `.mp4`, `.txt` caption+hashtags+sources and a
`.sheet.jpg` contact sheet).

## Layout

- `scripts/factory.py` — queue, validator, worker, stop/resume/status.
- `scripts/make_video.py` — spec → video (prep voice, build frames, render).
- `factory/brain/BRAIN.md` — the playbook the scheduled agent follows; `genres.json` — genre rotation;
  `automations.json` — the two scheduled Copilot automations; `brand.json`, `STRATEGY.md`, `STRATEGIST.md`.
- `scripts/dashboard.py` — dark command-center dashboard (localhost:8765): live progress, queue controls,
  ideas, image review, library (copy caption), analytics, activity log, failed retry.
- `factory/queue/` — inbox → proposed → (user approves) → ready → producing → done; plus revise, declined,
  rejected (validator), failed (production).
- `factory/state/` — `PAUSED` flag, `history.jsonl`, `feedback.jsonl` (user decisions), `events.log`, `qa-notes.md`.
- `assets/music/norm/*.mp3` — CC0 music beds, the fallback when no AI score (sources in `assets/music/SOURCES.md`).
- `assets/voice/signature.*` — reference for the opt-in cloned voice (not the default narrator).
- `output/factory/<date>/` — finished videos.
