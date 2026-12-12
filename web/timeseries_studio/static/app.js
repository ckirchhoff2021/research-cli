/* =========================================================
 * TimesFM Studio · 深色单屏双栏工作台逻辑
 * 左控右图一屏闭环：样例/CSV拖拽/AI/公式 → 实时回测切分预览 → TimesFM 预测评估
 * ========================================================= */
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// 适配深色画布的高对比度色板
const PALETTE = ["#6ea8fe", "#38bdf8", "#3dd68c", "#f5b942", "#f06565", "#c084fc", "#f472b6", "#2dd4bf"];
const STORE_KEY = "timesfm_studio_v1";

let series = [];
let seqId = 1;
let lastResult = null;
let activeSeries = 0;
let activeSampleId = null;
let MODE = "holdout";
let upstreamOnline = false;

/* ---------------- 通用 ---------------- */
let toastTimer = null;
function toast(msg, isErr) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.toggle("err", !!isErr);
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 3000);
}

async function api(path, body) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const j = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(j.detail || "HTTP " + res.status);
  return j;
}

/* ---------------- 日期轴 ---------------- */
function pad(n) {
  return String(n).padStart(2, "0");
}
function fmtDate(d, freq) {
  return freq === "h"
    ? `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:00`
    : `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
function dateAxis(startIso, n, freq) {
  const d = new Date((startIso || "2024-01-01") + "T00:00");
  if (isNaN(d)) d.setTime(new Date("2024-01-01T00:00"));
  const out = [];
  for (let i = 0; i < n; i++) {
    if (freq === "h") d.setHours(d.getHours() + 1);
    else if (freq === "D") d.setDate(d.getDate() + 1);
    else if (freq === "W") d.setDate(d.getDate() + 7);
    else if (freq === "M") d.setMonth(d.getMonth() + 1);
    out.push(fmtDate(d, freq));
  }
  return out;
}

/* ---------------- 公式引擎 ---------------- */
function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
function normalStream(seed, n) {
  const rnd = mulberry32(seed);
  const out = new Array(n);
  for (let i = 0; i < n; i++) {
    if (i + 1 < n) {
      const u = 1 - rnd(), v = rnd();
      out[i] = Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
      out[++i] = Math.sqrt(-2 * Math.log(u)) * Math.sin(2 * Math.PI * v);
    } else {
      const u = 1 - rnd(), v = rnd();
      out[i] = Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
    }
  }
  return out;
}
function evalFormula(formula, length, seed) {
  const noiseArr = normalStream(seed, length + 4);
  const compiled = math.compile(formula);
  const values = [];
  for (let t = 0; t < length; t++) {
    const scope = {
      t,
      pi: Math.PI,
      noise: (sigma) => (typeof sigma === "number" ? sigma : 1) * noiseArr[t],
      season: (period, amp, phase) => (amp || 0) * Math.sin((2 * Math.PI * t) / (period || 1) + (phase || 0)),
      randn: () => noiseArr[t],
    };
    let v;
    try {
      v = compiled.evaluate(scope);
    } catch (e) {
      throw new Error(`公式第 t=${t} 步求值失败：${e.message}`);
    }
    if (typeof v !== "number" || !isFinite(v)) {
      throw new Error(`公式第 t=${t} 步结果不是有限数字（${v}）`);
    }
    values.push(v);
  }
  return values;
}
function randomWalk(n, start, drift, vol, seed) {
  const z = normalStream(seed, n);
  const out = [start];
  let price = start;
  for (let i = 1; i < n; i++) {
    price = price * Math.exp(drift - 0.5 * vol * vol + vol * z[i]);
    out.push(price);
  }
  return out;
}

/* ---------------- 序列管理 ---------------- */
function addSeries(s) {
  s.id = seqId++;
  s.color = s.color || PALETTE[series.length % PALETTE.length];
  series.push(s);
  activeSeries = series.length - 1;
  lastResult = null;
  persist();
  renderAll();
}
function removeSeries(id) {
  series = series.filter((s) => s.id !== id);
  activeSeries = Math.max(0, Math.min(activeSeries, series.length - 1));
  lastResult = null;
  persist();
  renderAll();
}
function persist() {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(series.map(({ id, ...rest }) => rest)));
  } catch {}
}
function restore() {
  try {
    const arr = JSON.parse(localStorage.getItem(STORE_KEY) || "[]");
    if (Array.isArray(arr)) {
      arr.forEach((s) =>
        series.push({ ...s, id: seqId++, color: s.color || PALETTE[(seqId - 1) % PALETTE.length] })
      );
    }
  } catch {}
}

function sparkline(values, color) {
  const w = 64, h = 24, n = values.length;
  if (n < 2) return "";
  const min = Math.min(...values), max = Math.max(...values), span = max - min || 1;
  const step = Math.max(1, Math.floor(n / 40));
  const pts = [];
  for (let i = 0; i < n; i += step) {
    pts.push([2 + (i / (n - 1)) * (w - 4), h - 3 - ((values[i] - min) / span) * (h - 6)]);
  }
  const d = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
  return `<svg class="spark" viewBox="0 0 ${w} ${h}"><path d="${d}" fill="none" stroke="${color}" stroke-width="1.6"/></svg>`;
}

function renderSeriesList() {
  const pts = series.reduce((a, s) => a + s.values.length, 0);
  $("#listSummary").textContent = `${series.length} 条 · ${pts} 点`;
  if (!series.length) {
    $("#seriesList").innerHTML = `<div class="muted" style="padding:10px 2px;">暂无序列，请从上方选一条样例或导入 CSV</div>`;
    return;
  }
  $("#seriesList").innerHTML = series
    .map(
      (s, idx) => `
      <div class="srow ${idx === activeSeries ? "active" : ""}" data-idx="${idx}">
        <div class="cbar" style="background:${s.color}"></div>
        <div class="sinfo">
          <div class="sname" title="${esc(s.name)}">${esc(s.name)}</div>
          <div class="smeta">${s.values.length} 点 · ${s.freq} · 末值 ${s.values[s.values.length - 1].toFixed(1)}</div>
        </div>
        ${sparkline(s.values, s.color)}
        <button class="sdel" data-id="${s.id}" title="删除">✕</button>
      </div>`
    )
    .join("");

  $$("#seriesList .srow").forEach((row) => {
    row.onclick = (e) => {
      if (e.target.classList.contains("sdel")) return;
      activeSeries = Number(row.dataset.idx);
      renderSeriesList();
      renderCanvas();
    };
  });
  $$("#seriesList .sdel").forEach((btn) => {
    btn.onclick = (e) => {
      e.stopPropagation();
      removeSeries(Number(btn.dataset.id));
    };
  });
}

/* ---------------- 暗色 Plotly 主题 ---------------- */
const PLOT_CFG = {
  responsive: true,
  displaylogo: false,
  modeBarButtonsToRemove: ["select2d", "lasso2d", "autoScale2d"],
};

function darkLayout(title, h) {
  return {
    title: title ? { text: title, font: { size: 14, color: "#eef2fa" }, x: 0.01 } : undefined,
    height: h,
    margin: { l: 52, r: 18, t: title ? 38 : 14, b: 38 },
    hovermode: "x unified",
    hoverlabel: { bgcolor: "#1d2231", bordercolor: "#38425e", font: { color: "#eef2fa", size: 12 } },
    legend: { orientation: "h", y: -0.15, font: { color: "#b7c1d9", size: 11.5 } },
    xaxis: {
      showgrid: true,
      gridcolor: "#1c2131",
      linecolor: "#2a3146",
      tickfont: { size: 11, color: "#939cb4" },
    },
    yaxis: {
      gridcolor: "#22283a",
      zeroline: false,
      tickfont: { size: 11, color: "#939cb4" },
    },
    plot_bgcolor: "#11141e",
    paper_bgcolor: "rgba(0,0,0,0)",
  };
}

function renderCanvas() {
  const hasRes = Boolean(lastResult);
  $("#btnZoomForecast").classList.toggle("hidden", !hasRes);
  $("#btnResetZoom").classList.toggle("hidden", !hasRes);
  $("#expCsv").classList.toggle("hidden", !hasRes);
  $("#expPng").classList.toggle("hidden", !series.length);
  $("#expMetrics").classList.toggle("hidden", !(hasRes && lastResult.mode !== "none"));

  if (hasRes) {
    renderResultLayout();
    return;
  }

  // 预览模式（尚未运行预测）：展示当前序列 + 实时黄色虚线回测切分线
  $("#metricArea").innerHTML = "";
  $("#miniWrap").innerHTML = "";
  $("#elapsedTxt").textContent = series.length
    ? `预览模式 · ${series.length} 条序列已就绪`
    : "请先从左侧载入样例或导入 CSV";

  $("#resTabs").innerHTML = series
    .map(
      (s, i) => `
      <button class="${i === activeSeries ? "active" : ""}" data-i="${i}"
        style="${i === activeSeries ? `background:${s.color};border-color:${s.color}` : ""}">
        <span class="pdot" style="background:${i === activeSeries ? "#0a0d14" : s.color}"></span>${esc(s.name)}
      </button>`
    )
    .join("");
  $$("#resTabs button").forEach((b) => {
    b.onclick = () => {
      activeSeries = Number(b.dataset.i);
      renderSeriesList();
      renderCanvas();
    };
  });

  const el = $("#mainChart");
  if (!series.length) {
    Plotly.purge(el);
    el.innerHTML = `<div class="empty-box">暂无序列数据，请在左侧选择一个内置样例或拖入 CSV 文件</div>`;
    return;
  }
  if (el.querySelector(".empty-box")) {
    Plotly.purge(el);
    el.innerHTML = "";
  }

  const cur = series[activeSeries] || series[0];
  const traces = [
    {
      x: cur.dates,
      y: cur.values,
      type: "scatter",
      mode: "lines",
      name: cur.name,
      line: { color: cur.color, width: 2.3 },
    },
  ];
  const layout = darkLayout(`${cur.name} · 历史曲线预览`, 430);

  // 预留回测模式下实时画出黄色虚线切分点
  if (MODE === "holdout") {
    const h = Math.max(1, Math.min(512, +$("#pHoldout").value || 14));
    if (cur.values.length > h + 2) {
      const splitIdx = cur.values.length - h;
      const splitX = cur.dates[splitIdx];
      layout.shapes = [
        {
          type: "line",
          xref: "x",
          yref: "paper",
          x0: splitX,
          x1: splitX,
          y0: 0,
          y1: 1,
          line: { color: "#f5b942", width: 1.8, dash: "dash" },
        },
        {
          type: "rect",
          xref: "x",
          yref: "paper",
          x0: splitX,
          x1: cur.dates[cur.dates.length - 1],
          y0: 0,
          y1: 1,
          fillcolor: "rgba(245,185,66,0.08)",
          line: { width: 0 },
        },
      ];
      layout.annotations = [
        {
          x: splitX,
          y: 1,
          xref: "x",
          yref: "paper",
          text: ` 预留回测段 (${h} 步)`,
          showarrow: false,
          font: { size: 11, color: "#f5b942" },
          xanchor: "left",
        },
      ];
    }
  }
  Plotly.newPlot(el, traces, layout, PLOT_CFG);
}

function renderAll() {
  renderSeriesList();
  renderCanvas();
}

/* ---------------- 数据来源：公式 / AI / CSV ---------------- */
function applyFormula() {
  const formula = $("#fFormula").value.trim();
  const length = Math.max(10, Math.min(2000, +$("#fLength").value || 150));
  const freq = $("#fFreq").value;
  const seed = +$("#fSeed").value || 42;
  const name = $("#fName").value.trim() || "自定义序列";
  let values;
  try {
    values = evalFormula(formula, length, seed);
  } catch (e) {
    toast(e.message, true);
    return;
  }
  addSeries({ name, freq, values, dates: dateAxis($("#fStart").value, length, freq), formula });
  toast(`已加入「${name}」（${length} 点）`);
}

async function aiGenerate() {
  const prompt = $("#aiPrompt").value.trim();
  if (prompt.length < 4) {
    toast("请先输入至少 4 个字的序列描述", true);
    return;
  }
  const btn = $("#aiGen");
  btn.disabled = true;
  btn.textContent = "⏳ AI 正在设计公式…";
  try {
    const r = await api("/api/generate", { prompt });
    const d = r.data;
    const values = evalFormula(d.formula, d.length, 1234);
    addSeries({
      name: d.name,
      freq: d.freq,
      values,
      dates: dateAxis($("#fStart").value, d.length, d.freq),
      formula: d.formula,
    });
    $("#pHoldout").value = d.holdout;
    $("#aiNote").innerHTML = `<div class="note-box">
      🤖 公式：<code>${esc(d.formula)}</code><br>
      💡 ${esc(d.note)}（长度 ${d.length}，建议步长 ${d.horizon}）
    </div>`;
    renderCanvas();
    toast(`✨ 已生成「${d.name}」`);
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "✨ AI 设计并生成序列";
  }
}

function detectSplit(line) {
  if (line.includes("\t")) return "\t";
  if (line.includes(",")) return ",";
  if (line.includes(";")) return ";";
  return /\s+/;
}
const DATE_RE = /^\d{4}[-/]\d{1,2}([-/]\d{1,2})?([ T]\d{1,2}:\d{2})?$/;
function isDateish(x) {
  return DATE_RE.test(x.trim());
}
function parseTable(text) {
  const rawLines = text.trim().split(/\r?\n/).filter((l) => l.trim() !== "");
  if (rawLines.length < 2) throw new Error("至少需要表头 + 1 行数据");
  const split = detectSplit(rawLines[0]);
  const rows = rawLines.map((l) => l.split(split).map((c) => c.trim().replace(/^"|"$/g, "")));
  const ncol = Math.max(...rows.map((r) => r.length));
  rows.forEach((r) => {
    while (r.length < ncol) r.push("");
  });
  const firstColDate = rows.slice(1).every((r) => r[0] === "" || isDateish(r[0]));
  const firstRowNum = rows[0].map((c, j) => (j === 0 && firstColDate ? false : isNaN(Number(c))));
  const hasHeader = firstRowNum.some(Boolean);
  const names = hasHeader
    ? rows[0]
    : rows[0].map((_, j) => (j === 0 && firstColDate ? "date" : "序列" + (j + (firstColDate ? 0 : 1))));
  const dataRows = hasHeader ? rows.slice(1) : rows;

  const colIds = [];
  for (let j = 0; j < ncol; j++) {
    if (j === 0 && firstColDate) continue;
    const nums = dataRows.map((r) => Number(r[j]));
    if (nums.every((v) => isFinite(v))) colIds.push(j);
  }
  if (!colIds.length) throw new Error("未识别到纯数值列，请检查分隔符或空值");

  let dates = null, freq = "D";
  if (firstColDate) {
    const parsed = dataRows.map((r) => {
      const d = new Date(r[0]);
      return isNaN(d) ? null : d;
    });
    if (parsed.every(Boolean)) {
      freq = dataRows.some((r) => /[T ]\d{1,2}:\d{2}/.test(r[0])) ? "h" : "D";
      dates = parsed.map((d) => fmtDate(d, freq));
    }
  }
  const out = [];
  colIds.forEach((j) => {
    const values = dataRows.map((r) => Number(r[j]));
    out.push({
      name: names[j] && hasHeader ? names[j] : "序列" + (out.length + 1),
      values,
      dates: dates || dateAxis("2024-01-01", values.length, "D"),
      freq: dates ? freq : "D",
    });
  });
  return out;
}

function ingestCSVText(text) {
  let parsed;
  try {
    parsed = parseTable(text);
  } catch (e) {
    toast(e.message, true);
    return;
  }
  parsed.forEach(addSeries);
  toast(`已导入 ${parsed.length} 条序列（每条 ${parsed[0].values.length} 点）`);
}

/* ---------------- 样例载入 ---------------- */
function loadSample(s, silent = false) {
  series = [];
  lastResult = null;
  activeSeries = 0;
  activeSampleId = s.id;
  s.series.forEach((sp, i) => {
    let values, formula;
    if (sp.randomWalk) {
      values = randomWalk(sp.length, sp.start ?? 100, sp.drift ?? 0.0005, sp.vol ?? 0.015, 7 + i);
    } else {
      values = evalFormula(sp.formula, sp.length, 100 + i * 13);
      formula = sp.formula;
    }
    series.push({
      id: seqId++,
      name: sp.name,
      freq: sp.freq,
      values,
      formula,
      dates: dateAxis("2024-01-01", sp.length, sp.freq),
      color: PALETTE[i % PALETTE.length],
    });
  });
  if (s.id === "air" || s.id === "temp") $("#pHoldout").value = 12;
  else $("#pHoldout").value = 14;
  if (s.id === "sales" || s.id === "multi") $("#pPeriod").value = 7;
  else if (s.id === "traffic") $("#pPeriod").value = 24;
  else $("#pPeriod").value = 0;
  syncQuickSteps("pHoldout");
  persist();
  renderSamples();
  renderAll();
  if (!silent) toast(`已载入样例「${s.name}」`);
}

/* ---------------- 预测执行 ---------------- */
function parseExternalTruth(text) {
  const t = text.trim();
  if (!t) throw new Error("请填写外部真值");
  try {
    const j = JSON.parse(t.replace(/；/g, ","));
    if (Array.isArray(j) && typeof j[0] === "number") return [j.map(Number)];
    if (Array.isArray(j) && Array.isArray(j[0])) return j.map((a) => a.map(Number));
  } catch {}
  const lines = t.split(/\r?\n/).filter((l) => l.trim());
  const grid = lines.map((l) => l.split(/[,;\t]|\s+/).filter(Boolean).map(Number));
  if (grid.some((r) => r.some(isNaN))) throw new Error("外部真值包含非数字内容");
  const cols = grid[0].length;
  return Array.from({ length: cols }, (_, c) => grid.map((r) => r[c]));
}

async function runForecast() {
  if (!series.length) {
    toast("请先载入或导入至少一条序列", true);
    return;
  }
  const wantQ = $("#pQuant").value === "1";
  const ctxCut = Math.max(0, +$("#pCtx").value || 0);
  const period = Math.max(0, +$("#pPeriod").value || 0);

  const jobs = [];
  try {
    if (MODE === "holdout") {
      const h = Math.max(1, Math.min(512, +$("#pHoldout").value || 14));
      for (const s of series) {
        if (s.values.length <= h + 2) throw new Error(`「${s.name}」长度 ${s.values.length}，不足以预留 ${h} 步真值`);
        const rawCtx = s.values.slice(0, s.values.length - h);
        const rawDates = s.dates.slice(0, rawCtx.length);
        const ctx = ctxCut ? rawCtx.slice(-ctxCut) : rawCtx;
        const ctxDates = ctxCut ? rawDates.slice(-ctxCut) : rawDates;
        jobs.push({
          s,
          ctx,
          horizon: h,
          truth: s.values.slice(s.values.length - h),
          ctxDates,
          futDates: s.dates.slice(rawCtx.length),
        });
      }
    } else if (MODE === "external") {
      const truths = parseExternalTruth($("#externalTruth").value);
      const h = truths[0].length;
      for (let i = 0; i < series.length; i++) {
        const s = series[i], tv = truths[i] || truths[0];
        if (tv.length !== h) throw new Error("各条真值长度必须一致");
        const ctx = ctxCut ? s.values.slice(-ctxCut) : s.values.slice();
        const ctxDates = ctxCut ? s.dates.slice(-ctxCut) : s.dates.slice();
        jobs.push({
          s,
          ctx,
          horizon: h,
          truth: tv,
          ctxDates,
          futDates: dateAxis(s.dates[s.dates.length - 1], h + 1, s.freq).slice(1),
        });
      }
    } else {
      const h = Math.max(1, Math.min(1024, +$("#pHorizon").value || 14));
      for (const s of series) {
        const ctx = ctxCut ? s.values.slice(-ctxCut) : s.values.slice();
        const ctxDates = ctxCut ? s.dates.slice(-ctxCut) : s.dates.slice();
        jobs.push({
          s,
          ctx,
          horizon: h,
          truth: null,
          ctxDates,
          futDates: dateAxis(s.dates[s.dates.length - 1], h + 1, s.freq).slice(1),
        });
      }
    }
  } catch (e) {
    toast(e.message, true);
    return;
  }

  const btn = $("#runBtn");
  btn.disabled = true;
  btn.textContent = "⏳ TimesFM 推理中…";
  try {
    const r = await api("/api/forecast", {
      series: jobs.map((j) => j.ctx),
      horizon: jobs[0].horizon,
      return_quantiles: wantQ,
    });
    r.results.forEach((res, i) => {
      jobs[i].forecast = res.forecast;
      jobs[i].quantiles = res.quantiles || null;
      jobs[i].levels = res.quantile_levels || null;
      jobs[i].metrics = jobs[i].truth ? computeMetrics(jobs[i], period) : null;
    });
    lastResult = { jobs, mode: MODE, wantQ, elapsed: r.elapsed_ms, model: r.model };
    activeSeries = Math.min(activeSeries, jobs.length - 1);
    $("#elapsedTxt").textContent = `⚡ ${r.elapsed_ms} ms · ${r.model} · ${jobs.length} 条 × ${jobs[0].horizon} 步`;
    renderCanvas();
    toast("预测完成");
  } catch (e) {
    toast("预测失败：" + e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "🚀 开始预测";
  }
}

/* ---------------- 指标计算 ---------------- */
function metricsBlock(truth, fc) {
  const n = truth.length;
  let ae = 0, se = 0, ape = [], smape = 0, sst = 0;
  const mean = truth.reduce((a, b) => a + b, 0) / n;
  for (let i = 0; i < n; i++) {
    const e = fc[i] - truth[i];
    ae += Math.abs(e);
    se += e * e;
    if (Math.abs(truth[i]) > 1e-9) ape.push(Math.abs(e / truth[i]));
    smape += (2 * Math.abs(e)) / (Math.abs(truth[i]) + Math.abs(fc[i]) + 1e-12);
    sst += (truth[i] - mean) ** 2;
  }
  return {
    mae: ae / n,
    rmse: Math.sqrt(se / n),
    mape: ape.length ? (ape.reduce((a, b) => a + b, 0) / ape.length) * 100 : null,
    smape: (smape / n) * 100,
    r2: sst > 1e-12 ? 1 - se / sst : null,
  };
}
function directionAccuracy(truth, fc, lastCtx) {
  let prevT = lastCtx, prevF = lastCtx, hit = 0;
  for (let i = 0; i < truth.length; i++) {
    const dT = truth[i] - prevT, dF = fc[i] - prevF;
    if ((dT >= 0 && dF >= 0) || (dT <= 0 && dF <= 0)) hit++;
    prevT = truth[i];
    prevF = fc[i];
  }
  return (hit / truth.length) * 100;
}
function coverage(truth, qmatrix, levels, lo, hi) {
  if (!qmatrix || !levels) return null;
  const iLo = levels.findIndex((v) => Math.abs(v - lo) < 1e-6);
  const iHi = levels.findIndex((v) => Math.abs(v - hi) < 1e-6);
  if (iLo < 0 || iHi < 0) return null;
  let hit = 0;
  truth.forEach((v, t) => {
    if (v >= qmatrix[t][iLo] && v <= qmatrix[t][iHi]) hit++;
  });
  return (hit / truth.length) * 100;
}
function computeMetrics(job, period) {
  const m = metricsBlock(job.truth, job.forecast);
  m.dir = directionAccuracy(job.truth, job.forecast, job.ctx[job.ctx.length - 1]);
  m.cov90 = coverage(job.truth, job.quantiles, job.levels, 0.1, 0.9);
  m.cov80 = coverage(job.truth, job.quantiles, job.levels, 0.2, 0.8);
  const naive = job.truth.map(() => job.ctx[job.ctx.length - 1]);
  m.base = { naive: metricsBlock(job.truth, naive) };
  if (period > 0 && job.ctx.length >= period) {
    const seasonal = job.truth.map((_, i) => job.ctx[job.ctx.length - period + (i % period)]);
    m.base.seasonal = metricsBlock(job.truth, seasonal);
    m.base.period = period;
  }
  return m;
}
const f2 = (v) => (v === null || v === undefined ? "—" : v.toFixed(2));
const f3 = (v) => (v === null || v === undefined ? "—" : v.toFixed(3));

/* ---------------- 结果渲染 ---------------- */
function buildTraces(j, mode, wantQ) {
  const c = j.s.color;
  const traces = [];
  if (wantQ && j.quantiles && j.levels) {
    const lv = j.levels;
    const i90 = lv.indexOf(0.9), i10 = lv.indexOf(0.1), i80 = lv.indexOf(0.8), i20 = lv.indexOf(0.2);
    const bridgeX = [j.ctxDates[j.ctxDates.length - 1], ...j.futDates];
    const bridge = (col) => [j.ctx[j.ctx.length - 1], ...j.quantiles.map((row) => row[col])];
    if (i10 >= 0 && i90 >= 0) {
      traces.push({ x: bridgeX, y: bridge(i10), type: "scatter", mode: "lines", line: { width: 0 }, showlegend: false, hoverinfo: "skip" });
      traces.push({
        x: bridgeX, y: bridge(i90), type: "scatter", mode: "lines", name: "P10–P90",
        line: { width: 0 }, fill: "tonexty", fillcolor: "rgba(110,168,254,0.14)", hoverinfo: "skip",
      });
    }
    if (i20 >= 0 && i80 >= 0) {
      traces.push({ x: bridgeX, y: bridge(i20), type: "scatter", mode: "lines", line: { width: 0 }, showlegend: false, hoverinfo: "skip" });
      traces.push({
        x: bridgeX, y: bridge(i80), type: "scatter", mode: "lines", name: "P20–P80",
        line: { width: 0 }, fill: "tonexty", fillcolor: "rgba(56,189,248,0.20)", hoverinfo: "skip",
      });
    }
  }
  traces.push({ x: j.ctxDates, y: j.ctx, type: "scatter", mode: "lines", name: "历史上下文", line: { color: c, width: 2.4 } });
  traces.push({
    x: [j.ctxDates[j.ctxDates.length - 1], ...j.futDates],
    y: [j.ctx[j.ctx.length - 1], ...j.forecast],
    type: "scatter", mode: "lines", name: "TimesFM 预测",
    line: { color: "#3dd68c", width: 2.6, dash: "dash" },
  });
  if (mode !== "none" && j.truth) {
    traces.push({
      x: j.futDates, y: j.truth, type: "scatter", mode: "lines+markers", name: "真实值",
      line: { color: "#f5b942", width: 2.3 }, marker: { size: 5.5, color: "#f5b942" },
    });
  }
  return traces;
}

function renderResultLayout() {
  if (!lastResult) return;
  const { jobs, mode, wantQ } = lastResult;

  $("#resTabs").innerHTML = jobs
    .map(
      (j, i) => `
      <button class="${i === activeSeries ? "active" : ""}" data-i="${i}"
        style="${i === activeSeries ? `background:${j.s.color};border-color:${j.s.color}` : ""}">
        <span class="pdot" style="background:${i === activeSeries ? "#0a0d14" : j.s.color}"></span>${esc(j.s.name)}
      </button>`
    )
    .join("");
  $$("#resTabs button").forEach((b) => {
    b.onclick = () => {
      activeSeries = Number(b.dataset.i);
      renderSeriesList();
      renderResultLayout();
    };
  });

  const j = jobs[activeSeries];
  const traces = buildTraces(j, mode, wantQ);
  const layout = darkLayout(`${j.s.name} · ${mode === "none" ? "未来走势预测" : "回测预测 vs 真值"}`, 430);
  layout.shapes = [
    {
      type: "line", xref: "x", yref: "paper", x0: j.futDates[0], x1: j.futDates[0], y0: 0, y1: 1,
      line: { color: "#939cb4", width: 1.4, dash: "dot" },
    },
  ];
  layout.annotations = [
    {
      x: j.futDates[0], y: 1, xref: "x", yref: "paper", text: " 预测起点", showarrow: false,
      font: { size: 11, color: "#939cb4" }, xanchor: "left",
    },
  ];
  const mainEl = $("#mainChart");
  if (mainEl.querySelector(".empty-box")) {
    Plotly.purge(mainEl);
    mainEl.innerHTML = "";
  }
  Plotly.newPlot(mainEl, traces, layout, PLOT_CFG);

  // KPI 指标条
  if (mode !== "none" && j.metrics) {
    const m = j.metrics;
    const better = (a, b) => a !== null && b !== null && a <= b;
    const cards = [
      ["MAE", f3(m.mae), "平均绝对误差", better(m.mae, m.base.naive.mae)],
      ["RMSE", f3(m.rmse), "均方根误差", better(m.rmse, m.base.naive.rmse)],
      ["MAPE", m.mape === null ? "—" : f2(m.mape) + "%", "平均百分比误差", false],
      ["R²", m.r2 === null ? "—" : f3(m.r2), "拟合优度", m.r2 !== null && m.r2 >= 0.7],
      ["方向准确率", f2(m.dir) + "%", "涨跌命中率", m.dir >= 60],
      ["P10–P90 覆盖", m.cov90 === null ? "—" : f2(m.cov90) + "%", "理想约 80%", m.cov90 !== null && m.cov90 >= 65],
    ];
    $("#metricArea").innerHTML = `
      <div class="metric-grid">
        ${cards
          .map(
            ([k, v, sub, isGood]) => `
          <div class="metric ${isGood ? "good" : ""}">
            <div class="mv">${v}</div><div class="mt">${k}</div><div class="subv">${sub}</div>
          </div>`
          )
          .join("")}
      </div>
      <div class="note-box">
        📊 <b>基线对比</b>：朴素延续 MAE <b>${f3(m.base.naive.mae)}</b> / RMSE <b>${f3(m.base.naive.rmse)}</b>
        ${m.base.seasonal ? ` · 季节基线（周期 ${m.base.period}）MAE <b>${f3(m.base.seasonal.mae)}</b>` : ""}
        → TimesFM ${better(m.mae, m.base.naive.mae) ? "✅ 优于朴素基线" : "⚠️ 未优于朴素基线"}
      </div>`;
  } else {
    $("#metricArea").innerHTML = `<div class="note-box">🌤 当前为<b>纯预测模式</b>：绿色虚线为点预测，蓝色阴影为 P10–P90 / P20–P80 置信区间。</div>`;
  }

  // 多序列对比表 + 迷你图
  if (jobs.length > 1) {
    renderCompare(jobs, mode, wantQ);
  } else {
    $("#miniWrap").innerHTML = "";
  }
}

function renderCompare(jobs, mode, wantQ) {
  let tableHtml = "";
  if (mode === "none") {
    tableHtml = `<div class="tbl-wrap"><table class="mtab"><thead><tr>
      <th>序列</th><th>上下文</th><th>预测步长</th><th>预测首值</th><th>预测末值</th><th>均值变化</th>
    </tr></thead><tbody>${jobs
      .map((j) => {
        const mean = j.forecast.reduce((a, b) => a + b, 0) / j.forecast.length;
        const pct = ((mean / (j.ctx[j.ctx.length - 1] || 1) - 1) * 100).toFixed(1);
        return `<tr><td><span class="pdot" style="background:${j.s.color}"></span> ${esc(j.s.name)}</td>
          <td>${j.ctx.length}</td><td>${j.forecast.length}</td><td>${f3(j.forecast[0])}</td>
          <td>${f3(j.forecast[j.forecast.length - 1])}</td><td>${pct}%</td></tr>`;
      })
      .join("")}</tbody></table></div>`;
  } else {
    tableHtml = `<div class="tbl-wrap"><table class="mtab"><thead><tr>
      <th>序列</th><th>MAE ↓</th><th>RMSE ↓</th><th>MAPE</th><th>R² ↑</th><th>方向%</th><th>P10-90</th><th>优于Naive</th>
    </tr></thead><tbody>${jobs
      .map((j) => {
        const m = j.metrics;
        const win = m.mae <= m.base.naive.mae;
        return `<tr><td><span class="pdot" style="background:${j.s.color}"></span> ${esc(j.s.name)}</td>
          <td>${f3(m.mae)}</td><td>${f3(m.rmse)}</td><td>${m.mape === null ? "—" : f2(m.mape) + "%"}</td>
          <td>${m.r2 === null ? "—" : f3(m.r2)}</td><td>${f2(m.dir)}%</td>
          <td>${m.cov90 === null ? "—" : f2(m.cov90) + "%"}</td><td>${win ? "✅" : "⚠️"}</td></tr>`;
      })
      .join("")}</tbody></table></div>`;
  }

  $("#miniWrap").innerHTML = `
    <div class="compare-card">
      <h3>📋 多序列横向对比（共 ${jobs.length} 条）</h3>
      ${tableHtml}
      <div class="mini-grid">${jobs
        .map(
          (j, i) => `
        <div class="mini-card">
          <h4><span class="pdot" style="background:${j.s.color}"></span>${esc(j.s.name)}
            ${mode !== "none" && j.metrics ? `<span class="mini-m">MAE ${f3(j.metrics.mae)}</span>` : ""}</h4>
          <div id="mini${i}" style="height:170px"></div>
        </div>`
        )
        .join("")}</div>
    </div>`;

  jobs.forEach((j, i) => {
    const traces = buildTraces(j, mode, wantQ).filter((t) => t.name !== "P10–P90");
    const layout = darkLayout("", 170);
    layout.showlegend = false;
    layout.margin = { l: 38, r: 8, t: 6, b: 26 };
    Plotly.react($("#mini" + i), traces, layout, { ...PLOT_CFG, displayModeBar: false });
  });
}

/* ---------------- 导出与缩放 ---------------- */
function downloadFile(name, content) {
  const blob = new Blob(["\ufeff" + content], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
function exportCurrentCSV() {
  if (!lastResult) return;
  const j = lastResult.jobs[activeSeries];
  const rows = [["date", "type", "value", "q10", "q90"]];
  j.ctxDates.forEach((d, i) => rows.push([d, "history", j.ctx[i], "", ""]));
  j.futDates.forEach((d, i) => {
    const q = j.quantiles;
    rows.push([
      d,
      j.truth ? "truth" : "future",
      j.truth ? j.truth[i] : "",
      q ? q[i][j.levels.indexOf(0.1)] : "",
      q ? q[i][j.levels.indexOf(0.9)] : "",
    ]);
    rows.push([d, "forecast", j.forecast[i], "", ""]);
  });
  downloadFile(`${j.s.name}_预测结果.csv`, rows.map((r) => r.join(",")).join("\n"));
  toast("已导出预测 CSV");
}
function exportMetricsCSV() {
  if (!lastResult || lastResult.mode === "none") return;
  const rows = [["序列", "MAE", "RMSE", "MAPE%", "R2", "方向准确率%", "P10-90覆盖%", "naive_MAE"]];
  lastResult.jobs.forEach((j) => {
    const m = j.metrics;
    rows.push([j.s.name, m.mae, m.rmse, m.mape ?? "", m.r2 ?? "", m.dir, m.cov90 ?? "", m.base.naive.mae]);
  });
  downloadFile("TimesFM_指标对比.csv", rows.map((r) => r.join(",")).join("\n"));
  toast("已导出指标对比表");
}
function zoomToForecast() {
  if (!lastResult) return;
  const j = lastResult.jobs[activeSeries];
  const padBack = Math.min(j.ctxDates.length, Math.max(10, j.futDates.length));
  const x0 = j.ctxDates[j.ctxDates.length - padBack];
  const x1 = j.futDates[j.futDates.length - 1];
  Plotly.relayout($("#mainChart"), { "xaxis.range": [x0, x1] });
}
function resetZoom() {
  Plotly.relayout($("#mainChart"), { "xaxis.autorange": true, "yaxis.autorange": true });
}

/* ---------------- 样例列表与健康检查 ---------------- */
function renderSamples() {
  $("#sampleGrid").innerHTML = SAMPLES.map(
    (s) => `
    <button class="sample-item ${s.id === activeSampleId ? "active" : ""}" data-id="${s.id}">
      <span class="ic">${s.icon}</span>
      <div>
        <div class="st">${esc(s.name)}</div>
        <div class="sd">${esc(s.desc)}</div>
      </div>
    </button>`
  ).join("");
  $$("#sampleGrid .sample-item").forEach((b) => {
    b.onclick = () => {
      const found = SAMPLES.find((x) => x.id === b.dataset.id);
      if (found) loadSample(found);
    };
  });
}

async function refreshHealth() {
  const pill = $("#statusPill"), txt = $("#statusTxt");
  try {
    const r = await fetch("/api/health").then((x) => x.json());
    const u = r.upstream || {};
    upstreamOnline = Boolean(u.online);
    if (upstreamOnline) {
      pill.className = "status-pill online";
      txt.textContent = `TimesFM 在线 · ${u.latency_ms}ms`;
    } else {
      pill.className = "status-pill offline";
      txt.textContent = "TimesFM 离线";
    }
  } catch {
    upstreamOnline = false;
    pill.className = "status-pill offline";
    txt.textContent = "服务异常";
  }
  $("#offlineWarn").classList.toggle("hidden", upstreamOnline);
}

function syncQuickSteps(targetId) {
  const val = String($( "#" + targetId).value);
  $$(`.quick-steps[data-target="${targetId}"] button`).forEach((b) => {
    b.classList.toggle("active", b.dataset.v === val);
  });
}

/* ---------------- 事件绑定 ---------------- */
function bind() {
  // 嵌入 Media Lab 时隐藏重复的独立顶栏
  if (window.__MEDIALAB_PREFIX__) {
    $("#standaloneBar").classList.add("hidden");
  }

  $$("#srcTabs button").forEach((b) => {
    b.onclick = () => {
      $$("#srcTabs button").forEach((x) => x.classList.toggle("active", x === b));
      $$(".src-pane").forEach((p) => p.classList.toggle("show", p.id === "src-" + b.dataset.src));
    };
  });

  // 公式
  $$(".tokens button").forEach((b) => {
    b.onclick = () => {
      const inp = $("#fFormula");
      inp.value = inp.value.trim() ? inp.value.trim() + " + " + b.dataset.ins : b.dataset.ins;
      inp.focus();
    };
  });
  $("#fApply").onclick = applyFormula;
  $("#fFormula").addEventListener("keydown", (e) => {
    if (e.key === "Enter") applyFormula();
  });

  // AI 示例胶囊
  $("#aiChips").innerHTML = AI_EXAMPLES.slice(0, 4)
    .map((t) => `<button class="chip-ex" data-t="${esc(t)}">${esc(t.slice(0, 14))}…</button>`)
    .join("");
  $$("#aiChips .chip-ex").forEach((b) => (b.onclick = () => ($("#aiPrompt").value = b.dataset.t)));
  $("#aiGen").onclick = aiGenerate;

  // CSV 拖拽 & 点击上传 & 粘贴
  const dz = $("#csvDropzone"), fileInp = $("#csvFile");
  dz.onclick = () => fileInp.click();
  dz.addEventListener("dragover", (e) => {
    e.preventDefault();
    dz.classList.add("dragover");
  });
  dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    dz.classList.remove("dragover");
    const f = e.dataTransfer.files?.[0];
    if (f) readCsvFile(f);
  });
  fileInp.onchange = (e) => {
    const f = e.target.files?.[0];
    if (f) readCsvFile(f);
    fileInp.value = "";
  };
  function readCsvFile(f) {
    const reader = new FileReader();
    reader.onload = () => ingestCSVText(reader.result);
    reader.readAsText(f, "UTF-8");
  }
  $("#csvParse").onclick = () => ingestCSVText($("#csvText").value);

  $("#clearAllBtn").onclick = () => {
    if (!series.length) return;
    series = [];
    lastResult = null;
    activeSeries = 0;
    persist();
    renderAll();
    toast("已清空序列");
  };

  // 真值模式与步长
  $$("#modeSeg button").forEach((b) => {
    b.onclick = () => {
      MODE = b.dataset.mode;
      $$("#modeSeg button").forEach((x) => x.classList.toggle("active", x === b));
      $("#pgHoldout").classList.toggle("hidden", MODE !== "holdout");
      $("#pgHorizon").classList.toggle("hidden", MODE !== "none");
      $("#externalBox").classList.toggle("hidden", MODE !== "external");
      if (!lastResult) renderCanvas();
    };
  });

  $$(".quick-steps").forEach((grp) => {
    const tid = grp.dataset.target;
    $$("button", grp).forEach((btn) => {
      btn.onclick = () => {
        $("#" + tid).value = btn.dataset.v;
        syncQuickSteps(tid);
        if (!lastResult) renderCanvas();
      };
    });
  });
  $("#pHoldout").oninput = () => {
    syncQuickSteps("pHoldout");
    if (!lastResult) renderCanvas();
  };
  $("#pHorizon").oninput = () => syncQuickSteps("pHorizon");

  $("#runBtn").onclick = runForecast;
  $("#btnZoomForecast").onclick = zoomToForecast;
  $("#btnResetZoom").onclick = resetZoom;
  $("#expCsv").onclick = exportCurrentCSV;
  $("#expMetrics").onclick = exportMetricsCSV;
  $("#expPng").onclick = () =>
    Plotly.downloadImage($("#mainChart"), { format: "png", width: 1280, height: 600, filename: "timesfm_forecast" });

  window.addEventListener("resize", () => {
    const el = $("#mainChart");
    if (el && el.data) Plotly.Plots.resize(el);
  });
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(() => {
      const el = $("#mainChart");
      if (el && el.data && el.clientWidth > 0) Plotly.Plots.resize(el);
    });
    ro.observe($("#mainChart"));
  }

  setInterval(refreshHealth, 8000);
}

/* ---------------- 初始化 ---------------- */
restore();
bind();
renderSamples();
if (!series.length && SAMPLES.length) {
  loadSample(SAMPLES[0], true);
} else {
  renderAll();
}
refreshHealth();
