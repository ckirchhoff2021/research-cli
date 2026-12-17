const STUDIO_URLS = {
  image: "/apps/image/",
  picturebook: "/apps/picturebook/",
  drama: "/apps/drama/",
  podcast: "/apps/podcast/",
  threejs: "/apps/threejs/",
  musicviz: "/apps/musicviz/",
  golf: "/apps/golf/",
  gallery3d: "/apps/gallery3d/",
  speech: "/apps/speech/",
  timeseries: "/apps/timeseries/",
};

const state = {
  activeTab: "image",
  mountedFrames: {},
  assetCategory: "all",
  assetFolder: "all",
  assetQuery: "",
  timesfmStatus: null,
};

const $ = (id) => document.getElementById(id);

function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(window._t);
  window._t = setTimeout(() => el.classList.add("hidden"), 3000);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `请求失败 (${res.status})`);
  return data;
}

function switchTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll(".nav-item").forEach((el) => {
    el.classList.toggle("active", el.dataset.tab === tab);
  });

  const isStudio = Boolean(STUDIO_URLS[tab]);
  $("studio-frames").classList.toggle("hidden", !isStudio);
  $("view-gallery").classList.toggle("hidden", tab !== "gallery");
  $("view-settings").classList.toggle("hidden", tab !== "settings");
  $("ts-banner").classList.toggle("hidden", tab !== "timeseries");

  if (isStudio) {
    if (!state.mountedFrames[tab]) {
      const iframe = document.createElement("iframe");
      iframe.className = "studio-frame";
      iframe.allow = "microphone; camera";
      iframe.src = STUDIO_URLS[tab];
      iframe.dataset.studio = tab;
      $("studio-frames").appendChild(iframe);
      state.mountedFrames[tab] = iframe;
    }
    Object.entries(state.mountedFrames).forEach(([k, frame]) => {
      frame.classList.toggle("hidden", k !== tab);
    });
  }

  if (tab === "gallery") loadAssets();
  if (tab === "settings") loadSettings();
  if (tab === "timeseries") refreshTimesFMStatus();
}

// ── TimesFM 本地服务托管 ─────────────────────────────────────
async function refreshTimesFMStatus() {
  try {
    const st = await api("/api/services/timesfm/status");
    state.timesfmStatus = st;
    for (const id of ["ts-dot", "ts-banner-dot"]) {
      const el = $(id);
      el.className = `status-dot ${st.state}`;
    }
    if (st.model) $("ts-model-select").value = st.model;

    const textMap = {
      running: `TimesFM 本地推理已就绪 (${st.model} @ ${st.url})`,
      starting: `正在启动 ${st.model}（加载本地权重中，请稍候…）`,
      stopped: `TimesFM 本地服务未启动（点击右侧按钮一键拉起 ${st.model}）`,
    };
    $("ts-banner-text").textContent = textMap[st.state] || st.state;
    $("btn-ts-stop").classList.toggle("hidden", !st.managed);
    if (st.logs && st.logs.length) {
      $("ts-logs").textContent = st.logs.join("\n");
    }
  } catch (e) {
    // ignore transient poll error
  }
}

// ── 作品资产库 ───────────────────────────────────────────────
function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

async function loadAssets() {
  const qs = new URLSearchParams({
    category: state.assetCategory,
    folder: state.assetFolder,
    q: state.assetQuery,
    limit: "120",
  });
  const data = await api(`/api/assets?${qs}`);

  // 填充目录筛选
  const folderSel = $("asset-folder");
  const curFolder = state.assetFolder;
  folderSel.innerHTML =
    `<option value="all">全部目录 (${data.counts.all})</option>` +
    (data.folders || []).map((f) => `<option value="${f}">${f}</option>`).join("");
  folderSel.value = curFolder;

  // 类别标签（仅展示可预览的作品：图片、视频、音频、Markdown/HTML 博客与文档）
  const catNames = { all: "全部", image: "图片", video: "视频", audio: "音频", document: "博客 / 文档" };
  $("asset-tabs").innerHTML = Object.entries(catNames)
    .map(([k, label]) => {
      const cnt = data.counts[k] || 0;
      const cls = state.assetCategory === k ? "pill active" : "pill";
      return `<button class="${cls}" data-cat="${k}">${label} (${cnt})</button>`;
    })
    .join("");
  $("asset-tabs").querySelectorAll(".pill").forEach((btn) => {
    btn.onclick = () => {
      state.assetCategory = btn.dataset.cat;
      loadAssets();
    };
  });

  // 网格
  const grid = $("asset-grid");
  if (!data.items.length) {
    grid.innerHTML = `<div class="muted" style="padding:20px;">未找到匹配的资产文件</div>`;
    return;
  }
  grid.innerHTML = data.items
    .map((item, idx) => {
      let thumb = `<div class="doc-thumb"><span class="doc-ext">${item.ext.replace(".", "").toUpperCase()}</span><span>点击预览文档</span></div>`;
      if (item.category === "image") {
        thumb = `<img src="${item.url}" loading="lazy" alt="" />`;
      } else if (item.category === "video") {
        thumb = `<video class="inline-media" src="${item.url}" controls preload="metadata" playsinline></video>`;
      } else if (item.category === "audio") {
        thumb = `<div class="audio-thumb">
          <div class="audio-head"><span class="doc-ext">AUDIO</span><span class="audio-tag">🎵 直接播放</span></div>
          <audio class="inline-media" src="${item.url}" controls preload="metadata"></audio>
        </div>`;
      }
      return `<div class="asset-card" data-idx="${idx}">
        <div class="asset-thumb ${item.category === "audio" ? "is-audio" : ""}">
          ${thumb}
          <button class="zoom-btn" data-idx="${idx}" title="放大预览">⤢</button>
        </div>
        <div class="asset-meta">
          <div class="asset-name" title="${item.rel_path}">${item.name}</div>
          <div class="asset-sub">${item.folder} · ${formatSize(item.size)}</div>
        </div>
      </div>`;
    })
    .join("");

  const pauseAllInline = () => {
    grid.querySelectorAll(".inline-media").forEach((m) => { if (!m.paused) m.pause(); });
  };

  // 单击音视频控件时卡片内直接播放；双击画面则弹出放大窗口展示
  grid.querySelectorAll(".inline-media").forEach((media) => {
    media.addEventListener("click", (e) => e.stopPropagation());
    media.addEventListener("dblclick", (e) => {
      e.stopPropagation();
      const card = media.closest(".asset-card");
      if (!card) return;
      pauseAllInline();
      openAssetModal(data.items[Number(card.dataset.idx)]);
    });
    media.addEventListener("play", () => {
      grid.querySelectorAll(".inline-media").forEach((other) => {
        if (other !== media && !other.paused) other.pause();
      });
    });
  });

  grid.querySelectorAll(".zoom-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      pauseAllInline();
      openAssetModal(data.items[Number(btn.dataset.idx)]);
    });
  });

  grid.querySelectorAll(".asset-card").forEach((card) => {
    card.onclick = () => {
      pauseAllInline();
      openAssetModal(data.items[Number(card.dataset.idx)]);
    };
  });
}

function renderSimpleMarkdown(mdText, baseDirUrl) {
  const esc = (s) =>
    s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  let html = esc(mdText);
  // 代码块
  html = html.replace(/```[\w-]*\n([\s\S]*?)```/g, (_, code) => `<pre><code>${code}</code></pre>`);
  // 标题
  html = html.replace(/^####\s+(.+)$/gm, "<h4>$1</h4>");
  html = html.replace(/^###\s+(.+)$/gm, "<h3>$1</h3>");
  html = html.replace(/^##\s+(.+)$/gm, "<h2>$1</h2>");
  html = html.replace(/^#\s+(.+)$/gm, "<h1>$1</h1>");
  // 引用
  html = html.replace(/^&gt;\s+(.+)$/gm, "<blockquote>$1</blockquote>");
  // 图片（相对路径自动拼到当前目录）
  html = html.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_, alt, src) => {
    const resolved = /^https?:\/\/|^\//.test(src) ? src : `${baseDirUrl}/${src.replace(/^\.\//, "")}`;
    return `<img src="${resolved}" alt="${alt}" />`;
  });
  // 链接、粗体、行内代码
  html = html.replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, '<a href="$2" target="_blank">$1</a>');
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  // 列表与段落
  html = html.replace(/^\s*[-*]\s+(.+)$/gm, "<li>$1</li>");
  html = html.replace(/\n{2,}/g, "<br/><br/>").replace(/\n/g, "<br/>");
  return html;
}

async function openAssetModal(item) {
  $("modal-asset-name").textContent = item.rel_path;
  const body = $("modal-asset-body");
  if (item.category === "image") {
    body.innerHTML = `<img src="${item.url}" alt="${item.name}" />`;
  } else if (item.category === "video") {
    body.innerHTML = `<video src="${item.url}" controls autoplay></video>`;
  } else if (item.category === "audio") {
    body.innerHTML = `<audio src="${item.url}" controls autoplay></audio>`;
  } else if (item.ext === ".html" || item.ext === ".htm") {
    body.innerHTML = `<iframe class="doc-preview-frame" src="${item.url}"></iframe>`;
  } else if (item.ext === ".md") {
    body.innerHTML = `<div class="md-preview">正在加载 Markdown 预览…</div>`;
    try {
      const resp = await fetch(item.url);
      const text = await resp.text();
      const baseDirUrl = item.url.split("/").slice(0, -1).join("/");
      body.innerHTML = `<article class="md-preview">${renderSimpleMarkdown(text, baseDirUrl)}</article>`;
    } catch (e) {
      body.innerHTML = `<div class="muted">Markdown 加载失败：${e.message}</div>`;
    }
  }

  const actions = $("modal-asset-actions");
  actions.innerHTML = "";

  const addBtn = (label, cls, fn) => {
    const b = document.createElement("button");
    b.className = `btn ${cls}`;
    b.textContent = label;
    b.onclick = fn;
    actions.appendChild(b);
  };

  if (item.category === "image") {
    addBtn("🎨 发送到图像工坊", "", async () => {
      const r = await api("/api/assets/send", {
        method: "POST",
        body: JSON.stringify({ rel_path: item.rel_path, target_studio: "image" }),
      });
      toast(r.message);
    });
    addBtn("📖 发送到绘本参考图库", "", async () => {
      const r = await api("/api/assets/send", {
        method: "POST",
        body: JSON.stringify({ rel_path: item.rel_path, target_studio: "picturebook" }),
      });
      toast(r.message);
    });
  }

  addBtn("📂 在 Finder 中显示", "", async () => {
    await api("/api/assets/reveal", {
      method: "POST",
      body: JSON.stringify({ rel_path: item.rel_path }),
    });
    toast("已在 Finder 中打开");
  });
  addBtn("↗ 新窗口打开", "primary", () => window.open(item.url, "_blank"));

  $("asset-modal").classList.remove("hidden");
}

// ── 系统设置 ─────────────────────────────────────────────────
async function loadSettings() {
  const res = await api("/api/config");
  const cfg = res.config;
  const ff = res.ffmpeg || {};
  $("env-summary").innerHTML = `
    <div>平台：<b>${cfg.platform.system} (${cfg.platform.machine})</b> · Python ${cfg.platform.python}</div>
    <div>FFmpeg：<b>${ff.available ? `已就绪 (${ff.source})` : "未检测到"}</b></div>
    <div>配置文件：<code>${cfg.env_path}</code></div>
  `;

  $("config-groups").innerHTML = (cfg.groups || [])
    .map((g) => {
      const badge = g.ready
        ? `<span class="cfg-badge ok">已配置</span>`
        : `<span class="cfg-badge no">待配置</span>`;
      const rows = g.items
        .map((it) => `
          <div class="cfg-row">
            <label for="cfg_${it.key}">${it.label}</label>
            <input id="cfg_${it.key}" data-key="${it.key}" type="text" value="${(it.value || "").replace(/"/g, "&quot;")}" placeholder="${it.key}" />
          </div>`)
        .join("");
      return `<div class="card">
        <h3>${g.title}${badge}</h3>
        <div class="muted">${g.description}</div>
        ${rows}
      </div>`;
    })
    .join("");
  await refreshTimesFMStatus();
}

async function saveSettings() {
  const updates = {};
  document.querySelectorAll("#config-groups input[data-key]").forEach((inp) => {
    updates[inp.dataset.key] = inp.value;
  });
  const res = await api("/api/config", { method: "POST", body: JSON.stringify({ updates }) });
  toast(res.updated.length ? `已更新 ${res.updated.length} 项配置` : "配置无变更");
  await loadSettings();
}

// ── 初始化 ───────────────────────────────────────────────────
async function init() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.onclick = () => switchTab(btn.dataset.tab);
  });
  $("btn-close-asset").onclick = () => $("asset-modal").classList.add("hidden");
  $("btn-refresh-assets").onclick = loadAssets;
  $("asset-folder").onchange = (e) => {
    state.assetFolder = e.target.value;
    loadAssets();
  };
  $("asset-search").oninput = (e) => {
    state.assetQuery = e.target.value;
    clearTimeout(window._searchT);
    window._searchT = setTimeout(loadAssets, 220);
  };
  $("btn-save-config").onclick = saveSettings;
  $("btn-refresh-ts-log").onclick = refreshTimesFMStatus;

  $("btn-ts-start").onclick = async () => {
    const model = $("ts-model-select").value;
    await api("/api/services/timesfm/start", { method: "POST", body: JSON.stringify({ model }) });
    toast(`正在后台启动 ${model}，请稍候…`);
    refreshTimesFMStatus();
  };
  $("btn-ts-stop").onclick = async () => {
    await api("/api/services/timesfm/stop", { method: "POST" });
    toast("已停止 TimesFM 本地推理服务");
    refreshTimesFMStatus();
  };

  $("btn-shutdown-lab").onclick = async () => {
    if (!confirm("确定关闭 Media Lab 并回收全部后台服务（含 TimesFM）吗？")) return;
    try {
      await api("/api/shutdown", { method: "POST" });
      toast("服务已关闭，可以关闭当前标签页");
      setTimeout(() => window.close(), 500);
    } catch (e) {
      toast("服务已关闭");
    }
  };

  try {
    const h = await api("/api/health");
    $("ffmpeg-pill").textContent = h.ffmpeg?.available
      ? `FFmpeg ✓ (${h.ffmpeg.source})`
      : "FFmpeg 未安装";
  } catch (e) {
    $("ffmpeg-pill").textContent = "网关连接异常";
  }

  switchTab("image");
  refreshTimesFMStatus();
  setInterval(refreshTimesFMStatus, 5000);
}

init();
