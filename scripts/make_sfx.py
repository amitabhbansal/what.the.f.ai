"""Builds the animated-format action SFX kit in assets/sfx/act/ (one-off; outputs are committed).

  .venv/bin/python scripts/make_sfx.py

Cartoon foley that stock packs lack is synthesized here (deterministic, license-free): thud, boing, crackle, rattle,
blip, stamp. The rest are trimmed / faded / peak-normalized copies of the Pixabay set bundled with the HyperFrames
media-use skill (Pixabay Content License — see assets/sfx/SOURCES.md).
"""
import pathlib, subprocess, wave

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "sfx" / "act"
BUNDLED = pathlib.Path.home() / ".agents" / "skills" / "media-use" / "audio" / "assets" / "sfx"
SR = 48000


def _write(name, x, peak=0.89):
    x = np.asarray(x, dtype=np.float64)
    x = x / (np.abs(x).max() or 1) * peak
    fade = min(len(x), int(0.006 * SR))
    x[-fade:] *= np.linspace(1, 0, fade)
    st = np.repeat((x * 32767).astype("<i2")[:, None], 2, axis=1)
    with wave.open(str(OUT / f"{name}.wav"), "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(SR), w.writeframes(st.tobytes())


def _t(sec):
    return np.arange(int(sec * SR)) / SR


def _env(t, attack, decay):
    return np.minimum(1, t / max(attack, 1e-4)) * np.exp(-t / decay)


def _sweep(t, f0, f1):
    f = f0 * (f1 / f0) ** (t / t[-1])
    return np.sin(2 * np.pi * np.cumsum(f) / SR)


def _lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def synth():
    rng = np.random.default_rng(7)
    t = _t(0.32)  # soft cartoon landing: pitched-down body + a little felt noise
    _write("thud", _sweep(t, 140, 48) * _env(t, 0.002, 0.07) + 0.35 * _lowpass(rng.standard_normal(len(t)), 900) * _env(t, 0.001, 0.025))
    t = _t(0.55)  # spring boing: rising pitch with a fast vibrato
    f = 180 + 260 * (t / t[-1]) + 40 * np.sin(2 * np.pi * 14 * t)
    _write("boing", np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(t, 0.004, 0.18), peak=0.7)
    t = _t(0.5)  # crumbs: sparse seeded clicks
    x = np.zeros(len(t))
    for _ in range(26):
        at = int(rng.uniform(0, 0.42) * SR)
        n = int(rng.uniform(0.002, 0.008) * SR)
        x[at:at + n] += rng.standard_normal(n) * np.exp(-np.arange(n) / (n / 3)) * rng.uniform(0.3, 1)
    _write("crackle", x, peak=0.6)
    t = _t(0.45)  # rattle: amplitude-chopped low noise (appliance shake)
    _write("rattle", _lowpass(rng.standard_normal(len(t)), 1400) * (0.5 + 0.5 * np.sign(np.sin(2 * np.pi * 22 * t))) * _env(t, 0.01, 0.2), peak=0.6)
    t = _t(0.14)  # blip: UI/mascot pop-in
    _write("blip", _sweep(t, 620, 1250) * _env(t, 0.002, 0.05), peak=0.55)
    t = _t(0.3)  # stamp: hard thump + paper slap
    _write("stamp", _sweep(t, 110, 40) * _env(t, 0.001, 0.06) + 0.6 * rng.standard_normal(len(t)) * _env(t, 0.0005, 0.012))


def bundled():
    # (out name, source, start, max length, fade-out)
    for name, src, ss, dur, fade in [("pop", "pop.mp3", 0, 0.4, 0.1), ("whoosh", "whoosh-short.mp3", 0, 0.57, 0.08),
                                     ("ding", "chime.mp3", 0, 1.2, 0.5), ("sparkle", "sparkle.mp3", 0, 1.6, 0.5),
                                     ("buzzer", "error.mp3", 0, 1.0, 0.3), ("typing", "typing.mp3", 0, 1.5, 0.3),
                                     ("tick", "click-soft.mp3", 0, 0.3, 0.05)]:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(ss), "-t", str(dur), "-i", str(BUNDLED / src),
                        "-af", f"afade=t=out:st={dur - fade}:d={fade},loudnorm=I=-16:TP=-1.5,aresample={SR}",
                        "-ac", "2", str(OUT / f"{name}.wav")], check=True)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    synth()
    bundled()
    print("✓", ", ".join(sorted(p.stem for p in OUT.glob("*.wav"))))
