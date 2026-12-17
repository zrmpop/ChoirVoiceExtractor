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
- **谱流式三视图同屏**：五线谱 / 简谱 / 歌词同时浏览，可勾选显示、切换「上下同屏 / 左右分栏 / 歌词聚焦」布局，或一键「只看五线谱 / 只看简谱 / 只看歌词」（单面板自动占满全宽全高）；底部大字歌词条逐字卡拉 OK
- **专注谱面模式**：一键隐藏顶栏 / 播放器周边 / 下载区，让三视图撑满整个窗口；配合「只看五线谱」+ 五线谱标题栏的「适应页面」，可一屏看清整页 A4 总谱的 S/A/B 三行。app 内简谱视图采用紧凑字号（约 14px）与行高，保证一个 system 的 S/A/B 三行能完整装进面板；A4 打印页仍用独立的较大字号排版
- **AI 校对（参考谱流的「待确认」交互）**：把 Basic Pitch 置信度最低、同声部八度大跳、十六分碎片的音符标成橙色；顶栏「AI 校对」抽屉显示「已确认 0/N · 待确认 N」，可逐条「听一下」跳到该音试听、标记已确认，或「一个一个处理」依次过；其余音符自动定稿。校对状态只保存在本次窗口，真正改音高/时值请导出 MusicXML 到 MuseScore 精修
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

## 与标准谱的量化对照

`benchmarks/` + `tools/` 提供一条可复现的评估闭环：基准是 homr（OMR）对《Jambo》PDF 第 3 页（曲谱第 1 页，m1–18）的输出 `benchmarks/jambo_p3_ref.musicxml`，其中 m1–8 为 Bass 独唱引子（单行低音谱、无分声部歧义），用于逐音符评估；m9–18 为三声部，OMR 单 part 混排且按低音谱解读，音高不可靠，只用于密度对照。

```bash
# 用固化的 Basic Pitch 原始音符复现当前默认配置的 MusicXML
.venv/bin/python -c "
import sys; sys.path.insert(0,'.'); sys.path.insert(0,'tools')
from eval_score import load_raw_notes
from webapp.score import build_score, export_musicxml
export_musicxml(build_score(load_raw_notes(),bpm=120.,tonic=4,voices=3,preset='sab'),'/tmp/pred.musicxml','Jambo')"
.venv/bin/python tools/eval_score.py --pred /tmp/pred.musicxml --json benchmarks/eval_result.json
# 离线参数扫描 / 转录阈值实验
.venv/bin/python tools/opt_loop.py
.venv/bin/python tools/threshold_probe.py
```

当前结果（`benchmarks/eval_result.json`）：宏观框架一致（4 升 / 4/4 / ♩=120 / SAB 三声部），但**逐音符远未接近**——

| 指标（m1–8 Bass 引子） | 数值 |
|---|---|
| 音高 F1（精确 MIDI） | **0.0000** |
| 音高 F1（±1 半音） | 0.1316 |
| 起音网格 F1（十六分格） | 0.3611 |
| 时值分布 L1 距离 | 0.2670 |
| 每小节音符数 MAE | 2.50 |
| m1–8 低声部占比（应 1.0） | 0.2045 |
| m1–18 每小节密度 MAE | 2.39 |

已用同一闭环验证过：beam search 的八度候选/单声部先验、原始音符泛音去重、碎片合并、Basic Pitch 阈值（0.3/0.2 → 0.4/0.3）、`min_note_ms`、`melodia_trick`，**均无法提高音高命中率**（全局 ±12/±24 半音偏移扫描也排除单一八度错误）。结论是瓶颈在 Basic Pitch 的音高提取层（八度错误 + 0.12–0.22s 碎片化，1698 个原始音符对应标准谱约 775 个符头），而非编排层；要达到出版级接近度需更换多声部转录模型或改用 OMR 精标结果导入。上述实验开关均默认关闭，只保留为可复现入口。

> 注意：homr 基准本身有漏检（m7/m8 检出 0 音符），且 OMR 谱号解读存在歧义，因此上述 F1 应视为**下限参考**，而非绝对真值。

## 局限

这是「AI 提复音音符 + 算法分声部 + 逐字对齐歌词」的**可用初稿**，不是出版级排版：

- 声部分配是依据音域与音高连续性的算法推断，不是训练好的合唱转录模型；声部交叉、同音区仍可能归错
- 逐音符音高准确率很低（见上节量化对照），编排层调参无法解决，属于 Basic Pitch 模型能力上限
- 识别密度受音频质量与阈值影响，可在「识别灵敏度」里调整（默认起音 0.3 / 延音 0.2）
- 节奏边界、歌词对齐建议在 MuseScore 里人工校对
- 简谱为本工具自绘，五线谱由 Verovio 排版；A4 打印页由前端生成后 Cmd+P 存为 PDF
- 「AI 校对」只标注与试听定位，不直接修改音高/时值；逐音符编辑需要引入钢琴卷帘编辑器

## 竞品参考：谱流 AI

调研其 2.2 版本后的核心结论：谱流是**先分轨（人声/鼓/贝斯/吉他/钢琴/其它 6 stems），再对每条分轨用专用模型转录，最后用「AI 校对 / 待确认」把拿不准的音符交回人耳**，而不是在整段混音上直接跑一个通用模型；官方称对照 54 首出版谱人声旋律音高识别率 95%+。这解释了本项目量化对照里音高 F1 接近 0 的根因：Basic Pitch 在合唱混音上出现八度错误与碎片化，属于输入信号/模型层问题，编排层调参无法弥补（见上节 4 类实验全部无效）。

按投入产出排序的后续方向：① 接入音源分离或人声/合唱专用转录模型（PawCT/PagCT 方向）；② 和弦级数与段落结构（前奏/主歌/副歌/尾奏）；③ 钢琴卷帘式逐音符编辑与「改一小节、同步相似小节」；④ 动态曲谱视频导出。本次先落地了成本最低、收益明确的一条：AI 校对面板。

## 歌词自动识别实测与限制

在 `Jambo（SAB）.mp3`（三声部混声合唱 + 打击乐，约 193s）上实测本地 faster-whisper（x86_64 CPU、int8）：

| 配置 | 语种 | 结果 | 耗时 |
|---|---|---|---|
| tiny + VAD | 自动 | 0 段（VAD 把整段合唱滤光） | 4s |
| small，关 VAD | 自动（误判 `la`） | 6 段，天城文/泰卢固文混杂乱码，只覆盖 3–54s / 114–124s | 309s |
| base，关 VAD | 手动 `sw` | 13 段 / 133 词 / 514 字，覆盖 2.5–183.5s，可读的拉丁字母音译 | 15s（含模型加载约 55s） |

结论：**自动语种检测在合唱上不可靠，手动指定语种是关键**；VAD 必须关闭；`condition_on_previous_text=False` 减少滚雪球式幻觉。识别结果仍是「听写音译」而非出版歌词（例如把 *Jambo bwana* 听成 *Jago War*），副歌重复段也可能被模型复制多遍。因此：

- 选「自动识别」时先指定语种（内置中文/英语/斯瓦希里语等），选 base 模型作为速度质量折中
- 模型首次运行需联网从 Hugging Face 下载到 `~/.cache/huggingface/hub`，之后完全离线；也可用环境变量 `GEPU_WHISPER_MODEL` / `GEPU_WHISPER_CACHE` 覆盖
- 结果页提供「复制识别文本」，建议人工修正后用「粘贴歌词」重跑，或用「AI 校对」逐条核对
- 清晰独唱 / 单声部人声的识别率会明显高于三声部合唱；要根治仍需先做人声分离（见竞品分析方向 ①）
- 打包版 `.app` 已重新用 PyInstaller 打包并内置 faster-whisper / ctranslate2 / av / onnxruntime（体积由约 413 MB 增至 624 MB）；模型文件不打包，首次运行仍按上面的缓存路径下载。实测新打包版 `/api/lyrics-status` 返回就绪，真实转录 HTTP 200 / 143s 识别出 280 字、213 个音符带歌词

## 打包版同步（开发用）

改完源码后运行 `.venv/bin/python tools/sync_app.py`：把源文件同步到两个 `.app` 的 `Frameworks/` 与 `Resources/`（同名文件互为硬链接）、强制重编译 `__pycache__`，并逐一校验一致性；`--check` 只检查不写。**同步后必须 Cmd+Q 完全退出再重新打开 app**，运行中的进程缓存了模块对象。

注意 PyInstaller 会把 `choirvoice.*`、`app`、`melody` 编进可执行文件内的 PYZ 归档，frozen importer 优先加载归档中的字节码，磁盘上覆盖的 `.py` 不会自动生效。`webapp/score.py` 不在 PYZ（磁盘加载），其顶部的 `_use_fresh_voices_from_bundle()` 会在 frozen 环境下显式从磁盘源码重载 `choirvoice.voices`，保证编排层与仓库源码一致。本次已重新执行 PyInstaller 打包更新归档（同时带上歌词识别依赖），兼容逻辑仍保留作为保险。

**Verovio 并发坑**：Verovio 的 C++ 全局状态非线程安全，Flask `threaded=True` 下若有多个 `/api/engrave/<id>` 请求并发进入，会污染整个进程 —— 之后所有 `loadFile`/`loadData` 立即返回 False，界面显示「五线谱排版失败」，且只能完全退出并重新打开 app 才能恢复。实测复现：4 个并发请求后，后续串行请求也全部失败；重启后同一 XML 0.46s 正常出 14 页。因此后端用 `_ENGRAVE_LOCK` 串行化排版全流程（双检缓存 + 临时文件原子替换），前端 `loadEngrave()` 用请求队列 + 按任务缓存保证排版接口不会被并发调用，并在失败面板提供「重试排版」。后端锁与前端队列均已随本次重新打包 / 静态文件同步进入现有 `.app`。

## 作者

**zrmpop** · https://github.com/zrmpop

项目仓库：https://github.com/zrmpop/ChoirVoiceExtractor
