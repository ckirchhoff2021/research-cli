/* Knowledge Studio Frontend — Pure Vanilla JS (Zero Build) */

const state = {
  schema: { categories: [], types: [], statuses: [] },
  stats: {},
  embedding: {},
  docs: [],
  recallHits: null,
  filters: { category: null, type: null, status: null, tag: null, query: "", sort_by: "updated_at", mode: "hybrid" },
  currentDoc: null,
  mode: "preview", // preview | split | edit
  dirty: false,
  inspectorOpen: true,
  inspectorTab: "outline",
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return res.json();
}

function toast(msg) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), 2400);
}

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function slugifyHeading(text) {
  const cleaned = String(text || "")
    .replace(/[^\w\u4e00-\u9fff\s-]/g, "")
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "-");
  return cleaned || "section";
}

function highlightText(text, terms) {
  let html = escapeHtml(text || "");
  if (!terms || !terms.length) return html;
  const sorted = [...terms].filter(Boolean).sort((a, b) => b.length - a.length);
  for (const t of sorted) {
    const escaped = t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    html = html.replace(new RegExp(`(${escaped})`, "gi"), '<mark class="hl">$1</mark>');
  }
  return html;
}

function typeLabel(val) {
  const found = (state.schema.types || []).find((t) => t.value === val);
  return found ? `${found.icon || ""} ${found.label}`.trim() : val;
}

function statusLabel(val) {
  const found = (state.schema.statuses || []).find((s) => s.value === val);
  return found ? found.label : val;
}

/* ---------------- Markdown Rendering (with offline fallback) ---------------- */

function fallbackMarkdown(md) {
  let html = escapeHtml(md || "");
  html = html.replace(/```([\s\S]*?)```/g, (_, code) => `<pre><code>${code.trim()}</code></pre>`);
  html = html.replace(/^### (.+)$/gm, "<h3>$1</h3>");
  html = html.replace(/^## (.+)$/gm, "<h2>$1</h2>");
  html = html.replace(/^# (.+)$/gm, "<h1>$1</h1>");
  html = html.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  html = html.replace(/\n\n/g, "</p><p>");
  return `<p>${html}</p>`;
}

function renderMarkdownInto(container, markdownText) {
  // Protect [[wikilinks]] with placeholders before markdown parsing
  const wikiLinks = [];
  const prepared = (markdownText || "").replace(/\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|([^\]]+))?\]\]/g, (_, target, alias) => {
    const idx = wikiLinks.length;
    wikiLinks.push({ target: target.trim(), label: (alias || target).trim() });
    return `WIKILINKTOKEN${idx}END`;
  });

  let html = "";
  if (window.marked) {
    window.marked.setOptions({ gfm: true, breaks: true });
    html = window.marked.parse(prepared);
  } else {
    html = fallbackMarkdown(prepared);
  }

  // Restore wikilinks as interactive chips
  html = html.replace(/WIKILINKTOKEN(\d+)END/g, (_, idxStr) => {
    const item = wikiLinks[Number(idxStr)];
    return `<a class="wikilink" data-wikilink="${escapeHtml(item.target)}">🔗 ${escapeHtml(item.label)}</a>`;
  });

  container.innerHTML = html;

  // Assign deterministic heading anchors matching backend
  const anchorCounts = {};
  container.querySelectorAll("h1, h2, h3, h4, h5, h6").forEach((h) => {
    const base = slugifyHeading(h.textContent);
    const cnt = anchorCounts[base] || 0;
    anchorCounts[base] = cnt + 1;
    h.id = cnt === 0 ? base : `${base}-${cnt}`;
  });

  // Render Mermaid code blocks
  if (window.mermaid) {
    const mermaidBlocks = container.querySelectorAll("pre code.language-mermaid");
    mermaidBlocks.forEach((codeEl, idx) => {
      const pre = codeEl.parentElement;
      const div = document.createElement("div");
      div.className = "mermaid-box mermaid";
      div.id = `mermaid-${Date.now()}-${idx}`;
      div.textContent = codeEl.textContent;
      pre.replaceWith(div);
    });
    if (mermaidBlocks.length) {
      try {
        window.mermaid.initialize({
          startOnLoad: false,
          theme: document.body.dataset.theme === "dark" ? "dark" : "default",
        });
        window.mermaid.run({ nodes: container.querySelectorAll(".mermaid") });
      } catch (e) {
        console.warn("Mermaid render warning:", e);
      }
    }
  }

  // Syntax highlight code blocks
  if (window.hljs) {
    container.querySelectorAll("pre code").forEach((block) => {
      try {
        window.hljs.highlightElement(block);
      } catch (_) {}
    });
  }

  // Render KaTeX math
  if (window.renderMathInElement) {
    try {
      window.renderMathInElement(container, {
        delimiters: [
          { left: "$$", right: "$$", display: true },
          { left: "$", right: "$", display: false },
        ],
        throwOnError: false,
      });
    } catch (_) {}
  }

  // Bind wikilink navigation
  container.querySelectorAll("a.wikilink").forEach((a) => {
    a.addEventListener("click", (e) => {
      e.preventDefault();
      navigateByWikilink(a.dataset.wikilink);
    });
  });
}

async function navigateByWikilink(target) {
  const all = await api("/api/docs");
  const found = all.items.find(
    (d) => d.id === target || d.title.toLowerCase() === target.toLowerCase()
  );
  if (found) {
    await openDoc(found.id);
  } else {
    toast(`未找到关联条目「${target}」，可点击新建创建`);
  }
}

/* ---------------- Data Loading & Sidebar ---------------- */

async function loadMetaAndStats() {
  const [schema, stats, emb] = await Promise.all([
    api("/api/schema"),
    api("/api/stats"),
    api("/api/embedding/status").catch(() => ({ available: false })),
  ]);
  state.schema = schema;
  state.stats = stats;
  state.embedding = emb;
  renderSidebar();
  renderEmbeddingBadge();
  populateSelectOptions();
}

function renderEmbeddingBadge() {
  const e = state.embedding || {};
  const dot = $("#embed-dot");
  const label = $("#embed-label");
  const launchBtn = $("#btn-embed-launch");
  const qaLaunchBtn = $("#btn-qa-embed-launch");
  const qaBadge = $("#qa-mode-badge");
  if (!dot || !label) return;
  dot.classList.remove("online", "warn");
  if (e.available && e.index_ready) {
    dot.classList.add("online");
    label.textContent = `Embedding 就绪 (${e.indexed_chunks || 0} 块)`;
    if (qaBadge) qaBadge.textContent = "混合召回 · FAISS";
  } else if (e.available) {
    dot.classList.add("warn");
    label.textContent = `Embedding 在线 · 待建索引`;
    if (qaBadge) qaBadge.textContent = "Embedding 在线";
  } else if (e.starting || e.managed) {
    dot.classList.add("warn");
    label.textContent = `Embedding 启动中...`;
    if (qaBadge) qaBadge.textContent = "向量启动中";
  } else {
    label.textContent = `Embedding 未连接`;
    if (qaBadge) qaBadge.textContent = "FTS5 召回";
  }

  if (launchBtn) {
    launchBtn.textContent = e.available ? (e.managed ? "⏹ 停止" : "✓ 在线") : (e.starting ? "⏳ 启动中" : "⚡ 拉起");
    launchBtn.disabled = Boolean(e.starting && !e.available) || (e.available && !e.managed);
  }
  if (qaLaunchBtn) {
    qaLaunchBtn.textContent = e.available ? "🟢 向量在线" : (e.starting ? "⏳ 启动中" : "⚡ 拉起向量");
  }
}

function renderSidebar() {
  const s = state.stats;
  $("#stat-docs").textContent = s.total_docs ?? 0;
  $("#stat-words").textContent = (s.total_words ?? 0).toLocaleString();
  $("#stat-links").textContent = s.total_links ?? 0;
  $("#count-all").textContent = s.total_docs ?? 0;

  const isAll = !state.filters.category && !state.filters.type && !state.filters.status && !state.filters.tag;
  $("#nav-all").classList.toggle("active", isAll);

  // Categories
  const catWrap = $("#nav-categories");
  catWrap.innerHTML = "";
  (state.schema.categories || []).forEach((cat) => {
    const cnt = (s.categories || {})[cat] || 0;
    const btn = document.createElement("button");
    btn.className = `nav-item ${state.filters.category === cat ? "active" : ""}`;
    btn.innerHTML = `<span>📁 ${escapeHtml(cat)}</span><span class="badge">${cnt}</span>`;
    btn.onclick = () => toggleFilter("category", cat);
    catWrap.appendChild(btn);
  });

  // Types
  const typeWrap = $("#nav-types");
  typeWrap.innerHTML = "";
  (state.schema.types || []).forEach((t) => {
    const cnt = (s.types || {})[t.value] || 0;
    const btn = document.createElement("button");
    btn.className = `nav-item ${state.filters.type === t.value ? "active" : ""}`;
    btn.innerHTML = `<span>${t.icon || "•"} ${escapeHtml(t.label)}</span><span class="badge">${cnt}</span>`;
    btn.onclick = () => toggleFilter("type", t.value);
    typeWrap.appendChild(btn);
  });

  // Statuses
  const statusWrap = $("#nav-statuses");
  statusWrap.innerHTML = "";
  (state.schema.statuses || []).forEach((st) => {
    const cnt = (s.statuses || {})[st.value] || 0;
    const btn = document.createElement("button");
    btn.className = `nav-item ${state.filters.status === st.value ? "active" : ""}`;
    btn.innerHTML = `<span>● ${escapeHtml(st.label)}</span><span class="badge">${cnt}</span>`;
    btn.onclick = () => toggleFilter("status", st.value);
    statusWrap.appendChild(btn);
  });

  // Tags
  const tagWrap = $("#nav-tags");
  tagWrap.innerHTML = "";
  (s.tags || []).slice(0, 30).forEach((t) => {
    const chip = document.createElement("button");
    chip.className = `tag-chip ${state.filters.tag === t.tag ? "active" : ""}`;
    chip.textContent = `#${t.tag} (${t.count})`;
    chip.onclick = () => toggleFilter("tag", t.tag);
    tagWrap.appendChild(chip);
  });
}

function populateSelectOptions() {
  const catOptions = (state.schema.categories || [])
    .map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)
    .join("");
  const typeOptions = (state.schema.types || [])
    .map((t) => `<option value="${escapeHtml(t.value)}">${escapeHtml(t.icon || "")} ${escapeHtml(t.label)}</option>`)
    .join("");
  const statusOptions = (state.schema.statuses || [])
    .map((s) => `<option value="${escapeHtml(s.value)}">${escapeHtml(s.label)}</option>`)
    .join("");

  ["#ed-category", "#new-category", "#struct-category"].forEach((id) => {
    const el = $(id);
    if (el) el.innerHTML = catOptions;
  });
  ["#ed-type", "#new-type", "#struct-type"].forEach((id) => {
    const el = $(id);
    if (el) el.innerHTML = typeOptions;
  });
  const edStatus = $("#ed-status");
  if (edStatus) edStatus.innerHTML = statusOptions;
}

function toggleFilter(key, value) {
  state.filters[key] = state.filters[key] === value ? null : value;
  renderSidebar();
  refreshList();
}

function renderActiveFilters() {
  const wrap = $("#active-filters");
  wrap.innerHTML = "";
  const map = [
    ["category", "分类"],
    ["type", "类型"],
    ["status", "状态"],
    ["tag", "标签"],
  ];
  map.forEach(([key, label]) => {
    const val = state.filters[key];
    if (!val) return;
    const pill = document.createElement("span");
    pill.className = "filter-pill";
    const disp = key === "type" ? typeLabel(val) : key === "status" ? statusLabel(val) : val;
    pill.textContent = `${label}: ${disp} ✕`;
    pill.onclick = () => {
      state.filters[key] = null;
      renderSidebar();
      refreshList();
    };
    wrap.appendChild(pill);
  });
}

/* ---------------- List & Recall ---------------- */

async function refreshList() {
  renderActiveFilters();
  const q = state.filters.query.trim();
  const banner = $("#recall-banner");
  $("#btn-clear-search").classList.toggle("hidden", !q);

  if (q) {
    const data = await api("/api/recall", {
      method: "POST",
      body: JSON.stringify({
        query: q,
        category: state.filters.category,
        type: state.filters.type,
        status: state.filters.status,
        tag: state.filters.tag,
        mode: state.filters.mode,
        top_k: 25,
      }),
    });
    state.recallHits = data.hits;
    banner.classList.remove("hidden");
    const modeDesc = data.used_semantic
      ? (state.filters.mode === "semantic" ? "FAISS 语义向量召回" : "FTS5 + Embedding 混合 RRF 召回")
      : "FTS5 本地词法召回（Embedding 未就绪自动降级）";
    $("#recall-summary").textContent = `${modeDesc} · 命中 ${data.total} 篇`;
    renderRecallList(data.hits);
  } else {
    state.recallHits = null;
    banner.classList.add("hidden");
    const params = new URLSearchParams();
    if (state.filters.category) params.set("category", state.filters.category);
    if (state.filters.type) params.set("type", state.filters.type);
    if (state.filters.status) params.set("status", state.filters.status);
    if (state.filters.tag) params.set("tag", state.filters.tag);
    params.set("sort_by", state.filters.sort_by);
    const data = await api(`/api/docs?${params.toString()}`);
    state.docs = data.items;
    renderDocList(data.items);
  }
}

function renderDocList(items) {
  const list = $("#doc-list");
  list.innerHTML = "";
  if (!items.length) {
    list.innerHTML = `<div class="muted" style="padding: 20px; text-align: center;">当前条件下暂无知识条目</div>`;
    return;
  }
  items.forEach((doc) => {
    const card = document.createElement("div");
    card.className = `doc-card ${state.currentDoc?.id === doc.id ? "active" : ""}`;
    const tagsHtml = (doc.tags || []).slice(0, 3).map((t) => `#${escapeHtml(t)}`).join(" ");
    card.innerHTML = `
      <div class="doc-card-head">
        <div class="doc-card-title">${escapeHtml(doc.title)}</div>
      </div>
      ${doc.summary ? `<div class="doc-card-snippet">${escapeHtml(doc.summary)}</div>` : ""}
      <div class="doc-card-meta">
        <span>${escapeHtml(typeLabel(doc.type))}</span>
        <span>· ${escapeHtml(doc.category)}</span>
        ${tagsHtml ? `<span>· ${tagsHtml}</span>` : ""}
      </div>
    `;
    card.onclick = () => openDoc(doc.id);
    list.appendChild(card);
  });
}

function renderRecallList(hits) {
  const list = $("#doc-list");
  list.innerHTML = "";
  if (!hits.length) {
    list.innerHTML = `<div class="muted" style="padding: 20px; text-align: center;">未召回匹配内容，试试更简短的关键词</div>`;
    return;
  }
  hits.forEach((h) => {
    const card = document.createElement("div");
    card.className = `doc-card ${state.currentDoc?.id === h.doc_id ? "active" : ""}`;
    const srcLabel = h.recall_source === "hybrid" ? "混合" : h.recall_source === "semantic" ? "语义" : "词法";
    const simBadge = h.semantic_score != null ? ` · ${(h.semantic_score * 100).toFixed(0)}%` : "";
    card.innerHTML = `
      <div class="doc-card-head">
        <div class="doc-card-title">${highlightText(h.title, h.matched_terms)}</div>
        <span class="src-badge ${escapeHtml(h.recall_source || "keyword")}">${srcLabel}${simBadge}</span>
      </div>
      ${h.heading ? `<div class="doc-card-heading">§ ${highlightText(h.heading, h.matched_terms)}</div>` : ""}
      <div class="doc-card-snippet">${highlightText(h.snippet || h.summary, h.matched_terms)}</div>
      <div class="doc-card-meta">
        <span>${escapeHtml(typeLabel(h.type))}</span>
        <span>· ${escapeHtml(h.category)}</span>
        <span>· ${(h.tags || []).slice(0, 3).map((t) => "#" + escapeHtml(t)).join(" ")}</span>
      </div>
    `;
    card.onclick = () => openDoc(h.doc_id, h.anchor);
    list.appendChild(card);
  });
}

/* ---------------- Document Preview & Edit ---------------- */

async function openDoc(docId, scrollAnchor = "") {
  if (state.dirty && !confirm("当前文档有未保存修改，确定切换吗？")) return;
  const doc = await api(`/api/docs/${docId}`);
  state.currentDoc = doc;
  state.dirty = false;
  updateSaveIndicator();

  $("#tab-stage-docs")?.classList.add("active");
  $("#tab-stage-qa")?.classList.remove("active");
  $("#stage-docs")?.classList.remove("hidden");
  $("#stage-qa")?.classList.add("hidden");
  $("#empty-state").classList.add("hidden");
  $("#doc-workspace").classList.remove("hidden");

  renderCurrentDoc();
  refreshListHighlight();
  loadInspectorData(doc.id);

  if (scrollAnchor) {
    setTimeout(() => {
      const target = document.getElementById(scrollAnchor);
      if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 80);
  }
}

function refreshListHighlight() {
  if (state.recallHits) {
    renderRecallList(state.recallHits);
  } else {
    renderDocList(state.docs);
  }
}

function renderCurrentDoc() {
  const doc = state.currentDoc;
  if (!doc) return;

  // Preview metadata card
  $("#pv-type").textContent = typeLabel(doc.type);
  $("#pv-status").textContent = statusLabel(doc.status);
  $("#pv-category").textContent = `📁 ${doc.category}`;
  $("#pv-path").textContent = doc.rel_path;
  $("#pv-title").textContent = doc.title;

  const summaryEl = $("#pv-summary");
  if (doc.summary) {
    summaryEl.textContent = doc.summary;
    summaryEl.classList.remove("hidden");
  } else {
    summaryEl.classList.add("hidden");
  }

  const tagsEl = $("#pv-tags");
  tagsEl.innerHTML = "";
  (doc.tags || []).forEach((t) => {
    const chip = document.createElement("span");
    chip.className = "tag-chip";
    chip.textContent = `#${t}`;
    chip.onclick = () => {
      state.filters.tag = t;
      renderSidebar();
      refreshList();
    };
    tagsEl.appendChild(chip);
  });

  $("#pv-times").textContent = `更新于 ${doc.updated_at.replace("T", " ")} · ${doc.word_count} 字`;

  const srcEl = $("#pv-source");
  if (doc.source) {
    const isUrl = /^https?:\/\//i.test(doc.source);
    srcEl.innerHTML = isUrl
      ? `来源：<a href="${escapeHtml(doc.source)}" target="_blank" rel="noopener">${escapeHtml(doc.source)}</a>`
      : `来源：${escapeHtml(doc.source)}`;
    srcEl.classList.remove("hidden");
  } else {
    srcEl.classList.add("hidden");
  }

  const customEl = $("#pv-custom");
  const entries = Object.entries(doc.custom_fields || {});
  if (entries.length) {
    customEl.innerHTML = entries
      .map(([k, v]) => `<span class="custom-kv-pill"><strong>${escapeHtml(k)}:</strong> ${escapeHtml(v)}</span>`)
      .join("");
    customEl.classList.remove("hidden");
  } else {
    customEl.classList.add("hidden");
  }

  // Edit form values
  $("#ed-title").value = doc.title;
  $("#ed-category").value = doc.category;
  $("#ed-type").value = doc.type;
  $("#ed-status").value = doc.status;
  $("#ed-tags").value = (doc.tags || []).join(", ");
  $("#ed-summary").value = doc.summary || "";
  $("#ed-source").value = doc.source || "";
  $("#ed-content").value = doc.content || "";
  renderCustomFieldInputs(doc.custom_fields || {});

  // Render preview body
  renderMarkdownInto($("#preview-pane"), doc.content || "");
  renderOutline(doc.headings || []);
  applyMode(state.mode);
}

function renderCustomFieldInputs(fields) {
  const wrap = $("#ed-custom-fields");
  wrap.innerHTML = "";
  Object.entries(fields).forEach(([k, v]) => addCustomFieldRow(k, v));
}

function addCustomFieldRow(key = "", val = "") {
  const row = document.createElement("div");
  row.className = "custom-field-row";
  row.innerHTML = `
    <input type="text" class="cf-key" placeholder="属性名（如：作者）" value="${escapeHtml(key)}" />
    <input type="text" class="cf-val" placeholder="属性值" value="${escapeHtml(val)}" />
    <button type="button" class="icon-btn" title="删除字段">✕</button>
  `;
  row.querySelector("button").onclick = () => {
    row.remove();
    markDirty();
  };
  row.querySelectorAll("input").forEach((inp) => inp.addEventListener("input", markDirty));
  $("#ed-custom-fields").appendChild(row);
}

function collectCustomFields() {
  const out = {};
  $$("#ed-custom-fields .custom-field-row").forEach((row) => {
    const k = row.querySelector(".cf-key").value.trim();
    const v = row.querySelector(".cf-val").value.trim();
    if (k) out[k] = v;
  });
  return out;
}

function applyMode(mode) {
  state.mode = mode;
  $$(".mode-tab").forEach((btn) => btn.classList.toggle("active", btn.dataset.mode === mode));
  const stage = $("#content-stage");
  stage.classList.remove("mode-preview", "mode-split", "mode-edit");
  stage.classList.add(`mode-${mode}`);

  const isEditing = mode !== "preview";
  $("#meta-preview-card").classList.toggle("hidden", isEditing);
  $("#meta-edit-form").classList.toggle("hidden", !isEditing);
  $("#btn-save").classList.toggle("hidden", !isEditing && !state.dirty);

  if (mode === "preview" || mode === "split") {
    renderMarkdownInto($("#preview-pane"), $("#ed-content").value);
  }
}

function markDirty() {
  state.dirty = true;
  updateSaveIndicator();
  $("#btn-save").classList.remove("hidden");
  if (state.mode === "split") {
    renderMarkdownInto($("#preview-pane"), $("#ed-content").value);
  }
}

function updateSaveIndicator() {
  const el = $("#save-status");
  el.textContent = state.dirty ? "● 有未保存修改" : "✓ 已同步到本地 .md";
  el.classList.toggle("dirty", state.dirty);
}

async function saveCurrentDoc() {
  if (!state.currentDoc) return;
  const payload = {
    title: $("#ed-title").value.trim() || state.currentDoc.title,
    category: $("#ed-category").value,
    type: $("#ed-type").value,
    status: $("#ed-status").value,
    tags: $("#ed-tags").value
      .split(/[,，;；]+/)
      .map((s) => s.trim())
      .filter(Boolean),
    summary: $("#ed-summary").value.trim(),
    source: $("#ed-source").value.trim(),
    content: $("#ed-content").value,
    custom_fields: collectCustomFields(),
  };

  const updated = await api(`/api/docs/${state.currentDoc.id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
  state.currentDoc = updated;
  state.dirty = false;
  updateSaveIndicator();
  renderCurrentDoc();
  await loadMetaAndStats();
  await refreshList();
  loadInspectorData(updated.id);
  toast("已保存并更新本地 FTS5 索引");
}

/* ---------------- Inspector: Outline / Links / Related / History ---------------- */

function renderOutline(headings) {
  const wrap = $("#insp-outline");
  wrap.innerHTML = "";
  if (!headings.length) {
    wrap.innerHTML = `<div class="muted">本文暂无二级/三级标题</div>`;
    return;
  }
  headings.forEach((h) => {
    const a = document.createElement("a");
    a.className = `toc-item toc-l${Math.min(4, Math.max(2, h.level))}`;
    a.textContent = h.text;
    a.onclick = () => {
      const target = document.getElementById(h.anchor);
      if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    wrap.appendChild(a);
  });
}

async function loadInspectorData(docId) {
  const [related, versions] = await Promise.all([
    api(`/api/docs/${docId}/related`),
    api(`/api/docs/${docId}/versions`),
  ]);

  // Backlinks & Outlinks
  const backWrap = $("#list-backlinks");
  const doc = state.currentDoc;
  backWrap.innerHTML = "";
  if (!doc.backlinks.length) {
    backWrap.innerHTML = `<div class="muted">暂无反向引用</div>`;
  } else {
    doc.backlinks.forEach((b) => {
      const div = document.createElement("div");
      div.className = "link-item";
      div.innerHTML = `<div>${escapeHtml(b.title)}</div><div class="link-sub">${escapeHtml(b.category)}</div>`;
      div.onclick = () => openDoc(b.id);
      backWrap.appendChild(div);
    });
  }

  const outWrap = $("#list-outlinks");
  outWrap.innerHTML = "";
  if (!doc.resolved_outlinks.length && !doc.outlinks.length) {
    outWrap.innerHTML = `<div class="muted">正文可用 [[标题]] 建立双链</div>`;
  } else {
    doc.outlinks.forEach((raw) => {
      const resolved = doc.resolved_outlinks.find(
        (r) => r.id === raw || r.title.toLowerCase() === raw.toLowerCase()
      );
      const div = document.createElement("div");
      div.className = "link-item";
      div.innerHTML = `<div>${escapeHtml(resolved ? resolved.title : raw)}</div>
        <div class="link-sub">${resolved ? escapeHtml(resolved.category) : "未创建的链接目标"}</div>`;
      if (resolved) div.onclick = () => openDoc(resolved.id);
      outWrap.appendChild(div);
    });
  }

  // Related Docs
  const relWrap = $("#list-related");
  relWrap.innerHTML = "";
  if (!related.items.length) {
    relWrap.innerHTML = `<div class="muted">暂无相关推荐</div>`;
  } else {
    related.items.forEach((r) => {
      const div = document.createElement("div");
      div.className = "link-item";
      div.innerHTML = `<div>${escapeHtml(r.title)}</div><div class="link-sub">${escapeHtml(r.reason)}</div>`;
      div.onclick = () => openDoc(r.id);
      relWrap.appendChild(div);
    });
  }

  // Version History
  const verWrap = $("#list-versions");
  verWrap.innerHTML = "";
  if (!versions.items.length) {
    verWrap.innerHTML = `<div class="muted">修改并保存后将自动生成历史快照</div>`;
  } else {
    versions.items.forEach((v) => {
      const div = document.createElement("div");
      div.className = "version-item";
      div.innerHTML = `
        <div><strong>${escapeHtml(v.saved_at)}</strong></div>
        <div class="link-sub">${escapeHtml(v.title)} · ${(v.size_bytes / 1024).toFixed(1)} KB</div>
        <div class="version-actions">
          <button class="btn btn-xs btn-ghost btn-restore">回滚到此版本</button>
        </div>
      `;
      div.querySelector(".btn-restore").onclick = async () => {
        if (!confirm(`确定恢复到 ${v.saved_at} 的版本吗？当前版本也会自动备份。`)) return;
        const restored = await api(`/api/docs/${docId}/restore/${v.version_id}`, { method: "POST" });
        state.currentDoc = restored;
        state.dirty = false;
        renderCurrentDoc();
        await loadMetaAndStats();
        await refreshList();
        loadInspectorData(docId);
        toast("已恢复历史版本");
      };
      verWrap.appendChild(div);
    });
  }
}

/* ---------------- Modals & Event Wiring ---------------- */

function openModal(id) {
  $(id).classList.remove("hidden");
}
function closeModals() {
  $$(".modal").forEach((m) => m.classList.add("hidden"));
}

function wireEvents() {
  // Navigation
  $("#nav-all").onclick = () => {
    state.filters.category = null;
    state.filters.type = null;
    state.filters.status = null;
    state.filters.tag = null;
    renderSidebar();
    refreshList();
  };

  $("#btn-add-cat").onclick = async () => {
    const name = prompt("请输入新分类目录名称（例如：05_项目复盘）：");
    if (!name || !name.trim()) return;
    await api("/api/categories", { method: "POST", body: JSON.stringify({ name: name.trim() }) });
    await loadMetaAndStats();
    toast(`已新建分类「${name.trim()}」`);
  };

  // Search with debounce
  let searchTimer = null;
  $("#search-input").addEventListener("input", (e) => {
    state.filters.query = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => refreshList(), 140);
  });
  $("#btn-clear-search").onclick = () => {
    $("#search-input").value = "";
    state.filters.query = "";
    refreshList();
  };
  $("#sort-select").onchange = (e) => {
    state.filters.sort_by = e.target.value;
    refreshList();
  };

  // Mode tabs
  $$(".mode-tab").forEach((btn) => {
    btn.onclick = () => applyMode(btn.dataset.mode);
  });

  // Editor inputs
  ["#ed-title", "#ed-category", "#ed-type", "#ed-status", "#ed-tags", "#ed-summary", "#ed-source", "#ed-content"].forEach(
    (sel) => {
      $(sel).addEventListener("input", markDirty);
    }
  );
  $("#btn-add-custom-field").onclick = () => addCustomFieldRow("", "");

  // Markdown toolbar snippets
  $$(".editor-toolbar button[data-md]").forEach((btn) => {
    btn.onclick = () => {
      const ta = $("#ed-content");
      const snippet = btn.dataset.md.replace(/\\n/g, "\n");
      const start = ta.selectionStart;
      const end = ta.selectionEnd;
      ta.value = ta.value.slice(0, start) + snippet + ta.value.slice(end);
      ta.focus();
      ta.selectionStart = ta.selectionEnd = start + snippet.length;
      markDirty();
    };
  });
  $("#btn-insert-wikilink").onclick = () => {
    const target = prompt("输入要关联的知识标题（将插入 [[标题]]）：");
    if (!target || !target.trim()) return;
    const ta = $("#ed-content");
    const start = ta.selectionStart;
    const insert = `[[${target.trim()}]]`;
    ta.value = ta.value.slice(0, start) + insert + ta.value.slice(ta.selectionEnd);
    ta.focus();
    markDirty();
  };

  // Save / Delete / Inspector
  $("#btn-save").onclick = saveCurrentDoc;
  $("#btn-delete").onclick = async () => {
    if (!state.currentDoc) return;
    if (!confirm(`确定删除「${state.currentDoc.title}」吗？（删除前会自动备份到 .kb/history/）`)) return;
    await api(`/api/docs/${state.currentDoc.id}`, { method: "DELETE" });
    state.currentDoc = null;
    state.dirty = false;
    $("#doc-workspace").classList.add("hidden");
    $("#empty-state").classList.remove("hidden");
    await loadMetaAndStats();
    await refreshList();
    toast("已删除条目并保留历史快照");
  };

  $("#btn-inspector-toggle").onclick = () => {
    state.inspectorOpen = !state.inspectorOpen;
    $("#inspector-pane").classList.toggle("hidden", !state.inspectorOpen);
  };
  $$(".insp-tab").forEach((btn) => {
    btn.onclick = () => {
      state.inspectorTab = btn.dataset.tab;
      $$(".insp-tab").forEach((b) => b.classList.toggle("active", b === btn));
      $("#insp-outline").classList.toggle("hidden", state.inspectorTab !== "outline");
      $("#insp-links").classList.toggle("hidden", state.inspectorTab !== "links");
      $("#insp-history").classList.toggle("hidden", state.inspectorTab !== "history");
    };
  });

  // New Doc Modal
  const openNewModal = () => {
    $("#new-title").value = "";
    $("#new-tags").value = "";
    $("#new-summary").value = "";
    if (state.filters.category) $("#new-category").value = state.filters.category;
    if (state.filters.type) $("#new-type").value = state.filters.type;
    openModal("#modal-new");
    setTimeout(() => $("#new-title").focus(), 40);
  };
  $("#btn-new-doc").onclick = openNewModal;
  $("#btn-empty-new").onclick = openNewModal;

  $("#btn-confirm-new").onclick = async () => {
    const title = $("#new-title").value.trim();
    if (!title) return toast("请输入标题");
    const typeVal = $("#new-type").value;
    const typeObj = (state.schema.types || []).find((t) => t.value === typeVal);
    const created = await api("/api/docs", {
      method: "POST",
      body: JSON.stringify({
        title,
        category: $("#new-category").value,
        type: typeVal,
        tags: $("#new-tags").value.split(/[,，;；]+/).map((s) => s.trim()).filter(Boolean),
        summary: $("#new-summary").value.trim(),
        content: typeObj?.template || "## 核心内容\n\n",
      }),
    });
    closeModals();
    await loadMetaAndStats();
    await refreshList();
    await openDoc(created.id);
    applyMode("split");
    toast("已创建结构化知识条目");
  };

  // Structurize Modal
  $("#btn-structurize").onclick = () => {
    $("#struct-raw").value = "";
    openModal("#modal-structurize");
  };
  $("#btn-confirm-struct").onclick = async () => {
    const raw = $("#struct-raw").value.trim();
    if (!raw) return toast("请先粘贴文本内容");
    const btn = $("#btn-confirm-struct");
    btn.disabled = true;
    btn.textContent = "整理中...";
    try {
      const structured = await api("/api/structurize", {
        method: "POST",
        body: JSON.stringify({
          raw_text: raw,
          hint_category: $("#struct-category").value,
          hint_type: $("#struct-type").value,
        }),
      });
      const created = await api("/api/docs", {
        method: "POST",
        body: JSON.stringify({
          title: structured.title,
          category: structured.category,
          type: structured.type,
          tags: structured.tags,
          summary: structured.summary,
          content: structured.content,
        }),
      });
      closeModals();
      await loadMetaAndStats();
      await refreshList();
      await openDoc(created.id);
      toast(structured.used_llm ? "AI 已完成结构化整理并入库" : "已按本地规则完成结构化整理");
    } finally {
      btn.disabled = false;
      btn.textContent = "结构化并创建条目";
    }
  };

  // Unified Main Stage Switcher (Docs vs Full-Width AI Q&A)
  state.qaHistory = [];
  const switchMainStage = (stage) => {
    const isQa = stage === "qa";
    $("#tab-stage-docs")?.classList.toggle("active", !isQa);
    $("#tab-stage-qa")?.classList.toggle("active", isQa);
    $("#stage-docs")?.classList.toggle("hidden", isQa);
    $("#stage-qa")?.classList.toggle("hidden", !isQa);
    if (isQa) setTimeout(() => $("#qa-input")?.focus(), 40);
  };

  $("#tab-stage-docs").onclick = () => switchMainStage("docs");
  $("#tab-stage-qa").onclick = () => switchMainStage("qa");
  if ($("#btn-ask")) $("#btn-ask").onclick = () => switchMainStage("qa");
  $("#btn-qa-clear").onclick = () => {
    state.qaHistory = [];
    $("#qa-messages").innerHTML = `
      <div class="qa-welcome">
        <div class="qa-welcome-icon">✨</div>
        <h3>对话已清空</h3>
        <p>请继续向私人知识库提问，支持多轮追问与出处溯源。</p>
      </div>`;
  };

  const sendQaQuestion = async (presetQ = null) => {
    const input = $("#qa-input");
    const q = (presetQ ?? input.value).trim();
    if (!q) return;
    if (!presetQ) input.value = "";

    const msgBox = $("#qa-messages");
    const welcome = msgBox.querySelector(".qa-welcome");
    if (welcome) welcome.remove();

    const userEl = document.createElement("div");
    userEl.className = "qa-msg qa-msg-user";
    userEl.innerHTML = `<div class="qa-bubble">${escapeHtml(q)}</div>`;
    msgBox.appendChild(userEl);

    const aiEl = document.createElement("div");
    aiEl.className = "qa-msg qa-msg-ai";
    aiEl.innerHTML = `<div class="qa-bubble"><span style="color:var(--text-muted)">⏳ 正在检索知识库并调用大模型生成回答...</span></div>`;
    msgBox.appendChild(aiEl);
    msgBox.scrollTop = msgBox.scrollHeight;

    const llmMode = $("#qa-llm-select")?.value || "auto";
    const btn = $("#btn-qa-send");
    btn.disabled = true;
    try {
      const data = await api("/api/ask", {
        method: "POST",
        body: JSON.stringify({
          question: q,
          category: state.filters.category,
          type: state.filters.type,
          tag: state.filters.tag,
          top_k: 5,
          llm_mode: llmMode,
          history: state.qaHistory.slice(-6),
        }),
      });
      const srcLabel = data.llm_source === "cloud"
        ? `☁️ 云端大模型 (${escapeHtml(data.model_used || "LLM")})`
        : data.llm_source === "local"
          ? `⚡ 本地 Qwen (${escapeHtml(data.model_used || "MLX")})`
          : `📄 本地召回（未连接大模型）`;
      const citeCount = (data.citations || []).length;

      aiEl.innerHTML = `<div class="qa-model-tag">${srcLabel} · 召回 ${citeCount} 条片段</div><div class="qa-bubble"></div>`;
      const bubble = aiEl.querySelector(".qa-bubble");
      renderMarkdownInto(bubble, data.answer || "未生成有效回答。");

      state.qaHistory.push({ role: "user", content: q });
      state.qaHistory.push({ role: "assistant", content: data.answer || "" });

      const cites = data.citations || [];
      if (cites.length) {
        const citeList = document.createElement("div");
        citeList.className = "qa-citations";
        cites.forEach((c) => {
          const item = document.createElement("div");
          item.className = "qa-cite-item";
          item.innerHTML = `<div class="qa-cite-title">[${c.index}] ${escapeHtml(c.title)}${c.heading ? ` › ${escapeHtml(c.heading)}` : ""}</div>
            <div class="qa-cite-snippet">${escapeHtml(c.snippet)}</div>`;
          item.onclick = () => {
            switchMainStage("docs");
            openDoc(c.doc_id, c.anchor);
          };
          citeList.appendChild(item);
        });
        aiEl.appendChild(citeList);
      }
    } catch (err) {
      aiEl.querySelector(".qa-bubble").textContent = `问答失败：${err.message || err}`;
    } finally {
      btn.disabled = false;
      msgBox.scrollTop = msgBox.scrollHeight;
    }
  };

  $("#btn-qa-send").onclick = () => sendQaQuestion();
  $("#qa-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendQaQuestion();
    }
  });
  $("#qa-messages").addEventListener("click", (e) => {
    const chip = e.target.closest(".qa-chip");
    if (chip && chip.dataset.q) {
      sendQaQuestion(chip.dataset.q);
    }
  });

  // Import Markdown
  $("#btn-import").onclick = () => $("#file-import-input").click();
  $("#file-import-input").onchange = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    const created = await api("/api/import/markdown", {
      method: "POST",
      body: JSON.stringify({
        filename: file.name,
        raw_markdown: text,
        category: state.filters.category || undefined,
      }),
    });
    e.target.value = "";
    await loadMetaAndStats();
    await refreshList();
    await openDoc(created.id);
    toast(`已导入「${created.title}」`);
  };

  // Recall mode switcher
  $$(".rmode-tab").forEach((btn) => {
    btn.onclick = () => {
      state.filters.mode = btn.dataset.rmode;
      $$(".rmode-tab").forEach((b) => b.classList.toggle("active", b === btn));
      if (state.filters.query.trim()) refreshList();
    };
  });

  // Embedding config modal
  const renderEmbedStatusBox = (e) => {
    const box = $("#embed-status-box");
    const statusText = e.available
      ? `✅ 服务在线（模型：${escapeHtml(e.model || "-")}，维度：${e.dimension || "自动"}）`
      : `⚪ 服务未连接（${escapeHtml(e.error || "请先启动本地 embedding_server")}）`;
    const idxText = e.index_ready
      ? `📦 FAISS 向量索引已就绪：${e.indexed_docs || 0} 篇 / ${e.indexed_chunks || 0} 个分块`
      : `📦 FAISS 向量索引尚未构建（当前自动降级为 FTS5 词法召回）`;
    box.innerHTML = `<div>${statusText}</div><div>${idxText}</div>`;
  };

  // Embedding one-click start / stop
  let embedPollTimer = null;
  const pollEmbeddingUntilReady = () => {
    if (embedPollTimer) clearInterval(embedPollTimer);
    let tries = 0;
    embedPollTimer = setInterval(async () => {
      tries++;
      try {
        const e = await api("/api/embedding/status");
        state.embedding = e;
        renderEmbeddingBadge();
        if (!$("#modal-embed").classList.contains("hidden")) renderEmbedStatusBox(e);
        if (e.available || tries >= 30) {
          clearInterval(embedPollTimer);
          embedPollTimer = null;
          if (e.available) toast("本地 Embedding 向量服务已就绪！");
        }
      } catch {
        clearInterval(embedPollTimer);
        embedPollTimer = null;
      }
    }, 1500);
  };

  const startEmbeddingService = async () => {
    toast("正在拉起本地 Embedding 向量服务 (:8104)...");
    const res = await api("/api/embedding/start", { method: "POST" });
    state.embedding = res.embedding;
    renderEmbeddingBadge();
    if (!$("#modal-embed").classList.contains("hidden")) renderEmbedStatusBox(res.embedding);
    if (res.embedding?.available) {
      toast("Embedding 服务已在线！");
    } else {
      pollEmbeddingUntilReady();
    }
  };

  const stopEmbeddingService = async () => {
    if (embedPollTimer) {
      clearInterval(embedPollTimer);
      embedPollTimer = null;
    }
    const res = await api("/api/embedding/stop", { method: "POST" });
    state.embedding = res.embedding;
    renderEmbeddingBadge();
    if (!$("#modal-embed").classList.contains("hidden")) renderEmbedStatusBox(res.embedding);
    toast("已停止托管的 Embedding 服务");
  };

  $("#btn-embed-launch").onclick = () => {
    if (state.embedding?.managed) stopEmbeddingService();
    else startEmbeddingService();
  };
  $("#btn-qa-embed-launch").onclick = () => {
    if (state.embedding?.available) {
      $("#btn-embed-status").click();
    } else {
      startEmbeddingService();
    }
  };
  $("#btn-modal-embed-start").onclick = startEmbeddingService;
  $("#btn-modal-embed-stop").onclick = stopEmbeddingService;

  $("#btn-embed-status").onclick = async () => {
    const e = await api("/api/embedding/status");
    state.embedding = e;
    renderEmbeddingBadge();
    renderEmbedStatusBox(e);
    $("#cfg-embed-url").value = e.base_url || "http://127.0.0.1:8104/v1";
    $("#cfg-embed-model").value = e.model || "Qwen3-Embedding-0.6B-bf16";
    openModal("#modal-embed");
  };

  $("#btn-save-embed-cfg").onclick = async () => {
    const e = await api("/api/embedding/config", {
      method: "POST",
      body: JSON.stringify({
        base_url: $("#cfg-embed-url").value.trim(),
        model: $("#cfg-embed-model").value.trim(),
      }),
    });
    state.embedding = e;
    renderEmbeddingBadge();
    renderEmbedStatusBox(e);
    toast(e.available ? "Embedding 连接成功" : "配置已保存，但服务暂不可达");
  };

  $("#btn-rebuild-vectors").onclick = async () => {
    const btn = $("#btn-rebuild-vectors");
    btn.disabled = true;
    btn.textContent = "向量化构建中...";
    try {
      await api("/api/embedding/config", {
        method: "POST",
        body: JSON.stringify({
          base_url: $("#cfg-embed-url").value.trim(),
          model: $("#cfg-embed-model").value.trim(),
        }),
      });
      const res = await api("/api/reindex?with_vectors=true", { method: "POST" });
      state.embedding = res.embedding;
      renderEmbeddingBadge();
      renderEmbedStatusBox(res.embedding);
      if (res.vectors?.ok) {
        toast(`向量索引构建完成：${res.vectors.indexed_chunks} 个分块`);
      } else {
        toast(`FTS5 已重建，向量构建失败：${res.vectors?.error || "服务未启动"}`);
      }
    } finally {
      btn.disabled = false;
      btn.textContent = "保存并重建向量索引";
    }
  };

  // Reindex & Theme
  $("#btn-reindex").onclick = async () => {
    const res = await api("/api/reindex?with_vectors=true", { method: "POST" });
    state.embedding = res.embedding || state.embedding;
    await loadMetaAndStats();
    await refreshList();
    if (res.vectors?.ok) {
      toast(`已重建全文 + 向量索引（${res.reindexed} 篇 / ${res.vectors.indexed_chunks} 块）`);
    } else {
      toast(`已重建 FTS5 索引（${res.reindexed} 篇，Embedding 服务未连接）`);
    }
  };
  $("#btn-theme").onclick = () => {
    const next = document.body.dataset.theme === "dark" ? "light" : "dark";
    document.body.dataset.theme = next;
    localStorage.setItem("kb_theme", next);
    if (state.currentDoc) renderMarkdownInto($("#preview-pane"), $("#ed-content").value);
  };

  // Modal close
  $$(".modal-close").forEach((b) => (b.onclick = closeModals));
  $$(".modal").forEach((m) => {
    m.addEventListener("click", (e) => {
      if (e.target === m) closeModals();
    });
  });

  // Global Shortcuts: Cmd+K (search), Cmd+S (save), Esc (close modal)
  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      $("#search-input").focus();
      $("#search-input").select();
    } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
      if (state.currentDoc && (state.dirty || state.mode !== "preview")) {
        e.preventDefault();
        saveCurrentDoc();
      }
    } else if (e.key === "Escape") {
      closeModals();
    }
  });
}

async function init() {
  const savedTheme = localStorage.getItem("kb_theme");
  if (savedTheme) document.body.dataset.theme = savedTheme;
  wireEvents();
  await loadMetaAndStats();
  await refreshList();
  if (state.docs.length) {
    await openDoc(state.docs[0].id);
  }
}

init().catch((err) => {
  console.error(err);
  toast("初始化失败：" + err.message);
});
