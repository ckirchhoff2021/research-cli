const state = {
  books: [],
  currentBook: null,
  activeStep: "pages",
  styles: [],
  aspects: [],
  templates: [],
  sharedRefs: [],
  dramaProjects: [],
  newMode: "story",
  newStyleId: "watercolor",
  readerIndex: 0,
  logs: [],
};

const $ = (id) => document.getElementById(id);

function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(window._toastTimer);
  window._toastTimer = setTimeout(() => el.classList.add("hidden"), 3400);
}

async function api(url, opts = {}) {
  const isForm = opts.body instanceof FormData;
  const headers = isForm ? opts.headers || {} : { "Content-Type": "application/json", ...(opts.headers || {}) };
  const res = await fetch(url, { ...opts, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `请求失败 (${res.status})`);
  return data;
}

async function loadPresets() {
  const data = await api("/api/presets");
  state.styles = data.styles || [];
  state.aspects = data.aspects || [];
  state.templates = data.templates || [];
  state.sharedRefs = data.shared_refs || [];
  state.dramaProjects = data.drama_projects || [];

  // Aspect options
  $("new-aspect").innerHTML = state.aspects
    .map((a) => `<option value="${a.id}">${a.label}</option>`)
    .join("");

  // Drama projects
  $("drama-select").innerHTML =
    `<option value="">选择一个已有短剧项目…</option>` +
    state.dramaProjects
      .map((d) => `<option value="${d.id}">${d.title}（${d.shot_count} 镜）</option>`)
      .join("");

  // Style grid in modal
  renderStylePicker($("new-style-grid"), state.newStyleId, (s) => {
    state.newStyleId = s.id;
  });

  // Hero inspiration templates
  $("hero-templates").innerHTML = state.templates
    .map((t, idx) => `
      <div class="tpl-card" data-tpl="${idx}">
        <h4>${t.mode === "knowledge" ? "📚" : "🧚"} ${t.title}</h4>
        <p>${t.idea}</p>
      </div>`)
    .join("");
  $("hero-templates").querySelectorAll(".tpl-card").forEach((card) => {
    card.onclick = () => {
      const t = state.templates[Number(card.dataset.tpl)];
      openNewModal(t);
    };
  });
}

function renderStylePicker(container, activeId, onPick) {
  container.innerHTML = state.styles
    .map((s) => {
      const dots = (s.swatch || [])
        .map((c) => `<span class="swatch-dot" style="background:${c}"></span>`)
        .join("");
      return `<div class="style-card ${s.id === activeId ? "active" : ""}" data-sid="${s.id}">
        <div class="swatches">${dots}</div>
        <div class="style-card-name">${s.name}</div>
        <div class="style-card-desc">${s.desc || ""}</div>
      </div>`;
    })
    .join("");
  container.querySelectorAll(".style-card").forEach((el) => {
    el.onclick = () => {
      const found = state.styles.find((x) => x.id === el.dataset.sid);
      if (!found) return;
      container.querySelectorAll(".style-card").forEach((x) => x.classList.toggle("active", x === el));
      onPick(found);
    };
  });
}

function openNewModal(tpl = null) {
  $("modal-new").classList.remove("hidden");
  if (tpl) {
    setNewMode(tpl.mode || "story");
    $("new-title").value = tpl.title || "";
    $("new-idea").value = tpl.idea || "";
    $("new-audience").value = tpl.audience || "儿童（4-8岁）";
    $("new-pages").value = tpl.page_count || 8;
    state.newStyleId = tpl.style_id || "watercolor";
    renderStylePicker($("new-style-grid"), state.newStyleId, (s) => (state.newStyleId = s.id));
  }
}

function setNewMode(mode) {
  state.newMode = mode;
  document.querySelectorAll(".mode-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.mode === mode);
  });
  $("drama-import-bar").classList.toggle("hidden", mode !== "drama");
}

function switchStep(step) {
  state.activeStep = step;
  document.querySelectorAll(".step-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.step === step);
  });
  for (const s of ["pages", "characters", "outline", "reader"]) {
    $(`step-${s}`).classList.toggle("hidden", s !== step);
  }
  if (step === "reader") renderReader();
}

async function loadBooks(selectId = null) {
  const data = await api("/api/books");
  state.books = data.books || [];
  renderBookList();
  if (selectId) {
    await openBook(selectId);
  } else if (state.currentBook) {
    const stillExists = state.books.some((b) => b.id === state.currentBook.id);
    if (stillExists) await openBook(state.currentBook.id);
    else {
      state.currentBook = null;
      $("workspace").classList.add("hidden");
      $("empty-state").classList.remove("hidden");
    }
  } else if (state.books.length > 0) {
    await openBook(state.books[0].id);
  }
}

function renderBookList() {
  const list = $("book-list");
  if (!state.books.length) {
    list.innerHTML = `<div class="muted" style="padding:10px 4px;">暂无绘本，点击上方「新建绘本」或右侧灵感模板开始</div>`;
    return;
  }
  list.innerHTML = state.books
    .map((b) => {
      const active = state.currentBook && state.currentBook.id === b.id ? "active" : "";
      const thumb = b.cover_url
        ? `<img class="book-thumb" src="${b.cover_url}" alt="" />`
        : `<div class="book-thumb">${b.mode === "knowledge" ? "📚" : "📖"}</div>`;
      return `<div class="book-item ${active}" data-id="${b.id}">
        ${thumb}
        <div class="book-item-info">
          <div class="book-item-title">${b.title}</div>
          <div class="book-item-sub">${b.done_pages}/${b.page_count} 页 · ${b.style_name || "自定义"}</div>
        </div>
      </div>`;
    })
    .join("");
  list.querySelectorAll(".book-item").forEach((el) => {
    el.onclick = () => openBook(el.dataset.id);
  });
}

async function openBook(bookId) {
  const book = await api(`/api/books/${bookId}`);
  state.currentBook = book;
  $("empty-state").classList.add("hidden");
  $("workspace").classList.remove("hidden");
  renderBookList();
  renderWorkspace();
}

function renderWorkspace() {
  const b = state.currentBook;
  if (!b) return;
  $("book-title").textContent = `《${b.title}》`;
  $("book-badge").textContent = `${b.mode === "knowledge" ? "科普绘本" : "故事绘本"} · ${b.aspect || "16:9"}`;
  $("book-meta").textContent = `${b.audience || ""} · ${b.style_name || ""} · 共 ${b.pages.length} 页 · ${b.summary || ""}`;

  // Tab 3 basic fields
  $("edit-title").value = b.title || "";
  $("edit-audience").value = b.audience || "";
  $("edit-summary").value = b.summary || "";

  // Tab 2 style lock
  $("style-prompt").value = b.style_prompt || "";
  renderStylePicker($("ws-style-swatches"), b.style_id, (s) => {
    b.style_id = s.id;
    b.style_name = s.name;
    b.style_prompt = s.prompt;
    $("style-prompt").value = s.prompt;
    toast(`已切换画风预设：${s.name}（记得保存）`);
  });

  renderCharacters();
  renderPages();
  renderOutline();
  if (state.activeStep === "reader") renderReader();
}

function renderCharacters() {
  const b = state.currentBook;
  const cg = $("characters-grid");
  const chars = b.characters || [];
  if (!chars.length) {
    cg.innerHTML = `<div class="muted">暂无角色设定，点击右上角「+ 添加角色」可定义主角外观锁定</div>`;
    return;
  }
  cg.innerHTML = chars
    .map((c, idx) => {
      const img = c.ref_rel
        ? `<img class="char-img" src="/media/${c.ref_rel}" alt="${c.name}" />`
        : `<div class="char-img">待定妆</div>`;
      const refOpts = state.sharedRefs.length
        ? `<select class="ref-picker" data-char="${c.id}">
             <option value="">绑定参考图库…</option>
             ${state.sharedRefs.map((r) => `<option value="${r.rel}">${r.name}</option>`).join("")}
           </select>`
        : "";
      return `<div class="char-card">
        ${img}
        <div class="char-body">
          <div class="char-top">
            <input type="text" class="char-name-inp" data-idx="${idx}" value="${c.name || ""}" placeholder="角色名" />
            <button class="btn sm danger btn-del-char" data-idx="${idx}" title="删除角色">✕</button>
          </div>
          <textarea rows="3" class="char-lock" data-idx="${idx}" placeholder="外貌/服装/配色锁定描述…">${c.appearance_lock || ""}</textarea>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button class="btn sm primary btn-gen-char" data-char="${c.id}">🎨 生成定妆照</button>
            ${refOpts}
          </div>
        </div>
      </div>`;
    })
    .join("");

  cg.querySelectorAll(".char-name-inp").forEach((inp) => {
    inp.oninput = () => (b.characters[Number(inp.dataset.idx)].name = inp.value);
  });
  cg.querySelectorAll(".char-lock").forEach((ta) => {
    ta.oninput = () => (b.characters[Number(ta.dataset.idx)].appearance_lock = ta.value);
  });
  cg.querySelectorAll(".btn-del-char").forEach((btn) => {
    btn.onclick = () => {
      b.characters.splice(Number(btn.dataset.idx), 1);
      renderCharacters();
    };
  });
  cg.querySelectorAll(".btn-gen-char").forEach((btn) => {
    btn.onclick = async () => {
      await saveCurrentBook(true);
      await api(`/api/books/${b.id}/characters/${btn.dataset.char}/generate`, {
        method: "POST",
        body: JSON.stringify({ feedback: "" }),
      });
      toast("已提交角色定妆照生成任务");
    };
  });
  cg.querySelectorAll(".ref-picker").forEach((sel) => {
    sel.onchange = async () => {
      if (!sel.value) return;
      const updated = await api(`/api/books/${b.id}/characters/${sel.dataset.char}/bind-ref`, {
        method: "POST",
        body: JSON.stringify({ ref_rel: sel.value }),
      });
      state.currentBook = updated;
      renderCharacters();
      toast("已绑定共享参考图");
    };
  });
}

function renderPages() {
  const b = state.currentBook;
  const pgGrid = $("pages-grid");
  pgGrid.innerHTML = (b.pages || [])
    .map((p, idx) => {
      const label = p.page_no === 0 ? "封面" : `第 ${p.page_no} 页 · ${p.scene_title}`;
      const art = p.image_rel
        ? `<img src="/media/${p.image_rel}" alt="${label}" />`
        : `<span>尚未绘制插图</span>`;
      const hist = (p.history || []).filter((h) => h !== p.image_rel);
      const histHtml = hist.length
        ? `<div class="history-strip">
             <span class="muted" style="margin:0;white-space:nowrap;">历史版本：</span>
             ${hist.map((h) => `<img class="hist-thumb" src="/media/${h}" data-page="${p.page_no}" data-rel="${h}" title="点击切回此版本" />`).join("")}
           </div>`
        : "";
      return `<div class="page-card">
        <div class="page-art">
          <span class="page-badge">${label}</span>
          ${art}
        </div>
        ${histHtml}
        <div class="page-body">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <label class="field-label" style="margin:0;">故事文案</label>
            <button class="link-btn btn-polish" data-page="${p.page_no}">✨ AI 润色本页</button>
          </div>
          <textarea rows="2" class="pg-narration" data-idx="${idx}">${p.narration || ""}</textarea>
          <label class="field-label" style="margin:0;">英文画面提示词</label>
          <textarea rows="2" class="pg-prompt" data-idx="${idx}">${p.image_prompt || ""}</textarea>
          <div class="page-actions">
            <input type="text" class="pg-feedback" data-idx="${idx}" placeholder="重绘反馈（可选，如：更明亮温暖、主角面向镜头）" />
            <button class="btn sm primary btn-gen-page" data-page="${p.page_no}" data-idx="${idx}">
              ${p.image_rel ? "🔄 重绘" : "🎨 绘制"}
            </button>
          </div>
        </div>
      </div>`;
    })
    .join("");

  pgGrid.querySelectorAll(".pg-narration").forEach((ta) => {
    ta.oninput = () => (b.pages[Number(ta.dataset.idx)].narration = ta.value);
  });
  pgGrid.querySelectorAll(".pg-prompt").forEach((ta) => {
    ta.oninput = () => (b.pages[Number(ta.dataset.idx)].image_prompt = ta.value);
  });
  pgGrid.querySelectorAll(".btn-gen-page").forEach((btn) => {
    btn.onclick = async () => {
      const idx = Number(btn.dataset.idx);
      const fb = pgGrid.querySelector(`.pg-feedback[data-idx="${idx}"]`).value;
      await saveCurrentBook(true);
      await api(`/api/books/${b.id}/pages/${btn.dataset.page}/generate`, {
        method: "POST",
        body: JSON.stringify({ feedback: fb }),
      });
      toast(`已提交第 ${btn.dataset.page} 页绘制任务`);
    };
  });
  pgGrid.querySelectorAll(".btn-polish").forEach((btn) => {
    btn.onclick = async () => {
      btn.textContent = "润色中…";
      try {
        await saveCurrentBook(true);
        const updated = await api(`/api/books/${b.id}/pages/${btn.dataset.page}/polish`, {
          method: "POST",
          body: JSON.stringify({ instruction: "" }),
        });
        state.currentBook = updated;
        renderPages();
        toast("已润色本页文案与画面描述");
      } catch (e) {
        toast(`润色失败：${e.message}`);
        btn.textContent = "✨ AI 润色本页";
      }
    };
  });
  pgGrid.querySelectorAll(".hist-thumb").forEach((img) => {
    img.onclick = async () => {
      const updated = await api(`/api/books/${b.id}/pages/${img.dataset.page}/rollback`, {
        method: "POST",
        body: JSON.stringify({ target_rel: img.dataset.rel }),
      });
      state.currentBook = updated;
      renderPages();
      toast("已切换到选中的历史版本");
    };
  });
}

function renderOutline() {
  const b = state.currentBook;
  const list = $("outline-list");
  list.innerHTML = (b.pages || [])
    .map((p, idx) => `
      <div class="outline-row">
        <span class="pill-badge" style="text-align:center;">${p.page_no === 0 ? "封面" : `P${p.page_no}`}</span>
        <input type="text" class="ol-title" data-idx="${idx}" value="${p.scene_title || ""}" />
        <input type="text" class="ol-narr" data-idx="${idx}" value="${(p.narration || "").replace(/"/g, "&quot;")}" />
        <div style="display:flex;gap:4px;">
          <button class="btn sm ol-up" data-idx="${idx}" ${idx <= 1 ? "disabled" : ""}>↑</button>
          <button class="btn sm ol-down" data-idx="${idx}" ${idx === 0 || idx === b.pages.length - 1 ? "disabled" : ""}>↓</button>
          <button class="btn sm danger ol-del" data-idx="${idx}" ${p.page_no === 0 ? "disabled" : ""}>删除</button>
        </div>
      </div>`)
    .join("");

  list.querySelectorAll(".ol-title").forEach((inp) => {
    inp.oninput = () => (b.pages[Number(inp.dataset.idx)].scene_title = inp.value);
  });
  list.querySelectorAll(".ol-narr").forEach((inp) => {
    inp.oninput = () => (b.pages[Number(inp.dataset.idx)].narration = inp.value);
  });
  list.querySelectorAll(".ol-up").forEach((btn) => {
    btn.onclick = () => {
      const i = Number(btn.dataset.idx);
      if (i > 1) {
        [b.pages[i - 1], b.pages[i]] = [b.pages[i], b.pages[i - 1]];
        renumberPages();
      }
    };
  });
  list.querySelectorAll(".ol-down").forEach((btn) => {
    btn.onclick = () => {
      const i = Number(btn.dataset.idx);
      if (i > 0 && i < b.pages.length - 1) {
        [b.pages[i + 1], b.pages[i]] = [b.pages[i], b.pages[i + 1]];
        renumberPages();
      }
    };
  });
  list.querySelectorAll(".ol-del").forEach((btn) => {
    btn.onclick = () => {
      b.pages.splice(Number(btn.dataset.idx), 1);
      renumberPages();
    };
  });
}

function renumberPages() {
  const b = state.currentBook;
  b.pages.forEach((p, idx) => (p.page_no = idx));
  renderWorkspace();
}

function addNewPage() {
  const b = state.currentBook;
  if (!b) return;
  const nextNo = b.pages.length;
  b.pages.push({
    page_no: nextNo,
    scene_title: `第 ${nextNo} 页`,
    narration: "",
    tip: "",
    image_prompt: "",
    image_rel: null,
    history: [],
  });
  renderWorkspace();
  toast(`已插入第 ${nextNo} 页，请填写文案与画面描述后保存`);
}

function renderReader() {
  const b = state.currentBook;
  if (!b || !b.pages.length) return;
  state.readerIndex = Math.max(0, Math.min(b.pages.length - 1, state.readerIndex));
  const p = b.pages[state.readerIndex];
  $("reader-tag").textContent = p.page_no === 0 ? "封面" : `第 ${p.page_no} 页 · ${p.scene_title}`;
  $("reader-narration").textContent = p.narration || "（本页暂无文案）";
  const tip = $("reader-tip");
  if (p.tip) {
    tip.textContent = `💡 ${p.tip}`;
    tip.classList.remove("hidden");
  } else {
    tip.classList.add("hidden");
  }
  if (p.image_rel) {
    $("reader-img").src = `/media/${p.image_rel}`;
    $("reader-img").classList.remove("hidden");
    $("reader-placeholder").classList.add("hidden");
  } else {
    $("reader-img").classList.add("hidden");
    $("reader-placeholder").classList.remove("hidden");
  }
  $("reader-counter").textContent = `${state.readerIndex + 1} / ${b.pages.length}`;

  $("reader-thumbs").innerHTML = b.pages
    .map((pg, i) => `
      <div class="r-thumb ${i === state.readerIndex ? "active" : ""}" data-i="${i}">
        ${pg.image_rel ? `<img src="/media/${pg.image_rel}" alt="" />` : (pg.page_no === 0 ? "封面" : `P${pg.page_no}`)}
      </div>`)
    .join("");
  $("reader-thumbs").querySelectorAll(".r-thumb").forEach((el) => {
    el.onclick = () => {
      state.readerIndex = Number(el.dataset.i);
      renderReader();
    };
  });
}

async function saveCurrentBook(silent = false) {
  const b = state.currentBook;
  if (!b) return;
  b.title = $("edit-title").value.trim() || b.title;
  b.audience = $("edit-audience").value.trim() || b.audience;
  b.summary = $("edit-summary").value.trim();
  b.style_prompt = $("style-prompt").value;
  await api(`/api/books/${b.id}`, { method: "PUT", body: JSON.stringify(b) });
  if (!silent) {
    renderBookList();
    toast("已保存绘本修改");
  }
}

function connectSSE() {
  const es = new EventSource("/api/events");
  es.onmessage = async (e) => {
    const ev = JSON.parse(e.data);
    if (ev.type === "job_update" || ev.type === "job_log") {
      const j = ev.job;
      $("job-panel").classList.remove("hidden");
      $("job-title").textContent = `${j.label} (${Math.round(j.progress * 100)}%)`;
      $("job-progress").style.width = `${Math.round(j.progress * 100)}%`;
      if (ev.log) {
        state.logs.push(ev.log);
        $("job-log").textContent = state.logs.slice(-15).join("\n");
        $("job-log").scrollTop = $("job-log").scrollHeight;
      }
    } else if (ev.type === "job_done") {
      $("job-title").textContent = `✅ ${ev.job.label}`;
      $("job-progress").style.width = "100%";
      const newId = ev.result && ev.result.id ? ev.result.id : state.currentBook?.id;
      await loadBooks(newId);
      toast(`完成：${ev.job.label}`);
    } else if (ev.type === "job_failed") {
      $("job-panel").classList.remove("hidden");
      $("job-title").textContent = `❌ ${ev.job.label}`;
      state.logs.push(`错误详情：${ev.job.error || "执行失败"}`);
      $("job-log").textContent = state.logs.slice(-15).join("\n");
      $("job-log").classList.add("expanded");
      toast(`任务失败：${ev.job.error}`);
    }
  };
}

function bindEvents() {
  $("btn-new-book").onclick = () => openNewModal();
  $("btn-empty-new").onclick = () => openNewModal();
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.onclick = () => $(btn.dataset.close).classList.add("hidden");
  });
  document.querySelectorAll(".mode-tab").forEach((btn) => {
    btn.onclick = () => setNewMode(btn.dataset.mode);
  });
  document.querySelectorAll(".step-tab").forEach((btn) => {
    btn.onclick = () => switchStep(btn.dataset.step);
  });

  $("btn-import-drama").onclick = async () => {
    const pid = $("drama-select").value;
    if (!pid) return toast("请先选择一个短剧项目");
    try {
      const res = await api(`/api/drama/${pid}`);
      $("new-title").value = res.title || "";
      $("new-idea").value = res.idea || "";
      toast("已导入短剧剧本，可继续调整后点击开始策划");
    } catch (e) {
      toast(e.message);
    }
  };

  $("btn-confirm-new").onclick = async () => {
    try {
      state.logs = [];
      const payload = {
        title: $("new-title").value.trim(),
        idea: $("new-idea").value.trim(),
        mode: state.newMode === "knowledge" ? "knowledge" : "story",
        audience: $("new-audience").value,
        style_id: state.newStyleId,
        aspect: $("new-aspect").value || "16:9",
        page_count: Number($("new-pages").value) || 8,
      };
      await api("/api/books/create", { method: "POST", body: JSON.stringify(payload) });
      $("modal-new").classList.add("hidden");
      toast("已提交 AI 绘本策划任务");
    } catch (err) {
      toast(err.message);
    }
  };

  $("btn-save").onclick = () => saveCurrentBook(false);
  $("btn-add-page").onclick = addNewPage;
  $("btn-add-page-quick").onclick = addNewPage;
  $("btn-add-char").onclick = () => {
    const b = state.currentBook;
    if (!b) return;
    b.characters.push({
      id: `char_${Date.now().toString(36)}`,
      name: `角色 ${b.characters.length + 1}`,
      role: "主角",
      appearance_lock: "",
      ref_rel: null,
    });
    renderCharacters();
  };

  $("ref-upload-input").onchange = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      await api("/api/refs/upload", { method: "POST", body: fd });
      await loadPresets();
      renderCharacters();
      toast(`已上传参考图：${file.name}`);
    } catch (err) {
      toast(err.message);
    } finally {
      e.target.value = "";
    }
  };

  $("btn-gen-all").onclick = async () => {
    if (!state.currentBook) return;
    await saveCurrentBook(true);
    await api(`/api/books/${state.currentBook.id}/generate-all`, {
      method: "POST",
      body: JSON.stringify({ only_missing: true }),
    });
    toast("已开始批量绘制缺失插图");
  };

  $("btn-export").onclick = async () => {
    if (!state.currentBook) return;
    await saveCurrentBook(true);
    const res = await api(`/api/books/${state.currentBook.id}/export`, { method: "POST" });
    toast("已导出 Markdown 与交互翻页 HTML");
    window.open(res.html_url, "_blank");
  };

  $("btn-delete-book").onclick = async () => {
    const b = state.currentBook;
    if (!b || !confirm(`确定删除绘本《${b.title}》及其插图吗？`)) return;
    await api(`/api/books/${b.id}`, { method: "DELETE" });
    toast("已删除绘本");
    await loadBooks();
  };

  $("btn-toggle-log").onclick = () => {
    const el = $("job-log");
    el.classList.toggle("expanded");
    $("btn-toggle-log").textContent = el.classList.contains("expanded") ? "收起日志" : "展开日志";
  };

  $("reader-prev").onclick = () => {
    if (state.readerIndex > 0) {
      state.readerIndex--;
      renderReader();
    }
  };
  $("reader-next").onclick = () => {
    if (state.currentBook && state.readerIndex < state.currentBook.pages.length - 1) {
      state.readerIndex++;
      renderReader();
    }
  };
  window.addEventListener("keydown", (e) => {
    if (state.activeStep !== "reader" || !state.currentBook) return;
    if (e.key === "ArrowLeft" && state.readerIndex > 0) {
      state.readerIndex--;
      renderReader();
    } else if (e.key === "ArrowRight" && state.readerIndex < state.currentBook.pages.length - 1) {
      state.readerIndex++;
      renderReader();
    }
  });
}

(async function init() {
  bindEvents();
  connectSSE();
  await loadPresets();
  await loadBooks();
})();
