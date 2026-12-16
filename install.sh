#!/bin/bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

PY="/Users/zrmpop/anaconda3/bin/python"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3)"
fi

echo "使用 Python: $PY"
"$PY" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

echo
echo "安装完成。可用方式："
echo "  1) 双击 run_web.command   —— 网页版：拖入音频，出五线谱/简谱/歌词，播放同步高亮"
echo "  2) 双击 run_gui.command   —— 合唱多声部扒谱图形界面"
echo "  3) 命令行：.venv/bin/python main.py <音频文件> --voices 4 --preset satb"
echo
echo "若要重新打包 macOS 独立应用（歌谱工坊.app）："
echo "  .venv/bin/pyinstaller 歌谱工坊.spec --noconfirm"
