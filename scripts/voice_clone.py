"""Signature voice: clone assets/voice/signature.wav for every narration line (Chatterbox Turbo, MLX).

Runs in the mlx-audio venv (~/.venvs/mlx-audio) so the model loads once per reel:
  ~/.venvs/mlx-audio/bin/python scripts/voice_clone.py jobs.json
jobs.json = {"ref": "/abs/signature.wav", "lines": [{"text": "...", "out": "/abs/01.wav"}, ...]}
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
MODEL = "mlx-community/chatterbox-turbo-8bit"


def main():
    job = json.loads(Path(sys.argv[1]).read_text())
    from mlx_audio.tts.generate import generate_audio
    from mlx_audio.tts.utils import load_model
    model = load_model(MODEL)
    for ln in job["lines"]:
        out = Path(ln["out"])
        with tempfile.TemporaryDirectory() as td:
            generate_audio(text=ln["text"], model=model, ref_audio=job["ref"], output_path=td, file_prefix="line",
                           audio_format="wav", verbose=False, temperature=ln.get("temperature", 0.7))
            wav = next(Path(td).glob("line*.wav"), None)
            if not wav:
                sys.exit(f"no audio for: {ln['text'][:60]}")
            shutil.move(str(wav), out)
        print(f"✓ {out.name}", flush=True)


if __name__ == "__main__":
    main()
