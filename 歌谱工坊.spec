# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：歌谱工坊 macOS 应用。"""
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

HERE = Path(SPECPATH)
SP = str(HERE)

datas = []
binaries = []
hiddenimports = []

# 前端页面与资源
datas += [
    (str(HERE / "webapp" / "templates"), "webapp/templates"),
    (str(HERE / "webapp" / "static"), "webapp/static"),
]

# 后端模块（webapp 下的 .py）
for name in ["app", "melody", "score", "score_xml"]:
    datas.append((str(HERE / "webapp" / (name + ".py")), "webapp"))

# choirvoice 包源码
datas.append((str(HERE / "choirvoice"), "choirvoice"))

# basic-pitch 模型与数据文件（saved_models 已随包安装）
datas += collect_data_files("basic_pitch", includes=["saved_models/*", "saved_models/**/*"])

# 需要隐式导入的模块
hiddenimports += ["choirvoice", "choirvoice.transcribe", "choirvoice.voices"]
hiddenimports += collect_submodules("basic_pitch")
hiddenimports += ["flask", "flask_cors", "webview", "music21", "mido"]

# Verovio：C++ 排版引擎（A4 分页 + 音符级 timemap），含原生扩展与 SMuFL 字体数据
try:
    import verovio as _vrv
    _vrv_dir = Path(_vrv.__file__).parent
    datas += collect_data_files("verovio", includes=["data/*", "data/**/*"])
    datas += [(str(_vrv_dir / "__init__.py"), "verovio"),
              (str(_vrv_dir / "verovio.py"), "verovio")]
    binaries += [(str(_vrv_dir / "_verovio.abi3.so"), "verovio")]
    hiddenimports += ["verovio"]
except ImportError:
    pass

# 随 app 打包的静态 ffmpeg，保证换机器也能转码 mp3/mp4
datas += collect_data_files("imageio_ffmpeg", includes=["binaries/*"])
hiddenimports += ["imageio_ffmpeg"]

a = Analysis(
    [str(HERE / "desktop.py")],
    pathex=[SP, str(HERE / "webapp")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["matplotlib", "tkinter", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="歌谱工坊",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="歌谱工坊",
)

app_bundle = BUNDLE(
    coll,
    name="歌谱工坊.app",
    icon="assets/app.icns",
    bundle_identifier="com.local.gepugongfang.app",
    info_plist={
        "NSHighResolutionCapable": True,
        "CFBundleDisplayName": "歌谱工坊",
        "CFBundleShortVersionString": "1.0.0",
        "NSHumanReadableCopyright": "Copyright © 2026 zrmpop. https://github.com/zrmpop",
    },
)
