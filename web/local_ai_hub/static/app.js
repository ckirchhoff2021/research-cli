/* LocalMind — Apple Silicon 全栈本地 AI 工作台前端 */
(() => {
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));

  const state = {
    overview: null,
    docs: [],
    lastRag: null,
    lastBench: null,
    dsFiles: [],
    activeDsFile: "",
    dsOffset: 0,
    dsTotal: 0,
  };

  function toast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    $("#toastStack").appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  async function api(url, opts = {}) {
    const r = await fetch(url, opts);
    let data = null;
    try { data = await r.json(); } catch { data = { detail: await r.text() }; }
    if (!r.ok) throw new Error(data?.detail || `HTTP ${r.status}`);
    return data;
  }

  function esc(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function enginePayload() {
    return {
      qwen_model: $("#cfgQwenModel").value,
      qwen_backend: $("#cfgQwenBackend").value,
      thinking: $("#cfgThinking").checked,
      tts_model: "cosyvoice3",
    };
  }

  // ── 1. 总览与硬件监控 ──
  async function refreshOverview() {
    try {
      const data = await api("/api/overview");
      state.overview = data;
      renderOverview(data);
    } catch {
      // ignore polling hiccup
    }
  }

  function renderOverview(data) {
    const sys = data.system || {};
    $("#railChip").textContent = sys.chip || "Apple Silicon";
    $("#railMemText").textContent = `${sys.mem_used_gb} / ${sys.mem_total_gb} GB`;
    $("#railMemBar").style.width = `${sys.mem_pct || 0}%`;

    $("#statMem").textContent = `${sys.mem_used_gb} GB`;
    $("#statMemBar").style.width = `${sys.mem_pct || 0}%`;
    $("#statMemSub").textContent = `总计 ${sys.mem_total_gb} GB · 可用 ${sys.mem_free_gb} GB (${sys.mem_pct}%)`;

    $("#statCpu").textContent = `${sys.cpu_pct}%`;
    $("#statCpuBar").style.width = `${sys.cpu_pct || 0}%`;
    $("#statCpuSub").textContent = `${sys.cpu_cores} 核心 · Load ${sys.load_1m} · ${sys.os}`;

    $("#statKb").textContent = `${data.kb?.doc_count || 0} 篇`;
    $("#statKbSub").textContent = `${data.kb?.chunk_count || 0} 个语义片段已离线索引`;

    $("#statDs").textContent = `${data.datasets?.total_samples || 0} 条`;
    $("#statDsSub").textContent = `${(data.datasets?.files || []).length} 个 JSONL 数据集文件`;

    // 侧边引擎状态点
    for (const k of ["llm", "embedding", "stt", "tts"]) {
      const st = data.engines?.[k]?.state || "stopped";
      const dot = document.querySelector(`#railEngineDots [data-k="${k}"] .dot`);
      if (dot) dot.className = `dot ${st}`;
    }

    // 引擎卡片
    const cardsBox = $("#engineCards");
    cardsBox.innerHTML = "";
    for (const k of ["llm", "embedding", "stt", "tts"]) {
      const e = data.engines?.[k];
      if (!e) continue;
      const isUp = e.state === "running" || e.state === "starting";
      const stateLabel = e.state === "running" ? "常驻运行中" : e.state === "starting" ? "模型加载中..." : "未启动";
      const div = document.createElement("div");
      div.className = "engine-card";
      div.innerHTML = `
        <div class="engine-card-top">
          <div class="engine-card-title"><span class="dot ${e.state}"></span>${esc(e.title)}</div>
          <button class="btn ${isUp ? "btn-danger" : "btn-ghost"}" data-eng-toggle="${k}">
            ${isUp ? "停止" : "启动"}
          </button>
        </div>
        <div class="engine-card-sub">${esc(e.subtitle)}</div>
        <div class="engine-card-foot">
          <span>端口 :${e.port} · ${esc(e.venv)}</span>
          <span>${stateLabel}</span>
        </div>
      `;
      cardsBox.appendChild(div);
    }

    // 本地工坊快捷入口
    const appGrid = $("#appGrid");
    appGrid.innerHTML = "";
    for (const a of data.apps || []) {
      const el = document.createElement("a");
      el.className = "app-tile";
      el.href = a.url;
      el.target = "_blank";
      el.innerHTML = `
        <div class="app-tile-head">
          <span>${a.icon} ${esc(a.name)}</span>
          <span class="dot ${a.online ? "running" : "stopped"}" title="${a.online ? "在线" : "未启动"}"></span>
        </div>
        <div class="app-tile-cmd">${esc(a.cmd)}</div>
      `;
      appGrid.appendChild(el);
    }

    // 权重列表
    const ckpts = data.checkpoints || [];
    const totalGb = ckpts.reduce((acc, c) => acc + (c.size_gb || 0), 0).toFixed(1);
    $("#ckptSummary").textContent = `${ckpts.length} 个模型 · 共 ${totalGb} GB`;
    $("#ckptList").innerHTML = ckpts
      .map((c) => `<div class="ckpt-row"><span>${esc(c.name)}</span><span class="ckpt-size">${c.size_gb} GB</span></div>`)
      .join("");

    // RAG 朗读音色下拉框
    const vsel = $("#ragVoiceSelect");
    const prevV = vsel.value;
    const voices = data.voices || [];
    vsel.innerHTML = voices.length
      ? voices.map((v) => `<option value="${esc(v.id)}">🎤 朗读音色：${esc(v.name)}</option>`).join("")
      : `<option value="">暂无复刻音色</option>`;
    if (prevV && voices.some((v) => v.id === prevV)) vsel.value = prevV;

    // 微调数据集文件列表
    const dsFiles = data.datasets?.files || [];
    if (dsFiles.length && !state.activeDsFile) {
      state.dsFiles = dsFiles;
      state.activeDsFile = dsFiles[0].key;
      renderDsTabs();
      loadDatasetPage();
    } else if (dsFiles.length) {
      state.dsFiles = dsFiles;
      renderDsTabs();
    }
  }

  // ── 2. 离线知识库 RAG ──
  async function loadKbDocs() {
    const data = await api("/api/kb/docs");
    state.docs = data.docs || [];
    renderKbDocs();
  }

  function renderKbDocs() {
    const cat = $("#ragCategoryFilter").value;
    const list = cat ? state.docs.filter((d) => d.category === cat) : state.docs;
    $("#kbDocCount").textContent = String(list.length);
    const box = $("#kbDocList");
    if (!list.length) {
      box.innerHTML = `<div class="muted-sm" style="padding:12px;">当前分类下暂无文档</div>`;
      return;
    }
    box.innerHTML = list
      .map(
        (d) => `
      <div class="doc-item">
        <div class="doc-item-top">
          <span class="doc-name" title="${esc(d.rel_path)}">${esc(d.name)}</span>
          ${d.deletable ? `<button class="btn-icon" data-del-doc="${esc(d.name)}" title="删除">✕</button>` : ""}
        </div>
        <div class="doc-meta">
          <span>${esc(d.category)}</span>
          <span>${d.chunks} 片段</span>
          <span>${d.size_kb} KB</span>
        </div>
      </div>`
      )
      .join("");
  }

  async function askKnowledgeBase(questionText) {
    const q = (questionText ?? $("#ragQuestion").value).trim();
    if (!q) return toast("请输入要检索的问题", "err");
    $("#ragQuestion").value = q;
    const btn = $("#btnRagAsk");
    btn.disabled = true;
    btn.textContent = "检索与思考中...";
    try {
      const res = await api("/api/kb/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: q,
          category: $("#ragCategoryFilter").value,
          top_k: 5,
        }),
      });
      state.lastRag = { question: q, ...res };
      renderRagResult(res);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = "🔍 本地检索并回答";
    }
  }

  function renderRagResult(res) {
    const t = res.telemetry || {};
    const cites = res.citations || [];
    const thinkHtml = res.thinking
      ? `<details class="think-box"><summary>🧠 展开思考过程</summary><pre>${esc(res.thinking)}</pre></details>`
      : "";

    $("#ragResult").innerHTML = `
      <div class="card answer-card">
        <div class="telemetry-bar">
          <span class="telemetry-pill">🔍 离线检索 ${t.retrieve_ms || 0} ms</span>
          ${res.llm_online ? `<span class="telemetry-pill">🧠 Qwen 推理 ${t.llm_sec} s (${t.tok_per_sec} tok/s)</span>` : `<span class="telemetry-pill">⚠ Qwen 未启动（纯检索模式）</span>`}
          <span class="telemetry-pill">📎 命中 ${cites.length} 条出处</span>
        </div>
        ${thinkHtml}
        <div class="answer-prose">${esc(res.answer)}</div>
        <div class="result-actions">
          <button class="btn btn-ghost" id="btnSpeakRag">🔊 用复刻音色朗读</button>
          <button class="btn btn-ghost" id="btnSaveRagToSft">💾 沉淀为微调 SFT 样本</button>
        </div>
      </div>
      <div class="citations-grid">
        ${cites
          .map(
            (c, i) => `
          <div class="cite-card">
            <div class="cite-head">
              <span>[参考${i + 1}] ${esc(c.title)} · ${esc(c.section)}</span>
              <span>相关度 ${c.relevance}%</span>
            </div>
            <div class="cite-snippet">${esc(c.text)}</div>
          </div>`
          )
          .join("")}
      </div>
    `;

    $("#btnSpeakRag")?.addEventListener("click", async () => {
      try {
        toast("正在调用本地 CosyVoice 合成语音...");
        const r = await api("/api/speak", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: res.answer, voice_id: $("#ragVoiceSelect").value }),
        });
        const player = $("#kbAudioPlayer");
        player.src = r.audio_url;
        player.play().catch(() => {});
        toast(`合成完成（耗时 ${r.elapsed_sec}s），正在播放`, "ok");
      } catch (err) {
        toast(err.message, "err");
      }
    });

    $("#btnSaveRagToSft")?.addEventListener("click", async () => {
      if (!state.lastRag) return;
      try {
        const r = await api("/api/datasets/append", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ user: state.lastRag.question, assistant: state.lastRag.answer }),
        });
        toast(`已沉淀至 curated_sft.jsonl（累计 ${r.count} 条）`, "ok");
        refreshOverview();
      } catch (err) {
        toast(err.message, "err");
      }
    });
  }

  // ── 3. 本地模型实测压测 ──
  async function runBenchmark() {
    const prompt = $("#benchPrompt").value.trim();
    if (!prompt) return toast("请输入测试 Prompt", "err");
    const btn = $("#btnRunBench");
    btn.disabled = true;
    btn.textContent = "实测推理中...";
    try {
      const res = await api("/api/benchmark/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt,
          temperature: parseFloat($("#benchTemp").value) || 0.7,
          max_tokens: parseInt($("#benchMaxTok").value, 10) || 512,
        }),
      });
      state.lastBench = { prompt, ...res };
      $("#benchOutputCard").classList.remove("hidden");
      const m = res.metrics;
      $("#benchMetrics").innerHTML = `
        <div class="metric-chip"><span>首字延迟 TTFT</span><strong>${m.ttft_ms} ms</strong></div>
        <div class="metric-chip"><span>生成速率</span><strong>${m.tok_per_sec} tok/s</strong></div>
        <div class="metric-chip"><span>总耗时</span><strong>${m.total_sec} s</strong></div>
        <div class="metric-chip"><span>输出字数</span><strong>${m.chars} 字</strong></div>
      `;
      if (res.thinking) {
        $("#benchThinkBox").classList.remove("hidden");
        $("#benchThinkText").textContent = res.thinking;
      } else {
        $("#benchThinkBox").classList.add("hidden");
      }
      $("#benchAnswerText").textContent = res.answer;

      const tbody = $("#benchHistoryBody");
      if (tbody.querySelector(".empty-td")) tbody.innerHTML = "";
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${new Date().toLocaleTimeString()}</td>
        <td>${esc(res.model)}</td>
        <td>${m.ttft_ms} ms</td>
        <td><strong>${m.tok_per_sec} tok/s</strong></td>
        <td>${m.total_sec} s</td>
        <td>${m.chars}</td>
      `;
      tbody.prepend(tr);
      toast(`实测完成：${m.tok_per_sec} tok/s`, "ok");
    } catch (err) {
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = "🚀 开始流式实测";
    }
  }

  // ── 4. 微调数据集浏览 ──
  function renderDsTabs() {
    const box = $("#dsFileTabs");
    box.innerHTML = state.dsFiles
      .map(
        (f) =>
          `<button class="ds-tab ${f.key === state.activeDsFile ? "active" : ""}" data-ds-key="${esc(f.key)}">${esc(f.label)} (${f.count})</button>`
      )
      .join("");
  }

  async function loadDatasetPage() {
    if (!state.activeDsFile) return;
    const kw = encodeURIComponent($("#dsSearchInput").value.trim());
    try {
      const res = await api(`/api/datasets/${encodeURIComponent(state.activeDsFile)}?offset=${state.dsOffset}&limit=10&q=${kw}`);
      state.dsTotal = res.total;
      const box = $("#dsSamples");
      if (!res.items.length) {
        box.innerHTML = `<div class="muted-sm" style="padding:18px;text-align:center;">未找到匹配样本</div>`;
      } else {
        box.innerHTML = res.items
          .map((item) => {
            const d = item.data;
            let bodyHtml = "";
            if (Array.isArray(d.messages)) {
              bodyHtml = d.messages
                .map((m) => `<div class="sample-msg"><span class="sample-role">${esc(m.role)}</span>${esc(m.content)}</div>`)
                .join("");
            } else {
              bodyHtml = `<div class="sample-msg">${esc(JSON.stringify(d, null, 2))}</div>`;
            }
            return `<div class="sample-card"><div class="sample-idx">#${item.index}</div>${bodyHtml}</div>`;
          })
          .join("");
      }
      const page = Math.floor(state.dsOffset / 10) + 1;
      const totalPages = Math.max(1, Math.ceil(state.dsTotal / 10));
      $("#dsPageInfo").textContent = `第 ${page} / ${totalPages} 页（共 ${state.dsTotal} 条）`;
    } catch (err) {
      toast(err.message, "err");
    }
  }

  // ── 事件绑定 ──
  function bindEvents() {
    $$(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$(".nav-item").forEach((b) => b.classList.remove("active"));
        $$(".tab-pane").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        $(`#tab-${btn.dataset.tab}`).classList.add("active");
      });
    });

    $("#btnStartAll").addEventListener("click", async () => {
      toast("正在启动全部本地 MLX 引擎...");
      await api("/api/engines/start_all", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(enginePayload()),
      });
      refreshOverview();
    });

    $("#btnStopAll").addEventListener("click", async () => {
      await api("/api/engines/stop_all", { method: "POST" });
      toast("已停止全部托管引擎");
      refreshOverview();
    });

    $("#engineCards").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-eng-toggle]");
      if (!btn) return;
      const k = btn.dataset.engToggle;
      const st = state.overview?.engines?.[k]?.state;
      try {
        if (st === "running" || st === "starting") {
          await api(`/api/engines/${k}/stop`, { method: "POST" });
          toast(`已停止 ${k.toUpperCase()} 引擎`);
        } else {
          toast(`正在启动 ${k.toUpperCase()} 引擎...`);
          await api(`/api/engines/${k}/start`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(enginePayload()),
          });
        }
        refreshOverview();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    // RAG 事件
    $("#ragCategoryFilter").addEventListener("change", renderKbDocs);
    $("#btnReindex").addEventListener("click", async () => {
      const r = await api("/api/kb/reindex", { method: "POST" });
      toast(`索引重建完成：${r.doc_count} 篇文档 / ${r.chunk_count} 片段 (${r.elapsed_ms}ms)`, "ok");
      loadKbDocs();
      refreshOverview();
    });
    $("#btnOpenAddDoc").addEventListener("click", () => $("#addDocModal").classList.remove("hidden"));
    $$("[data-close]").forEach((b) =>
      b.addEventListener("click", () => $(`#${b.dataset.close}`).classList.add("hidden"))
    );
    $("#btnSubmitKbDoc").addEventListener("click", async () => {
      const fd = new FormData();
      const f = $("#kbFileInput").files?.[0];
      if (f) fd.append("file", f);
      fd.append("title", $("#kbNoteTitle").value.trim());
      fd.append("content", $("#kbNoteContent").value.trim());
      try {
        const r = await api("/api/kb/upload", { method: "POST", body: fd });
        toast(`已入库：${r.file}`, "ok");
        $("#addDocModal").classList.add("hidden");
        $("#kbFileInput").value = "";
        $("#kbNoteTitle").value = "";
        $("#kbNoteContent").value = "";
        loadKbDocs();
        refreshOverview();
      } catch (err) {
        toast(err.message, "err");
      }
    });

    $("#kbDocList").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-del-doc]");
      if (!btn) return;
      await api(`/api/kb/docs/${encodeURIComponent(btn.dataset.delDoc)}`, { method: "DELETE" });
      toast("已删除文档并刷新索引");
      loadKbDocs();
      refreshOverview();
    });

    $("#btnRagAsk").addEventListener("click", () => askKnowledgeBase());
    $("#ragQuestion").addEventListener("keydown", (e) => {
      if (e.key === "Enter") askKnowledgeBase();
    });
    $$("[data-q]").forEach((b) => b.addEventListener("click", () => askKnowledgeBase(b.dataset.q)));

    // 压测事件
    $$("[data-bench]").forEach((b) =>
      b.addEventListener("click", () => {
        $("#benchPrompt").value = b.dataset.bench;
      })
    );
    $("#btnRunBench").addEventListener("click", runBenchmark);
    $("#btnSaveBenchToSft").addEventListener("click", async () => {
      if (!state.lastBench) return;
      const r = await api("/api/datasets/append", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user: state.lastBench.prompt, assistant: state.lastBench.answer }),
      });
      toast(`已沉淀至 curated_sft.jsonl（累计 ${r.count} 条）`, "ok");
      refreshOverview();
    });

    // 数据集事件
    $("#dsFileTabs").addEventListener("click", (e) => {
      const b = e.target.closest("[data-ds-key]");
      if (!b) return;
      state.activeDsFile = b.dataset.dsKey;
      state.dsOffset = 0;
      renderDsTabs();
      loadDatasetPage();
    });
    $("#btnDsSearch").addEventListener("click", () => {
      state.dsOffset = 0;
      loadDatasetPage();
    });
    $("#btnDsPrev").addEventListener("click", () => {
      state.dsOffset = Math.max(0, state.dsOffset - 10);
      loadDatasetPage();
    });
    $("#btnDsNext").addEventListener("click", () => {
      if (state.dsOffset + 10 < state.dsTotal) {
        state.dsOffset += 10;
        loadDatasetPage();
      }
    });
    $("#btnCopyLoraCmd").addEventListener("click", () => {
      navigator.clipboard?.writeText($("#loraCmdBox").textContent);
      toast("已复制 MLX LoRA 微调命令", "ok");
    });
  }

  async function init() {
    bindEvents();
    await Promise.all([refreshOverview(), loadKbDocs()]);
    setInterval(refreshOverview, 3000);
  }

  init();
})();
