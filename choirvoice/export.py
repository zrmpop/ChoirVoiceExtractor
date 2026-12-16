from __future__ import annotations

import csv
import logging
from pathlib import Path
from typing import Optional, Sequence

from .voices import Note, VoicePreset

LOGGER = logging.getLogger("choirvoice.export")

_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(pitch: int) -> str:
    return f"{_NOTE_NAMES[pitch % 12]}{pitch // 12 - 1}"


def _seconds_to_ticks(seconds: float, bpm: float, ticks_per_beat: int = 480) -> int:
    return int(round(seconds * ticks_per_beat * bpm / 60.0))


def export_midi(
    notes: Sequence[Note],
    preset: VoicePreset,
    output_path: str,
    bpm: float = 120.0,
) -> str:
    import mido

    bpm = float(bpm) if bpm > 0 else 120.0
    ticks_per_beat = 480
    midi = mido.MidiFile(type=1, ticks_per_beat=ticks_per_beat)

    tempo_track = mido.MidiTrack()
    tempo_track.append(mido.MetaMessage("track_name", name="Tempo", time=0))
    tempo_track.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0))
    tempo_track.append(
        mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0)
    )
    tempo_track.append(mido.MetaMessage("end_of_track", time=0))
    midi.tracks.append(tempo_track)

    for voice_index, label in enumerate(preset.labels):
        track = mido.MidiTrack()
        channel = voice_index % 16
        events = [
            (0, -3, mido.MetaMessage("track_name", name=label)),
            (0, -2, mido.Message("program_change", program=52, channel=channel)),
        ]
        voice_notes = sorted(
            [n for n in notes if n.voice == voice_index],
            key=lambda n: (n.onset, n.pitch),
        )
        for note in voice_notes:
            start = _seconds_to_ticks(note.onset, bpm, ticks_per_beat)
            end = max(start + 1, _seconds_to_ticks(note.offset, bpm, ticks_per_beat))
            velocity = int(round(20 + 100 * note.velocity))
            velocity = min(127, max(1, velocity))
            events.append(
                (start, 1, mido.Message("note_on", note=note.pitch, velocity=velocity, channel=channel))
            )
            events.append(
                (end, 0, mido.Message("note_off", note=note.pitch, velocity=0, channel=channel))
            )

        events.sort(key=lambda item: (item[0], item[1]))
        previous_tick = 0
        for tick, _priority, message in events:
            message.time = tick - previous_tick
            track.append(message)
            previous_tick = tick
        track.append(mido.MetaMessage("end_of_track", time=0))
        midi.tracks.append(track)

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    midi.save(str(target))
    return str(target)


def export_musicxml(
    notes: Sequence[Note],
    preset: VoicePreset,
    output_path: str,
    bpm: float = 120.0,
) -> Optional[str]:
    try:
        from music21 import instrument, meter, metadata as m21metadata, note as m21note, stream
    except ImportError:
        LOGGER.warning("未安装 music21，跳过 MusicXML 导出。")
        return None

    bpm = float(bpm) if bpm > 0 else 120.0

    def quarter_length(seconds: float) -> float:
        return max(0.0625, seconds * bpm / 60.0)

    score = stream.Score()
    score.metadata = score.metadata or m21metadata.Metadata()
    score.metadata.title = "ChoirVoiceExtractor 多声部初稿"

    for voice_index, label in enumerate(preset.labels):
        part = stream.Part(id=f"Voice{voice_index + 1}")
        part.partName = label
        vocal = instrument.Vocalist()
        vocal.partName = label
        part.insert(0, vocal)

        measure = stream.Measure(number=1)
        measure.insert(0, meter.TimeSignature("4/4"))
        voice_notes = sorted(
            [n for n in notes if n.voice == voice_index],
            key=lambda n: (n.onset, n.offset, n.pitch),
        )
        cursor = 0.0
        for item in voice_notes:
            gap = item.onset - cursor
            if gap > 0.03:
                measure.append(m21note.Rest(quarterLength=quarter_length(gap)))
            pitched = m21note.Note(int(item.pitch))
            pitched.quarterLength = quarter_length(item.offset - item.onset)
            measure.append(pitched)
            cursor = max(cursor, item.offset)
        part.append(measure)
        score.append(part)

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    score.write("musicxml", fp=str(target))
    return str(target)


def export_csv(notes: Sequence[Note], preset: VoicePreset, output_path: str) -> str:
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["voice", "voice_name", "onset_sec", "offset_sec", "pitch", "note", "velocity", "confidence"]
        )
        for item in sorted(notes, key=lambda n: (n.voice, n.onset, n.pitch)):
            writer.writerow(
                [
                    item.voice + 1,
                    preset.labels[item.voice],
                    f"{item.onset:.3f}",
                    f"{item.offset:.3f}",
                    item.pitch,
                    note_name(item.pitch),
                    f"{item.velocity:.3f}",
                    f"{item.confidence:.3f}",
                ]
            )
    return str(target)


def export_piano_roll(
    notes: Sequence[Note],
    preset: VoicePreset,
    output_path: str,
) -> Optional[str]:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        LOGGER.warning("未安装 matplotlib，跳过可视化导出。")
        return None

    colors = ["#2b6cb0", "#2f855a", "#b7791f", "#c05621"]
    figure, axis = plt.subplots(figsize=(12, 6))
    for voice_index in range(preset.count):
        group = [n for n in notes if n.voice == voice_index]
        if not group:
            continue
        axis.hlines(
            [n.pitch for n in group],
            [n.onset for n in group],
            [n.offset for n in group],
            colors=colors[voice_index % len(colors)],
            linewidth=6,
            label=preset.labels[voice_index],
        )
    axis.set_xlabel("Time (s)")
    axis.set_ylabel("MIDI pitch")
    axis.set_title("ChoirVoiceExtractor - voice assignment")
    axis.grid(True, alpha=0.25)
    axis.legend(loc="best")
    figure.tight_layout()

    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(str(target), dpi=150)
    plt.close(figure)
    return str(target)
