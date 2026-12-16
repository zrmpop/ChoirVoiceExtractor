#!/bin/bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

export PATH="/Users/zrmpop/anaconda3/envs/spleeter/bin:$PATH"

PY="$DIR/.venv/bin/python"
if [ ! -x "$PY" ]; then
  PY="/Users/zrmpop/anaconda3/bin/python"
fi

exec "$PY" main.py "$@"
