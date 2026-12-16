#!/bin/bash
cd "$(dirname "$0")"
echo "正在启动 歌谱工坊 ..."
.venv/bin/python webapp/app.py &
SERVER_PID=$!
sleep 2
open "http://127.0.0.1:8770"
echo "服务已启动：http://127.0.0.1:8770"
echo "关闭此窗口或按 Ctrl+C 停止服务"
trap "kill $SERVER_PID 2>/dev/null" EXIT
wait $SERVER_PID
