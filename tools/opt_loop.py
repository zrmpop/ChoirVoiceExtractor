#!/usr/bin/env python3
"""离线评估闭环：复用缓存的 Basic Pitch 原始音符，快速迭代编排层并量化对照标准谱。

  python tools/opt_loop.py --raw /tmp/jambo_raw.pkl
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from webapp.score import build_score, export_musicxml  # noqa: E402
from eval_score import load_raw_notes, parse, evaluate  # noqa: E402

REF = Path(__file__).resolve().parent.parent / "benchmarks" / "jambo_p3_ref.musicxml"


def run(raw, name: str, **kw):
    score = build_score(raw, bpm=120.0, tonic=4, voices=3, preset="sab", **kw)
    xml_path = f"/tmp/opt_{name}.musicxml"
    export_musicxml(score, xml_path, "Jambo（SAB）")
    pred, pm = parse(xml_path)
    ref, rm = parse(REF)
    res = evaluate(ref, pred, rm, pm)
    s = res["strict"]
    d = res["density"]
    st = res["structure"]
    print(f"{name:>16}  notes={len(score.notes):>4} measures={score.measures:>3} "
          f"pitchF1={s['pitch_exact_f1']:.4f} tol1F1={s['pitch_tol1_f1']:.4f} "
          f"onsetF1={s['onset_grid_f1']:.4f} durL1={s['duration_hist_l1']:.4f} "
          f"countMAE={s['note_count_mae']:.3f} densityMAE={d['per_measure_mae']:.3f} "
          f"lowRatio={st['low_ratio']:.3f}")
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=str(Path(__file__).resolve().parent.parent / "benchmarks" / "jambo_raw_notes.json"))
    a = ap.parse_args()
    raw = load_raw_notes(a.raw)
    print(f"raw notes: {len(raw)}, ref: {REF}")
    run(raw, "baseline", octave_correction=False)
    run(raw, "dedup", octave_correction=False, octave_dedup=True)
    for g in (0.13, 0.25, 0.4):
        run(raw, f"merge{g}", octave_correction=False, merge_gap=g)
    for g in (0.13, 0.25):
        run(raw, f"dedup_m{g}", octave_correction=False, octave_dedup=True, merge_gap=g)
    run(raw, "dedup_oct", octave_dedup=True)


if __name__ == "__main__":
    main()
