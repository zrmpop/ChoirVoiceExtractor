from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence

from .voices import Note

LOGGER = logging.getLogger("choirvoice.transcribe")


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _note_events_to_notes(note_events: Sequence[Any]) -> List[Note]:
    notes: List[Note] = []
    for event in note_events:
        if isinstance(event, dict):
            start = _to_float(event.get("start_time", event.get("onset", 0.0)))
            end = _to_float(event.get("end_time", event.get("offset", 0.0)))
            pitch = int(round(_to_float(event.get("pitch", 60), 60)))
            velocity = _to_float(event.get("velocity", 0.8), 0.8)
            confidence = _to_float(event.get("confidence", 1.0), 1.0)
        elif isinstance(event, (tuple, list)) and len(event) >= 4:
            # basic-pitch 0.4.x: (onset, offset, pitch, confidence, contour)
            start = _to_float(event[0])
            end = _to_float(event[1])
            pitch = int(round(_to_float(event[2], 60)))
            velocity = 0.8
            confidence = _to_float(event[3], 1.0)
        else:
            start = _to_float(getattr(event, "start_time", getattr(event, "onset", 0.0)))
            end = _to_float(getattr(event, "end_time", getattr(event, "offset", 0.0)))
            pitch = int(round(_to_float(getattr(event, "pitch", 60), 60)))
            velocity = _to_float(getattr(event, "velocity", 0.8), 0.8)
            confidence = _to_float(getattr(event, "confidence", 1.0), 1.0)

        if velocity > 1.0:
            velocity = velocity / 127.0
        velocity = min(1.0, max(0.05, velocity))
        confidence = min(1.0, max(1e-3, confidence))
        if end <= start + 0.02:
            continue
        notes.append(
            Note(
                onset=start,
                offset=end,
                pitch=pitch,
                velocity=velocity,
                confidence=confidence,
            )
        )
    return notes


def _pretty_midi_to_notes(midi_data: Any) -> List[Note]:
    notes: List[Note] = []
    try:
        instruments = midi_data.instruments
    except AttributeError:
        return notes
    for instrument in instruments:
        for item in getattr(instrument, "notes", []):
            start = _to_float(getattr(item, "start", 0.0))
            end = _to_float(getattr(item, "end", 0.0))
            pitch = int(round(_to_float(getattr(item, "pitch", 60), 60)))
            velocity = _to_float(getattr(item, "velocity", 100), 100) / 127.0
            if end > start + 0.02:
                notes.append(
                    Note(
                        onset=start,
                        offset=end,
                        pitch=pitch,
                        velocity=min(1.0, max(0.05, velocity)),
                        confidence=1.0,
                    )
                )
    return notes


def transcribe_basic_pitch(
    audio_path: str,
    onset_threshold: float = 0.5,
    frame_threshold: float = 0.3,
    min_note_ms: int = 100,
    melodia_trick: bool = False,
    min_frequency: float = 65.0,
    max_frequency: float = 1100.0,
) -> List[Note]:
    """用本地 Basic Pitch 模型把音频转成音符事件。"""
    try:
        from basic_pitch.inference import predict
    except ImportError as exc:
        raise RuntimeError(
            "未安装 basic-pitch。请先运行：.venv/bin/pip install -r requirements.txt"
        ) from exc

    kwargs: Dict[str, Any] = {
        "onset_threshold": float(onset_threshold),
        "frame_threshold": float(frame_threshold),
        "minimum_note_length": int(min_note_ms),
        "minimum_frequency": float(min_frequency),
        "maximum_frequency": float(max_frequency),
        "melodia_trick": bool(melodia_trick),
        "midi_tempo": 120,
    }
    try:
        _model_output, midi_data, note_events = predict(audio_path, **kwargs)
    except TypeError as exc:
        LOGGER.warning("Basic Pitch 参数不兼容，改用默认参数重试：%s", exc)
        _model_output, midi_data, note_events = predict(audio_path)

    notes = _note_events_to_notes(note_events or [])
    if not notes:
        notes = _pretty_midi_to_notes(midi_data)
    if not notes:
        raise RuntimeError(
            "Basic Pitch 没有识别出任何音符。请降低 onset/frame 阈值，或检查输入是否为有效人声音频。"
        )
    return notes
