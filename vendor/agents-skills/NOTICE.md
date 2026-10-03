# Vendored HyperFrames agent skills

These folders are copies of the agent skills from **HyperFrames** by HeyGen
(https://github.com/heygen-com/hyperframes), licensed under the Apache License 2.0 (see `LICENSE`).

They are vendored at the exact versions this factory was built and tested with, so a fresh machine gets a
known-good setup (`setup.sh` copies them to `~/.agents/skills`).

Local modification (Apache-2.0 §4b notice):
- `media-use/audio/scripts/lib/tts.mjs` — the Kokoro branch forwards the `speed` option to
  `npx hyperframes tts --speed` (upstream dropped it, so every voiceover came out at 1.0×).
