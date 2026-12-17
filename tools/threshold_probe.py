#!/usr/bin/env python3
"""针对瓶颈（Basic Pitch 音符提取）做阈值 / melodia_trick 实验，并用同一套标准谱基准评估。

  python tools/threshold_probe.py
"""
from __future__ import annotations

import pickle
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from choirvoice.transcribe import transcribe_basic_pitch  # noqa: E402
from webapp.score import build_score, export_musicxml  # noqa: E402
from eval_score import parse, evaluate  # noqa: E402

WAV = Path(__file__).resolve().parent.parent / "webapp/jobs/b8ace000f6c7/input.wav"
REF = Path(__file__).resolve().parent.parent / "benchmarks/jambo_p3_ref.musicxml"

CONFIGS = [
    ("base_03_02",   dict(onset_threshold=0.3, frame_threshold=0.2, min_note_ms=100)),
    ("hi_04_03",     dict(onset_threshold=0.4, frame_threshold=0.3, min_note_ms=100)),
    ("min150",       dict(onset_threshold=0.3, frame_threshold=0.2, min_note_ms=150)),
    ("melodia",      dict(onset_threshold=0.3, frame_threshold=0.2, min_note_ms=100, melodia_trick=True)),
    ("melodia_hi",   dict(onset_threshold=0.4, frame_threshold=0.25, min_note_ms=150, melodia_trick=True)),
]


def evaluate_raw(raw, name: str) -> None:
    score = build_score(raw, bpm=120.0, tonic=4, voices=3, preset="sab",
                        octave_correction=False)
    xml = f"/tmp/thr_{name}.musicxml"
    export_musicxml(score, xml, "Jambo（SAB）")
    pred, pm = parse(xml)
    ref, rm = parse(REF)
    r = evaluate(ref, pred, rm, pm)
    s, d, st = r["strict"], r["density"], r["structure"]
    print(f"{name:>14}  raw={len(raw):>4} score={len(score.notes):>4} "
          f"pitchF1={s['pitch_exact_f1']:.4f} tol1F1={s['pitch_tol1_f1']:.4f} "
          f"onsetF1={s['onset_grid_f1']:.4f} durL1={s['duration_hist_l1']:.4f} "
          f"countMAE={s['note_count_mae']:.3f} densityMAE={d['per_measure_mae']:.3f} "
          f"lowRatio={st['low_ratio']:.3f}", flush=True)


def main() -> None:
    print(f"wav={WAV}", flush=True)
    for name, kw in CONFIGS:
        cache = Path(f"/tmp/thr_{name}.pkl")
        t = time.time()
        if cache.exists():
            raw = pickle.load(open(cache, "rb"))
            print(f"[{name}] cached {len(raw)} notes", flush=True)
        else:
            print(f"[{name}] transcribing {kw} ...", flush=True)
            raw = transcribe_basic_pitch(str(WAV), **kw)
            pickle.dump(raw, open(cache, "wb"))
            print(f"[{name}] {len(raw)} notes in {time.time()-t:.1f}s", flush=True)
        evaluate_raw(raw, name)


if __name__ == "__main__":
    main()
