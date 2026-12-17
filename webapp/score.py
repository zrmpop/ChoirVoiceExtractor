"""多声部合唱谱编排核心。

把 Basic Pitch 的复音音符分配到 S/A/B（或 SATB 等）声部，
再按 BPM 网格量化、严格分小节，产出：
- 多 part MusicXML（供 OSMD 渲染总谱）
- 分声部简谱数据（供前端渲染与 A4 打印）
- 扁平音符表（供播放同步高亮）
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence


def _use_fresh_voices_from_bundle() -> None:
    """让打包版也使用磁盘上最新版的 choirvoice.voices。

    PyInstaller 会把 choirvoice.* 编进可执行文件内的 PYZ 归档，frozen
    importer 优先加载归档里的字节码；因此打包后同步到 Resources/、Frameworks/
    的新版 .py 并不会被 import 到。score.py 本身不在 PYZ 里（磁盘加载），
    于是它就成了唯一可靠的注入点：在 frozen 环境下显式从磁盘源码重新加载
    voices 模块并覆盖 sys.modules，保证编排层与源码仓库一致。
    """
    import importlib.util
    import sys
    from pathlib import Path

    if not getattr(sys, "frozen", False):
        return
    here = Path(__file__).resolve()
    bundle = Path(getattr(sys, "_MEIPASS", ""))
    candidates = (
        here.parent.parent / "choirvoice" / "voices.py",
        bundle / "choirvoice" / "voices.py",
    )
    for path in candidates:
        if not path.is_file():
            continue
        spec = importlib.util.spec_from_file_location("choirvoice.voices", str(path))
        if spec is None or spec.loader is None:
            continue
        previous = sys.modules.get("choirvoice.voices")
        module = importlib.util.module_from_spec(spec)
        sys.modules["choirvoice.voices"] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            if previous is not None:
                sys.modules["choirvoice.voices"] = previous
            continue
        pkg = sys.modules.get("choirvoice")
        if pkg is not None:
            pkg.voices = module
        return


_use_fresh_voices_from_bundle()

from choirvoice.voices import Note, assign_voices, clean_raw_notes, get_preset, quantize_notes

_MAJOR_STEPS = {0: "1", 2: "2", 4: "3", 5: "4", 7: "5", 9: "6", 11: "7"}
_ACCIDENTALS = {1: "#1", 3: "b3", 6: "#4", 8: "b6", 10: "b7"}
_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
# 大调主音 → MusicXML 调号升降号数（五度圈）
_KEY_FIFTHS = {0: 0, 1: 7, 2: 2, 3: -5, 4: 4, 5: -1, 6: 6, 7: 1, 8: -4, 9: 3, 10: -2, 11: 5}
# 可记谱的标准时值（含附点）；用于把量化结果吸附成真实乐谱会写出的时值
_STANDARD_BEATS = (0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0)


@dataclass
class ScoreNote:
    onset: float
    offset: float
    pitch: int
    voice: int
    index: int = -1
    measure: int = 1
    beat: float = 0.0
    duration_beats: float = 1.0
    is_rest: bool = False
    lyric: str = ""
    jianpu: str = ""
    octave: int = 0
    confidence: float = 1.0       # Basic Pitch 原始音符置信度，供前端「AI 校对」标注

    def as_dict(self) -> Dict[str, Any]:
        return {
            "onset": round(self.onset, 3),
            "offset": round(self.offset, 3),
            "pitch": self.pitch,
            "voice": self.voice,
            "index": self.index,
            "measure": self.measure,
            "beat": round(self.beat, 3),
            "duration_beats": round(self.duration_beats, 3),
            "is_rest": self.is_rest,
            "lyric": self.lyric,
            "jianpu": self.jianpu,
            "octave": self.octave,
            "confidence": round(self.confidence, 4),
        }


@dataclass
class Part:
    label: str
    voice: int
    clef: str = "G"
    measures: List[List[ScoreNote]] = field(default_factory=list)


@dataclass
class Score:
    parts: List[Part]
    notes: List[ScoreNote]          # 不含休止符，全局 index 连续
    bpm: float
    tonic: int
    fifths: int
    measures: int
    beats_per_measure: int
    preset: str
    duration: float

    @property
    def display_parts(self) -> List[Part]:
        """合唱总谱标准行序：高声部在上（S/A/B），内部 voice 索引仍为低→高。

        标准混声合唱总谱（如 Jambo SAB）从上到下依次为 Soprano / Alto / Bass，
        而 beam search 的声部索引 0 表示最低声部，故只在展示/导出层反转。
        """
        return sorted(self.parts, key=lambda p: -p.voice)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "parts": [
                {
                    "label": p.label,
                    "voice": p.voice,
                    "clef": p.clef,
                    "measures": [[n.as_dict() for n in m] for m in p.measures],
                }
                for p in self.display_parts
            ],
            "notes": [n.as_dict() for n in self.notes],
            "bpm": self.bpm,
            "key": self.tonic,
            "key_name": _NOTE_NAMES[self.tonic % 12],
            "fifths": self.fifths,
            "measures": self.measures,
            "beats_per_measure": self.beats_per_measure,
            "preset": self.preset,
            "duration": round(self.duration, 2),
        }


def clean_lyrics(text: str) -> List[str]:
    if not text:
        return []
    text = re.sub(r"\[[^\]]*\]", "", text)
    text = re.sub(r"[，。！？、；：,.!?;:~\-—\s]", "", text)
    return [c for c in text if c.strip()]


def align_timed_lyrics(
    moments: Sequence[float],
    timed: Sequence[Dict[str, Any]],
    grid: float,
    tolerance: float = 0.9,
) -> Dict[int, str]:
    """把语音识别的逐字时间戳贴到「有音符起始」的时刻上。

    识别出的字只使用一次，就近吸附到最近的空闲音符时刻；超出容差的丢弃。
    与手动粘贴的循环填充不同，这里绝不凭空重复歌词，识别到几分就显示几分。
    返回 {量化网格 index: 字}。
    """
    from lyrics import timed_chars

    chars = timed_chars(timed)
    if not chars or not moments:
        return {}
    ms = sorted(float(m) for m in moments)
    used: set = set()
    out: Dict[int, str] = {}
    for t, ch in chars:
        best_j, best_d = None, 1e9
        # moments 有序，扫描到明显超过 t 就可以停
        for j, m in enumerate(ms):
            if j in used:
                continue
            d = abs(m - t)
            if d < best_d:
                best_j, best_d = j, d
            if m > t + tolerance:
                break
        if best_j is not None and best_d <= tolerance:
            used.add(best_j)
            out[int(round(ms[best_j] / grid))] = ch
    return out


def jianpu_digit(pitch: int, tonic: int) -> str:
    relative = (pitch - tonic) % 12
    return _MAJOR_STEPS.get(relative) or _ACCIDENTALS.get(relative, "1")


def _clef_for(label: str) -> str:
    l = label.lower()
    if "bass" in l:
        return "F"
    return "G"


def build_score(
    raw_notes: Sequence[Note],
    bpm: float,
    tonic: int,
    voices: int = 3,
    preset: str = "sab",
    lyrics_text: str = "",
    beats_per_measure: int = 4,
    subdivisions: int = 4,
    octave_correction: bool = False,
    octave_weight: float = 0.6,
    solo_bonus: float = 0.8,
    octave_dedup: bool = False,
    merge_gap: float = 0.0,
    lyric_timed: Optional[Sequence[Dict[str, Any]]] = None,
) -> Score:
    """复音音符 → 多声部 → 网格量化 → 分小节编排。"""
    vp = get_preset(preset, voices)
    raw = clean_raw_notes(raw_notes, bpm, octave_dedup=octave_dedup, merge_gap=merge_gap)
    assigned = assign_voices(
        raw, vp,
        octave_correction=octave_correction,
        octave_weight=octave_weight,
        solo_bonus=solo_bonus,
    )
    assigned = quantize_notes(assigned, bpm, subdivisions=subdivisions)

    grid = 60.0 / max(bpm, 1.0) / subdivisions      # 一个十六分音符的秒数
    measure_len = beats_per_measure * subdivisions * grid
    # 只编排到最后一个真实音符所在小节，裁掉尾部纯休止小节（否则会多出空白打印页）
    last_onset = max((n.onset for n in assigned), default=0.0)
    n_measures = max(1, int(math.floor(last_onset / measure_len)) + 1)

    # 每个声部：按小节网格生成音符与休止符事件，保证每小节严格填满
    parts: List[Part] = []
    all_events: List[ScoreNote] = []
    for voice in range(voices):
        group = sorted(
            [n for n in assigned if n.voice == voice],
            key=lambda n: (n.onset, n.offset, n.pitch),
        )
        # 同一声部内裁掉重叠、合并紧邻同音
        cleaned: List[Note] = []
        for n in group:
            cur = Note(n.onset, n.offset, n.pitch, n.velocity, n.confidence, n.voice)
            if cleaned:
                prev = cleaned[-1]
                if prev.offset > cur.onset + 1e-6:
                    prev.offset = cur.onset
                    if prev.offset - prev.onset < grid * 0.4:
                        cleaned.pop()
                if cleaned and cleaned[-1].pitch == cur.pitch and cur.onset - cleaned[-1].offset <= grid * 1.02:
                    cleaned[-1].offset = max(cleaned[-1].offset, cur.offset)
                    continue
            if cur.offset > cur.onset + grid * 0.4:
                cleaned.append(cur)

        part = Part(label=vp.labels[voice], voice=voice, clef=_clef_for(vp.labels[voice]))
        for m in range(1, n_measures + 1):
            t0 = (m - 1) * measure_len
            t1 = m * measure_len
            # 落在小节内、按网格对齐的音符
            in_measure = [n for n in cleaned if t0 - 1e-6 <= n.onset < t1 - 1e-6]
            starts = {int(round((n.onset - t0) / grid)): n for n in in_measure}
            events: List[ScoreNote] = []
            g = 0
            while g < beats_per_measure * subdivisions:
                if g in starts:
                    n = starts[g]
                    # 时值延伸到下一个音符起点或自身终点，且不超过小节末
                    next_g = min(
                        [k for k in starts if k > g] + [beats_per_measure * subdivisions]
                    )
                    end_grid = min(
                        next_g,
                        int(round((n.offset - t0) / grid)),
                    )
                    end_grid = max(g + 1, min(end_grid, beats_per_measure * subdivisions))
                    # 吸附到标准记谱时值：标准乐谱不会写 1.25/1.75/2.25/3.5 拍的音符，
                    # 余下的零头由休止符吸收，仍保持每小节严格 4 拍。
                    span = end_grid - g
                    allowed = [int(round(v * subdivisions)) for v in _STANDARD_BEATS]
                    end_grid = g + max([a for a in allowed if a <= span], default=1)
                    beats = (end_grid - g) / subdivisions
                    ev = ScoreNote(
                        onset=t0 + g * grid,
                        offset=t0 + end_grid * grid,
                        pitch=n.pitch,
                        voice=voice,
                        measure=m,
                        beat=g / subdivisions,
                        duration_beats=beats,
                        confidence=n.confidence,
                    )
                    events.append(ev)
                    all_events.append(ev)
                    g = end_grid
                else:
                    # 合并连续休止
                    next_g = min(
                        [k for k in starts if k > g] + [beats_per_measure * subdivisions]
                    )
                    beats = (next_g - g) / subdivisions
                    events.append(
                        ScoreNote(
                            onset=t0 + g * grid,
                            offset=t0 + next_g * grid,
                            pitch=0,
                            voice=voice,
                            measure=m,
                            beat=g / subdivisions,
                            duration_beats=beats,
                            is_rest=True,
                        )
                    )
                    g = next_g
            part.measures.append(events)
        parts.append(part)

    # 全局 index（仅真实音符），按时间排序，供播放同步与 MusicXML note-id
    real = sorted([e for e in all_events if not e.is_rest], key=lambda e: (e.onset, e.voice))
    for i, e in enumerate(real):
        e.index = i

    # 歌词：手动粘贴 → 按唯一音符起始时刻循环填充；自动识别 → 按逐字时间戳就近吸附
    chars = clean_lyrics(lyrics_text)
    if lyric_timed:
        moments_sec = sorted({round(e.onset / grid) * grid for e in real})
        word_at = align_timed_lyrics(moments_sec, lyric_timed, grid)
        for e in real:
            e.lyric = word_at.get(round(e.onset / grid), "")
    elif chars:
        moments = sorted({round(e.onset / grid) for e in real})
        word_at = {moment: chars[j % len(chars)] for j, moment in enumerate(moments)}
        for e in real:
            e.lyric = word_at.get(round(e.onset / grid), "")

    # 简谱数字与八度点：以各声部自身中位八度作为中音区
    for part in parts:
        pitches = [n.pitch for m in part.measures for n in m if not n.is_rest]
        if not pitches:
            continue
        octs = sorted(p // 12 for p in pitches)
        mid = octs[len(octs) // 2]
        for measure in part.measures:
            for n in measure:
                if n.is_rest:
                    n.jianpu = "0"
                    continue
                n.jianpu = jianpu_digit(n.pitch, tonic)
                n.octave = n.pitch // 12 - mid

    duration = n_measures * measure_len
    return Score(
        parts=parts,
        notes=real,
        bpm=bpm,
        tonic=tonic,
        fifths=_KEY_FIFTHS.get(tonic % 12, 0),
        measures=n_measures,
        beats_per_measure=beats_per_measure,
        preset=vp.key,
        duration=duration,
    )


def _duration_type(beats: float) -> tuple[str, int]:
    """拍数 → MusicXML type / dots，取最接近的标准时值。"""
    targets = [
        (4.0, "whole", 0), (3.0, "half", 1), (2.0, "half", 0),
        (1.5, "quarter", 1), (1.0, "quarter", 0), (0.75, "eighth", 1),
        (0.5, "eighth", 0), (0.375, "16th", 1), (0.25, "16th", 0),
        (0.125, "32nd", 0),
    ]
    t = min(targets, key=lambda x: abs(x[0] - beats))
    return t[1], t[2]


def _pitch_parts(pitch: int) -> tuple[str, int, int]:
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    step = names[pitch % 12]
    alter = 1 if "#" in step else 0
    return step[0], alter, pitch // 12 - 1


def export_musicxml(score: Score, output_path: str, title: str = "扒谱结果") -> str:
    """生成多 part 合唱总谱 MusicXML：严格小节、含休止符、调号、歌词与 note-id。"""
    import html
    from pathlib import Path

    div = 480
    lines: List[str] = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">',
        '<score-partwise version="4.0">',
        "  <work><work-title>" + html.escape(title) + "</work-title></work>",
        "  <part-list>",
    ]
    # 合唱总谱：用方括号把各声部连成一组；行序按标准总谱 S/A/B（高→低）
    lines.append('    <part-group number="1" type="start"><group-symbol>bracket</group-symbol><group-barline>yes</group-barline></part-group>')
    for i, part in enumerate(score.display_parts, 1):
        lines.append(
            f'    <score-part id="P{i}"><part-name>{html.escape(part.label)}</part-name>'
            f'<part-abbreviation>{html.escape(part.label[:1])}</part-abbreviation></score-part>'
        )
    lines.append('    <part-group number="1" type="stop"/>')
    lines.append("  </part-list>")

    for i, part in enumerate(score.display_parts, 1):
        lines.append(f'  <part id="P{i}">')
        for m_idx, measure in enumerate(part.measures, 1):
            lines.append(f'    <measure number="{m_idx}">')
            if m_idx == 1:
                lines += [
                    "      <attributes>",
                    f"        <divisions>{div}</divisions>",
                    f"        <key><fifths>{score.fifths}</fifths></key>",
                    f"        <time><beats>{score.beats_per_measure}</beats><beat-type>4</beat-type></time>",
                ]
                if part.clef == "F":
                    lines.append("        <clef><sign>F</sign><line>4</line></clef>")
                else:
                    lines.append("        <clef><sign>G</sign><line>2</line></clef>")
                lines.append("      </attributes>")
                lines.append(
                    '      <direction placement="above"><direction-type><metronome>'
                    f'<beat-unit>quarter</beat-unit><per-minute>{int(round(score.bpm))}</per-minute>'
                    f'</metronome></direction-type><sound tempo="{int(round(score.bpm))}"/></direction>'
                )
            for n in measure:
                duration = int(round(n.duration_beats * div))
                ntype, dots = _duration_type(n.duration_beats)
                if n.is_rest:
                    lines.append("      <note>")
                    lines.append("        <rest/>")
                    lines.append(f"        <duration>{duration}</duration>")
                    lines.append(f"        <type>{ntype}</type>")
                    for _ in range(dots):
                        lines.append("        <dot/>")
                    lines.append("      </note>")
                    continue
                step, alter, octave = _pitch_parts(n.pitch)
                lines.append(f'      <note id="n{n.index}">')
                lines.append(f"        <pitch><step>{step}</step>")
                if alter:
                    lines.append(f"          <alter>{alter}</alter>")
                lines.append(f"          <octave>{octave}</octave></pitch>")
                lines.append(f"        <duration>{duration}</duration>")
                lines.append(f"        <type>{ntype}</type>")
                for _ in range(dots):
                    lines.append("        <dot/>")
                if n.lyric:
                    lines.append(
                        f'        <lyric number="1"><syllabic>single</syllabic>'
                        f'<text>{html.escape(n.lyric)}</text></lyric>'
                    )
                lines.append("      </note>")
            lines.append("    </measure>")
        lines.append("  </part>")
    lines.append("</score-partwise>")

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8")
    return str(target)
