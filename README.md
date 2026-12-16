# 歌谱工坊 · ChoirVoiceExtractor

![App 图标](assets/icon_master.png)

> macOS 本地扒谱与动态曲谱工具：拖入音频即生成五线谱 / 简谱与歌词，播放时谱面与歌词同步高亮。基于 Basic Pitch + OSMD，全程离线，可打包为独立 `.app`。

**Repository**: https://github.com/zrmpop/ChoirVoiceExtractor.git
**Author**: [zrmpop](https://github.com/zrmpop)

音频不上传云端，所有推理与转码都在本机完成。

## 功能

- **拖入音频**：MP3 / WAV / M4A / FLAC / MP4，内置 ffmpeg 自动转码
- **本地 AI 扒谱**：Basic Pitch（CoreML 本地推理）提取主旋律音符
- **歌词**：粘贴歌词自动逐字对齐到音符（推荐）/ 本地语音识别 / 不要歌词，三选一
- **两种谱式**：五线谱（OSMD 渲染 MusicXML）与简谱（数字 + 升降号 + 八度点 + 节奏下划线）标签切换
- **动态跟谱播放**：播放原音频时，当前音符与歌词同步高亮，谱面自动跟随滚动
- **导出**：五线谱 MusicXML（MuseScore 可继续修谱）、音符 CSV

## 快速开始

### 双击 .app（推荐）

双击项目根目录的 `歌谱工坊.app`，会弹出独立应用窗口。首次打开若提示「来自身份不明的开发者」：右键 app →「打开」→ 再点「打开」即可。

app 自带 ffmpeg 与 AI 模型，无需安装 Python，换一台 Mac 也能用。处理的文件保存在 `~/Library/Application Support/GePuGongFang/jobs/`。

### 源码运行

```bash
./install.command        # 首次安装依赖
./run_web.command        # 网页版，浏览器打开 http://127.0.0.1:8770
./run_cli.sh <音频> --voices 4 --preset satb   # 合唱多声部 CLI
```

重新打包 .app：

```bash
.venv/bin/pyinstaller 歌谱工坊.spec --noconfirm
cp -R "dist/歌谱工坊.app" "."
```

## 技术栈

| 环节 | 方案 |
|---|---|
| 音符提取 | Spotify Basic Pitch（CoreML 本地推理） |
| 五线谱渲染 | OpenSheetMusicDisplay (OSMD) |
| 歌词 | 逐字对齐 / faster-whisper 本地识别 |
| 音频转码 | ffmpeg（imageio-ffmpeg 静态二进制，随 app 打包） |
| 后端 | Flask + pywebview 原生窗口 |
| 打包 | PyInstaller（BUNDLE 模式） |
| 声部分配 | beam search（音域 / 音高连续性 / 声部顺序 / 重叠惩罚） |

## 项目结构

- `desktop.py` — 桌面窗口入口（pywebview + 后台 Flask）
- `歌谱工坊.spec` — PyInstaller 打包配置
- `webapp/app.py` — Flask 后端（上传、转码、扒谱、出谱）
- `webapp/melody.py` — 主旋律提取、歌词对齐、简谱转换
- `webapp/score_xml.py` — 带歌词与同步标记的 MusicXML 生成
- `webapp/templates/` + `webapp/static/` — 前端界面
- `choirvoice/` — Basic Pitch 扒谱内核与多声部分配
- `assets/` — app 图标源文件与 `.icns`

## 局限

这是「AI 提音符 + 逐字对齐歌词」的**可用初稿**，不是出版级排版：

- 主旋律提取取同一时刻最高音符作为旋律线，复杂和弦 / 复音会简化为单旋律
- 同音、节奏边界、歌词对齐建议在 MuseScore 里人工校对
- 简谱为本工具自绘，五线谱由 OSMD 渲染

## 作者

**zrmpop** · https://github.com/zrmpop
