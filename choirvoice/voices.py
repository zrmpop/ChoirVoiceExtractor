from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Sequence, Tuple


@dataclass
class Note:
    onset: float
    offset: float
    pitch: int
    velocity: float = 0.8
    confidence: float = 1.0
    voice: int = 0


@dataclass
class VoicePreset:
    key: str
    labels: List[str]
    lows: List[int]
    highs: List[int]

    @property
    def count(self) -> int:
        return len(self.labels)

    @property
    def centers(self) -> List[float]:
        return [(lo + hi) / 2.0 for lo, hi in zip(self.lows, self.highs)]


# 音域按 MIDI 编号，顺序为低 → 高。
PRESETS: Dict[str, VoicePreset] = {
    "satb": VoicePreset(
        "satb",
        ["Bass", "Tenor", "Alto", "Soprano"],
        [36, 48, 55, 60],
        [55, 64, 72, 84],
    ),
    "ttbb": VoicePreset(
        "ttbb",
        ["Bass 2", "Bass 1", "Tenor 2", "Tenor 1"],
        [36, 43, 50, 55],
        [52, 58, 64, 69],
    ),
    "ssa": VoicePreset(
        "ssa",
        ["Alto 2", "Alto 1", "Soprano"],
        [53, 58, 64],
        [67, 72, 84],
    ),
    "sab": VoicePreset(
        "sab",
        ["Bass", "Alto", "Soprano"],
        [36, 55, 60],
        [55, 72, 84],
    ),
    "sa": VoicePreset(
        "sa",
        ["Alto", "Soprano"],
        [50, 60],
        [72, 84],
    ),
    "tb": VoicePreset(
        "tb",
        ["Bass", "Tenor"],
        [36, 48],
        [55, 69],
    ),
}


def get_preset(name: str, voices: int) -> VoicePreset:
    key = (name or "auto").strip().lower()
    if key == "auto":
        key = {2: "sa", 3: "sab", 4: "satb"}.get(voices)
        if key is None:
            raise ValueError("声部数只能是 2、3 或 4")
    if key not in PRESETS:
        raise ValueError(f"未知声部预设：{name}。可选：auto, {', '.join(PRESETS)}")
    preset = PRESETS[key]
    if preset.count != voices:
        raise ValueError(
            f"预设 {key.upper()} 是 {preset.count} 声部，与 --voices {voices} 不一致。"
        )
    return preset


@dataclass(frozen=True)
class _State:
    last_end: Tuple[float, ...]
    last_pitch: Tuple[float, ...]
    cost: float
    path: Tuple[int, ...]


def _voice_cost(
    note: Note,
    voice: int,
    state: _State,
    preset: VoicePreset,
    range_weight: float,
    continuity_weight: float,
    crossing_weight: float,
    overlap_weight: float,
    spacing_weight: float,
) -> float:
    pitch = float(note.pitch)
    n = preset.count

    lo, hi = preset.lows[voice], preset.highs[voice]
    center = preset.centers[voice]
    # 越界惩罚带二次项：标准合唱总谱各声部音域是硬约束，
    # 线性惩罚不足以阻止 Alto 被分到 D2 这类低音。
    if pitch < lo:
        d = (lo - pitch) / 12.0
        range_cost = (d + 0.8 * d * d) * range_weight
    elif pitch > hi:
        d = (pitch - hi) / 12.0
        range_cost = (d + 0.8 * d * d) * range_weight
    else:
        range_cost = abs(pitch - center) / 12.0 * range_weight * 0.15

    continuity = abs(pitch - state.last_pitch[voice]) / 12.0 * continuity_weight

    overlap = max(0.0, state.last_end[voice] - note.onset)
    overlap_cost = min(overlap, 1.5) * overlap_weight

    crossing = 0.0
    for other in range(n):
        if other == voice:
            continue
        other_pitch = state.last_pitch[other]
        if other < voice and pitch < other_pitch - 1.5:
            crossing += (other_pitch - pitch) / 12.0 * crossing_weight
        if other > voice and pitch > other_pitch + 1.5:
            crossing += (pitch - other_pitch) / 12.0 * crossing_weight

    closest = min(abs(pitch - state.last_pitch[i]) for i in range(n) if i != voice)
    spacing_cost = max(0.0, 3.0 - closest) / 12.0 * spacing_weight

    duration = max(0.05, note.offset - note.onset)
    bonus = -math.log(max(note.confidence, 1e-3)) * 0.12 - min(duration, 1.0) * 0.04

    return range_cost + continuity + overlap_cost + crossing + spacing_cost + bonus


def _normalize_notes(notes: Sequence[Note], preset: VoicePreset, merge_gap: float = 0.12) -> List[Note]:
    result: List[Note] = []
    for voice in range(preset.count):
        group = sorted(
            [n for n in notes if n.voice == voice],
            key=lambda n: (n.onset, n.offset, n.pitch),
        )
        cleaned: List[Note] = []
        for note in group:
            current = replace(note)
            if cleaned:
                prev = cleaned[-1]
                if prev.offset > current.onset + 0.02:
                    prev.offset = current.onset
                    if prev.offset - prev.onset < 0.05:
                        cleaned.pop()
                        if cleaned:
                            prev = cleaned[-1]
                            if prev.offset > current.onset + 0.02:
                                prev.offset = current.onset
                if cleaned and cleaned[-1].pitch == current.pitch and (
                    current.onset - cleaned[-1].offset <= merge_gap
                ):
                    cleaned[-1].offset = max(cleaned[-1].offset, current.offset)
                    cleaned[-1].confidence = max(cleaned[-1].confidence, current.confidence)
                    continue
            if current.offset > current.onset + 0.02:
                cleaned.append(current)
        result.extend(cleaned)
    return sorted(result, key=lambda n: (n.voice, n.onset, n.pitch))


def quantize_notes(notes: Sequence[Note], bpm: float = 120.0, subdivisions: int = 4) -> List[Note]:
    """按节拍网格量化音符起点与终点，然后重新整理各声部。"""
    bpm = float(bpm) if bpm > 0 else 120.0
    subdivisions = max(1, int(subdivisions))
    grid = 60.0 / bpm / subdivisions

    quantized: List[Note] = []
    for note in notes:
        onset = round(note.onset / grid) * grid
        raw_end = round(note.offset / grid) * grid
        offset = max(onset + grid, raw_end)
        quantized.append(replace(note, onset=onset, offset=offset))

    # 量化后可能出现同一声部相邻同音，做一次合并与裁切。
    count = max((n.voice for n in quantized), default=0) + 1
    dummy = VoicePreset(
        "quantized",
        [f"V{i + 1}" for i in range(count)],
        [0] * count,
        [127] * count,
    )
    return _normalize_notes(quantized, dummy)


def assign_voices(
    notes: Sequence[Note],
    preset: VoicePreset,
    beam_width: int = 48,
    range_weight: float = 3.5,
    continuity_weight: float = 0.9,
    crossing_weight: float = 1.1,
    overlap_weight: float = 5.0,
    spacing_weight: float = 0.6,
) -> List[Note]:
    """用 beam search 把复音音符分配到有序声部。声部索引 0 为最低声部。"""
    if not notes:
        return []

    ordered = sorted(notes, key=lambda n: (n.onset, n.pitch))
    n = preset.count
    centers = tuple(preset.centers)
    initial = _State(
        last_end=tuple([-1e9] * n),
        last_pitch=centers,
        cost=0.0,
        path=tuple(),
    )
    beam = [initial]

    for note in ordered:
        candidates: List[_State] = []
        for state in beam:
            for voice in range(n):
                cost = state.cost + _voice_cost(
                    note,
                    voice,
                    state,
                    preset,
                    range_weight,
                    continuity_weight,
                    crossing_weight,
                    overlap_weight,
                    spacing_weight,
                )
                new_end = list(state.last_end)
                new_pitch = list(state.last_pitch)
                new_end[voice] = note.offset
                new_pitch[voice] = float(note.pitch)
                candidates.append(
                    _State(
                        last_end=tuple(new_end),
                        last_pitch=tuple(new_pitch),
                        cost=cost,
                        path=state.path + (voice,),
                    )
                )
        candidates.sort(key=lambda s: s.cost)
        beam = candidates[: max(1, beam_width)]

    best = beam[0]
    assigned = [replace(note, voice=v) for note, v in zip(ordered, best.path)]
    return _normalize_notes(assigned, preset)


def quantize_notes(notes: Sequence[Note], bpm: float, subdivisions: int = 4) -> List[Note]:
    """按 BPM 与每拍细分网格量化音符起始和结束。"""
    if bpm <= 0:
        return list(notes)
    grid = 60.0 / float(bpm) / max(1, int(subdivisions))
    quantized = []
    for note in notes:
        start = round(note.onset / grid) * grid
        end = max(start + grid * 0.5, round(note.offset / grid) * grid)
        quantized.append(replace(note, onset=start, offset=end))
    return quantized
