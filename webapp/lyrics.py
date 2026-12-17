"""本地歌词识别（faster-whisper）与逐字时间戳。

设计目标（参照谱流 AI 的「本机听写」）：
- 全程离线，不上传音频；模型按需从 Hugging Face 下载一次并缓存到本机
- 自动语种检测，也可手动指定（合唱/非英语曲目自动检测常出错）
- 返回逐词时间戳，交给编排层把字对齐到真实音符时刻，而不是循环填充
- 任何失败都返回明确原因，绝不静默返回空串让界面假装「没有歌词」

实测备注（Jambo SAB + 打击乐，x86_64 CPU）：
small 模型自动检测误判为拉丁语，输出天城文/泰卢固文混杂音译，耗时约 5 分钟；
VAD 会把整段合唱滤成 0 段，因此默认关闭 vad_filter。独唱/清唱效果明显更好。
"""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

# 模型缓存：faster-whisper 走 Hugging Face Hub 的本地缓存
CACHE_DIR = Path(os.environ.get("GEPU_WHISPER_CACHE", str(Path.home() / ".cache" / "huggingface" / "hub")))
DEFAULT_MODEL = os.environ.get("GEPU_WHISPER_MODEL", "base")
AVAILABLE_MODELS = ("tiny", "base", "small", "medium", "large-v3")
MODEL_HINT = {
    "tiny": "约 75 MB，最快，质量最低",
    "base": "约 145 MB，速度与质量折中（推荐）",
    "small": "约 460 MB，更准但慢",
    "medium": "约 1.5 GB，很慢",
    "large-v3": "约 3 GB，极慢",
}

# 模型加载是全局状态，串行化避免并发转录互相踩
_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: Dict[str, Any] = {}

_PUNCT = re.compile(r"[，。！？、；：,.!?;:~\-—\s\[\]]")


def _clean_chars(text: str) -> List[str]:
    return [c for c in _PUNCT.sub("", text or "") if c.strip()]


def cached_models() -> List[str]:
    """列出本机已缓存的模型名，供前端提示「首次需下载」。"""
    out = []
    try:
        for p in CACHE_DIR.glob("models--Systran--faster-whisper-*"):
            name = p.name.split("faster-whisper-")[-1]
            if name in AVAILABLE_MODELS:
                out.append(name)
    except OSError:
        pass
    return sorted(set(out))


def status(model: str = DEFAULT_MODEL) -> Dict[str, Any]:
    """识别能力自检，不加载模型，可随时调用。"""
    try:
        import faster_whisper  # noqa: F401
    except Exception as exc:
        return {
            "available": False,
            "reason": "未安装本地语音识别依赖 faster-whisper（在虚拟环境执行 pip install faster-whisper）",
            "detail": str(exc),
            "model": model,
            "cached": [],
        }
    cached = cached_models()
    return {
        "available": True,
        "model": model,
        "cached": cached,
        "model_ready": model in cached,
        "cache_dir": str(CACHE_DIR),
        "hint": MODEL_HINT.get(model, ""),
        "note": "合唱/多声部与打击乐会明显降低识别率；清晰独唱效果更好。识别结果可在「AI 校对」里人工修正。",
    }


def _load_model(model: str) -> Any:
    with _MODEL_LOCK:
        if model in _MODEL_CACHE:
            return _MODEL_CACHE[model]
        from faster_whisper import WhisperModel

        # 优先在线（可下载），失败时退回纯离线缓存，便于完全断网使用
        try:
            obj = WhisperModel(model, device="cpu", compute_type="int8")
        except Exception:
            obj = WhisperModel(model, device="cpu", compute_type="int8", local_files_only=True)
        _MODEL_CACHE[model] = obj
        return obj


def timed_chars(words: Sequence[Dict[str, Any]]) -> List[tuple]:
    """把逐词时间戳展开成字符级 (秒, 字)，中文逐字、英文按词内字符均分。"""
    out: List[tuple] = []
    for w in words or []:
        chs = _clean_chars(str(w.get("word", "")))
        if not chs:
            continue
        try:
            start = float(w.get("start", 0.0))
            end = float(w.get("end", start + 0.2))
        except (TypeError, ValueError):
            continue
        if end <= start:
            end = start + 0.2
        step = (end - start) / len(chs)
        for i, ch in enumerate(chs):
            out.append((start + step * (i + 0.5), ch))
    out.sort(key=lambda x: x[0])
    return out


def recognize(
    wav: Path,
    model: str = DEFAULT_MODEL,
    language: str = "",
    vad: bool = False,
) -> Dict[str, Any]:
    """识别歌词，返回结构化结果；失败时 ok=False 且带可读 reason。"""
    started = time.time()
    model = model if model in AVAILABLE_MODELS else DEFAULT_MODEL
    st = status(model)
    if not st["available"]:
        return {"ok": False, "error": st["reason"], "model": model, "elapsed": 0.0}

    language = (language or "").strip() or None  # None = 自动检测
    try:
        engine = _load_model(model)
        segments, info = engine.transcribe(
            str(wav),
            language=language,
            beam_size=5,
            word_timestamps=True,
            vad_filter=vad,
            condition_on_previous_text=False,  # 合唱容易滚雪球式幻觉
        )
        segments = list(segments)
        words: List[Dict[str, Any]] = []
        parts: List[str] = []
        for seg in segments:
            parts.append((seg.text or "").strip())
            for w in getattr(seg, "words", None) or []:
                words.append({
                    "word": w.word,
                    "start": round(float(w.start), 3),
                    "end": round(float(w.end), 3),
                })
        text = " ".join(p for p in parts if p).strip()
        result = {
            "ok": True,
            "text": text,
            "words": words,
            "chars": len(timed_chars(words)),
            "language": getattr(info, "language", "") or "",
            "language_probability": round(float(getattr(info, "language_probability", 0) or 0), 3),
            "segments": len(segments),
            "model": model,
            "elapsed": round(time.time() - started, 1),
        }
        if not text:
            result["ok"] = False
            result["error"] = "语音模型未识别到任何歌词：可能是纯器乐、人声太小，或 VAD 把人声滤掉了"
        return result
    except Exception as exc:
        return {
            "ok": False,
            "error": f"歌词识别失败：{exc}",
            "model": model,
            "elapsed": round(time.time() - started, 1),
        }
