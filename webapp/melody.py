"""旋律整理、歌词对齐、简谱转换。

把 Basic Pitch 的复音音符整理成一条可演唱的主旋律，
再把歌词逐字对齐到音符，并生成简谱显示所需的数据。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from choirvoice.voices import Note

# 大调音级到简谱数字的半音映射
_MAJOR_STEPS = {0: "1", 2: "2", 4: "3", 5: "4", 7: "5", 9: "6", 11: "7"}
_ACCIDENTALS = {1: "#1", 3: "b3", 6: "#4", 8: "b6", 10: "b7"}
_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


@dataclass
class MelodyNote:
    onset: float
    offset: float
    pitch: int
    confidence: float = 1.0
    lyric: str = ""
    jianpu: str = ""
    octave: int = 0
    duration_beats: float = 1.0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "onset": round(self.onset, 3),
            "offset": round(self.offset, 3),
            "pitch": self.pitch,
            "confidence": round(self.confidence, 3),
            "lyric": self.lyric,
            "jianpu": self.jianpu,
            "octave": self.octave,
            "duration_beats": round(self.duration_beats, 2),
        }


def infer_key(notes: Sequence[Note]) -> int:
    """根据音符出现频次推断主音（返回 0-11，0=C）。"""
    counts = [0] * 12
    for n in notes:
        counts[n.pitch % 12] += 1
    if not any(counts):
        return 0
    # 大调音阶权重，优先落在音阶内的主音
    best, best_score = 0, -1.0
    for tonic in range(12):
        score = 0.0
        for pc, cnt in enumerate(counts):
            interval = (pc - tonic) % 12
            if interval in _MAJOR_STEPS:
                score += cnt * 1.0
            elif interval in (1, 3, 6, 8, 10):
                score += cnt * 0.4
            else:
                score += cnt * 0.1
        if score > best_score:
            best, best_score = tonic, score
    return best


def key_name(tonic: int) -> str:
    return _NOTE_NAMES[tonic % 12]


def extract_melody(
    notes: Sequence[Note],
    bpm: float = 120.0,
    max_polyphony_gap: float = 0.06,
) -> List[MelodyNote]:
    """从复音音符中整理出单条主旋律。

    同一时刻（onset 接近）的多个音符只保留一个：优先音高最高且置信度高的，
    通常对应演唱/演奏的主旋律。相邻音符间没有音符的空隙并入前一个音符时值，
    使音符序列连续，便于五线谱游标与播放时间一一对应。
    """
    ordered = sorted(notes, key=lambda n: (n.onset, -n.pitch))
    if not ordered:
        return []

    # 按 onset 聚类，每个时刻保留旋律候选
    clusters: List[List[Note]] = []
    for n in ordered:
        if clusters and abs(n.onset - clusters[-1][0].onset) <= max_polyphony_gap:
            clusters[-1].append(n)
        else:
            clusters.append([n])

    picked: List[Note] = []
    for group in clusters:
        # 主旋律通常是最高音，置信度作为次要权重
        best = max(group, key=lambda n: (n.pitch * 0.6 + n.confidence * 12))
        picked.append(best)

    melody: List[MelodyNote] = []
    for i, n in enumerate(picked):
        # 时值延伸到下一个音符起点（把中间休止并入），最后一个用自身时值
        if i + 1 < len(picked):
            end = picked[i + 1].onset
        else:
            end = n.offset
        end = max(end, n.onset + 0.08)
        beats = max(0.125, (end - n.onset) * bpm / 60.0)
        melody.append(
            MelodyNote(
                onset=n.onset,
                offset=end,
                pitch=n.pitch,
                confidence=n.confidence,
                duration_beats=beats,
            )
        )
    return melody


def clean_lyrics(text: str) -> List[str]:
    """把歌词文本拆成逐字/逐词单元，去掉标点与空白。"""
    if not text:
        return []
    text = re.sub(r"\[[^\]]*\]", "", text)  # 去掉 LRC 时间标签
    text = re.sub(r"[，。！？、；：,.!?;:~\-—\s]", "", text)
    return [c for c in text if c.strip()]


def align_lyrics(melody: List[MelodyNote], lyric_text: str) -> List[MelodyNote]:
    """把歌词逐字对齐到音符。字数不足时循环填充，多余时截断。"""
    chars = clean_lyrics(lyric_text)
    if not melody or not chars:
        return melody
    for i, note in enumerate(melody):
        note.lyric = chars[i % len(chars)]
    return melody


def jianpu_digits(pitch: int, tonic: int) -> tuple[str, int]:
    """返回简谱数字（含升降号）与八度偏移（0=中音区）。"""
    relative = pitch - tonic
    semitone = relative % 12
    octave = relative // 12
    digit = _MAJOR_STEPS.get(semitone) or _ACCIDENTALS.get(semitone, "1")
    return digit, octave


def apply_jianpu(melody: List[MelodyNote], tonic: int) -> List[MelodyNote]:
    if not melody:
        return melody
    # 以旋律中出现最多的音区作为简谱中音区（不加点的 1-7）
    from collections import Counter

    octaves = [n.pitch // 12 for n in melody]
    mid_oct = Counter(octaves).most_common(1)[0][0]
    for note in melody:
        digit, _ = jianpu_digits(note.pitch, tonic)
        note.jianpu = digit
        # 相对中音区的八度，用于画上下方的点（通常 -1 / 0 / 1）
        note.octave = note.pitch // 12 - mid_oct
    return melody


def estimate_bpm(notes: Sequence[Note], default: float = 120.0) -> float:
    """根据相邻音符 onset 间隔估计 BPM。"""
    if len(notes) < 4:
        return default
    onsets = sorted({round(n.onset, 3) for n in notes})
    deltas = [b - a for a, b in zip(onsets, onsets[1:]) if 0.08 < b - a < 1.5]
    if not deltas:
        return default
    deltas.sort()
    median = deltas[len(deltas) // 2]
    bpm = 60.0 / median
    # 起音间隔受复音 onset 抖动影响很大（Jambo 实测自动估 108、标准谱为 120），
    # 只给整数结果，避免虚假精度；已知曲目速度请在界面手动填写。
    while bpm < 70:
        bpm *= 2
    while bpm > 180:
        bpm /= 2
    return float(round(bpm))
