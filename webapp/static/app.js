(() => {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const state = {
    file: null,
    lyricMode: "paste",
    result: null,
    osmd: null,
    noteEls: [],       // 五线谱 SVG 音符元素，按全局 index
    jpEls: new Map(),  // 简谱音符元素：index → el
    lyricEls: [],
    activeIndices: new Set(),
    systemsHtml: "",   // 供 A4 打印复用
  };

  // ---- 文件上传与拖放 ----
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
  document.querySelectorAll(".tab[data-lyric-mode]").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab[data-lyric-mode]").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      state.lyricMode = btn.dataset.lyricMode;
      const ta = $("#lyricsInput");
      if (state.lyricMode === "auto") {
        ta.placeholder = "将用本地语音模型自动识别歌词（首次需下载模型，可能较慢）";
        ta.readOnly = true;
      } else if (state.lyricMode === "none") {
        ta.placeholder = "已选择不要歌词";
        ta.readOnly = true;
      } else {
        ta.placeholder = "粘贴歌词文本，会自动逐字对齐到各声部（可带 [00:12.00] 时间标签）";
        ta.readOnly = false;
      }
    });
  });

  // ---- 谱式切换 ----
  document.querySelectorAll(".ntab").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".ntab").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      const staff = btn.dataset.score === "staff";
      $("#staffView").hidden = !staff;
      $("#jianpuView").hidden = staff;
    });
  });

  // ---- 开始扒谱 ----
  $("#startBtn").addEventListener("click", async () => {
    const btn = $("#startBtn");
    btn.disabled = true;
    $("#progress").hidden = false;
    $("#errorBox").hidden = true;
    $("#progressText").textContent = "正在分析音频（本地模型，多声部分配，长音频可能需要一两分钟）…";

    const form = new FormData();
    form.append("audio", state.file);
    form.append("lyrics", $("#lyricsInput").value.trim());
    form.append("auto_lyrics", state.lyricMode === "auto" ? "1" : "0");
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
      await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
      await renderResult(data);
    } catch (err) {
      $("#errorBox").textContent = "出错：" + err.message;
      $("#errorBox").hidden = false;
      btn.disabled = false;
    } finally {
      $("#progress").hidden = true;
    }
  });

  // ---- 渲染结果 ----
  async function renderResult(data) {
    const labels = (data.parts || []).map(p => p.label).join(" / ");
    $("#resultTitle").textContent = data.title;
    $("#resultMeta").textContent =
      `${data.measures} 小节 · ${data.notes.length} 个音符 · ${data.bpm} BPM · 1=${data.key_name}` +
      ` · ${data.parts.length} 声部（${labels}）` +
      (data.lyrics_detected ? " · 已自动识别歌词" : "");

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
    await renderStaff(data);
    bindPlayback(data);
  }

  async function renderStaff(data) {
    const container = $("#osmdContainer");
    container.innerHTML = "";
    try {
      const osmd = new opensheetmusicdisplay.OpenSheetMusicDisplay(container, {
        autoResize: true,
        backend: "svg",
        drawTitle: true,
        followCursor: false,
      });
      state.osmd = osmd;
      await osmd.load(data.musicxml_url);
      osmd.render();
      state.noteEls = data.notes.map(n => container.querySelector(`[id="n${n.index}"]`) || null);
    } catch (e) {
      container.innerHTML = '<div class="lyric-empty">五线谱渲染失败：' + e.message + '</div>';
      state.noteEls = [];
    }
  }

  // ---- 分声部简谱：按 system（每 4 小节 × 各声部）编排，贴近合唱总谱 ----
  const MEASURES_PER_SYSTEM = 4;

  function buildJianpuHtml(data) {
    const parts = data.parts || [];
    const total = data.measures || 0;
    let html = "";
    for (let m0 = 1; m0 <= total; m0 += MEASURES_PER_SYSTEM) {
      html += '<div class="jp-system">';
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
        for (let m = m0; m < Math.min(m0 + MEASURES_PER_SYSTEM, total + 1); m++) {
          const events = (p.measures && p.measures[m - 1]) || [];
          html += '<div class="jp-measure"><div class="jp-notes">';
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

  function renderLyrics(data) {
    const wrap = $("#lyricChars");
    wrap.innerHTML = "";
    state.lyricEls = [];
    const withLyric = data.notes.filter(n => n.lyric);
    if (!withLyric.length) {
      wrap.innerHTML = '<span class="lyric-empty">（未包含歌词，可在上方粘贴歌词后重新扒谱）</span>';
      return;
    }
    // 顶部歌词条按时间顺序去重显示（同一时刻各声部共享一个字）
    const seen = new Set();
    data.notes.forEach(n => {
      if (!n.lyric || seen.has(n.onset)) return;
      seen.add(n.onset);
      const el = document.createElement("span");
      el.className = "lyric-char";
      el.textContent = n.lyric;
      el.dataset.onset = n.onset;
      wrap.appendChild(el);
      state.lyricEls.push(el);
    });
  }

  // ---- 播放同步：按时间找出所有声部当前同时响的音符 ----
  let rafId = null;
  function bindPlayback(data) {
    const audio = $("#audio");
    const seek = $("#seek");
    const follow = $("#followChk");

    const onTime = () => {
      $("#curTime").textContent = fmt(audio.currentTime);
      if (!audio.seeking) seek.value = String(audio.currentTime || 0);
      const active = activeNotesAt(data.notes, audio.currentTime);
      setActive(active, follow.checked);
    };
    audio.addEventListener("timeupdate", onTime);
    audio.addEventListener("seeking", onTime);
    audio.addEventListener("play", () => {
      const loop = () => { onTime(); rafId = requestAnimationFrame(loop); };
      rafId = requestAnimationFrame(loop);
    });
    audio.addEventListener("pause", () => { if (rafId) cancelAnimationFrame(rafId); });
    audio.addEventListener("ended", () => { if (rafId) cancelAnimationFrame(rafId); setActive([]); });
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

  function setActive(active, follow) {
    const indices = new Set(active.map(n => n.index));
    if (indices.size === state.activeIndices.size &&
        [...indices].every(i => state.activeIndices.has(i))) return;
    state.activeIndices = indices;

    state.jpEls.forEach((el, i) => el.classList.toggle("active", indices.has(i)));
    state.lyricEls.forEach(el => {
      el.classList.toggle("active", active.some(n => n.lyric && n.onset === Number(el.dataset.onset)));
    });
    // 五线谱：直接给对应音符 SVG 元素加高亮类，适配多声部同时发声
    state.noteEls.forEach((el, i) => {
      if (el) el.classList.toggle("osmd-note-active", indices.has(i));
    });

    if (follow && active.length) {
      const el = state.jpEls.get(active[0].index);
      if (el && !$("#jianpuView").hidden) {
        el.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
      }
      const first = state.lyricEls.find(e => e.classList.contains("active"));
      if (first) first.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
    }
  }

  // ---- A4 分页打印 ----
  $("#printBtn").addEventListener("click", async () => {
    if (!state.result) return;
    const btn = $("#printBtn");
    btn.textContent = "正在生成 A4 分页…";
    btn.disabled = true;
    try {
      const html = buildPrintHtml(state.result);
      const resp = await fetch(`/api/save-print/${state.result.job_id}`, {
        method: "POST",
        headers: { "Content-Type": "text/html; charset=utf-8" },
        body: html,
      });
      const d = await resp.json();
      if (!d.ok) throw new Error(d.error || "生成打印页失败");
      window.location.href = d.url;
    } catch (e) {
      $("#errorBox").textContent = "打印页生成失败：" + e.message;
      $("#errorBox").hidden = false;
      btn.textContent = "A4 打印 / 分页预览";
      btn.disabled = false;
    }
  });

  function buildPrintHtml(data) {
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
      .page-title { font-size:11pt; font-weight:600; margin:0 0 3mm; border-bottom:1px solid #ccc; padding-bottom:1mm; }
      .jp-system { margin:0 0 5mm; }
      .jp-system-head { font-size:9pt; color:#555; display:flex; justify-content:space-between; border-bottom:1px solid #ddd; margin-bottom:1mm; }
      .jp-part-row { display:flex; align-items:stretch; margin:0.5mm 0; }
      .jp-part-name { width:8mm; font-size:10pt; font-weight:600; display:flex; align-items:center; }
      .jp-measures { display:flex; flex:1; }
      .jp-measure { flex:1; border-left:1px solid #333; padding-left:1mm; }
      .jp-notes { display:flex; align-items:flex-end; min-height:9mm; }
      .jp-note { display:flex; flex-direction:column; align-items:center; flex:1; font-family:"Times New Roman",serif; }
      .jp-digit { font-size:15pt; font-weight:600; line-height:1.1; }
      .jp-dot-top,.jp-dot-bottom { height:2mm; font-size:9pt; line-height:2mm; }
      .jp-under { height:2mm; display:flex; align-items:flex-start; justify-content:center; }
      .jp-under .bar { width:4mm; border-top:1.5px solid #111; margin-top:0.5mm; }
      .jp-lyric { height:4mm; font-size:9pt; font-family:-apple-system,"PingFang SC",sans-serif; }
      .staff-svg { width:100%; }
      @media print { body{background:#fff;} .a4-page{box-shadow:none; margin:0; width:auto; min-height:auto; padding:0;} }
    `;
    const sysHtml = state.systemsHtml || buildJianpuHtml(data);
    const temp = document.createElement("div");
    temp.innerHTML = sysHtml;
    const systems = [...temp.querySelectorAll(".jp-system")];
    let jianpuPages = "";
    const PER_PAGE = 4;
    for (let i = 0; i < systems.length; i += PER_PAGE) {
      jianpuPages += `<div class="a4-page"><div class="page-title">简谱 · 分声部总谱（1=${esc(data.key_name)}　♩=${Math.round(data.bpm)}）</div>`;
      systems.slice(i, i + PER_PAGE).forEach(s => { jianpuPages += s.outerHTML; });
      jianpuPages += `<div class="page-no">${Math.floor(i / PER_PAGE) + 1}</div></div>`;
    }
    if (!jianpuPages) jianpuPages = '<div class="a4-page"><div class="page-title">简谱</div><p>（无内容）</p></div>';

    // 五线谱：把 OSMD 的长 SVG 按 A4 高度切片分页。
    // 关键：SVG 内容只内联一次，各页用 <use> 引用，避免把上 MB 的内容复制多份。
    let staffPages = "";
    let svgDefs = "";
    const svg = $("#osmdContainer svg");
    if (svg) {
      const vb = svg.getAttribute("viewBox");
      const nums = vb ? vb.split(/[\s,]+/).map(Number) : null;
      const x0 = nums ? nums[0] : 0;
      const y0 = nums ? nums[1] : 0;
      const w = nums ? nums[2] : (svg.width?.baseVal?.value || 1000);
      const totalH = nums ? nums[3] : (svg.height?.baseVal?.value || 1000);
      svgDefs = `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><g id="scoreSrc">${svg.innerHTML}</g></svg>`;
      // 优先按 OSMD 的 system 边界分页，保证不会把谱行切断
      const systems = (state.osmd?.graphic?.MusicPages?.[0]?.MusicSystems) || [];
      const bounds = [];
      if (systems.length) {
        const last = systems[systems.length - 1].PositionAndShape;
        const totalUnits = last.AbsolutePosition.y + last.Size.height + 6;
        const scale = totalH / totalUnits;
        systems.forEach(s => {
          const y = (s.PositionAndShape.AbsolutePosition.y - 2) * scale;
          bounds.push(Math.max(0, Math.min(totalH, y)));
        });
        if (bounds.length) bounds[0] = 0;  // 首页从谱面顶端开始，保留首小节号
      }
      const PER_STAFF_PAGE = 4;
      if (bounds.length > 1) {
        for (let k = 0; k < bounds.length; k += PER_STAFF_PAGE) {
          const start = bounds[k];
          const end = k + PER_STAFF_PAGE < bounds.length ? bounds[k + PER_STAFF_PAGE] : totalH;
          if (end - start < 10) continue;
          staffPages += `<div class="a4-page"><div class="page-title">五线谱 · ${title}</div>` +
            `<svg class="staff-svg" viewBox="${x0} ${y0 + start} ${w} ${end - start}" preserveAspectRatio="xMidYMin meet"><use href="#scoreSrc"/></svg>` +
            `<div class="page-no">${Math.floor(k / PER_STAFF_PAGE) + 1}</div></div>`;
        }
      } else {
        const pageH = 1000;
        const nPages = Math.max(1, Math.ceil(totalH / pageH));
        for (let p = 0; p < nPages; p++) {
          const y = y0 + p * pageH;
          const h = Math.min(pageH, totalH - p * pageH);
          if (h <= 0) break;
          staffPages += `<div class="a4-page"><div class="page-title">五线谱 · ${title}</div>` +
            `<svg class="staff-svg" viewBox="${x0} ${y} ${w} ${h}" preserveAspectRatio="xMidYMin meet"><use href="#scoreSrc"/></svg>` +
            `<div class="page-no">${p + 1}</div></div>`;
        }
      }
    } else {
      staffPages = `<div class="a4-page"><div class="page-title">五线谱</div><p>（五线谱未渲染，请先切到「五线谱」标签）</p></div>`;
    }

    return `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>${title} · A4 打印</title><style>${css}</style></head>
<body>${svgDefs}<div class="bar-top"><h1>${title}</h1><div class="sub">歌谱工坊 · ${data.parts.length} 声部 · ${data.measures} 小节 · 1=${esc(data.key_name)} · ♩=${Math.round(data.bpm)}　|　Cmd+P 可存储为 PDF</div></div>
<div style="text-align:center;font-size:10pt;margin-bottom:4mm">↑ 五线谱 ↓ 简谱（两种谱式均按 A4 分页）</div>
${staffPages}${jianpuPages}</body></html>`;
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

  // 调试/复现用：允许从已有 result.json 直接渲染一次结果
  window.__gepu = { renderResult, buildPrintHtml, buildJianpuHtml, getOsmd: () => state.osmd };
})();
