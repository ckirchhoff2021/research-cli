/* Math Studio 前端：math.js 求值 + Plotly 渲染 + AI 文本转图形 */
"use strict";

const PALETTE = ["#7c9cff", "#ff6b8a", "#ffd166", "#3ddc97", "#b18cff", "#4cc9f0", "#ff9f68"];
const COLORSCALES = ["Viridis", "Plasma", "Inferno", "Magma", "Cividis", "Turbo", "Blues", "Earth", "Rainbow", "Sunset"];
const MODE_LABEL = {
  yfx: "y = f(x)", parametric2d: "参数曲线 2D", polar: "极坐标",
  zfx: "z = f(x, y)", parametric3d: "参数曲面 3D",
};
const MODE_CONF = {
  yfx: {
    dim: 2, single: false,
    ranges: [{ v: "x", d: ["-10", "10"] }],
    fields: [{ k: "expr", label: "y =" }],
    equal: false,
  },
  parametric2d: {
    dim: 2, single: false,
    ranges: [{ v: "t", d: ["0", "2*pi"] }],
    fields: [{ k: "x", label: "x(t) =" }, { k: "y", label: "y(t) =" }],
    equal: true,
  },
  polar: {
    dim: 2, single: false,
    ranges: [{ v: "theta", d: ["0", "2*pi"] }],
    fields: [{ k: "r", label: "r(θ) =" }],
    equal: true,
  },
  zfx: {
    dim: 3, single: true,
    ranges: [{ v: "x", d: ["-3", "3"] }, { v: "y", d: ["-3", "3"] }],
    fields: [{ k: "expr", label: "z =" }],
  },
  parametric3d: {
    dim: 3, single: true,
    ranges: [{ v: "u", d: ["0", "2*pi"] }, { v: "v", d: ["0", "pi"] }],
    fields: [{ k: "x", label: "x(u,v) =" }, { k: "y", label: "y(u,v) =" }, { k: "z", label: "z(u,v) =" }],
  },
};
const AI_CHIPS = ["画一颗爱心", "八叶玫瑰线", "莫比乌斯带", "水面涟漪", "甜甜圈环面", "利萨茹曲线", "海螺曲面", "蝴蝶曲线"];

const state = {
  mode: "yfx",
  series: [{ label: "sin(x)/x", color: PALETTE[0], expr: "sin(x)/(x+0.00001)" }],
  ranges: { x: ["-10", "10"] },
  samples: 900,
  grid: 80,
  title: "辛格函数",
  explanation: "",
};

const $ = (s) => document.querySelector(s);
const plotDiv = $("#plot");

// ── 工具 ────────────────────────────────────────────
function linspace(a, b, n) {
  if (n < 2) n = 2;
  const step = (b - a) / (n - 1);
  return Array.from({ length: n }, (_, i) => a + i * step);
}
function evalBound(str, fallback) {
  try {
    const v = math.evaluate(String(str));
    return Number.isFinite(v) ? v : fallback;
  } catch { return fallback; }
}
function clean(v) {
  return Number.isFinite(v) ? v : null;
}
function compileOrThrow(expr) {
  if (!expr || !expr.trim()) throw new Error("表达式不能为空");
  return math.compile(expr);
}

// ── 表单渲染 ────────────────────────────────────────
function renderModeTabs() {
  document.querySelectorAll("#modeTabs button").forEach((b) => {
    b.classList.toggle("active", b.dataset.mode === state.mode);
  });
}

function renderSeriesEditor() {
  const conf = MODE_CONF[state.mode];
  const box = $("#seriesEditor");
  box.innerHTML = "";
  state.series.forEach((s, idx) => {
    const card = document.createElement("div");
    card.className = "series-card";
    const del = conf.single || state.series.length === 1 ? "" :
      `<button class="series-del" data-act="del" title="删除该曲线">✕</button>`;
    const ctl = conf.dim === 3
      ? `<select class="scale-sel" data-k="colorscale" style="flex:1">
           ${COLORSCALES.map((c) => `<option ${s.colorscale === c ? "selected" : ""}>${c}</option>`).join("")}
         </select>`
      : `<input type="color" class="color-dot" data-k="color" value="${s.color || PALETTE[0]}">`;
    card.innerHTML = `
      <div class="series-head">
        ${ctl}
        <input type="text" data-k="label" value="${(s.label || "").replace(/"/g, "&quot;")}" placeholder="名称" ${conf.dim === 3 ? 'style="display:none"' : ""}>
        ${del}
      </div>
      ${conf.fields.map((f) => `
        <div class="expr-row">
          <label>${f.label}</label>
          <input type="text" data-k="${f.k}" value="${(s[f.k] || "").replace(/"/g, "&quot;")}"
                 spellcheck="false" placeholder="${f.label.replace("=", "").trim()} …">
        </div>`).join("")}`;
    card.querySelectorAll("input,select").forEach((el) => {
      el.addEventListener("input", () => {
        state.series[idx][el.dataset.k] = el.value;
      });
    });
    const delBtn = card.querySelector('[data-act="del"]');
    if (delBtn) delBtn.addEventListener("click", () => {
      state.series.splice(idx, 1);
      renderSeriesEditor();
    });
    box.appendChild(card);
  });
  $("#addSeriesBtn").style.display = conf.single ? "none" : "";
}

function renderRangeEditor() {
  const conf = MODE_CONF[state.mode];
  const box = $("#rangeEditor");
  box.innerHTML = "";
  conf.ranges.forEach((r) => {
    const cur = state.ranges[r.v] || r.d;
    const row = document.createElement("div");
    row.className = "range-row";
    row.innerHTML = `
      <span class="var-name">${r.v}</span>
      <input type="text" data-lo spellcheck="false" value="${cur[0]}">
      <span class="range-sep">→</span>
      <input type="text" data-hi spellcheck="false" value="${cur[1]}">`;
    const [lo, hi] = row.querySelectorAll("input");
    const save = () => { state.ranges[r.v] = [lo.value, hi.value]; };
    lo.addEventListener("input", save);
    hi.addEventListener("input", save);
    box.appendChild(row);
  });
}

function syncCommonInputs() {
  $("#samplesInput").value = state.samples;
  $("#gridInput").value = state.grid;
  $("#titleInput").value = state.title;
  const conf = MODE_CONF[state.mode];
  $("#samplesField").classList.toggle("hidden", conf.dim === 3);
  $("#gridField").classList.toggle("hidden", conf.dim !== 3);
}

function setMode(mode) {
  if (mode === state.mode) return;
  state.mode = mode;
  const conf = MODE_CONF[mode];
  state.ranges = Object.fromEntries(conf.ranges.map((r) => [r.v, [...r.d]]));
  if (conf.dim === 3) {
    state.series = [{ label: "曲面", colorscale: "Viridis", expr: state.series[0]?.expr || "" }];
  } else {
    state.series = state.series.filter((s) => s.expr !== undefined && s.x === undefined)
      .map((s) => ({ label: s.label, color: s.color, expr: s.expr }));
    if (!state.series.length) {
      state.series = [{ label: "曲线 1", color: PALETTE[0], expr: "" }];
    }
  }
  rebuildForm();
}

function rebuildForm() {
  renderModeTabs();
  renderSeriesEditor();
  renderRangeEditor();
  syncCommonInputs();
}

// ── 绘图核心 ────────────────────────────────────────
function build2DTrace(series, conf) {
  if (state.mode === "yfx") {
    const [a, b] = state.ranges.x;
    const xs = linspace(evalBound(a, -10), evalBound(b, 10), state.samples);
    const code = compileOrThrow(series.expr);
    const ys = xs.map((x) => clean(code.evaluate({ x, pi: math.pi, e: math.e })));
    return { x: xs, y: ys, mode: "lines", type: "scatter", name: series.label || "f(x)",
      line: { color: series.color, width: 3 }, connectgaps: false, hovertemplate: "x=%{x:.3f}<br>y=%{y:.3f}<extra></extra>" };
  }
  if (state.mode === "parametric2d") {
    const [a, b] = state.ranges.t;
    const ts = linspace(evalBound(a, 0), evalBound(b, 2 * math.pi), state.samples);
    const cx = compileOrThrow(series.x), cy = compileOrThrow(series.y);
    const xs = ts.map((t) => clean(cx.evaluate({ t, pi: math.pi, e: math.e })));
    const ys = ts.map((t) => clean(cy.evaluate({ t, pi: math.pi, e: math.e })));
    return { x: xs, y: ys, mode: "lines", type: "scatter", name: series.label || "参数曲线",
      line: { color: series.color, width: 3 }, connectgaps: false, hovertemplate: "x=%{x:.3f}<br>y=%{y:.3f}<extra></extra>" };
  }
  // polar
  const [a, b] = state.ranges.theta;
  const ts = linspace(evalBound(a, 0), evalBound(b, 2 * math.pi), state.samples);
  const cr = compileOrThrow(series.r);
  const xs = [], ys = [];
  for (const theta of ts) {
    const r = cr.evaluate({ theta, pi: math.pi, e: math.e });
    if (!Number.isFinite(r)) { xs.push(null); ys.push(null); continue; }
    xs.push(clean(r * math.cos(theta)));
    ys.push(clean(r * math.sin(theta)));
  }
  return { x: xs, y: ys, mode: "lines", type: "scatter", name: series.label || "极坐标",
    line: { color: series.color, width: 3 }, connectgaps: false, hovertemplate: "x=%{x:.3f}<br>y=%{y:.3f}<extra></extra>" };
}

function build3DSurface(series) {
  const n = state.grid;
  if (state.mode === "zfx") {
    const [ax, bx] = state.ranges.x, [ay, by] = state.ranges.y;
    const xs = linspace(evalBound(ax[0], -3), evalBound(ax[1], 3), n);
    const ys = linspace(evalBound(ay[0], -3), evalBound(ay[1], 3), n);
    const code = compileOrThrow(series.expr);
    const z = ys.map((y) => xs.map((x) => clean(code.evaluate({ x, y, pi: math.pi, e: math.e }))));
    return { type: "surface", x: xs, y: ys, z, colorscale: series.colorscale || "Viridis",
      contours: { z: { show: true, usecolormap: true, project: { z: true } } },
      colorbar: { thickness: 12, len: 0.7, tickfont: { size: 10 } } };
  }
  // parametric3d：u × v 网格
  const [au, bu] = state.ranges.u, [av, bv] = state.ranges.v;
  const us = linspace(evalBound(au[0], 0), evalBound(bu[1], 2 * math.pi), n);
  const vs = linspace(evalBound(av[0], 0), evalBound(bv[1], math.pi), n);
  const cx = compileOrThrow(series.x), cy = compileOrThrow(series.y), cz = compileOrThrow(series.z);
  const X = [], Y = [], Z = [];
  vs.forEach((v) => {
    const rx = [], ry = [], rz = [];
    us.forEach((u) => {
      const scope = { u, v, pi: math.pi, e: math.e };
      rx.push(clean(cx.evaluate(scope)));
      ry.push(clean(cy.evaluate(scope)));
      rz.push(clean(cz.evaluate(scope)));
    });
    X.push(rx); Y.push(ry); Z.push(rz);
  });
  return { type: "surface", x: X, y: Y, z: Z, colorscale: series.colorscale || "Viridis",
    colorbar: { thickness: 12, len: 0.7, tickfont: { size: 10 } } };
}

function plot() {
  const errBox = $("#plotError");
  errBox.classList.add("hidden");
  $("#plotHint").style.display = "none";
  const conf = MODE_CONF[state.mode];
  try {
    let data, layout;
    const baseFont = { family: "-apple-system,'PingFang SC',sans-serif", color: "#cdd6f4", size: 12 };
    if (conf.dim === 2) {
      data = state.series.map((s, i) => {
        if (!s.color) s.color = PALETTE[i % PALETTE.length];
        return build2DTrace(s, conf);
      });
      const axis = (title) => ({
        gridcolor: "rgba(255,255,255,.08)", zerolinecolor: "rgba(255,255,255,.32)",
        title: { text: title, font: { size: 12 } }, tickfont: { size: 10 },
      });
      layout = {
        template: "plotly_dark", paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
        font: baseFont, margin: { t: 26, r: 24, b: 46, l: 58 },
        xaxis: { ...axis("x"), constrain: conf.equal ? "domain" : undefined },
        yaxis: { ...axis("y"), scaleanchor: conf.equal ? "x" : undefined, scaleratio: 1 },
        legend: { bgcolor: "rgba(10,13,26,.55)", bordercolor: "rgba(255,255,255,.12)", borderwidth: 1,
          font: { size: 11 }, orientation: "h", y: -0.12 },
        hovermode: "x unified",
      };
    } else {
      data = [build3DSurface(state.series[0])];
      const ax = () => ({
        gridcolor: "rgba(255,255,255,.10)", zerolinecolor: "rgba(255,255,255,.25)",
        backgroundcolor: "rgba(0,0,0,0)", showbackground: true, tickfont: { size: 9 },
      });
      layout = {
        template: "plotly_dark", paper_bgcolor: "rgba(0,0,0,0)",
        font: baseFont, margin: { t: 20, r: 10, b: 20, l: 0 },
        scene: {
          xaxis: ax(), yaxis: ax(), zaxis: ax(),
          aspectmode: state.mode === "parametric3d" ? "cube" : "auto",
          camera: { eye: { x: 1.6, y: -1.7, z: 1.1 } },
        },
      };
    }
    Plotly.react(plotDiv, data, layout, {
      responsive: true, displaylogo: false,
      modeBarButtonsToRemove: ["lasso2d", "select2d", "autoScale2d"],
    });
    state.title = $("#titleInput").value || "未命名图形";
    $("#crumbTitle").innerHTML = `${state.title}<span class="mode-tag">${MODE_LABEL[state.mode]}</span>`;
    const exp = $("#explanationBar");
    if (state.explanation) {
      exp.classList.add("show");
      exp.innerHTML = `💡 ${state.explanation}`;
    } else exp.classList.remove("show");
  } catch (e) {
    errBox.textContent = "⚠️ " + e.message;
    errBox.classList.remove("hidden");
  }
}

// ── spec 载入（预设 / AI / 画廊）────────────────────
function loadSpec(spec) {
  state.mode = spec.mode;
  state.series = (spec.series || []).map((s, i) => ({
    ...s,
    color: s.color || PALETTE[i % PALETTE.length],
    colorscale: s.colorscale || "Viridis",
  }));
  state.ranges = { ...spec.ranges };
  state.samples = spec.samples || 800;
  state.grid = spec.grid || 80;
  state.title = spec.title || "未命名图形";
  state.explanation = spec.explanation || "";
  rebuildForm();
  $("#titleInput").value = state.title;
  plot();
}

// ── AI ──────────────────────────────────────────────
async function aiGenerate(text) {
  const btn = $("#aiBtn"), statusEl = $("#aiStatus");
  btn.disabled = true;
  btn.querySelector(".btn-label").innerHTML = '<span class="spinner"></span> AI 解析中…';
  statusEl.className = "ai-status";
  statusEl.textContent = "";
  try {
    const resp = await fetch("/api/ai-graph", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "生成失败");
    loadSpec(data.spec);
    statusEl.className = "ai-status ok";
    statusEl.textContent = `✓ 已生成：${data.spec.title}`;
  } catch (e) {
    statusEl.className = "ai-status error";
    statusEl.textContent = "✕ " + e.message;
  } finally {
    btn.disabled = false;
    btn.querySelector(".btn-label").textContent = "✨ 生成图形";
  }
}

// ── 画廊 ────────────────────────────────────────────
async function refreshGallery() {
  const pane = $("#pane-gallery");
  const resp = await fetch("/api/gallery");
  const data = await resp.json();
  $("#galleryCount").textContent = data.items.length;
  if (!data.items.length) {
    pane.innerHTML = `<div class="empty-tip">还没有收藏作品<br>画出满意图形后点击「💾 存入画廊」</div>`;
    return;
  }
  pane.innerHTML = data.items.map((it) => `
    <div class="card-item" data-id="${it.id}">
      ${it.has_thumb ? `<img class="card-thumb" src="/media/gallery/${it.id}/thumb.png?t=${Math.round(it.created_at)}">`
        : `<div class="card-emoji">📊</div>`}
      <div class="card-meta">
        <div class="card-name">${it.title}</div>
        <div class="card-sub">${MODE_LABEL[it.mode] || it.mode}</div>
      </div>
      <button class="card-del" data-del="${it.id}" title="删除">🗑️</button>
    </div>`).join("");
  pane.querySelectorAll(".card-item").forEach((el) => {
    el.addEventListener("click", async (ev) => {
      if (ev.target.dataset.del) {
        ev.stopPropagation();
        if (!confirm("确定删除这个作品？")) return;
        await fetch(`/api/gallery/${ev.target.dataset.del}`, { method: "DELETE" });
        refreshGallery();
        return;
      }
      const spec = await (await fetch(`/api/gallery/${el.dataset.id}`)).json();
      loadSpec(spec);
    });
  });
}

async function saveCurrent() {
  const btn = $("#saveBtn");
  btn.disabled = true;
  btn.textContent = "保存中…";
  try {
    const thumbnail = await Plotly.toImage(plotDiv, {
      format: "png", width: 1100, height: 720, scale: 1, bgcolor: "#10142a",
    });
    await fetch("/api/gallery", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        spec: {
          mode: state.mode, series: state.series, ranges: state.ranges,
          samples: state.samples, grid: state.grid,
          title: $("#titleInput").value || "未命名图形", explanation: state.explanation,
        },
        thumbnail,
      }),
    });
    await refreshGallery();
    document.querySelector('.rail-tab[data-tab="gallery"]').click();
    btn.textContent = "✓ 已保存";
    setTimeout(() => { btn.textContent = "💾 存入画廊"; btn.disabled = false; }, 1500);
  } catch (e) {
    alert("保存失败：" + e.message);
    btn.textContent = "💾 存入画廊";
    btn.disabled = false;
  }
}

// ── 预设 ────────────────────────────────────────────
async function loadPresets() {
  const resp = await fetch("/api/presets");
  const presets = await resp.json();
  const groups = {};
  presets.forEach((p) => (groups[p.category] ||= []).push(p));
  const pane = $("#pane-presets");
  pane.innerHTML = Object.entries(groups).map(([cat, items]) => `
    <div class="preset-group-title">${cat}</div>
    ${items.map((p) => `
      <div class="card-item" data-id="${p.id}">
        <div class="card-emoji">${p.emoji}</div>
        <div class="card-meta">
          <div class="card-name">${p.spec.title}</div>
          <div class="card-sub">${p.spec.explanation}</div>
        </div>
      </div>`).join("")}`).join("");
  const byId = Object.fromEntries(presets.map((p) => [p.id, p]));
  pane.querySelectorAll(".card-item").forEach((el) => {
    el.addEventListener("click", () => loadSpec(structuredClone(byId[el.dataset.id].spec)));
  });
}

// ── 事件绑定 & 启动 ─────────────────────────────────
document.querySelectorAll("#modeTabs button").forEach((b) =>
  b.addEventListener("click", () => setMode(b.dataset.mode)));
$("#addSeriesBtn").addEventListener("click", () => {
  const i = state.series.length;
  const conf = MODE_CONF[state.mode];
  const s = { label: `曲线 ${i + 1}`, color: PALETTE[i % PALETTE.length] };
  conf.fields.forEach((f) => { s[f.k] = ""; });
  state.series.push(s);
  renderSeriesEditor();
});
$("#plotBtn").addEventListener("click", plot);
$("#saveBtn").addEventListener("click", saveCurrent);
$("#aiBtn").addEventListener("click", () => {
  const t = $("#aiInput").value.trim();
  if (t) aiGenerate(t);
});
$("#aiInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) aiGenerate($("#aiInput").value.trim());
});
$("#aiChips").innerHTML = AI_CHIPS.map((c) => `<span class="chip">${c}</span>`).join("");
document.querySelectorAll("#aiChips .chip").forEach((c) =>
  c.addEventListener("click", () => {
    $("#aiInput").value = c.textContent;
    aiGenerate(c.textContent);
  }));
$("#samplesInput").addEventListener("input", (e) => { state.samples = +e.target.value || 800; });
$("#gridInput").addEventListener("input", (e) => { state.grid = +e.target.value || 80; });
$("#titleInput").addEventListener("input", (e) => { state.title = e.target.value; });
$("#resetViewBtn").addEventListener("click", plot);
$("#downloadPngBtn").addEventListener("click", () =>
  Plotly.downloadImage(plotDiv, { format: "png", width: 1600, height: 1000, filename: state.title, bgcolor: "#10142a" }));
$("#downloadSvgBtn").addEventListener("click", () => {
  if (MODE_CONF[state.mode].dim === 3) return alert("3D 曲面暂不支持 SVG，请用 PNG");
  Plotly.downloadImage(plotDiv, { format: "svg", width: 1400, height: 900, filename: state.title });
});
document.querySelectorAll(".rail-tab").forEach((t) =>
  t.addEventListener("click", () => {
    document.querySelectorAll(".rail-tab").forEach((x) => x.classList.toggle("active", x === t));
    document.querySelectorAll(".rail-pane").forEach((p) =>
      p.classList.toggle("active", p.id === `pane-${t.dataset.tab}`));
  }));

rebuildForm();
plot();

// 支持深链 #preset=heart 直接打开预设 / #ai=画一个甜甜圈
(async () => {
  await loadPresets();
  const hash = new URLSearchParams(location.hash.slice(1));
  const presetId = hash.get("preset");
  const aiText = hash.get("ai");
  if (presetId) {
    const resp = await fetch("/api/presets");
    const all = await resp.json();
    const hit = all.find((p) => p.id === presetId);
    if (hit) loadSpec(structuredClone(hit.spec));
  } else if (aiText) {
    $("#aiInput").value = aiText;
    await aiGenerate(aiText);
  }
})();
refreshGallery();
