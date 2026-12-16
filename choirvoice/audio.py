from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

try:
    import soundfile as sf
except ImportError:  # pragma: no cover - handled by transcriber path
    sf = None


FFMPEG_CANDIDATES = [
    "/Users/zrmpop/anaconda3/envs/spleeter/bin/ffmpeg",
    "/opt/homebrew/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
    "/Users/zrmpop/homebrew/bin/ffmpeg",
]


def find_ffmpeg() -> Optional[str]:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in FFMPEG_CANDIDATES:
        expanded = os.path.expanduser(candidate)
        if os.path.isfile(expanded) and os.access(expanded, os.X_OK):
            return expanded
    return None


def _decode_with_ffmpeg(path: str, target_sr: int, ffmpeg: str) -> Tuple[np.ndarray, int]:
    cmd = [
        ffmpeg,
        "-nostdin",
        "-loglevel", "error",
        "-i", path,
        "-vn",
        "-ac", "1",
        "-ar", str(target_sr),
        "-f", "f32le",
        "-acodec", "pcm_f32le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="ignore").strip()
        raise RuntimeError(f"ffmpeg 解码失败：{detail or '未知错误'}")
    audio = np.frombuffer(proc.stdout, dtype="<f4").astype(np.float32)
    if audio.size == 0:
        raise RuntimeError("ffmpeg 解码得到空音频")
    return audio, target_sr


def load_audio_mono(path: str, target_sr: int = 22050) -> Tuple[np.ndarray, int]:
    """读取音频为单声道 float32。优先 soundfile，失败则用 ffmpeg。"""
    src = str(Path(path).expanduser().resolve())
    if not Path(src).is_file():
        raise FileNotFoundError(f"找不到音频文件：{src}")

    audio: Optional[np.ndarray] = None
    sr = target_sr

    if sf is not None:
        try:
            data, sr = sf.read(src, dtype="float32", always_2d=True)
            audio = data.mean(axis=1)
        except Exception:
            audio = None

    if audio is None:
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError(
                "当前音频格式无法直接读取，且未找到 ffmpeg。请安装 ffmpeg，或先把音频转为 WAV。"
            )
        audio, sr = _decode_with_ffmpeg(src, target_sr, ffmpeg)

    if sr != target_sr:
        # 线性插值重采样，足够用于音高跟踪；Basic Pitch 自身也会按需要重采样。
        duration = audio.shape[0] / float(sr)
        new_len = int(round(duration * target_sr))
        if new_len > 1:
            old_idx = np.linspace(0, audio.shape[0] - 1, new_len)
            audio = np.interp(old_idx, np.arange(audio.shape[0]), audio).astype(np.float32)
        sr = target_sr

    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak > 1.0:
        audio = audio / peak
    elif 0.0 < peak < 0.25:
        audio = audio * (0.25 / peak)

    return audio.astype(np.float32), sr
