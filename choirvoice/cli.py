from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import __version__
from .export import export_csv, export_midi, export_musicxml, export_piano_roll
from .transcribe import transcribe_basic_pitch
from .voices import Note, VoicePreset, assign_voices, get_preset, quantize_notes

LogFunc = Callable[[str], None]


@dataclass
class RunConfig:
    audio: str
    voices: int = 4
    preset: str = "auto"
    out_dir: Optional[str] = None
    onset_threshold: float = 0.5
    frame_threshold: float = 0.3
    min_note_ms: int = 100
    bpm: float = 120.0
    quantize: bool = False
    grid: int = 4
    melodia_trick: bool = False
    plot: bool = False
    musicxml: bool = True
    csv: bool = True
    beam_width: int = 48
    verbose: bool = False


def _default_log(message: str) -> None:
    print(message, flush=True)


def run_transcription(config: RunConfig, log: Optional[LogFunc] = None) -> Dict[str, object]:
    emit = log or _default_log
    source = Path(config.audio).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"找不到音频文件：{source}")

    out_dir = (
        Path(config.out_dir).expanduser().resolve()
        if config.out_dir
        else source.parent / f"{source.stem}_voices"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    preset = get_preset(config.preset, config.voices)
    emit(f"输入音频：{source}")
    emit(f"声部预设：{preset.key.upper()}（{preset.count} 声部：{', '.join(preset.labels)}）")
    emit("正在用本地 Basic Pitch 模型提取音符，请稍候……")

    notes: List[Note] = transcribe_basic_pitch(
        str(source),
        onset_threshold=config.onset_threshold,
        frame_threshold=config.frame_threshold,
        min_note_ms=config.min_note_ms,
        melodia_trick=config.melodia_trick,
    )
    emit(f"音符提取完成：{len(notes)} 个音符")

    if config.quantize:
        notes = quantize_notes(notes, bpm=config.bpm, subdivisions=config.grid)
        emit(f"已按 {config.bpm:g} BPM / 每拍 {config.grid} 格量化")

    notes = assign_voices(notes, preset, beam_width=config.beam_width)
    emit("声部分配完成")

    stem = source.stem
    outputs: Dict[str, str] = {}
    outputs["midi"] = export_midi(notes, preset, str(out_dir / f"{stem}_voices.mid"), config.bpm)
    if config.musicxml:
        result = export_musicxml(notes, preset, str(out_dir / f"{stem}_voices.musicxml"), config.bpm)
        if result:
            outputs["musicxml"] = result
    if config.csv:
        outputs["csv"] = export_csv(notes, preset, str(out_dir / f"{stem}_voices.csv"))
    if config.plot:
        result = export_piano_roll(notes, preset, str(out_dir / f"{stem}_voices.png"))
        if result:
            outputs["png"] = result

    counts = [sum(1 for n in notes if n.voice == i) for i in range(preset.count)]
    emit("各声部音符数：" + "，".join(f"{label}={count}" for label, count in zip(preset.labels, counts)))
    emit(f"输出目录：{out_dir}")
    for key, path in outputs.items():
        emit(f"  - {key}: {path}")

    return {
        "source": source,
        "out_dir": out_dir,
        "preset": preset,
        "notes": notes,
        "outputs": outputs,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="choirvoice",
        description="本地 AI 合唱/人声多声部扒谱工具：音频 → 2/3/4 声部 MIDI/MusicXML/CSV。",
    )
    parser.add_argument("audio", nargs="?", help="输入音频，建议使用已分离的人声或合唱 stem")
    parser.add_argument("--voices", type=int, choices=[2, 3, 4], default=4, help="声部数，默认 4")
    parser.add_argument(
        "--preset",
        default="auto",
        help="声部预设：auto/satb/ttbb/ssa/sab/sa/tb，默认 auto",
    )
    parser.add_argument("--out-dir", default=None, help="输出目录，默认在音频同目录生成 <文件名>_voices")
    parser.add_argument("--onset-threshold", type=float, default=0.5, help="Basic Pitch onset 阈值，默认 0.5")
    parser.add_argument("--frame-threshold", type=float, default=0.3, help="Basic Pitch frame 阈值，默认 0.3")
    parser.add_argument("--min-note-ms", type=int, default=100, help="最短音符毫秒数，默认 100")
    parser.add_argument("--bpm", type=float, default=120.0, help="用于导出与量化的 BPM，默认 120")
    parser.add_argument("--quantize", action="store_true", help="把音符量化到节拍网格")
    parser.add_argument("--grid", type=int, default=4, help="每拍细分格数，默认 4（十六分音符）")
    parser.add_argument("--melodia-trick", action="store_true", help="开启同音合并（单旋律更干净，合唱慎用）")
    parser.add_argument("--plot", action="store_true", help="导出声部 piano roll PNG")
    parser.add_argument("--no-musicxml", action="store_true", help="不导出 MusicXML")
    parser.add_argument("--no-csv", action="store_true", help="不导出 CSV")
    parser.add_argument("--beam-width", type=int, default=48, help="声部分配搜索宽度，默认 48")
    parser.add_argument("--list-presets", action="store_true", help="列出声部预设并退出")
    parser.add_argument("--verbose", action="store_true", help="显示详细日志")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_presets:
        from .voices import PRESETS

        print("可用声部预设：")
        for key, preset in PRESETS.items():
            print(f"  {key:5s} {preset.count} 声部：{' / '.join(preset.labels)}")
        return 0

    if not args.audio:
        parser.error("请提供输入音频，或使用 --list-presets 查看预设")

    if args.verbose:
        logging.basicConfig(level=logging.DEBUG)

    config = RunConfig(
        audio=args.audio,
        voices=args.voices,
        preset=args.preset,
        out_dir=args.out_dir,
        onset_threshold=args.onset_threshold,
        frame_threshold=args.frame_threshold,
        min_note_ms=args.min_note_ms,
        bpm=args.bpm,
        quantize=args.quantize,
        grid=args.grid,
        melodia_trick=args.melodia_trick,
        plot=args.plot,
        musicxml=not args.no_musicxml,
        csv=not args.no_csv,
        beam_width=args.beam_width,
        verbose=args.verbose,
    )

    try:
        run_transcription(config)
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
