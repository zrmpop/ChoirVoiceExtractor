# 歌谱工坊 · ChoirVoiceExtractor

<img src="assets/icon_thumb.png" width="112" alt="App 图标">

> macOS 本地扒谱与动态曲谱工具：拖入音频即生成五线谱 / 简谱与歌词，播放时谱面与歌词同步高亮。基于 Basic Pitch + Verovio，全程离线，可打包为独立 `.app`。

**Repository**: https://github.com/zrmpop/ChoirVoiceExtractor
**Author**: [zrmpop](https://github.com/zrmpop)

音频不上传云端，所有推理与转码都在本机完成。

## 功能

- **拖入音频**：MP3 / WAV / M4A / FLAC / MP4，内置 ffmpeg 自动转码
- **本地 AI 扒谱**：Basic Pitch（CoreML 本地推理）提取复音音符，再用 beam search 分配到 **2 / 3 / 4 声部**
- **声部编排**：SAB、SATB、SSA、TTBB、SA、TB 预设或自动匹配；按 BPM 网格量化、严格 4/4 分小节，自动推断调号与 BPM
- **歌词**：粘贴歌词自动逐字对齐到各声部（推荐）/ **本地语音识别（faster-whisper，全程离线）** / 不要歌词，三选一；选「自动识别」时可指定**识别语种**与**模型大小**，界面先自检依赖与模型缓存；识别结果带逐字时间戳，按时间就近吸附到真实音符时刻（不循环填充假歌词），结果页显示语种、字数、耗时与失败原因，可一键复制识别文本去人工修正
- **五线谱**：Verovio 排版**多声部合唱总谱**（Bass 低音谱号、各声部独立谱表、方括号连谱、调号、小节号、每行歌词），原生 A4 分页
- **简谱**：分声部总谱，每 system 4 小节，含数字、升降号、八度点、节奏下划线、小节线与歌词；小节宽度按各声部音符密度加权（三声部小节线上下对齐），字号按最密的一行自适应，密集十六分音符段落也不会溢出 A4
- **三视图同屏**：五线谱 / 简谱 / 歌词同时浏览，可勾选显示、切换「上下同屏 / 左右分栏 / 歌词聚焦」布局，或一键「只看五线谱 / 只看简谱 / 只看歌词」（单面板自动占满全宽全高）；底部大字歌词条逐字卡拉 OK
- **专注谱面模式**：一键隐藏顶栏 / 播放器周边 / 下载区，让三视图撑满整个窗口；配合「只看五线谱」+ 五线谱标题栏的「适应页面」，可一屏看清整页 A4 总谱的 S/A/B 三行。app 内简谱视图采用紧凑字号（约 14px）与行高，保证一个 system 的 S/A/B 三行能完整装进面板；A4 打印页仍用独立的较大字号排版
- **AI 校对**：把 Basic Pitch 置信度最低、同声部八度大跳、十六分碎片的音符标成橙色；顶栏「AI 校对」抽屉显示「已确认 0/N · 待确认 N」，可逐条「听一下」跳到该音试听、标记已确认，或「一个一个处理」依次过；其余音符自动定稿。校对状态只保存在本次窗口，真正改音高/时值请导出 MusicXML 到 MuseScore 精修
- **最近扒谱（历史记录）**：每次结果自动存档，右上角「历史记录」抽屉可秒开旧结果，无需重跑模型；列表显示创建时间、调号 / 小节 / 音符数、当时的参数快照、是否有 A4 打印页与存档体积，可直接打开打印页或删除（两段式确认）
- **动态跟谱播放**：播放原音频时，三视图按同一时间轴同步高亮、同步滚动到同一段（每 4 小节一段）；手动滚动任一视图其它两个联动；点谱面音符或歌词字可跳转播放位置
- **A4 分页打印**：五线谱由 Verovio 按 system 边界原生分页（每页 4 行）、简谱按 system 分组分页，`@page A4` + 页码，Cmd+P 可存储为 PDF；**打印内容可选「五线谱 + 简谱 / 仅五线谱 / 仅简谱」**（主界面选择，打印页工具条也能即时切换），只输出选中部分的页，PDF 标题带范围名
- **导出**：多声部 MusicXML（MuseScore 可继续修谱）、音符 CSV、A4 打印页

## 快速开始

### 下载现成版本（推荐）

从 [Releases](https://github.com/zrmpop/ChoirVoiceExtractor/releases/latest) 下载 `GePuGongFang-v1.0.0-macOS-Intel.zip`（218 MB），解压得到 `歌谱工坊.app`，拖入「应用程序」即可双击使用，无需安装 Python。

- 仅 **Intel (x86_64)** 架构；Apple Silicon Mac 需先安装 Rosetta 2（`softwareupdate --install-rosetta`）
- 未做 Apple 签名 / 公证，首次打开请右键 app →「打开」，或执行 `xattr -d com.apple.quarantine /Applications/歌谱工坊.app`
- 扒谱 / 出谱 / 打印全程离线；仅「歌词自动识别」首次需联网下载 base 模型（约 145 MB）
- SHA-256：`2496e93d409d663e31e002d42a7d0003f50520dcde39bb8b8e6e2809dae83900`

仓库源码不含 `.app`（体积原因），从源码自行打包的方法见下文。

### 使用本地已打包的 .app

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
| 声部分配 | beam search（音域 / 音高连续性 / 声部顺序 / 重叠惩罚） |
| 编排层 | `webapp/score.py`：网格量化、分小节、调号/谱号、简谱与歌词 |
| 五线谱排版 | Verovio，多 part MusicXML → A4 分页 SVG，原生扩展与 SMuFL 字体随 app 打包（无需联网） |
| 简谱渲染 | 自绘分声部 system（4 小节/组） |
| 三视图同步 | 按「4 小节一段」建立统一段号；Verovio SVG 的 `n<index>` 音符 id 与 timemap 直接对应全局 index，无需图形对象映射；滚动联动 + 音符/歌词点击跳转 |
| 历史存档 | `jobs/<id>/result.json` + `/api/history`（GET 列表 / DELETE 删除）；含 `created_at` 与参数快照，老存档用文件时间兜底 |
| A4 打印 | `@page size A4` + Verovio 原生分页 SVG（每页独立）+ 简谱分组分页；`?scope=all\|staff\|jianpu` 控制输出范围，工具条切换即时生效且刷新后保持 |
| 歌词 | 粘贴文本循环填充 / faster-whisper 本地识别（自动语种或手动指定，`word_timestamps=True`、关闭 VAD、关闭上文条件），逐字时间戳就近吸附到音符时刻 |
| AI 校对 | `ScoreNote.confidence` + 相对分位数（最低 18%）与八度跳进/碎片规则打分，前端橙色标注与逐条试听确认 |
| 音频转码 | ffmpeg（imageio-ffmpeg 静态二进制，随 app 打包） |
| 后端 | Flask + pywebview 原生窗口 |
| 打包 | PyInstaller（BUNDLE 模式） |

## 项目结构

- `desktop.py` — 桌面窗口入口（pywebview + 后台 Flask）
- `歌谱工坊.spec` — PyInstaller 打包配置
- `webapp/app.py` — Flask 后端（上传、转码、扒谱、出谱）
- `webapp/score.py` — 多声部编排核心：声部分配、网格量化、分小节、多 part MusicXML、简谱/歌词数据
- `webapp/melody.py` — BPM / 主音估计等辅助函数（`score_xml.py` 为旧版单声部生成器，已不使用）
- `webapp/templates/` + `webapp/static/` — 前端界面
- `choirvoice/` — Basic Pitch 扒谱内核与多声部分配
- `assets/` — app 图标源文件与 `.icns`

## 局限

这是「AI 提复音音符 + 算法分声部 + 逐字对齐歌词」的**可用初稿**，不是出版级排版：

- 声部分配是依据音域与音高连续性的算法推断，不是训练好的合唱转录模型；声部交叉、同音区仍可能归错
- 逐音符音高准确率受 Basic Pitch 模型能力限制，编排层调参无法解决
- 识别密度受音频质量与阈值影响，可在「识别灵敏度」里调整（默认起音 0.3 / 延音 0.2）
- 节奏边界、歌词对齐建议在 MuseScore 里人工校对
- 歌词自动识别：合唱的自动语种检测不可靠，建议手动指定语种并选 base 模型；结果为听写音译而非出版歌词，可用结果页「复制识别文本」人工修正后再用「粘贴歌词」重跑
- 简谱为本工具自绘，五线谱由 Verovio 排版；A4 打印页由前端生成后 Cmd+P 存为 PDF
- 「AI 校对」只标注与试听定位，不直接修改音高/时值；逐音符编辑需要引入钢琴卷帘编辑器

## 作者

**zrmpop** · https://github.com/zrmpop

项目仓库：https://github.com/zrmpop/ChoirVoiceExtractor
