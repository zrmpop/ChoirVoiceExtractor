"""本地 Web 扒谱服务。

项目地址：https://github.com/zrmpop/ChoirVoiceExtractor

提供：
- 拖入音频 → Basic Pitch 提取主旋律
- 粘贴/自动识别歌词 → 逐字对齐
- 生成五线谱 MusicXML + 简谱数据
- 播放时按音频时钟同步高亮当前音符/歌词（前端实现）
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
import uuid
from datetime import datetime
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

REPO_URL = "https://github.com/zrmpop/ChoirVoiceExtractor"

app = Flask(__name__, static_folder="static", static_url_path="/static")
CORS(app)

# Verovio 的 C++ 全局状态不是线程安全的：Flask threaded=True 时并发排版会污染
# 整个进程，之后所有 loadFile/loadData 立即返回 False，只有重启 app 才能恢复。
_ENGRAVE_LOCK = threading.Lock()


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


@app.route("/api/lyrics-status")
def api_lyrics_status():
    """前端选「自动识别」时先自检：依赖、模型缓存、预计耗时。"""
    from lyrics import status

    return jsonify(status(request.args.get("model", "").strip() or "base"))


@app.route("/")
def index():
    return send_from_directory(str(FRONTEND / "templates"), "index.html")


@app.route("/health")
def health():
    return jsonify({"ok": True, "repo": REPO_URL})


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
        lyric_model = request.form.get("lyric_model", "base").strip() or "base"
        lyric_lang = request.form.get("lyric_lang", "").strip()
        bpm_param = request.form.get("bpm", "").strip()
        key_param = request.form.get("key", "").strip()

        suffix = Path(audio_file.filename).suffix or ".audio"
        uploaded = job_dir / f"original{suffix}"
        audio_file.save(str(uploaded))
        wav = to_wav(uploaded, job_dir / "input.wav")

        from choirvoice.transcribe import transcribe_basic_pitch
        from melody import estimate_bpm, infer_key
        from score import build_score, export_musicxml

        onset = float(request.form.get("onset", "0.3") or 0.3)
        frame = float(request.form.get("frame", "0.2") or 0.2)
        raw_notes = transcribe_basic_pitch(
            str(wav), onset_threshold=onset, frame_threshold=frame
        )
        if not raw_notes:
            return jsonify({"ok": False, "error": "未识别到音符，请检查音频或调低阈值。"}), 422

        bpm = float(bpm_param) if bpm_param.replace(".", "", 1).isdigit() else estimate_bpm(raw_notes)
        bpm_source = "manual" if bpm_param.replace(".", "", 1).isdigit() else "auto"
        tonic = int(key_param) if key_param.isdigit() else infer_key(raw_notes)
        voices = int(request.form.get("voices", "3") or 3)
        if voices not in (2, 3, 4):
            voices = 3
        preset = request.form.get("preset", "auto").strip() or "auto"

        lyric_status: Dict[str, Any] = {"ok": True, "source": "none"}
        lyric_words = None
        if auto_lyrics and not lyrics_text:
            from lyrics import recognize

            lyric_status = recognize(wav, model=lyric_model, language=lyric_lang)
            lyric_status["source"] = "auto"
            if lyric_status.get("ok"):
                lyrics_text = lyric_status.get("text", "")
                lyric_words = lyric_status.get("words", [])
            else:
                # 不静默失败：把可读原因写进结果，前端在歌词面板明确展示
                lyric_status["hint"] = "可改用「粘贴歌词」（支持 [00:12.00] 时间标签），或在设置里指定正确的语种后重试"

        score = build_score(
            raw_notes,
            bpm=bpm,
            tonic=tonic,
            voices=voices,
            preset=preset,
            lyrics_text=lyrics_text,
            lyric_timed=lyric_words,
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
                "lyrics_status": lyric_status,
                "lyrics_words": lyric_words or [],
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "bpm_source": bpm_source,
                # 参数快照：历史记录里能看出当时用什么设置跑出来的，便于复现/对比
                "params": {
                    "voices": voices,
                    "preset": preset,
                    "onset": onset,
                    "frame": frame,
                    "bpm_input": bpm_param or "",
                    "key_input": key_param or "",
                    "lyric_mode": "auto" if auto_lyrics else ("paste" if lyrics_text else "none"),
                    "lyric_model": lyric_model if auto_lyrics else "",
                    "lyric_lang": lyric_lang if auto_lyrics else "",
                },
                **score.as_dict(),
            }
        import json
        (job_dir / "result.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return jsonify(payload)
    except Exception as exc:
        traceback.print_exc()
        return jsonify({"ok": False, "error": str(exc) or exc.__class__.__name__}), 500


@app.route("/api/engrave/<job_id>")
def api_engrave(job_id: str):
    """用 Verovio 把任务的 MusicXML 排成 A4 分页 SVG，并给出音符级时间轴。

    返回 pages（每页一个完整 SVG）、timemap（Verovio 原生 on/off 事件，
    id 就是 MusicXML 的 n<index>，与 result.json 的 index 一致）、
    note_pages（index → 页码）。结果缓存到任务目录，历史任务也能按需生成。
    """
    if not re.fullmatch(r"[0-9a-f]{12}", job_id):
        return jsonify({"ok": False, "error": "非法任务号"}), 400
    job_dir = JOBS / job_id
    xml = job_dir / "score.musicxml"
    if not xml.is_file():
        return jsonify({"ok": False, "error": "找不到乐谱文件"}), 404
    cache = job_dir / "engrave.json"
    if not cache.is_file():
        # 串行排版：见 _ENGRAVE_LOCK 说明。拿到锁后复查缓存，避免排队期间重复计算。
        with _ENGRAVE_LOCK:
            if not cache.is_file():
                try:
                    # 打包版：Verovio 的原生扩展与字体数据随 app 放在 Resources/verovio/
                    if FROZEN:
                        for _p in (str(BUNDLE_DIR), str(ROOT)):
                            if _p not in sys.path:
                                sys.path.insert(0, _p)
                        import importlib
                        importlib.invalidate_caches()
                    import verovio
                except ImportError as exc:
                    hint = ""
                    if FROZEN:
                        hint = (f" [资源目录 {BUNDLE_DIR}，verovio 目录 {(BUNDLE_DIR / 'verovio').is_dir()}，"
                                f"sys.path 前 2 项 {sys.path[:2]}]")
                    return jsonify({"ok": False, "error": f"Verovio 不可用：{exc}{hint}"}), 500
                try:
                    # 用字符串加载，绕开 frozen 环境下工作目录/资源路径对文件读取的影响；
                    # loadFile 仅作兜底。
                    xml_text = xml.read_text(encoding="utf-8")
                    tk = None
                    for _attempt in range(2):
                        _tk = verovio.toolkit()
                        _tk.setOptions({
                            "pageWidth": 2100, "pageHeight": 2970,   # A4，单位 0.1mm
                            "pageMarginLeft": 100, "pageMarginRight": 100,
                            "pageMarginTop": 100, "pageMarginBottom": 100,
                            "breaks": "auto", "scale": 40,
                            "header": "none", "footer": "none",  # 页码/页眉由打印 HTML 自己提供
                        })
                        if _tk.loadData(xml_text) or _tk.loadFile(str(xml)):
                            tk = _tk
                            break
                    if tk is None:
                        return jsonify({"ok": False, "error":
                                        f"Verovio 加载 MusicXML 失败（已重试 2 次，{len(xml_text)} 字符）；"
                                        "若持续出现请完全退出并重新打开 app"}), 500
                    count = tk.getPageCount()
                    pages = [tk.renderToSVG(p) for p in range(1, count + 1)]
                    # Verovio 的 timemap 中 n<数字> 即 export_musicxml 写入的全局 index
                    events = []
                    for e in tk.renderToTimemap():
                        def ids(key):
                            return [int(x[1:]) for x in (e.get(key) or [])
                                    if re.fullmatch(r"n\d+", str(x))]
                        events.append({
                            "t": round(float(e.get("tstamp", 0)) / 1000.0, 4),
                            "on": ids("on"), "off": ids("off"),
                        })
                    note_pages: Dict[int, int] = {}
                    for p, svg in enumerate(pages, 1):
                        for m in re.finditer(r'id="n(\d+)"', svg):
                            note_pages[int(m.group(1))] = p
                    payload = json.dumps({
                        "ok": True, "job_id": job_id,
                        "page_count": count, "pages": pages,
                        "timemap": events, "note_pages": note_pages,
                    }, ensure_ascii=False)
                    tmp = cache.with_name(cache.name + ".tmp")
                    tmp.write_text(payload, encoding="utf-8")
                    tmp.replace(cache)
                except Exception as exc:  # noqa: BLE001
                    traceback.print_exc()
                    return jsonify({"ok": False, "error": f"排版失败：{exc}"}), 500
    return send_from_directory(str(job_dir), "engrave.json")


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


def _history_entry(job_dir: Path) -> Optional[Dict[str, Any]]:
    """从任务目录读一份轻量摘要；无 result.json 的目录视为未完成，不显示。"""
    import json

    rp = job_dir / "result.json"
    if not rp.is_file():
        return None
    try:
        d = json.loads(rp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not d.get("ok"):
        return None
    # 老任务没有 created_at，用 result.json 的修改时间兜底
    created = d.get("created_at") or datetime.fromtimestamp(rp.stat().st_mtime).isoformat(timespec="seconds")
    try:
        size = sum(f.stat().st_size for f in job_dir.iterdir() if f.is_file())
    except OSError:
        size = 0
    parts = [p.get("label") for p in (d.get("parts") or []) if isinstance(p, dict)]
    params = d.get("params") or {
        "voices": len(parts), "preset": d.get("preset"), "onset": None, "frame": None
    }
    return {
        "job_id": d.get("job_id") or job_dir.name,
        "title": d.get("title") or job_dir.name,
        "created_at": created,
        "bpm": d.get("bpm"),
        "bpm_source": d.get("bpm_source") or ("manual" if (d.get("params") or {}).get("bpm_input") else "auto"),
        "key_name": d.get("key_name"),
        "measures": d.get("measures"),
        "duration": d.get("duration"),
        "note_count": len(d.get("notes") or []),
        "parts": parts,
        "params": params,
        "has_print": (job_dir / "print.html").is_file(),
        "size_bytes": size,
    }


@app.route("/api/history")
def api_history():
    """最近扒谱列表，按创建时间倒序；只扫描本机 JOBS 目录。"""
    items = []
    try:
        for job_dir in JOBS.iterdir():
            if not job_dir.is_dir() or job_dir.name.startswith("."):
                continue
            entry = _history_entry(job_dir)
            if entry:
                items.append(entry)
    except OSError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    items.sort(key=lambda e: e["created_at"] or "", reverse=True)
    return jsonify({
        "ok": True,
        "items": items,
        "total_bytes": sum(e["size_bytes"] for e in items),
    })


@app.route("/api/history/<job_id>", methods=["DELETE"])
def api_history_delete(job_id: str):
    """删除一个历史任务（含音频、谱面与打印页）。"""
    if not re.fullmatch(r"[0-9a-f]{12}", job_id):
        return jsonify({"ok": False, "error": "无效的任务编号"}), 400
    job_dir = JOBS / job_id
    if not job_dir.is_dir():
        return jsonify({"ok": False, "error": "任务不存在"}), 404
    try:
        shutil.rmtree(job_dir)
    except OSError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 500
    return jsonify({"ok": True})


@app.route("/jobs/<job_id>/<filename>")
def job_file(job_id: str, filename: str):
    return send_from_directory(str(JOBS / job_id), filename)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8770, debug=False, threaded=True)
