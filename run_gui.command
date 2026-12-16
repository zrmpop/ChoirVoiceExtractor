#!/bin/bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

export PATH="/Users/zrmpop/anaconda3/envs/spleeter/bin:$PATH"

PY="$DIR/.venv/bin/python"
if [ ! -x "$PY" ]; then
  echo "未找到 .venv，请先双击 install.command 或在终端运行 ./install.sh"
  echo "现在尝试用 Conda Python 直接启动（可能缺少依赖）。"
  PY="/Users/zrmpop/anaconda3/bin/python"
fi

exec "$PY" main.py --gui
