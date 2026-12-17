(() => {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const REPO_URL = "https://github.com/zrmpop/ChoirVoiceExtractor";
  const MEASURES_PER_SYSTEM = 4;
  const state = {
    file: null,
    lyricMode: "paste",
    result: null,
    engrave: null,     // Verovio A4 分页 SVG + 音符级 timemap
    vrvActive: new Set(), // 当前 timemap 判定为发声中的音符 index
    tmIds: new Set(),     // Verovio timemap 中出现的音符 id（= 全局 index）
    jpEls: new Map(),  // 简谱音符元素：index → el
    lyricEls: [],      // 歌词视图里的字
    karaokeEls: [],    // 大字歌词条里的字
    activeIndices: new Set(),
    systemsHtml: "",   // 供 A4 打印复用
    notesByIndex: new Map(),
    staffSystems: [],  // 五线谱每个 system 的像素位置（相对 #osmdContainer）
    sysCount: 0,
    sysIndex: -1,
    syncing: false,
    syncUntil: 0,
    follow: true,
    mode: "stack",
    staffWidth: 0,
    karaokeSys: -1,
    reviewItems: [],   // AI 校对：被标为「拿不准」的音符
    reviewDone: new Set(),
  };

  // Verovio 排版接口必须串行调用：后端的 C++ 全局状态非线程安全，并发请求会
  // 污染整个 app 进程，之后所有排版都失败且只能重启恢复。这里做请求队列 + 按任务缓存。
  let engraveQueue = Promise.resolve();
  const engraveCache = new Map();

  // 等一帧让结果面板真正可见/宽度定下来；后台或离屏窗口 rAF 可能不触发，故加超时兜底
  function nextPaint() {
    return new Promise(resolve => {
      let done = false;
      const fire = () => { if (!done) { done = true; resolve(); } };
      requestAnimationFrame(() => requestAnimationFrame(fire));
      setTimeout(fire, 120);
    });
  }

  // ---- 上传文件与拖放 ----
  const dropzone = $("#dropzone");
  const fileInput = $("#fileInput");

  function pickFile(file) {
    if (!file) return;
    state.file = file;
    $("#fileName").textContent = file.name + "  (" + (file.size / 1048576).toFixed(1) + " MB)";
    $("#fileInfo").hidden = false;
    dropzone.style.display = "none";
    $("#startBtn").disabled = false;
    $("#errorBox").hidden = true;
  }

  fileInput.addEventListener("change", (e) => pickFile(e.target.files[0]));
  ["dragenter", "dragover"].forEach(ev => dropzone.addEventListener(ev, (e) => {
    e.preventDefault(); dropzone.classList.add("dragover");
  }));
  ["dragleave", "drop"].forEach(ev => dropzone.addEventListener(ev, (e) => {
    e.preventDefault(); dropzone.classList.remove("dragover");
  }));
  dropzone.addEventListener("drop", (e) => pickFile(e.dataTransfer.files[0]));
  $("#changeBtn").addEventListener("click", () => fileInput.click());
  $("#newBtn").addEventListener("click", () => location.reload());

  // ---- 歌词模式切换 ----
  async function refreshLyricStatus() {
    const box = $("#lyricStatus");
    box.hidden = false;
    box.className = "lyric-status";
    box.textContent = "正在检查本地语音模型…";
    const model = $("#lyricModel").value;
    try {
      const r = await fetch("/api/lyrics-status?model=" + encodeURIComponent(model));
      const s = await r.json();
      if (!s.available) {
        box.classList.add("error");
        box.textContent = "自动识别不可用：" + s.reason;
        return;
      }
      const ready = s.model_ready ? "已缓存，可离线使用" : "首次运行需联网下载一次";
      if (!s.model_ready) box.classList.add("warn");
      box.textContent = `本地语音识别就绪 · ${s.model}（${ready}）· ${s.hint}。${s.note}`;
    } catch (e) {
      box.classList.add("error");
      box.textContent = "无法检查语音模型状态：" + e.message;
    }
  }

  document.querySelectorAll(".tab[data-lyric-mode]").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab[data-lyric-mode]").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      state.lyricMode = btn.dataset.lyricMode;
      const ta = $("#lyricsInput");
      const isAuto = state.lyricMode === "auto";
      $("#lyricAsrRow").hidden = !isAuto;
      $("#lyricStatus").hidden = !isAuto;
      if (isAuto) {
        ta.placeholder = "识别结果会显示在这里（可先跑一次，再复制修正后重新粘贴）";
        ta.readOnly = true;
        refreshLyricStatus();
      } else if (state.lyricMode === "none") {
        ta.placeholder = "已选择不要歌词";
        ta.readOnly = true;
      } else {
        ta.placeholder = "粘贴歌词文本，会自动逐字对齐到各声部（可带 [00:12.00] 时间标签）";
        ta.readOnly = false;
      }
    });
  });
  $("#lyricModel").addEventListener("change", () => {
    if (state.lyricMode === "auto") refreshLyricStatus();
  });

  // ---- 三视图：显示开关 / 布局模式 ----
  const paneOf = { staff: "#paneStaff", jianpu: "#paneJianpu", lyrics: "#paneLyrics" };
  [["#showStaff", "staff"], ["#showJianpu", "jianpu"], ["#showLyrics", "lyrics"]].forEach(([sel, key]) => {
    $(sel).addEventListener("change", (e) => {
      $(paneOf[key]).classList.toggle("off", !e.target.checked);
      if (key === "staff" && e.target.checked) requestAnimationFrame(() => rerenderStaff());
      else requestAnimationFrame(() => syncPanes(Math.max(0, state.sysIndex), true));
    });
  });
  document.querySelectorAll(".vmode").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".vmode").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      state.mode = btn.dataset.mode;
      $("#scoreStage").dataset.mode = state.mode;
      // 容器宽度变化后 OSMD 需按新宽度重绘，否则谱面被拉伸/压扁
      requestAnimationFrame(() => rerenderStaff());
    });
  });
  // 一键单独看：复用上面的显示开关，单面板自动占满整个舞台
  const soloMap = {
    all: ["#showStaff", "#showJianpu", "#showLyrics"],
    staff: ["#showStaff"], jianpu: ["#showJianpu"], lyrics: ["#showLyrics"],
  };
  const soloChks = ["#showStaff", "#showJianpu", "#showLyrics"];
  document.querySelectorAll(".solo").forEach(btn => {
    btn.addEventListener("click", () => {
      const on = new Set(soloMap[btn.dataset.solo] || soloMap.all);
      soloChks.forEach(sel => {
        const el = $(sel);
        const want = on.has(sel);
        if (el.checked !== want) { el.checked = want; el.dispatchEvent(new Event("change")); }
      });
      document.querySelectorAll(".solo").forEach(b => b.classList.toggle("active", b === btn));
      // 左右分栏对单面板没有意义，自动切回上下同屏
      if (btn.dataset.solo !== "all" && state.mode !== "stack") {
        document.querySelector('.vmode[data-mode="stack"]')?.click();
      }
      requestAnimationFrame(() => rerenderStaff());
    });
  });
  // 手动改复选框时取消「快速切换」的高亮
  soloChks.forEach(sel => $(sel).addEventListener("change", () => {
    document.querySelectorAll(".solo").forEach(b => b.classList.remove("active"));
  }));
  $("#followChk").addEventListener("change", (e) => { state.follow = e.target.checked; });

  // ---- 开始扒谱 ----
  $("#startBtn").addEventListener("click", async () => {
    const btn = $("#startBtn");
    btn.disabled = true;
    $("#progress").hidden = false;
    $("#errorBox").hidden = true;
    $("#progressText").textContent = state.lyricMode === "auto"
      ? "正在分析音频并本地识别歌词（首次需下载语音模型，长音频可能需要几分钟）…"
      : "正在分析音频（本地模型，多声部分配，长音频可能需要一两分钟）…";

    const form = new FormData();
    form.append("audio", state.file);
    form.append("lyrics", $("#lyricsInput").value.trim());
    form.append("auto_lyrics", state.lyricMode === "auto" ? "1" : "0");
    if (state.lyricMode === "auto") {
      form.append("lyric_model", $("#lyricModel").value);
      form.append("lyric_lang", $("#lyricLang").value);
    }
    if ($("#bpmInput").value.trim()) form.append("bpm", $("#bpmInput").value.trim());
    if ($("#keyInput").value) form.append("key", $("#keyInput").value);
    form.append("voices", $("#voicesInput").value);
    form.append("preset", $("#presetInput").value);
    form.append("onset", $("#onsetInput").value);
    form.append("frame", $("#frameInput").value);

    try {
      const resp = await fetch("/api/transcribe", { method: "POST", body: form });
      const data = await resp.json();
      if (!data.ok) throw new Error(data.error || "扒谱失败");
      state.result = data;
      // 必须先切布局并显示结果面板，让 OSMD 在可见的宽容器里渲染；
      // 否则 SVG 会按隐藏时的窄宽度定死，之后不再重绘，谱面就变形了
      $("#setupPanel").style.display = "none";
      $("#resultPanel").hidden = false;
      $(".layout").classList.add("result-mode");
      await nextPaint();
      await renderResult(data);
    } catch (err) {
      $("#errorBox").textContent = "出错：" + err.message;
      $("#errorBox").hidden = false;
      btn.disabled = false;
    } finally {
      $("#progress").hidden = true;
    }
  });

  // ---- 歌词自动识别状态提示 ----
  const LANG_NAME = { zh: "中文", en: "英语", sw: "斯瓦希里语", ja: "日语", ko: "韩语",
    fr: "法语", es: "西班牙语", de: "德语", it: "意大利语", la: "拉丁语" };

  function showLyricNotice(data) {
    const box = $("#lyricNotice");
    const st = data.lyrics_status;
    if (!st || st.source !== "auto") { box.hidden = true; box.innerHTML = ""; return; }
    box.hidden = false;
    if (st.ok) {
      const lang = LANG_NAME[st.language] || st.language || "自动检测";
      box.className = "lyric-notice";
      box.innerHTML = `本地语音识别完成：<b>${esc(lang)}</b>（置信度 ${st.language_probability ?? "-"}）· ` +
        `${esc(st.model || "")} · ${st.chars || 0} 字 / ${st.segments || 0} 段 · ${st.elapsed || 0}s。` +
        `每个字按识别时间戳贴到最近的音符时刻，可在「AI 校对」里人工修正。` +
        `<button type="button" id="copyLyricBtn">复制识别文本</button>`;
      const btn = $("#copyLyricBtn");
      if (btn) btn.addEventListener("click", () => {
        const text = data.lyrics_detected || "";
        const done = () => { btn.textContent = "已复制"; setTimeout(() => { btn.textContent = "复制识别文本"; }, 1600); };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(done, () => { btn.textContent = "复制失败"; });
        } else {
          const ta = document.createElement("textarea");
          ta.value = text; document.body.appendChild(ta); ta.select();
          try { document.execCommand("copy"); done(); } catch (e) { btn.textContent = "复制失败"; }
          ta.remove();
        }
      });
    } else {
      box.className = "lyric-notice error";
      box.innerHTML = `<b>歌词自动识别失败</b>：${esc(st.error || "未知原因")}<br>${esc(st.hint || "")}`;
    }
  }

  // ---- 渲染结果 ----
  async function renderResult(data) {
    state.result = data;
    const labels = (data.parts || []).map(p => p.label).join(" / ");
    $("#resultTitle").textContent = data.title;
    $("#resultMeta").textContent =
      `${data.measures} 小节 · ${data.notes.length} 个音符 · ${data.bpm} BPM${data.bpm_source === "manual" ? "（手填）" : "（自动估）"} · 1=${data.key_name}` +
      ` · ${data.parts.length} 声部（${labels}）` +
      (data.lyrics_status && data.lyrics_status.source === "auto"
        ? (data.lyrics_status.ok
            ? ` · 自动识别 ${data.lyrics_status.chars || 0} 字（${LANG_NAME[data.lyrics_status.language] || data.lyrics_status.language || "自动"}）`
            : " · 歌词自动识别失败")
        : "");
    showLyricNotice(data);

    state.notesByIndex = new Map(data.notes.map(n => [n.index, n]));
    state.sysCount = Math.ceil((data.measures || 0) / MEASURES_PER_SYSTEM);
    state.sysIndex = -1;
    state.karaokeSys = -1;
    state.activeIndices = new Set();
    state.vrvActive = new Set();
    state.tmIds = new Set();
    state.engrave = null;

    const audio = $("#audio");
    audio.src = data.audio_url;
    audio.load();
    audio.addEventListener("loadedmetadata", () => {
      $("#durTime").textContent = fmt(audio.duration);
      $("#seek").max = String(audio.duration || 100);
    }, { once: true });
    $("#durTime").textContent = fmt(data.duration);
    $("#seek").max = String(data.duration || 100);
    $("#dlXml").href = data.musicxml_url;
    $("#dlXml").download = data.title + ".musicxml";
    $("#jianpuKey").textContent =
      `1 = ${data.key_name}　（数字上/下方的点为高/低八度，下划线为节奏，竖线为小节线）`;

    renderJianpu(data);
    renderLyrics(data);
    state.reviewItems = buildReviewItems(data);
    state.reviewDone = new Set();
    refreshReview();
    applyReviewMarks();
    await renderStaff(data);
    state.sysIndex = 0;
    markCurrentSystem(0);
    syncPanes(0, true);
    refreshBadge();
  }

  let resizeObserver = null;
  // Verovio 排版的 A4 分页 SVG：note id 就是 MusicXML 里的 n<index>，
  // 与 result.json 的全局 index 天然一致，不再需要 OSMD 的图形对象映射。
  async function renderStaff(data) {
    const container = $("#osmdContainer");
    container.innerHTML = "";
    try {
      const eng = await loadEngrave(data);
      if (!eng) throw new Error("Verovio 排版暂不可用，请点下方「重试」");
      state.engrave = eng;
      state.tmIds = buildTimemapIndex();
      container.innerHTML = eng.pages.map((svg, i) =>
        `<div class="staff-page" data-page="${i + 1}">${svg}</div>`).join("");
      await nextPaint();
      computeStaffSystems();
      ensureStaffCursor();
      observeStaffResize();
      applyStaffFit();
    } catch (e) {
      container.innerHTML = '<div class="lyric-empty staff-error">五线谱排版失败：' + esc(e.message) +
        '<div class="staff-error-hint">可先点「重试」；若持续失败，请 Cmd+Q 完全退出并重新打开 app。</div>' +
        '<button type="button" class="btn-ghost staff-retry" id="staffRetry">重试排版</button></div>';
      state.engrave = null;
      state.staffSystems = [];
      const retry = container.querySelector("#staffRetry");
      if (retry) retry.addEventListener("click", () => {
        if (!state.result) return;
        invalidateEngrave(state.result.job_id);
        renderStaff(state.result);
      });
    }
  }

  // Verovio 的 SVG 是静态的（一次排版、按需缓存），布局变化只靠 CSS 缩放，无需重绘或重新映射
  function observeStaffRedraw() {}
  // 五线谱 A4 页默认按面板宽度铺满（适合细看）；「适应页面」改为按面板高度缩放，一屏看整页
  function applyStaffFit() {
    const fit = $("#paneStaff").dataset.fit === "page";
    const scroller = $("#staffScroll");
    const h = Math.max(160, (scroller ? scroller.clientHeight : 0) - 24);
    $("#osmdContainer").querySelectorAll(".staff-page > svg").forEach(svg => {
      if (fit) { svg.style.height = h + "px"; svg.style.width = "auto"; }
      else { svg.style.height = ""; svg.style.width = ""; }
    });
  }
  function rerenderStaff() {
    if (!state.engrave) return;
    applyStaffFit();
    computeStaffSystems();
    applyHighlights();
  }
  function observeStaffResize() {
    if (resizeObserver || typeof ResizeObserver === "undefined") return;
    const container = $("#osmdContainer");
    let timer = null;
    resizeObserver = new ResizeObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(rerenderStaff, 200);
    });
    resizeObserver.observe(container);
  }

  function staffCursorTop(px) {
    return ($("#osmdContainer").offsetTop || 0) + px;
  }

  function ensureStaffCursor() {
    // 放在滚动容器里（而不是 OSMD 的 container），OSMD 自行重绘时不会被清掉
    const scroller = $("#staffScroll");
    let cursor = scroller.querySelector(".staff-cursor");
    if (!cursor) {
      cursor = document.createElement("div");
      cursor.className = "staff-cursor";
      cursor.style.display = "none";
      scroller.appendChild(cursor);
    }
    return cursor;
  }

  // Verovio 的 A4 谱行（g.system）→ 按「4 小节一段」聚合的像素范围，
  // 与简谱/歌词段号一一对应。音符 id 即全局 index，可直接查 DOM 定位谱行。
  function computeStaffSystems() {
    state.staffSystems = [];
    const container = $("#osmdContainer");
    if (!state.engrave || !state.result || !container.querySelector("svg")) return;
    const cRect = container.getBoundingClientRect();
    const systems = [...container.querySelectorAll("g.system")];
    if (!systems.length) return;
    const boxes = systems.map(g => {
      const r = g.getBoundingClientRect();
      return { y: r.top - cRect.top, h: Math.max(20, r.height), el: g };
    }).sort((a, b) => a.y - b.y);
    const segs = [];
    for (let sys = 0; sys < state.sysCount; sys++) {
      const m0 = sys * MEASURES_PER_SYSTEM + 1;
      const first = state.result.notes.find(n =>
        n.measure >= m0 && n.measure < m0 + MEASURES_PER_SYSTEM && !n.is_rest);
      let box = null;
      if (first != null) {
        const g = document.getElementById("n" + first.index)?.closest("g.system");
        if (g) box = boxes.find(b => b.el === g) || null;
      }
      if (box) segs[sys] = { y: box.y, end: box.y + box.h };
      else {
        const prev = segs[sys - 1];
        const y = prev ? prev.end : 0;
        segs[sys] = { y, end: y + 20 };
      }
    }
    state.staffSystems = segs.map(s => ({ y: s.y, h: Math.max(20, s.end - s.y) }));
  }

  // ---- 分声部简谱：按 system（每 4 小节 × 各声部）编排，贴近合唱总谱 ----
  function buildJianpuHtml(data) {
    const parts = data.parts || [];
    const total = data.measures || 0;
    let html = "";
    for (let m0 = 1; m0 <= total; m0 += MEASURES_PER_SYSTEM) {
      const mEnd = Math.min(m0 + MEASURES_PER_SYSTEM, total + 1);
      // 小节宽度按「该小节各声部最大音符数」加权，保证三声部小节线上下对齐，
      // 同时让密集小节拿到足够宽度（等宽分配时 14 音符的小节必然溢出 A4）。
      const weights = [];
      let maxRowTotal = 1;
      for (let pi = parts.length - 1; pi >= 0; pi--) {
        const measures = parts[pi].measures || [];
        let rowTotal = 0;
        for (let m = m0; m < mEnd; m++) {
          const c = ((measures[m - 1]) || []).length;
          const k = m - m0;
          weights[k] = Math.max(weights[k] || 1, c, 2);
          rowTotal += c;
        }
        maxRowTotal = Math.max(maxRowTotal, rowTotal);
      }
      // 字号按该 system 最密的一行自适应：A4 简谱可用宽约 166mm，
      // 每音符约 166/maxRowTotal mm，留出 "b7" 两字符与减时线的余量。
      const fs = Math.max(9, Math.min(15, 400 / maxRowTotal));
      html += `<div class="jp-system" style="--jp-fs:${fs.toFixed(1)}pt">`;
      html += '<div class="jp-system-head">';
      html += `<span class="jp-system-no">${m0}</span>`;
      html += `<span class="jp-key-tag">1=${data.key_name}　♩=${Math.round(data.bpm)}</span>`;
      html += "</div>";
      // 声部从高到低显示（Soprano 在最上）
      for (let pi = parts.length - 1; pi >= 0; pi--) {
        const p = parts[pi];
        html += '<div class="jp-part-row">';
        html += `<span class="jp-part-name" title="${esc(p.label)}">${esc(p.label.slice(0, 1))}</span>`;
        html += '<div class="jp-measures">';
        for (let m = m0; m < mEnd; m++) {
          const events = (p.measures && p.measures[m - 1]) || [];
          html += `<div class="jp-measure" style="flex:${weights[m - m0]} 1 0"><div class="jp-notes">`;
          events.forEach(ev => {
            const idx = ev.is_rest ? "" : ` data-index="${ev.index}"`;
            const cls = ev.is_rest ? "jp-note jp-rest" : "jp-note";
            html += `<div class="${cls}"${idx}>`;
            html += `<div class="jp-dot-top">${ev.octave > 0 ? "•".repeat(Math.min(ev.octave, 2)) : ""}</div>`;
            html += `<div class="jp-digit">${esc(ev.jianpu || "0")}</div>`;
            const bars = ev.duration_beats <= 0.3 ? 2 : (ev.duration_beats <= 0.6 ? 1 : 0);
            html += `<div class="jp-under">${'<div class="bar"></div>'.repeat(bars)}</div>`;
            html += `<div class="jp-dot-bottom">${ev.octave < 0 ? "•".repeat(Math.min(-ev.octave, 2)) : ""}</div>`;
            html += `<div class="jp-lyric">${esc(ev.lyric || "")}</div>`;
            html += "</div>";
          });
          html += "</div></div>";
        }
        html += "</div></div>";
      }
      html += "</div>";
    }
    return html;
  }

  function renderJianpu(data) {
    const lines = $("#jianpuLines");
    state.systemsHtml = buildJianpuHtml(data);
    lines.innerHTML = state.systemsHtml;
    state.jpEls = new Map();
    lines.querySelectorAll(".jp-note[data-index]").forEach(el => {
      state.jpEls.set(Number(el.dataset.index), el);
    });
  }

  // 歌词按简谱 system 分组，和五线谱/简谱共用同一段号
  function renderLyrics(data) {
    const wrap = $("#lyricLines");
    wrap.innerHTML = "";
    state.lyricEls = [];
    const withLyric = data.notes.filter(n => n.lyric);
    if (!withLyric.length) {
      const st = data.lyrics_status || {};
      wrap.innerHTML = st.source === "auto" && st.error
        ? `<span class="lyric-empty">自动识别歌词失败：${esc(st.error)}<br>${esc(st.hint || "")}</span>`
        : '<span class="lyric-empty">（未包含歌词，可在新建时粘贴歌词，或选「自动识别」由本地语音模型识别后重新扒谱）</span>';
      renderKaraoke(-1, -1);
      return;
    }
    // 按唯一时刻去重（同一时刻各声部共享一个字），并按小节归段
    const seen = new Set();
    const chars = [];
    data.notes.forEach(n => {
      if (!n.lyric || seen.has(n.onset)) return;
      seen.add(n.onset);
      chars.push({ onset: n.onset, ch: n.lyric, measure: n.measure });
    });
    const secPerMeasure = 60 / Math.max(data.bpm, 1) * (data.beats_per_measure || 4);
    for (let s = 0; s < state.sysCount; s++) {
      const line = document.createElement("div");
      line.className = "lyric-line";
      const no = document.createElement("span");
      no.className = "lyric-line-no";
      no.textContent = String(s * MEASURES_PER_SYSTEM + 1);
      line.appendChild(no);
      chars.filter(c => c.measure == null
        ? Math.floor(c.onset / secPerMeasure / MEASURES_PER_SYSTEM) === s
        : Math.floor(((c.measure || 1) - 1) / MEASURES_PER_SYSTEM) === s
      ).forEach(c => {
        const el = document.createElement("span");
        el.className = "lyric-char";
        el.textContent = c.ch;
        el.dataset.onset = c.onset;
        el.dataset.sys = String(s);
        line.appendChild(el);
        state.lyricEls.push(el);
      });
      wrap.appendChild(line);
    }
    renderKaraoke(0, -1);
  }

  // 大字歌词条：显示当前段歌词，当前字放大高亮
  function renderKaraoke(sys, onset) {
    const box = $("#karaoke");
    if (sys < 0 || !state.lyricEls.length) {
      box.innerHTML = '<span class="k-empty">（未包含歌词）</span>';
      state.karaokeEls = [];
      state.karaokeSys = -1;
      return;
    }
    if (sys !== state.karaokeSys) {
      box.innerHTML = "";
      state.karaokeEls = [];
      state.lyricEls.filter(el => Number(el.dataset.sys) === sys).forEach(el => {
        const k = document.createElement("span");
        k.className = "k-char";
        k.textContent = el.textContent;
        k.dataset.onset = el.dataset.onset;
        box.appendChild(k);
        state.karaokeEls.push(k);
      });
      if (!state.karaokeEls.length) box.innerHTML = '<span class="k-empty">（本段无歌词）</span>';
      state.karaokeSys = sys;
    }
    state.karaokeEls.forEach(el => {
      el.classList.toggle("active", Math.abs(Number(el.dataset.onset) - onset) < 0.02);
    });
  }

  // ---- 播放同步：按时间找出所有声部当前同时响的音符 ----
  let rafId = null;
  // 只绑定一次；打开历史任务时用 state.result 取当前数据，避免重复监听旧任务
  function bindPlayback() {
    const audio = $("#audio");
    const seek = $("#seek");

    const onTime = () => {
      $("#curTime").textContent = fmt(audio.currentTime);
      if (!audio.seeking) seek.value = String(audio.currentTime || 0);
      const d = state.result;
      if (!d) return;
      const active = activeNotesAt(d.notes, audio.currentTime);
      setActive(active, state.follow, audio.currentTime);
    };
    audio.addEventListener("timeupdate", onTime);
    audio.addEventListener("seeking", onTime);
    audio.addEventListener("play", () => {
      const loop = () => { onTime(); rafId = requestAnimationFrame(loop); };
      rafId = requestAnimationFrame(loop);
    });
    audio.addEventListener("pause", () => { if (rafId) cancelAnimationFrame(rafId); });
    audio.addEventListener("ended", () => { if (rafId) cancelAnimationFrame(rafId); setActive([], false, audio.currentTime); });
    seek.addEventListener("input", () => { audio.currentTime = Number(seek.value); onTime(); });
  }

  function activeNotesAt(notes, t) {
    const out = [];
    for (const n of notes) {
      if (t >= n.onset - 0.02 && t <= n.offset + 0.02) out.push(n);
      else if (n.onset > t + 0.5) break;
    }
    return out;
  }

  function measureAtTime(t, data) {
    if (!data) return 1;
    const secPerMeasure = 60 / Math.max(data.bpm, 1) * (data.beats_per_measure || 4);
    return Math.max(1, Math.floor(t / secPerMeasure) + 1);
  }

  function setActive(active, follow, t) {
    const indices = new Set(active.map(n => n.index));
    const changed = indices.size !== state.activeIndices.size ||
      ![...indices].every(i => state.activeIndices.has(i));
    if (changed) {
      state.activeIndices = indices;
      applyHighlights(active);
    }
    // 五线谱高亮每帧按 timemap 更新（即使音符集合没变，也可能跨越 on/off 边界）
    updateStaffHighlight(t || 0);
    // 当前段：优先用发声音符的小节，休止/间隙时按时间推算
    const measure = active.length ? active[0].measure : measureAtTime(t || 0, state.result);
    let sys = Math.floor(((measure || 1) - 1) / MEASURES_PER_SYSTEM);
    sys = Math.max(0, Math.min(state.sysCount - 1, sys));
    if (sys !== state.sysIndex) {
      state.sysIndex = sys;
      markCurrentSystem(sys);
      if (follow) syncPanes(sys);
    }
    if (changed) {
      const cur = active.length ? active[0].onset : -1;
      renderKaraoke(sys, cur);
    }
  }

  // Verovio timemap 的 tstamp 是「记谱时间轴」（按时值累加），与原音频时间可能有漂移；
  // 但 timemap 里的 n<id> 与 MusicXML/SVG 的 id、result 的全局 index 是同一套。
  // 因此：发声判定用 result 的 onset/offset（真实音频时间），
  // timemap 用来确认谱面确实存在的音符 id 与页码，保证高亮只落在真实谱面元素上。
  function buildTimemapIndex() {
    const tm = state.engrave?.timemap;
    const ids = new Set();
    (tm || []).forEach(e => {
      (e.on || []).forEach(i => ids.add(i));
      (e.off || []).forEach(i => ids.add(i));
    });
    return ids;
  }

  function timemapOnAt(t) {
    const tm = state.engrave?.timemap;
    if (!tm || !tm.length) return null;
    const on = new Set();
    for (const e of tm) {
      if (e.t > t + 0.02) break;
      (e.off || []).forEach(i => on.delete(i));
      (e.on || []).forEach(i => on.add(i));
    }
    return on;
  }

  function updateStaffHighlight(t) {
    const on = new Set();
    state.activeIndices.forEach(i => { if (!state.tmIds.size || state.tmIds.has(i)) on.add(i); });
    const prev = state.vrvActive;
    prev.forEach(i => {
      if (!on.has(i)) document.getElementById("n" + i)?.classList.remove("vrv-note-active");
    });
    on.forEach(i => {
      if (!prev.has(i)) document.getElementById("n" + i)?.classList.add("vrv-note-active");
    });
    state.vrvActive = on;
  }

  function applyHighlights(active) {
    const indices = state.activeIndices;
    const onsets = new Set((active || [...indices].map(i => state.notesByIndex.get(i)).filter(Boolean))
      .map(n => n.onset));
    state.jpEls.forEach((el, i) => el.classList.toggle("active", indices.has(i)));
    state.lyricEls.forEach(el => el.classList.toggle("active", onsets.has(Number(el.dataset.onset))));
    updateStaffHighlight($("#audio").currentTime || 0);
  }

  function markCurrentSystem(sys) {
    document.querySelectorAll(".jp-system").forEach((el, i) => el.classList.toggle("current", i === sys));
    document.querySelectorAll(".lyric-line").forEach((el, i) => el.classList.toggle("current", i === sys));
    const cursor = ensureStaffCursor();
    const m = state.staffSystems[Math.min(sys, state.staffSystems.length - 1)];
    if (m) {
      cursor.style.display = "block";
      cursor.style.top = staffCursorTop(m.y) + "px";
      cursor.style.height = m.h + "px";
    } else cursor.style.display = "none";
    const label = `第 ${sys * MEASURES_PER_SYSTEM + 1} 小节 · ${sys + 1}/${state.sysCount} 段`;
    $("#staffPos").textContent = label;
    $("#jianpuPos").textContent = label;
    $("#lyricPos").textContent = label;
  }

  // 三个视图滚到同一段（播放跟随 / 手动滚动联动共用）
  function scrollToEl(scroller, el, bias) {
    if (!scroller || !el) return;
    const s = scroller.getBoundingClientRect();
    const e = el.getBoundingClientRect();
    const delta = e.top - s.top;
    const top = scroller.scrollTop + delta - scroller.clientHeight * (bias == null ? 0.2 : bias);
    scroller.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
  }

  function syncPanes(sys, force) {
    if (state.syncing && !force) return;
    sys = Math.max(0, Math.min(state.sysCount - 1, sys));
    state.syncing = true;
    state.syncUntil = Date.now() + 650;
    const cursor = ensureStaffCursor();
    const m = state.staffSystems[Math.min(sys, state.staffSystems.length - 1)];
    if (m && !$("#paneStaff").classList.contains("off")) {
      cursor.style.display = "block";
      cursor.style.top = staffCursorTop(m.y) + "px";
      cursor.style.height = m.h + "px";
      scrollToEl($("#staffScroll"), cursor, 0.18);
    }
    const jp = $("#jianpuLines").querySelectorAll(".jp-system")[sys];
    if (jp && !$("#paneJianpu").classList.contains("off")) scrollToEl($("#jianpuScroll"), jp, 0.12);
    const ly = $("#lyricLines").querySelectorAll(".lyric-line")[sys];
    if (ly && !$("#paneLyrics").classList.contains("off")) scrollToEl($("#lyricScroll"), ly, 0.15);
    setTimeout(() => { state.syncing = false; }, 80);
  }

  // 手动滚动任一视图，另外两个跟到同一段（不改变播放位置）
  function bindScrollSync() {
    const indexFromScroll = (scroller, selector) => {
      const items = [...scroller.querySelectorAll(selector)];
      if (!items.length) return -1;
      const sr = scroller.getBoundingClientRect();
      const line = sr.top + sr.height * 0.28;
      let idx = 0;
      items.forEach((el, i) => { if (el.getBoundingClientRect().top <= line) idx = i; });
      return idx;
    };
    const link = (sel, getter) => {
      const sc = $(sel);
      let timer = null;
      sc.addEventListener("scroll", () => {
        if (state.syncing || Date.now() < state.syncUntil) return;
        clearTimeout(timer);
        timer = setTimeout(() => {
          const i = getter();
          if (i < 0 || i === state.sysIndex) return;
          state.sysIndex = i;
          markCurrentSystem(i);
          syncPanes(i, true);
        }, 110);
      });
    };
    link("#jianpuScroll", () => indexFromScroll($("#jianpuScroll"), ".jp-system"));
    link("#lyricScroll", () => indexFromScroll($("#lyricScroll"), ".lyric-line"));
    link("#staffScroll", () => {
      if (!state.staffSystems.length) return -1;
      const sc = $("#staffScroll");
      const c = ensureStaffCursor();
      const center = sc.scrollTop + sc.clientHeight * 0.28 - staffCursorTop(0);
      let idx = 0;
      state.staffSystems.forEach((m, i) => { if (m.y <= center) idx = i; });
      return idx;
    });
  }

  // 点谱面/歌词任意位置 → 音频跳到对应时刻，三视图一起跟随（同样只绑一次）
  function bindClickSeek() {
    const seek = (t) => {
      const audio = $("#audio");
      if (!isFinite(t) || !state.result) return;
      audio.currentTime = Math.max(0, t - 0.01);
      const active = activeNotesAt(state.result.notes, audio.currentTime);
      setActive(active, true, audio.currentTime);
    };
    $("#jianpuLines").addEventListener("click", (e) => {
      const el = e.target.closest(".jp-note[data-index]");
      if (!el) return;
      const n = state.notesByIndex.get(Number(el.dataset.index));
      if (n) seek(n.onset);
    });
    $("#lyricLines").addEventListener("click", (e) => {
      const el = e.target.closest(".lyric-char[data-onset]");
      if (el) seek(Number(el.dataset.onset));
    });
    $("#karaoke").addEventListener("click", (e) => {
      const el = e.target.closest(".k-char[data-onset]");
      if (el) seek(Number(el.dataset.onset));
    });
    $("#osmdContainer").addEventListener("click", (e) => {
      // Verovio 的 <g class="note" id="n<index>"> 直接携带全局 index
      let node = e.target;
      const container = $("#osmdContainer");
      while (node && node !== container) {
        if (/^n\d+$/.test(node.id || "")) {
          const n = state.notesByIndex.get(Number(node.id.slice(1)));
          if (n) seek(n.onset);
          return;
        }
        node = node.parentElement;
      }
    });
  }

  // ---- A4 分页打印 ----
  const PRINT_SCOPE_LABEL = { all: "五线谱 + 简谱", staff: "仅五线谱", jianpu: "仅简谱" };

  function currentPrintScope() {
    const on = document.querySelector("#printScope .solo.active");
    return PRINT_SCOPE_LABEL[on?.dataset.scope] ? on.dataset.scope : "all";
  }

  document.querySelectorAll("#printScope .solo").forEach(b => {
    b.addEventListener("click", () => {
      document.querySelectorAll("#printScope .solo").forEach(x => x.classList.toggle("active", x === b));
    });
  });

  $("#printBtn").addEventListener("click", async () => {
    if (!state.result) return;
    const btn = $("#printBtn");
    const scope = currentPrintScope();
    btn.textContent = "正在生成 A4 分页…";
    btn.disabled = true;
    try {
      const html = await buildPrintHtml(state.result, scope);
      const resp = await fetch(`/api/save-print/${state.result.job_id}`, {
        method: "POST",
        headers: { "Content-Type": "text/html; charset=utf-8" },
        body: html,
      });
      const d = await resp.json();
      if (!d.ok) throw new Error(d.error || "生成打印页失败");
      window.location.href = `${d.url}?scope=${encodeURIComponent(scope)}`;
    } catch (e) {
      $("#errorBox").textContent = "打印页生成失败：" + e.message;
      $("#errorBox").hidden = false;
      btn.textContent = "A4 打印 / 分页预览";
      btn.disabled = false;
    }
  });

  function loadEngrave(data) {
    const id = data.job_id;
    if (engraveCache.has(id)) return engraveCache.get(id);
    const p = engraveQueue.then(async () => {
      try {
        const r = await fetch(`/api/engrave/${id}`);
        const e = await r.json();
        return e.ok ? e : null;
      } catch (_) { return null; }
    });
    engraveQueue = p.catch(() => null);
    engraveCache.set(id, p);
    return p;
  }

  function invalidateEngrave(id) { engraveCache.delete(id); }

  async function buildPrintHtml(data, scope = "all") {
    if (!PRINT_SCOPE_LABEL[scope]) scope = "all";
    const title = esc(data.title || "扒谱结果");
    const css = `
      @page { size: A4 portrait; margin: 12mm 10mm; }
      * { box-sizing: border-box; }
      body { margin:0; font-family: -apple-system,"PingFang SC",serif; color:#111; background:#eee; }
      .bar-top { text-align:center; margin-bottom:6mm; }
      .bar-top h1 { font-size:20pt; margin:0 0 2mm; }
      .bar-top .sub { font-size:9pt; color:#555; }
      .a4-page { width:190mm; min-height:273mm; background:#fff; padding:8mm 8mm 10mm; margin:6mm auto;
                 box-shadow:0 2px 10px rgba(0,0,0,.12); page-break-after:always; position:relative; }
      .a4-page:last-child { page-break-after:auto; }
      .page-no { position:absolute; bottom:4mm; right:8mm; font-size:9pt; color:#888; }
      .page-credit { position:absolute; bottom:4mm; left:8mm; font-size:8pt; color:#999; }
      @media print { .page-credit { left:0; bottom:2mm; } }
      .page-title { font-size:11pt; font-weight:600; margin:0 0 3mm; border-bottom:1px solid #ccc; padding-bottom:1mm; }
      .jp-system { margin:0 0 5mm; max-width:100%; overflow:hidden; }
      .jp-system-head { font-size:9pt; color:#555; display:flex; justify-content:space-between; border-bottom:1px solid #ddd; margin-bottom:1mm; }
      .jp-part-row { display:flex; align-items:stretch; margin:0.5mm 0; min-width:0; }
      .jp-part-name { width:8mm; flex:none; font-size:10pt; font-weight:600; display:flex; align-items:center; }
      .jp-measures { display:flex; flex:1 1 0; min-width:0; }
      .jp-measure { flex:1 1 0; min-width:0; border-left:1px solid #333; padding-left:0.8mm; }
      .jp-notes { display:flex; align-items:flex-end; min-width:0; min-height:9mm; }
      .jp-note { display:flex; flex-direction:column; align-items:center; flex:1 1 0; min-width:0;
                 overflow:hidden; font-family:"Times New Roman",serif; }
      .jp-digit { font-size:var(--jp-fs,15pt); font-weight:600; line-height:1.1; white-space:nowrap; }
      .jp-dot-top,.jp-dot-bottom { height:2mm; font-size:calc(var(--jp-fs,15pt) * .6); line-height:2mm; white-space:nowrap; }
      .jp-under { height:2mm; display:flex; align-items:flex-start; justify-content:center; min-width:0; }
      .jp-under .bar { width:42%; max-width:4mm; border-top:1.5px solid #111; margin-top:0.5mm; }
      .jp-lyric { height:4mm; font-size:min(9pt, calc(var(--jp-fs,15pt) * .7));
                  font-family:-apple-system,"PingFang SC",sans-serif; white-space:nowrap; overflow:hidden; }
      .staff-page-svg { width:100%; }
      .staff-page-svg > svg { width:100%; height:auto; display:block; }
      .print-toolbar { position:sticky; top:0; z-index:20; display:flex; gap:12px; align-items:center;
                       padding:8px 14px; background:#fff; border-bottom:1px solid #ddd;
                       font-family:-apple-system,"PingFang SC",sans-serif; font-size:10pt; }
      .print-toolbar a { color:#2563eb; text-decoration:none; font-weight:600; }
      .print-toolbar a:hover { text-decoration:underline; }
      .print-toolbar button { border:1px solid #ccc; background:#f7f7f8; border-radius:6px;
                              padding:4px 10px; font-size:10pt; cursor:pointer; }
      .print-toolbar .hint { margin-left:auto; color:#888; font-size:9pt; }
      .print-toolbar .scope-btn { border:1px solid #ccc; background:#f7f7f8; border-radius:6px;
                                  padding:4px 10px; font-size:10pt; cursor:pointer; }
      .print-toolbar .scope-btn.on { background:#2563eb; color:#fff; border-color:#2563eb; font-weight:600; }
      .print-toolbar .scope-label { color:#666; font-size:9pt; }
      body[data-scope="staff"] .a4-page[data-kind="jianpu"],
      body[data-scope="jianpu"] .a4-page[data-kind="staff"] { display:none !important; }
      .a4-page.last-visible { page-break-after:auto; }
      @media print { .print-toolbar { display:none !important; } }
      @media print { body{background:#fff;} .a4-page{box-shadow:none; margin:0; width:auto; min-height:auto; padding:0;} }
    `;
    const sysHtml = state.systemsHtml || buildJianpuHtml(data);
    const temp = document.createElement("div");
    temp.innerHTML = sysHtml;
    const systems = [...temp.querySelectorAll(".jp-system")];
    let jianpuPages = "";
    const PER_PAGE = 4;
    for (let i = 0; i < systems.length; i += PER_PAGE) {
      jianpuPages += `<div class="a4-page" data-kind="jianpu"><div class="page-title">简谱 · 分声部总谱（1=${esc(data.key_name)}　♩=${Math.round(data.bpm)}）</div>`;
      systems.slice(i, i + PER_PAGE).forEach(s => { jianpuPages += s.outerHTML; });
      jianpuPages += `<div class="page-credit">歌谱工坊 · zrmpop · ${REPO_URL}</div>` +
        `<div class="page-no">${Math.floor(i / PER_PAGE) + 1}</div></div>`;
    }
    if (!jianpuPages) jianpuPages = '<div class="a4-page" data-kind="jianpu"><div class="page-title">简谱</div><p>（无内容）</p></div>';

    // 五线谱：直接用 Verovio 排好的 A4 分页 SVG（原生按 system 边界分页，不会切断谱行）
    const eng = state.engrave || await loadEngrave(data);
    let staffPages = "";
    if (eng?.pages?.length) {
      eng.pages.forEach((svg, i) => {
        staffPages += `<div class="a4-page" data-kind="staff"><div class="page-title">五线谱 · ${title}</div>` +
          `<div class="staff-page-svg">${svg}</div>` +
          `<div class="page-credit">歌谱工坊 · zrmpop · ${REPO_URL}</div>` +
          `<div class="page-no">${i + 1} / ${eng.pages.length}</div></div>`;
      });
    } else {
      staffPages = `<div class="a4-page" data-kind="staff"><div class="page-title">五线谱</div><p>（五线谱排版未完成）</p></div>`;
    }

    const backUrl = `/?job=${encodeURIComponent(data.job_id || "")}`;
    const script = `
(function(){
  var labels = {all:"五线谱 + 简谱", staff:"仅五线谱", jianpu:"仅简谱"};
  var baseTitle = ${JSON.stringify(data.title || "扒谱结果")};
  var pages = [].slice.call(document.querySelectorAll(".a4-page"));
  function apply(scope, push){
    if(!labels[scope]) scope = "all";
    document.body.dataset.scope = scope;
    [].forEach.call(document.querySelectorAll(".scope-btn"), function(b){
      if(b.dataset.scope === scope) b.classList.add("on"); else b.classList.remove("on");
    });
    var visible = pages.filter(function(p){ return scope === "all" || p.dataset.kind === scope; });
    pages.forEach(function(p){ p.classList.remove("last-visible"); });
    if(visible.length) visible[visible.length - 1].classList.add("last-visible");
    var note = document.getElementById("scopeNote");
    if(note) note.textContent = scope === "all"
      ? "↑ 五线谱 ↓ 简谱（两种谱式均按 A4 分页）"
      : "当前仅输出 " + labels[scope] + "（按 A4 分页）";
    var hint = document.getElementById("scopeHint");
    if(hint) hint.textContent = "当前输出：" + labels[scope] + " · " + visible.length + " 页 A4 · Cmd+P 存储为 PDF";
    var pb = document.getElementById("printDo");
    if(pb) pb.textContent = "打印 / 存储为 PDF（" + labels[scope] + "）";
    document.title = baseTitle + " · A4 打印（" + labels[scope] + "）";
    if(push){ try { var u = new URL(location.href); u.searchParams.set("scope", scope); history.replaceState(null, "", u); } catch(e){} }
  }
  [].forEach.call(document.querySelectorAll(".scope-btn"), function(b){
    b.addEventListener("click", function(){ apply(b.dataset.scope, true); });
  });
  var q = null;
  try { q = new URL(location.href).searchParams.get("scope"); } catch(e){}
  apply(q || document.body.dataset.scope || "all", false);
})();
`;
    return `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>${title} · A4 打印（${PRINT_SCOPE_LABEL[scope]}）</title><style>${css}</style></head>
<body data-scope="${scope}"><div class="print-toolbar"><a href="${backUrl}">← 返回主页面</a>
<span class="scope-label">打印内容</span>
<button class="scope-btn" type="button" data-scope="all">全部</button>
<button class="scope-btn" type="button" data-scope="staff">仅五线谱</button>
<button class="scope-btn" type="button" data-scope="jianpu">仅简谱</button>
<button id="printDo" type="button" onclick="window.print()" title="此工具条不会被打印进 PDF">打印 / 存储为 PDF（Cmd+P）</button>
<span class="hint" id="scopeHint"></span></div>
<div class="bar-top"><h1>${title}</h1><div class="sub">歌谱工坊 · by zrmpop (${REPO_URL}) · ${data.parts.length} 声部 · ${data.measures} 小节 · 1=${esc(data.key_name)} · ♩=${Math.round(data.bpm)}　|　Cmd+P 可存储为 PDF</div></div>
<div id="scopeNote" style="text-align:center;font-size:10pt;margin-bottom:4mm">↑ 五线谱 ↓ 简谱（两种谱式均按 A4 分页）</div>
${staffPages}${jianpuPages}<script>${script}</script></body></html>`;
  }

  // ---- 最近扒谱（历史记录） ----
  const histDrawer = $("#histDrawer");
  const histMask = $("#histMask");

  function openHistory() {
    histDrawer.hidden = false;
    histMask.hidden = false;
    loadHistory();
  }
  function closeHistory() {
    histDrawer.hidden = true;
    histMask.hidden = true;
  }
  $("#histBtn").addEventListener("click", openHistory);
  $("#histClose").addEventListener("click", closeHistory);
  histMask.addEventListener("click", closeHistory);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeHistory(); closeAbout(); closeReview(); } });

  // ---- AI 校对：把 AI 拿不准的音符显式标出来，逐条试听确认 ----
  // 参考谱流的「橙色的音 = AI 拿不准」「待确认 N / 其余已自动定稿」交互：
  // 不假装模型全对，而是把最可疑的一批音符交回给人耳判断。
  const REVIEW_LIMIT = 20;
  const reviewDrawer = $("#reviewDrawer");
  const reviewMask = $("#reviewMask");

  function buildReviewItems(data) {
    const notes = (data.notes || []).filter(n => !n.is_rest);
    if (!notes.length) return [];
    const parts = data.parts || [];
    const labelOf = v => {
      const p = parts.find(x => x.voice === v);
      return p ? p.label : ("声部 " + (v + 1));
    };
    // 置信度用相对分位数，避免 Basic Pitch 的绝对值整体偏低导致满屏标橙
    const conf = notes.map(n => Number(n.confidence)).filter(Number.isFinite);
    const varied = conf.length > 5 && (Math.max(...conf) - Math.min(...conf)) > 1e-6;
    let lowCut = -Infinity;
    if (varied) {
      const sorted = conf.slice().sort((a, b) => a - b);
      lowCut = sorted[Math.floor(sorted.length * 0.18)];
    }
    // 同声部相邻音高跨超过一个八度：Basic Pitch 常见的八度识别错误
    const leaps = new Set();
    const byVoice = new Map();
    notes.forEach(n => {
      if (!byVoice.has(n.voice)) byVoice.set(n.voice, []);
      byVoice.get(n.voice).push(n);
    });
    byVoice.forEach(arr => {
      arr.sort((a, b) => a.onset - b.onset);
      for (let i = 1; i < arr.length; i++) {
        if (Math.abs(arr[i].pitch - arr[i - 1].pitch) > 12) {
          leaps.add(arr[i].index);
          leaps.add(arr[i - 1].index);
        }
      }
    });
    const scored = [];
    notes.forEach(n => {
      const reasons = [];
      let score = 0;
      const c = Number(n.confidence);
      if (varied && c <= lowCut) {
        reasons.push(`AI 对这个音把握只有 ${Math.round(c * 100)}%，试听后再定`);
        score += 2 + (lowCut - c);
      }
      if (leaps.has(n.index)) {
        reasons.push("相邻音高跨超过一个八度，可能是八度识别错误");
        score += 2;
      }
      if (n.duration_beats <= 0.26) {
        reasons.push("时值只有一个十六分，可能是识别碎片");
        score += 0.6;
      }
      if (!reasons.length) return;
      scored.push({
        index: n.index, measure: n.measure, beat: n.beat, voice: n.voice,
        label: labelOf(n.voice), jianpu: n.jianpu, onset: n.onset,
        confidence: c, reasons, score,
      });
    });
    scored.sort((a, b) => b.score - a.score || a.onset - b.onset);
    return scored.slice(0, REVIEW_LIMIT);
  }

  function refreshReview() {
    const items = state.reviewItems || [];
    const pending = items.filter(it => !state.reviewDone.has(it.index));
    $("#reviewCount").textContent = items.length
      ? `已确认 ${state.reviewDone.size}/${items.length} · 待确认 ${pending.length}` : "";
    const badge = $("#reviewBadge");
    badge.textContent = pending.length || "";
    badge.hidden = !pending.length;
    $("#reviewFoot").textContent = items.length
      ? "其余音符已自动定稿 · 校对状态只保存在本次窗口" : "";
    const list = $("#reviewList");
    if (!state.result) {
      list.innerHTML = '<div class="hist-empty">还没有扒谱结果<br>完成一次扒谱后，这里会列出 AI 拿不准的音符</div>';
      return;
    }
    if (!items.length) {
      list.innerHTML = '<div class="hist-empty">这份谱没有发现明显可疑的音符</div>';
      return;
    }
    list.innerHTML = items.map((it, i) => `
      <div class="review-item${state.reviewDone.has(it.index) ? " done" : ""}" data-index="${it.index}">
        <div class="review-item-title"><span class="review-no">${String(i + 1).padStart(2, "0")}</span>第 ${it.measure} 小节 · 第 ${Math.floor(it.beat) + 1} 拍 · ${esc(it.label)}<span class="review-pitch">${esc(it.jianpu || "")}</span></div>
        <div class="review-reasons">${it.reasons.slice(0, 2).map(r => `<div>${esc(r)}</div>`).join("")}</div>
        <div class="review-item-actions">
          <button class="listen" type="button">听一下</button>
          <button class="confirm" type="button">${state.reviewDone.has(it.index) ? "已确认 ✓" : "标记已确认"}</button>
        </div>
      </div>`).join("");
  }

  function applyReviewMarks() {
    const pending = new Set((state.reviewItems || [])
      .filter(it => !state.reviewDone.has(it.index)).map(it => it.index));
    state.jpEls.forEach((el, index) => {
      const on = pending.has(index);
      el.classList.toggle("jp-uncertain", on);
      el.title = on ? "AI 拿不准，点顶栏「AI 校对」逐条确认" : "";
    });
  }

  function listenTo(onset) {
    const audio = $("#audio");
    audio.currentTime = Math.max(0, Number(onset || 0) - 0.25);
    const p = audio.play();
    if (p && p.catch) p.catch(() => {});
  }
  function openReview() {
    refreshReview();
    reviewDrawer.hidden = false;
    reviewMask.hidden = false;
  }
  function closeReview() { reviewDrawer.hidden = true; reviewMask.hidden = true; }
  $("#reviewBtn").addEventListener("click", openReview);
  $("#reviewClose").addEventListener("click", closeReview);
  reviewMask.addEventListener("click", closeReview);
  $("#reviewList").addEventListener("click", (e) => {
    const item = e.target.closest(".review-item");
    if (!item) return;
    const it = (state.reviewItems || []).find(x => x.index === Number(item.dataset.index));
    if (!it) return;
    if (e.target.closest(".confirm")) {
      if (state.reviewDone.has(it.index)) state.reviewDone.delete(it.index);
      else state.reviewDone.add(it.index);
      refreshReview();
      applyReviewMarks();
      return;
    }
    listenTo(it.onset);
  });
  $("#reviewNext").addEventListener("click", () => {
    const next = (state.reviewItems || []).find(it => !state.reviewDone.has(it.index));
    if (!next) return;
    const el = $("#reviewList").querySelector(`.review-item[data-index="${next.index}"]`);
    if (el) el.scrollIntoView({ block: "center", behavior: "smooth" });
    listenTo(next.onset);
  });

  // ---- 关于 / 作者信息 ----
  const aboutCard = $("#aboutCard");
  const aboutMask = $("#aboutMask");
  function openAbout() { aboutCard.hidden = false; aboutMask.hidden = false; }
  function closeAbout() { aboutCard.hidden = true; aboutMask.hidden = true; }
  $("#aboutBtn").addEventListener("click", openAbout);
  $("#aboutClose").addEventListener("click", closeAbout);
  aboutMask.addEventListener("click", closeAbout);

  function histTime(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(iso || "");
    return m ? `${m[2]}-${m[3]} ${m[4]}:${m[5]}` : (iso || "");
  }
  function histSize(bytes) {
    const b = Number(bytes || 0);
    return b >= 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB";
  }
  function histParams(p) {
    if (!p) return "";
    const bits = [];
    if (p.voices) bits.push(p.voices + " 声部");
    if (p.preset && p.preset !== "auto") bits.push(String(p.preset).toUpperCase());
    if (p.onset != null && p.frame != null) bits.push(`灵敏度 ${p.onset}/${p.frame}`);
    return bits.join(" · ");
  }

  async function refreshBadge() {
    try {
      const d = await (await fetch("/api/history")).json();
      if (!d.ok) return;
      $("#histBadge").textContent = d.items.length || "";
      $("#histBadge").hidden = !d.items.length;
    } catch (e) { /* 离线或首次启动，忽略 */ }
  }

  async function loadHistory() {
    const list = $("#histList");
    try {
      const data = await (await fetch("/api/history")).json();
      if (!data.ok) throw new Error(data.error || "读取失败");
      $("#histCount").textContent = data.items.length ? `${data.items.length} 项` : "";
      $("#histBadge").textContent = data.items.length || "";
      $("#histBadge").hidden = !data.items.length;
      $("#histFoot").textContent = data.items.length
        ? `本机存档共 ${histSize(data.total_bytes)}，全部保存在本地，不会上传`
        : "";
      if (!data.items.length) {
        list.innerHTML = '<div class="hist-empty">还没有历史记录<br>拖入音频完成一次扒谱后，这里会自动保存结果</div>';
        return;
      }
      const current = state.result?.job_id;
      list.innerHTML = data.items.map(it => `
        <div class="hist-item${it.job_id === current ? " current" : ""}" data-job="${esc(it.job_id)}">
          <div class="hist-item-title"><span class="hist-item-time">${esc(histTime(it.created_at))}</span>${esc(it.title)}</div>
          <div class="hist-item-meta">${it.measures || 0} 小节 · ${it.note_count || 0} 音符 · ${it.bpm || "?"} BPM${it.bpm_source === "manual" ? "（手填）" : "（自动估）"} · 1=${esc(it.key_name || "?")} · ${esc((it.parts || []).join("/")) || "—"} · ${fmt(it.duration)}</div>
          <div class="hist-item-params">${esc(histParams(it.params)) || "参数未记录（旧存档）"}${it.has_print ? " · 已有 A4 打印页" : ""} · ${histSize(it.size_bytes)}</div>
          <div class="hist-item-actions">
            <button class="open" type="button">打开曲谱</button>
            ${it.has_print ? `<a href="/jobs/${esc(it.job_id)}/print.html" target="_blank">打印页</a>` : ""}
            <button class="del" type="button">删除</button>
          </div>
        </div>`).join("");
    } catch (e) {
      list.innerHTML = `<div class="hist-empty">读取历史失败：${esc(e.message)}</div>`;
    }
  }

  $("#histList").addEventListener("click", async (e) => {
    const item = e.target.closest(".hist-item");
    if (!item) return;
    const id = item.dataset.job;
    const del = e.target.closest(".del");
    if (del) {
      // 两段式确认，避免 pywebview 里系统 confirm 被吞掉
      if (del.dataset.confirm !== "1") {
        del.dataset.confirm = "1";
        del.textContent = "再点一次确认";
        setTimeout(() => { if (del.isConnected) { del.dataset.confirm = ""; del.textContent = "删除"; } }, 4000);
        return;
      }
      try {
        const r = await (await fetch(`/api/history/${id}`, { method: "DELETE" })).json();
        if (!r.ok) throw new Error(r.error || "删除失败");
        if (state.result?.job_id === id) { location.reload(); return; }
        await loadHistory();
      } catch (err) { alert("删除失败：" + err.message); }
      return;
    }
    if (e.target.closest("a")) return;
    await openJob(id);
  });

  // 从已有 result.json 直接恢复整套三视图，无需重新跑模型
  async function openJob(jobId) {
    try {
      const resp = await fetch(`/jobs/${jobId}/result.json`);
      if (!resp.ok) throw new Error("存档不存在");
      const data = await resp.json();
      if (!data.ok) throw new Error("存档数据不完整");
      $("#setupPanel").style.display = "none";
      $("#resultPanel").hidden = false;
      $(".layout").classList.add("result-mode");
      $("#errorBox").hidden = true;
      await nextPaint();
      await renderResult(data);
      closeHistory();
    } catch (err) {
      alert("打开失败：" + err.message);
      await loadHistory();
    }
  }

  // ---- CSV 下载 ----
  $("#dlCsv").addEventListener("click", () => {
    if (!state.result) return;
    const rows = [["index", "voice", "measure", "onset", "offset", "pitch", "jianpu", "octave", "duration_beats", "lyric"]];
    state.result.notes.forEach(n => rows.push([
      n.index, n.voice, n.measure, n.onset, n.offset, n.pitch,
      n.jianpu, n.octave, n.duration_beats, n.lyric
    ]));
    const csv = "\uFEFF" + rows.map(r => r.join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = state.result.title + ".csv";
    a.click();
    URL.revokeObjectURL(a.href);
  });

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, c =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function fmt(sec) {
    sec = Math.max(0, Number(sec || 0));
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
  }

  // 全局事件只绑定一次；切换历史任务靠 state.result 提供当前数据
  bindPlayback();
  bindClickSeek();
  bindScrollSync();
  refreshBadge();

  $("#theaterBtn").addEventListener("click", () => {
    const on = document.body.classList.toggle("theater");
    $("#theaterBtn").textContent = on ? "退出专注" : "专注谱面";
    $("#theaterBtn").classList.toggle("active", on);
    requestAnimationFrame(() => rerenderStaff());
  });

  $("#staffFitBtn").addEventListener("click", () => {
    const pane = $("#paneStaff");
    const on = pane.dataset.fit !== "page";
    pane.dataset.fit = on ? "page" : "width";
    $("#staffFitBtn").textContent = on ? "按宽度" : "适应页面";
    $("#staffFitBtn").classList.toggle("active", on);
    applyStaffFit();
    rerenderStaff();
  });

  // 从 A4 打印页点「返回主页面」会带 ?job=<id>，自动恢复刚才的三视图结果
  const backJob = new URLSearchParams(location.search).get("job");
  if (backJob) openJob(backJob);

  // 调试/复现用：允许从已有 result.json 直接渲染一次结果
  window.__gepu = {
    renderResult, buildPrintHtml, buildJianpuHtml,
    loadHistory, openHistory, openJob,
    getEngrave: () => state.engrave,
    getOsmd: () => state.engrave,  // 兼容旧调用
    getState: () => state,
  };
})();
