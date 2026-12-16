#!/usr/bin/env python3
"""生成一个简单 SATB 合成音频，用于端到端验证。"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

SR = 22050
DURATION = 8.0

VOICES = [
    # Bass
    [(48, 0.0, 2.0), (43, 2.0, 4.0), (45, 4.0, 6.0), (41, 6.0, 8.0)],
    # Tenor
    [(52, 0.0, 2.0), (50, 2.0, 4.0), (48, 4.0, 6.0), (48, 6.0, 8.0)],
    # Alto
    [(55, 0.0, 2.0), (59, 2.0, 4.0), (64, 4.0, 6.0), (57, 6.0, 8.0)],
    # Soprano
    [(60, 0.0, 2.0), (62, 2.0, 4.0), (67, 4.0, 6.0), (60, 6.0, 8.0)],
]


def midi_to_hz(pitch: int) -> float:
    return 440.0 * (2.0 ** ((pitch - 69) / 12.0))


def render_note(pitch: int, start: float, end: float) -> np.ndarray:
    length = int(round((end - start) * SR))
    t = np.arange(length, dtype=np.float32) / SR
    freq = midi_to_hz(pitch)
    vibrato = 1.0 + 0.004 * np.sin(2.0 * np.pi * 5.0 * t)
    signal = np.zeros(length, dtype=np.float32)
    for harmonic, amplitude in [(1, 1.0), (2, 0.25), (3, 0.10)]:
        signal += amplitude * np.sin(2.0 * np.pi * freq * harmonic * vibrato * t)
    attack = int(0.03 * SR)
    release = int(0.12 * SR)
    if attack > 0:
        signal[:attack] *= np.linspace(0.0, 1.0, attack)
    if release > 0:
        signal[-release:] *= np.linspace(1.0, 0.0, release)
    return signal.astype(np.float32)


def main() -> None:
    total = int(DURATION * SR)
    mix = np.zeros(total, dtype=np.float32)
    for voice in VOICES:
        for pitch, start, end in voice:
            note_audio = render_note(pitch, start, end)
            offset = int(round(start * SR))
            stop = min(total, offset + len(note_audio))
            mix[offset:stop] += note_audio[: stop - offset] * 0.22

    fade = int(0.05 * SR)
    mix[:fade] *= np.linspace(0.0, 1.0, fade)
    mix[-fade:] *= np.linspace(1.0, 0.0, fade)
    peak = float(np.max(np.abs(mix)))
    if peak > 0:
        mix = mix / peak * 0.92

    out = Path(__file__).parent / "test_audio" / "satb_test.wav"
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out), mix, SR)
    print(out)


if __name__ == "__main__":
    main()
