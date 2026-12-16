"""本地 Web 扒谱服务。

提供：
- 拖入音频 → Basic Pitch 提取主旋律
- 粘贴/自动识别歌词 → 逐字对齐
- 生成五线谱 MusicXML + 简谱数据
- 播放时按音频时钟同步高亮当前音符/歌词（前端实现）
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import traceback
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    BUNDLE_DIR = Path(sys._MEIPASS)
    ROOT = BUNDLE_DIR / "webapp"
    PROJECT = BUNDLE_DIR
    JOBS = Path.home() / "Library" / "Application Support" / "GePuGongFang" / "jobs"
else:
    ROOT = Path(__file__).resolve().parent
    PROJECT = ROOT.parent
    JOBS = ROOT / "jobs"
try:
    JOBS.mkdir(parents=True, exist_ok=True)
except (FileExistsError, OSError):
    pass
FRONTEND = ROOT  # 同源提供前端

# 让脚本能 import choirvoice 与 melody
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(ROOT))

app = Flask(__name__, static_folder="static", static_url_path="/static")
CORS(app)


def find_ffmpeg() -> Optional[str]:
    import shutil

    # 优先用随 app 打包的静态 ffmpeg（可移植）
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in [
        "/Users/zrmpop/anaconda3/envs/spleeter/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/opt/homebrew/bin/ffmpeg",
    ]:
        if Path(candidate).exists():
            return candidate
    return None


def to_wav(src: Path, dst: Path) -> Path:
    """统一转成 16k 单声道 wav，保证 Basic Pitch 稳定读取。"""
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        cmd = [ffmpeg, "-y", "-i", str(src), "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(dst)]
        proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if proc.returncode == 0 and dst.exists():
            return dst
    # 无 ffmpeg 时若是 wav 直接复制
    if src.suffix.lower() == ".wav":
        if src.resolve() != dst.resolve():
            import shutil

            shutil.copyfile(src, dst)
        return src
    raise RuntimeError("无法转换音频：未找到可用的 ffmpeg，且输入不是 wav。")


def transcribe_whisper(wav: Path) -> str:
    """可选：用本机 faster-whisper / whisper 识别歌词文本。失败返回空串。"""
    try:
        from faster_whisper import WhisperModel

        model = WhisperModel("small", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(
            str(wav), language="zh", vad_filter=True, beam_size=5
        )
        return "".join(seg.text.strip() for seg in segments)
    except Exception:
        pass
    try:
        import whisper

        model = whisper.load_model("small")
        result = model.transcribe(str(wav), language="zh")
        return result.get("text", "").strip()
    except Exception:
        return ""


@app.route("/")
def index():
    return send_from_directory(str(FRONTEND / "templates"), "index.html")


@app.route("/health")
def health():
    return jsonify({"ok": True})


@app.route("/api/transcribe", methods=["POST"])
def api_transcribe():
    job_id = uuid.uuid4().hex[:12]
    job_dir = JOBS / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    try:
        if "audio" not in request.files:
            return jsonify({"ok": False, "error": "没有收到音频文件"}), 400
        audio_file = request.files["audio"]
        if not audio_file.filename:
            return jsonify({"ok": False, "error": "文件名为空"}), 400

        lyrics_text = request.form.get("lyrics", "").strip()
        auto_lyrics = request.form.get("auto_lyrics", "0") == "1"
        bpm_param = request.form.get("bpm", "").strip()
        key_param = request.form.get("key", "").strip()

        suffix = Path(audio_file.filename).suffix or ".audio"
        uploaded = job_dir / f"original{suffix}"
        audio_file.save(str(uploaded))
        wav = to_wav(uploaded, job_dir / "input.wav")

        from choirvoice.transcribe import transcribe_basic_pitch
        from melody import estimate_bpm, infer_key
        from score import build_score, export_musicxml

        raw_notes = transcribe_basic_pitch(
            str(wav),
            onset_threshold=float(request.form.get("onset", "0.3") or 0.3),
            frame_threshold=float(request.form.get("frame", "0.2") or 0.2),
        )
        if not raw_notes:
            return jsonify({"ok": False, "error": "未识别到音符，请检查音频或调低阈值。"}), 422

        bpm = float(bpm_param) if bpm_param.replace(".", "", 1).isdigit() else estimate_bpm(raw_notes)
        tonic = int(key_param) if key_param.isdigit() else infer_key(raw_notes)
        voices = int(request.form.get("voices", "3") or 3)
        if voices not in (2, 3, 4):
            voices = 3
        preset = request.form.get("preset", "auto").strip() or "auto"

        if auto_lyrics and not lyrics_text:
            lyrics_text = transcribe_whisper(wav)

        score = build_score(
            raw_notes,
            bpm=bpm,
            tonic=tonic,
            voices=voices,
            preset=preset,
            lyrics_text=lyrics_text,
        )
        xml_path = job_dir / "score.musicxml"
        export_musicxml(score, str(xml_path), title=Path(audio_file.filename).stem)

        # 复制音频供前端播放（保留上传的原始文件）
        play_name = "audio" + (suffix if suffix.lower() in (".wav", ".mp3", ".m4a", ".ogg", ".flac") else ".wav")
        play_path = job_dir / play_name
        if play_path.name != uploaded.name:
            import shutil

            shutil.copyfile(uploaded, play_path)

        payload = {
                "ok": True,
                "job_id": job_id,
                "title": Path(audio_file.filename).stem,
                "audio_url": f"/jobs/{job_id}/{play_path.name}",
                "musicxml_url": f"/jobs/{job_id}/score.musicxml",
                "bpm": bpm,
                "key": tonic,
                "lyrics_detected": lyrics_text if auto_lyrics else "",
                **score.as_dict(),
            }
        import json
        (job_dir / "result.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return jsonify(payload)
    except Exception as exc:
        traceback.print_exc()
        return jsonify({"ok": False, "error": str(exc) or exc.__class__.__name__}), 500


@app.route("/api/save-print/<job_id>", methods=["POST"])
def api_save_print(job_id: str):
    """保存前端生成的 A4 分页打印页，返回可打开的 URL。"""
    # 支持表单字段或直接 POST 原始 HTML（大内容用后者更稳）
    html = request.form.get("html") or request.get_data(as_text=True) or ""
    if not html.strip():
        return jsonify({"ok": False, "error": "打印内容为空"}), 400
    job_dir = JOBS / job_id
    if not job_dir.is_dir():
        return jsonify({"ok": False, "error": "任务不存在"}), 404
    target = job_dir / "print.html"
    target.write_text(html, encoding="utf-8")
    return jsonify({"ok": True, "url": f"/jobs/{job_id}/print.html"})


@app.route("/jobs/<job_id>/<filename>")
def job_file(job_id: str, filename: str):
    return send_from_directory(str(JOBS / job_id), filename)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8770, debug=False, threaded=True)
