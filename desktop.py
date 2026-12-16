"""歌谱工坊 - macOS 原生桌面应用入口。

后台线程运行 Flask 服务，主线程用 pywebview 打开原生窗口，
用户双击 .app 后无需浏览器、无需手动启动服务。
"""
from __future__ import annotations

import os
import socket
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "webapp"))


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main():
    import webview
    from app import app

    import os
    port = int(os.environ.get("GEPU_PORT", "0")) or free_port()
    url = f"http://127.0.0.1:{port}"

    def run_server():
        app.run(host="127.0.0.1", port=port, debug=False, threaded=True, use_reloader=False)

    threading.Thread(target=run_server, daemon=True).start()

    webview.create_window(
        "歌谱工坊 · 本地扒谱与动态曲谱",
        url,
        width=1280,
        height=900,
        min_size=(1000, 700),
        background_color="#f5f6f8",
    )
    webview.start()


if __name__ == "__main__":
    main()
