"""生成带歌词与同步标记的单声部 MusicXML，供前端 OSMD 渲染五线谱。

每个音符携带 <lyric> 与一个 note-id，前端用 note-id 把播放时间与五线谱音符对应起来。
"""
from __future__ import annotations

import html
import math
from pathlib import Path
from typing import List

from melody import MelodyNote


def _duration_type(beats: float) -> tuple[str, int, bool]:
    """把拍数量化为 MusicXML 的 type / dots。返回 (type, dots, 是否附点)。"""
    # 量化到 2 的幂 + 附点
    targets = [
        (4.0, "whole", 0),
        (3.0, "half", 1),
        (2.0, "half", 0),
        (1.5, "quarter", 1),
        (1.0, "quarter", 0),
        (0.75, "eighth", 1),
        (0.5, "eighth", 0),
        (0.375, "16th", 1),
        (0.25, "16th", 0),
        (0.125, "32nd", 0),
    ]
    best = min(targets, key=lambda t: abs(math.log2(max(beats, 0.01) / t[0])))
    return best[1], best[2], best[2] > 0


def _pitch_parts(pitch: int) -> tuple[str, int, int]:
    names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
    step = names[pitch % 12]
    alter = 1 if "#" in step else 0
    step = step[0]
    octave = pitch // 12 - 1
    return step, alter, octave


def export_musicxml_with_lyrics(
    melody: List[MelodyNote],
    output_path: str,
    bpm: float = 120.0,
    title: str = "扒谱结果",
    beats_per_measure: int = 4,
) -> str:
    """生成单声部、分小节、带歌词与 note-id 的 MusicXML。"""
    part_lines: List[str] = []
    measure_number = 1
    beat_in_measure = 0.0

    part_lines.append('  <part id="P1">')
    part_lines.append('    <measure number="1">')
    part_lines.append("      <attributes>")
    part_lines.append("        <divisions>480</divisions>")
    part_lines.append(f"        <key><fifths>0</fifths></key>")
    part_lines.append(f"        <time><beats>{beats_per_measure}</beats><beat-type>4</beat-type></time>")
    part_lines.append("        <clef><sign>G</sign><line>2</line></clef>")
    part_lines.append("      </attributes>")
    part_lines.append(f'      <direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>{int(round(bpm))}</per-minute></metronome></direction-type><sound tempo="{int(round(bpm))}"/></direction>')

    divisions = 480
    for idx, note in enumerate(melody):
        # 小节换行：在小节已满且不是第一个音时开新小节
        if beat_in_measure >= beats_per_measure - 0.01:
            measure_number += 1
            beat_in_measure = 0.0
            part_lines.append("    </measure>")
            part_lines.append(f'    <measure number="{measure_number}">')

        step, alter, octave = _pitch_parts(note.pitch)
        ntype, dots, _ = _duration_type(note.duration_beats)
        duration = int(round(note.duration_beats * divisions))
        # 校正到小节剩余空间，避免超过拍号
        remaining = (beats_per_measure - beat_in_measure) * divisions
        if duration > remaining:
            duration = max(1, int(remaining))

        part_lines.append(f'      <note id="n{idx}">')
        part_lines.append(f"        <pitch><step>{step}</step>")
        if alter:
            part_lines.append(f"          <alter>{alter}</alter>")
        part_lines.append(f"          <octave>{octave}</octave></pitch>")
        part_lines.append(f"        <duration>{duration}</duration>")
        part_lines.append(f"        <type>{ntype}</type>")
        for _ in range(dots):
            part_lines.append("        <dot/>")
        if note.lyric:
            safe = html.escape(note.lyric)
            part_lines.append(f'        <lyric number="1"><syllabic>single</syllabic><text>{safe}</text></lyric>')
        part_lines.append("      </note>")
        beat_in_measure += duration / divisions

    part_lines.append("    </measure>")
    part_lines.append("  </part>")

    xml = "\n".join(
        [
            '<?xml version="1.0" encoding="utf-8"?>',
            '<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">',
            "<score-partwise version=\"4.0\">",
            "  <work><work-title>" + html.escape(title) + "</work-title></work>",
            '  <identification><creator type="composer">自动扒谱</creator></identification>',
            "  <part-list>",
            '    <score-part id="P1"><part-name>旋律</part-name><part-abbreviation>旋律</part-abbreviation></score-part>',
            "  </part-list>",
            *part_lines,
            "</score-partwise>",
        ]
    )
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(xml, encoding="utf-8")
    return str(target)
