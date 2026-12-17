"""把源码改动同步到两个打包版 .app，并刷新陈旧的字节码缓存。

打包版里有两类文件，行为不同：

1. 前端资源与 ``webapp/`` 下的 .py（app.py / score.py / melody.py 等）
   是 PyInstaller 的 data 文件，运行时从磁盘读取，直接覆盖即可生效。
   ``score.py`` 不在 PYZ 归档里，是磁盘加载，因此被用作 choirvoice 的注入点。

2. ``choirvoice/`` 下的模块被编进可执行文件内的 PYZ 归档，frozen importer
   优先加载归档里的旧字节码，磁盘上覆盖的 .py 不会自动生效。
   解决办法是 ``webapp/score.py`` 顶部的 ``_use_fresh_voices_from_bundle()``，
   它在 frozen 环境下显式从磁盘源码重新加载 choirvoice.voices。

Frameworks/ 与 Resources/ 下的同名文件互为硬链接（同一 inode），
所以两处都要写，保持一致性。同步后必须重启 app（旧进程缓存了模块）。

用法：
    .venv/bin/python tools/sync_app.py            # 同步 + 校验
    .venv/bin/python tools/sync_app.py --check    # 只校验，不改动
"""
from __future__ import annotations

import argparse
import compileall
import filecmp
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APPS = ("歌谱工坊.app", "dist/歌谱工坊.app")
BASES = ("Frameworks", "Resources")

# 源码相对路径 -> .app 内 Contents/<base>/ 下的相对路径
FILES = (
    "webapp/app.py",
    "webapp/score.py",
    "webapp/melody.py",
    "webapp/score_xml.py",
    "webapp/lyrics.py",
    "webapp/templates/index.html",
    "webapp/static/app.js",
    "webapp/static/style.css",
    "choirvoice/__init__.py",
    "choirvoice/audio.py",
    "choirvoice/cli.py",
    "choirvoice/export.py",
    "choirvoice/gui.py",
    "choirvoice/transcribe.py",
    "choirvoice/voices.py",
)


def targets() -> list[tuple[Path, Path]]:
    out = []
    for app in APPS:
        for base in BASES:
            for rel in FILES:
                dst = ROOT / app / "Contents" / base / rel
                if dst.parent.is_dir():
                    out.append((ROOT / rel, dst))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只校验一致性，不写文件")
    args = ap.parse_args()

    pairs = targets()
    if not pairs:
        print("未找到任何打包版目录，跳过。", file=sys.stderr)
        return 1

    changed, missing, stale = [], [], []
    for src, dst in pairs:
        if not src.is_file():
            missing.append(f"源码缺失 {src}")
            continue
        # 新增源文件（如 lyrics.py）在旧打包版里不存在，此时也要复制过去
        if not dst.is_file() or not filecmp.cmp(src, dst, shallow=False):
            stale.append(dst)
            if not args.check:
                shutil.copy2(src, dst)
                changed.append(dst)

    if not args.check:
        # 刷新 __pycache__，避免打包时生成的旧字节码被优先读取
        for app in APPS:
            for base in BASES:
                pkg = ROOT / app / "Contents" / base / "choirvoice"
                if pkg.is_dir():
                    compileall.compile_dir(str(pkg), quiet=1, force=True)

    # 复检
    bad = [str(dst) for src, dst in pairs
           if src.is_file() and (not dst.is_file() or not filecmp.cmp(src, dst, shallow=False))]
    print(f"检查 {len(pairs)} 个打包版副本")
    print(f"  更新 {len(changed)} 个，同步前不一致 {len(stale)} 个")
    if missing:
        print("  源码缺失：", *sorted(set(missing)), sep="\n    ")
    if bad:
        print("  仍有不一致：", *bad, sep="\n    ")
        return 2
    print("  全部一致 ✓")
    if changed and not args.check:
        print("\n请完全退出并重新打开 app（Cmd+Q，不是关窗口）：运行中的进程缓存了旧模块。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
