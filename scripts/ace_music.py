"""Score one reel with ACE-Step 1.5 turbo (instrumental, DiT only — no lyrics LM). Runs in .tools/acestep/.venv:
  .tools/acestep/.venv/bin/python scripts/ace_music.py OUT.wav "mood caption" SECONDS [SEED] [LYRICS_FILE LANG]
With a lyrics file the track is sung (e.g. a devotional chant of public-domain verses, LANG "hi").
"""
import os
import shutil
import sys
import time
from pathlib import Path

ACE = Path(__file__).resolve().parent.parent / ".tools" / "acestep"
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
sys.path.insert(0, str(ACE))
os.chdir(ACE)

from acestep.handler import AceStepHandler  # noqa: E402
from acestep.inference import GenerationConfig, GenerationParams, generate_music  # noqa: E402


def main():
    out, caption, secs = Path(sys.argv[1]).resolve(), sys.argv[2], float(sys.argv[3])
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else -1
    t = time.time()
    dit = AceStepHandler()
    msg, ok = dit.initialize_service(project_root=str(ACE), config_path="acestep-v15-turbo", device="auto")
    if not ok:
        sys.exit(f"ACE-Step init failed: {msg[:300]}")
    lyrics = Path(sys.argv[5]).read_text().strip() if len(sys.argv) > 5 else ""
    lang = sys.argv[6] if len(sys.argv) > 6 else "en"
    p = GenerationParams(caption=caption, lyrics=lyrics or "[Instrumental]", instrumental=not lyrics, duration=secs,
                         vocal_language=lang if lyrics else "unknown", thinking=False,
                         use_cot_metas=False, use_cot_caption=False, use_cot_language=False, fade_out_duration=2.0,
                         seed=seed)
    tmp = out.parent / ".ace_tmp"
    r = generate_music(dit, None, p, GenerationConfig(batch_size=1, audio_format="wav"), save_dir=str(tmp))
    if not r.success:
        shutil.rmtree(tmp, ignore_errors=True)
        sys.exit(f"ACE-Step failed: {r.error}")
    shutil.move(r.audios[0]["path"], out)
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"✓ {out.name} {secs:.0f}s in {time.time() - t:.0f}s")


if __name__ == "__main__":
    main()
