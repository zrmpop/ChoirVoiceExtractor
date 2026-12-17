#!/usr/bin/env python3
"""把 app 输出的 MusicXML 与 OMR 标准谱基准做逐音符量化对照。

基准：benchmarks/jambo_p3_ref.musicxml
  来自 homr (liebharc/homr) 对《Jambo》PDF 第 3 页（曲谱第 1 页，m1-18）的 OMR 结果。
  该页前 8 小节是 Bass 独唱引子（单行低音谱），谱号正确、无分声部歧义，
  因此 m1-8 用于逐音符评估；m9-18 为三声部，homr 单 part 混排且按低音谱解读，
  音高不可靠，只用于密度/结构对照。

用法：
  python tools/eval_score.py --pred webapp/jobs/<id>/score.musicxml \
      --ref benchmarks/jambo_p3_ref.musicxml --json benchmarks/eval_result.json
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Dict, Any
import xml.etree.ElementTree as ET

STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
RAW_DEFAULT = Path(__file__).resolve().parent.parent / "benchmarks" / "jambo_raw_notes.json"


def load_raw_notes(path: str | Path = RAW_DEFAULT):
    """从基准 JSON 恢复 Basic Pitch 原始音符（Note 对象列表）。"""
    from choirvoice.voices import Note
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [Note(onset=d["onset"], offset=d["offset"], pitch=int(d["pitch"]),
                 confidence=float(d.get("confidence", 1.0))) for d in data]


@dataclass
class Ev:
    measure: int
    onset: float          # 小节内起音，单位：拍
    pitch: int            # MIDI
    beats: float          # 时值，单位：拍
    part: str = ""


def _pitch_el(el: ET.Element) -> int | None:
    p = el.find("pitch")
    if p is None:
        return None
    step = p.findtext("step")
    if step not in STEP:
        return None
    alt = int(float(p.findtext("alter") or 0))
    octv = int(p.findtext("octave") or 4)
    return STEP[step] + alt + 12 * (octv + 1)


def parse(path: str | Path) -> tuple[List[Ev], Dict[str, Any]]:
    """解析 MusicXML，返回 (音符事件, 宏观元数据)。onset 用拍（小节内）。"""
    root = ET.parse(path).getroot()
    meta: Dict[str, Any] = {"fifths": None, "beats": None, "beat_type": None,
                           "bpm": None, "parts": [], "part_ids": [], "n_measures": 0}
    events: List[Ev] = []
    for part in root.findall("part"):
        pid = part.get("id", "")
        pname_el = root.find(f"./part-list/score-part[@id='{pid}']/part-name")
        meta["parts"].append(pname_el.text if pname_el is not None else pid)
        meta["part_ids"].append(pid)
        divisions = 1
        cursor = 0.0          # 小节内拍位置
        for m in part.findall("measure"):
            mnum = int(m.get("number", "0"))
            cursor = 0.0
            # homr 会把 divisions 与 key/time/clef 拆成多个 <attributes>，需全部遍历
            for attrs in m.findall("attributes"):
                d = attrs.findtext("divisions")
                if d:
                    divisions = int(float(d))
                k = attrs.find("key/fifths")
                if k is not None and meta["fifths"] is None:
                    meta["fifths"] = int(k.text)
                t = attrs.find("time")
                if t is not None and meta["beats"] is None:
                    meta["beats"] = int(t.findtext("beats"))
                    meta["beat_type"] = int(t.findtext("beat-type"))
            if meta["bpm"] is None:
                pm = m.find("direction/direction-type/metronome/per-minute")
                if pm is not None:
                    meta["bpm"] = float(pm.text)
            for n in m.findall("note"):
                dur = float(n.findtext("duration") or 0)
                beats = dur / divisions
                if n.find("chord") is None:
                    onset = cursor
                else:
                    onset = cursor
                pit = _pitch_el(n)
                if pit is not None:
                    events.append(Ev(mnum, round(onset, 4), pit, round(beats, 4), pid))
                if n.find("chord") is None:
                    cursor += beats
                bk = n.find("backup")
                if bk is not None:
                    cursor -= float(bk.findtext("duration") or 0) / divisions
            meta["n_measures"] = max(meta["n_measures"], mnum)
    return events, meta


def _greedy_match(ref: List[int], pred: List[int], tol: int = 0) -> int:
    """多重集贪心匹配：返回匹配上的音符数。tol 为半音容差。"""
    pool = sorted(pred)
    used = [False] * len(pool)
    hits = 0
    for r in sorted(ref):
        best = None
        for i, p in enumerate(pool):
            if used[i] or abs(p - r) > tol:
                continue
            if best is None or abs(p - r) < abs(pool[best] - r):
                best = i
        if best is not None:
            used[best] = True
            hits += 1
    return hits


def hist_l1(a: List[float], b: List[float], bins: List[float]) -> float:
    ca, cb = Counter(a), Counter(b)
    sa = sum(ca.get(x, 0) for x in bins) or 1
    sb = sum(cb.get(x, 0) for x in bins) or 1
    return 0.5 * sum(abs(ca.get(x, 0) / sa - cb.get(x, 0) / sb) for x in bins)


def evaluate(ref: List[Ev], pred: List[Ev], rmeta: Dict, pmeta: Dict,
            strict_end: int = 8, density_end: int = 18, subdiv: int = 4) -> Dict[str, Any]:
    ref_s = [e for e in ref if e.measure <= strict_end]
    pred_s = [e for e in pred if e.measure <= strict_end]
    measures = list(range(1, strict_end + 1))
    ref_by = {m: [e for e in ref_s if e.measure == m] for m in measures}
    pred_by = {m: [e for e in pred_s if e.measure == m] for m in measures}

    per_measure = []
    for m in measures:
        r, p = ref_by[m], pred_by[m]
        exact = _greedy_match([e.pitch for e in r], [e.pitch for e in p])
        tol1 = _greedy_match([e.pitch for e in r], [e.pitch for e in p], 1)
        ro = {round(e.onset * subdiv) for e in r}
        po = {round(e.onset * subdiv) for e in p}
        inter = len(ro & po)
        per_measure.append({
            "measure": m, "ref_notes": len(r), "pred_notes": len(p),
            "pitch_exact": exact, "pitch_tol1": tol1,
            "onset_inter": inter,
        })

    n_ref = sum(x["ref_notes"] for x in per_measure)
    n_pred = sum(x["pred_notes"] for x in per_measure)
    exact = sum(x["pitch_exact"] for x in per_measure)
    tol1 = sum(x["pitch_tol1"] for x in per_measure)
    onset_inter = sum(x["onset_inter"] for x in per_measure)
    onset_ref = len({(e.measure, round(e.onset * subdiv)) for e in ref_s})
    onset_pred = len({(e.measure, round(e.onset * subdiv)) for e in pred_s})
    onset_p = onset_inter / onset_pred if onset_pred else 0
    onset_r = onset_inter / onset_ref if onset_ref else 0
    onset_f1 = 2 * onset_p * onset_r / (onset_p + onset_r) if onset_p + onset_r else 0

    bins = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0]
    rd = [e.beats for e in ref_s]
    pd = [e.beats for e in pred_s]
    def clamp(x: float) -> float:
        return min(bins, key=lambda b: abs(b - x))
    rd, pd = [clamp(x) for x in rd], [clamp(x) for x in pd]

    # 密度段 m1..density_end（含三声部，只看数量不比音高）
    ref_d = [e for e in ref if e.measure <= density_end]
    pred_d = [e for e in pred if e.measure <= density_end]
    rc = Counter(e.measure for e in ref_d)
    pc = Counter(e.measure for e in pred_d)
    density_mae = sum(abs(rc.get(m, 0) - pc.get(m, 0)) for m in range(1, density_end + 1)) / density_end

    # 结构：m1-8 标准谱应只有 Bass 一行（pred 里低声部占比）
    low_part = pmeta["part_ids"][-1] if pmeta["part_ids"] else ""
    pred_low = [e for e in pred_s if e.part == low_part]
    structure = {
        "expected": "m1-8 仅低声部（Bass 引子）",
        "pred_low_part": low_part,
        "pred_low_notes": len(pred_low),
        "pred_total": len(pred_s),
        "low_ratio": round(len(pred_low) / len(pred_s), 4) if pred_s else 0,
        "ref_low_notes": len(ref_s),
    }

    return {
        "scope": {
            "strict_measures": f"m1-{strict_end}（Bass 引子，逐音符）",
            "density_measures": f"m1-{density_end}（含三声部，仅密度）",
            "subdivision": subdiv,
            "pred_part_order": pmeta["parts"],
        },
        "macro": {
            "fifths": {"ref": rmeta["fifths"], "pred": pmeta["fifths"]},
            "time": {"ref": f"{rmeta['beats']}/{rmeta['beat_type']}",
                     "pred": f"{pmeta['beats']}/{pmeta['beat_type']}"},
            "bpm": {"ref": rmeta["bpm"] or 120, "pred": pmeta["bpm"]},
            "measures_total": {"ref": "(仅第 1 页 18 小节)", "pred": pmeta["n_measures"]},
        },
        "strict": {
            "ref_notes": n_ref, "pred_notes": n_pred,
            "note_count_mae": round(sum(abs(x["ref_notes"] - x["pred_notes"]) for x in per_measure) / strict_end, 4),
            "pitch_exact_precision": round(exact / n_pred, 4) if n_pred else 0,
            "pitch_exact_recall": round(exact / n_ref, 4) if n_ref else 0,
            "pitch_exact_f1": round(2 * exact / (n_ref + n_pred), 4) if n_ref + n_pred else 0,
            "pitch_tol1_f1": round(2 * tol1 / (n_ref + n_pred), 4) if n_ref + n_pred else 0,
            "onset_grid_precision": round(onset_p, 4),
            "onset_grid_recall": round(onset_r, 4),
            "onset_grid_f1": round(onset_f1, 4),
            "duration_hist_l1": round(hist_l1(rd, pd, bins), 4),
            "duration_hist": {"ref": dict(Counter(rd)), "pred": dict(Counter(pd))},
        },
        "per_measure": per_measure,
        "density": {
            "ref_notes": len(ref_d), "pred_notes": len(pred_d),
            "per_measure_mae": round(density_mae, 4),
            "ref_by_measure": [rc.get(m, 0) for m in range(1, density_end + 1)],
            "pred_by_measure": [pc.get(m, 0) for m in range(1, density_end + 1)],
        },
        "structure": structure,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", default="benchmarks/jambo_p3_ref.musicxml")
    ap.add_argument("--pred", required=True)
    ap.add_argument("--json", default="")
    ap.add_argument("--strict-end", type=int, default=8)
    ap.add_argument("--density-end", type=int, default=18)
    a = ap.parse_args()
    ref, rm = parse(a.ref)
    pred, pm = parse(a.pred)
    res = evaluate(ref, pred, rm, pm, a.strict_end, a.density_end)
    s = res["strict"]
    print(f"基准 {a.ref}  预测 {a.pred}")
    print(f"宏观: 调号 {rm['fifths']} vs {pm['fifths']}  拍号 {rm['beats']}/{rm['beat_type']} vs {pm['beats']}/{pm['beat_type']}  BPM {rm['bpm']} vs {pm['bpm']}  总小节 {pm['n_measures']}")
    print(f"\n[逐音符 m1-{a.strict_end}]  基准 {s['ref_notes']} 音符 / 预测 {s['pred_notes']} 音符")
    print(f"  每小节音符数 MAE      {s['note_count_mae']}")
    print(f"  音高 F1 (精确)        {s['pitch_exact_f1']}   P={s['pitch_exact_precision']} R={s['pitch_exact_recall']}")
    print(f"  音高 F1 (±1 半音)     {s['pitch_tol1_f1']}")
    print(f"  起音网格 F1           {s['onset_grid_f1']}   P={s['onset_grid_precision']} R={s['onset_grid_recall']}")
    print(f"  时值分布 L1           {s['duration_hist_l1']}")
    print(f"  时值分布 ref  {s['duration_hist']['ref']}")
    print(f"  时值分布 pred {s['duration_hist']['pred']}")
    d = res["density"]
    print(f"\n[密度 m1-{a.density_end}]  基准 {d['ref_notes']} / 预测 {d['pred_notes']}  每小节 MAE={d['per_measure_mae']}")
    print(f"  ref  {d['ref_by_measure']}")
    print(f"  pred {d['pred_by_measure']}")
    st = res["structure"]
    print(f"\n[结构]  m1-8 低声部占比 {st['low_ratio']}  ({st['pred_low_notes']}/{st['pred_total']}, 基准 {st['ref_low_notes']} 全在低声部)")
    print(f"\n[逐小节]")
    for x in res["per_measure"]:
        print(f"  m{x['measure']:>2}: ref {x['ref_notes']:>2} / pred {x['pred_notes']:>2}  音高精确 {x['pitch_exact']:>2}  ±1 {x['pitch_tol1']:>2}  起音命中 {x['onset_inter']:>2}")
    if a.json:
        Path(a.json).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n已写出 {a.json}")


if __name__ == "__main__":
    main()
