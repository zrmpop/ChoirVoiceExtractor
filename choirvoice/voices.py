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


def clean_raw_notes(
    notes: Sequence[Note],
    bpm: float = 120.0,
    octave_dedup: bool = False,
    merge_gap: float = 0.0,
) -> List[Note]:
    """Basic Pitch 原始复音音符的通用后处理（在声部分配之前）。

    - octave_dedup: 同一时刻（±60ms）出现相差 12/24 半音的音符时，低音是基频、
      高音多为泛音重复，保留低音。这正是复音转录典型的八度错误。实验显示它
      能小幅改善音符密度，但无法区分真实八度齐唱（Bass C3 + Tenor C4），
      有误删风险，默认关闭。
    - merge_gap: 同音高且起音间隔不超过该值（秒）的相邻碎片合并成一个长音，
      避免一个持续的合唱音被切成多个十六分音符。0 表示不合并（对照显示合并
      会让时值分布明显变差，故默认关闭）。
    """
    result = list(notes)
    if octave_dedup and result:
        result.sort(key=lambda n: (n.onset, n.pitch))
        keep: List[Note] = []
        for n in result:
            drop = False
            for prev in reversed(keep):
                if n.onset - prev.onset > 0.06:
                    break
                d = n.pitch - prev.pitch
                if d in (12, 24):
                    drop = True
                    break
            if not drop:
                keep.append(n)
        result = keep
    if merge_gap > 0 and result:
        grid = 60.0 / max(bpm, 1.0)
        cap = min(merge_gap, grid * 0.5)
        result.sort(key=lambda n: (n.pitch, n.onset))
        merged: List[Note] = []
        for n in result:
            if merged and merged[-1].pitch == n.pitch and n.onset - merged[-1].onset <= cap:
                prev = merged[-1]
                merged[-1] = replace(
                    prev,
                    offset=max(prev.offset, n.offset),
                    confidence=max(prev.confidence, n.confidence),
                )
                continue
            merged.append(replace(n))
        result = merged
    return sorted(result, key=lambda n: (n.onset, n.pitch))


_OCTAVE_SHIFTS = (0, -12, 12)


def _simultaneity(notes: Sequence[Note], window: float = 0.12) -> List[int]:
    """每个音符所在「同时发声」的音符数（含自身），用于识别单旋律段落。"""
    onsets = [n.onset for n in notes]
    counts: List[int] = []
    j = 0
    for i, t in enumerate(onsets):
        while j < len(onsets) and onsets[j] < t - window:
            j += 1
        k = j
        while k < len(onsets) and onsets[k] <= t + window:
            k += 1
        counts.append(k - j)
    return counts


def assign_voices(
    notes: Sequence[Note],
    preset: VoicePreset,
    beam_width: int = 48,
    range_weight: float = 3.5,
    continuity_weight: float = 0.9,
    crossing_weight: float = 1.1,
    overlap_weight: float = 5.0,
    spacing_weight: float = 0.6,
    octave_correction: bool = False,
    octave_weight: float = 0.6,
    solo_bonus: float = 0.8,
) -> List[Note]:
    """用 beam search 把复音音符分配到有序声部。声部索引 0 为最低声部。

    Basic Pitch 对低音常把基频识别成第一泛音（高八度）。因此提供实验开关
    octave_correction：把 ±12 半音作为候选一起参与声部竞争，并在单旋律段落
    给「最低声部 + 下移八度」一点先验。经《Jambo》标准谱量化对照，该策略
    并未提升音高准确率且使密度指标变差、beam 开销增为 3 倍，故默认关闭，
    仅保留为可复现实验入口。
    """
    if not notes:
        return []

    ordered = sorted(notes, key=lambda n: (n.onset, n.pitch))
    n = preset.count
    centers = tuple(preset.centers)
    shifts = _OCTAVE_SHIFTS if octave_correction else (0,)
    n_shift = len(shifts)
    simult = _simultaneity(ordered)
    initial = _State(
        last_end=tuple([-1e9] * n),
        last_pitch=centers,
        cost=0.0,
        path=tuple(),
    )
    beam = [initial]

    for idx, note in enumerate(ordered):
        solo = simult[idx] <= 1
        candidates: List[_State] = []
        for state in beam:
            for voice in range(n):
                for si, shift in enumerate(shifts):
                    cand = replace(note, pitch=note.pitch + shift) if shift else note
                    cost = state.cost + _voice_cost(
                        cand,
                        voice,
                        state,
                        preset,
                        range_weight,
                        continuity_weight,
                        crossing_weight,
                        overlap_weight,
                        spacing_weight,
                    )
                    if shift:
                        cost += octave_weight
                    # 单旋律段落：优先最低声部；若原音高偏高，允许下移八度进 Bass
                    if solo:
                        if voice == 0 and shift == -12:
                            cost -= solo_bonus
                        elif voice > 0:
                            cost += 0.25
                    new_end = list(state.last_end)
                    new_pitch = list(state.last_pitch)
                    new_end[voice] = note.offset
                    new_pitch[voice] = float(cand.pitch)
                    # path 编码声部与八度候选，便于回溯时重建音高
                    code = voice * n_shift + si
                    candidates.append(
                        _State(
                            last_end=tuple(new_end),
                            last_pitch=tuple(new_pitch),
                            cost=cost,
                            path=state.path + (code,),
                        )
                    )
        candidates.sort(key=lambda s: s.cost)
        beam = candidates[: max(1, beam_width)]

    best = beam[0]
    assigned: List[Note] = []
    for note, code in zip(ordered, best.path):
        voice, si = divmod(code, n_shift)
        assigned.append(replace(note, voice=voice, pitch=note.pitch + shifts[si]))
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
