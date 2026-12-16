(() => {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const state = {
    file: null,
    lyricMode: "paste",
    result: null,
    osmd: null,
    noteEls: [],       // 五线谱 SVG 音符元素，按 note index
    jpEls: [],         // 简谱音符元素
    lyricEls: [],      // 歌词字元素
    activeIndex: -1,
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
        ta.placeholder = "粘贴歌词文本，会自动逐字对齐到音符（可带 [00:12.00] 时间标签）";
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
    $("#progressText").textContent = "正在分析音频（本地模型，可能需要十几秒）…";

    const form = new FormData();
    form.append("audio", state.file);
    form.append("lyrics", $("#lyricsInput").value.trim());
    form.append("auto_lyrics", state.lyricMode === "auto" ? "1" : "0");
    if ($("#bpmInput").value.trim()) form.append("bpm", $("#bpmInput").value.trim());
    if ($("#keyInput").value) form.append("key", $("#keyInput").value);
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
    $("#resultTitle").textContent = data.title;
    $("#resultMeta").textContent =
      `${data.notes.length} 个音符 · ${data.bpm} BPM · 主音 ${keyName(data.key)}` +
      (data.lyrics_detected ? " · 已自动识别歌词" : "");

    const audio = $("#audio");
    audio.src = data.audio_url;
    audio.load();
    $("#durTime").textContent = fmt(data.duration);
    $("#seek").max = String(data.duration || 100);
    $("#dlXml").href = data.musicxml_url;
    $("#dlXml").download = data.title + ".musicxml";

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
        drawTitle: false,
        followCursor: true,
      });
      state.osmd = osmd;
      await osmd.load(data.musicxml_url);
      osmd.render();
      // 建立 note index → SVG 元素映射
      const svgs = container.querySelectorAll('[id^="n"]');
      state.noteEls = data.notes.map((_, i) => container.querySelector(`[id="n${i}"]`) || null);
    } catch (e) {
      container.innerHTML = '<div class="lyric-empty">五线谱渲染失败：' + e.message + '</div>';
      state.noteEls = [];
    }
  }

  function renderJianpu(data) {
    const lines = $("#jianpuLines");
    lines.innerHTML = "";
    $("#jianpuKey").textContent = `1 = ${keyName(data.key)}　（数字上方/下方的点表示高/低八度，下划线表示节奏）`;
    state.jpEls = [];
    data.notes.forEach((n, i) => {
      const el = document.createElement("div");
      el.className = "jp-note";
      el.dataset.index = i;

      const top = document.createElement("div");
      top.className = "jp-dot-top";
      top.textContent = n.octave > 0 ? "•".repeat(Math.min(n.octave, 2)) : "";
      el.appendChild(top);

      const digit = document.createElement("div");
      digit.className = "jp-digit";
      digit.textContent = n.jianpu;
      el.appendChild(digit);

      const under = document.createElement("div");
      under.className = "jp-under";
      const bars = n.duration_beats <= 0.3 ? 2 : (n.duration_beats <= 0.6 ? 1 : 0);
      for (let b = 0; b < bars; b++) {
        const bar = document.createElement("div");
        bar.className = "bar";
        under.appendChild(bar);
      }
      el.appendChild(under);

      const bottom = document.createElement("div");
      bottom.className = "jp-dot-bottom";
      bottom.textContent = n.octave < 0 ? "•".repeat(Math.min(-n.octave, 2)) : "";
      el.appendChild(bottom);

      lines.appendChild(el);
      state.jpEls.push(el);
    });
  }

  function renderLyrics(data) {
    const wrap = $("#lyricChars");
    wrap.innerHTML = "";
    state.lyricEls = [];
    const withLyric = data.notes.filter(n => n.lyric);
    if (!withLyric.length) {
      wrap.innerHTML = '<span class="lyric-empty">（未包含歌词）</span>';
      return;
    }
    data.notes.forEach((n, i) => {
      if (!n.lyric) return;
      const el = document.createElement("span");
      el.className = "lyric-char";
      el.textContent = n.lyric;
      el.dataset.index = i;
      wrap.appendChild(el);
      state.lyricEls.push(el);
    });
  }

  // ---- 播放同步 ----
  let rafId = null;
  function bindPlayback(data) {
    const audio = $("#audio");
    const seek = $("#seek");
    const follow = $("#followChk");

    const onTime = () => {
      $("#curTime").textContent = fmt(audio.currentTime);
      if (!audio.seeking) seek.value = String(audio.currentTime || 0);
      const idx = findNoteIndex(data.notes, audio.currentTime);
      setActive(idx, follow.checked);
    };
    audio.addEventListener("timeupdate", onTime);
    audio.addEventListener("seeking", onTime);
    audio.addEventListener("play", () => {
      const loop = () => { onTime(); rafId = requestAnimationFrame(loop); };
      rafId = requestAnimationFrame(loop);
    });
    audio.addEventListener("pause", () => { if (rafId) cancelAnimationFrame(rafId); });
    audio.addEventListener("ended", () => { if (rafId) cancelAnimationFrame(rafId); setActive(-1); });

    seek.addEventListener("input", () => { audio.currentTime = Number(seek.value); onTime(); });
  }

  function findNoteIndex(notes, t) {
    if (!notes || !notes.length) return -1;
    let lo = 0, hi = notes.length - 1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const n = notes[mid];
      if (t < n.onset) hi = mid - 1;
      else if (t > n.offset) lo = mid + 1;
      else return mid;
    }
    // 落在空隙：取最近的音符
    return Math.max(0, Math.min(notes.length - 1, lo));
  }

  function setActive(idx, follow) {
    if (idx === state.activeIndex) return;
    state.activeIndex = idx;

    state.jpEls.forEach((el, i) => el.classList.toggle("active", i === idx));
    state.lyricEls.forEach(el => el.classList.toggle("active", Number(el.dataset.index) === idx));

    // 五线谱：用 OSMD 游标按 index 步进（只在 index 变化时执行）
    if (state.osmd && state.noteEls.length) {
      try {
        const cursor = state.osmd.cursor;
        cursor.reset();
        for (let i = 0; i < idx; i++) cursor.next();
      } catch (e) { /* 游标步进失败不影响其它高亮 */ }
    }

    if (follow && idx >= 0) {
      const el = state.jpEls[idx];
      if (el && !$("#jianpuView").hidden) {
        el.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
      }
      const activeLyric = state.lyricEls.find(e => Number(e.dataset.index) === idx);
      if (activeLyric) activeLyric.scrollIntoView({ block: "nearest", inline: "center", behavior: "smooth" });
    }
  }

  // ---- CSV 下载 ----
  $("#dlCsv").addEventListener("click", () => {
    if (!state.result) return;
    const rows = [["index", "onset", "offset", "pitch", "jianpu", "octave", "duration_beats", "lyric"]];
    state.result.notes.forEach((n, i) => rows.push([i, n.onset, n.offset, n.pitch, n.jianpu, n.octave, n.duration_beats, n.lyric]));
    const csv = "\uFEFF" + rows.map(r => r.join(",")).join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = state.result.title + ".csv";
    a.click();
    URL.revokeObjectURL(a.href);
  });

  function fmt(sec) {
    sec = Math.max(0, Number(sec || 0));
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
  }
  function keyName(t) {
    return ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"][t] || "?";
  }
})();
