/* Drama Studio 前端：原生 JS 单页应用 */
'use strict';

// ── 工具 ─────────────────────────────────────────────
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtTime = t => { const d = new Date(t * 1000); return d.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }); };
const voiceLabel = id => {
  const v = state.voices.find(x => x.id === id);
  return v ? v.label : (id || '').replace(/^(ICL_)?zh_(fe)?male_?/, '').slice(0, 12);
};

async function api(path, opts = {}) {
  const isForm = opts.body instanceof FormData;
  const res = await fetch(path, {
    headers: (opts.body && !isForm) ? { 'Content-Type': 'application/json' } : {},
    ...opts,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch {}
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
  }
  return res.status === 204 ? null : res.json();
}

// ── 全局状态 ─────────────────────────────────────────
const state = {
  project: null,
  stage: 'script',
  voices: [],
  artStyles: [],
  artSelected: '3d_cartoon',
  jobs: new Map(),          // id -> job snapshot
  jobLogs: new Map(),       // id -> lines[]
  logTab: null,
  dirty: false,
  pendingSaveEl: null,
};

const STAGES = [
  { key: 'concept', label: '创意', icon: '💡' },
  { key: 'script', label: '剧本', icon: '📖' },
  { key: 'characters', label: '角色', icon: '🎭' },
  { key: 'shots', label: '分镜', icon: '🎬' },
  { key: 'segments', label: '片段', icon: '🎥' },
  { key: 'final', label: '成片', icon: '🏆' },
];

const projBusy = () =>
  state.project && [...state.jobs.values()].some(j => j.project_id === state.project.id && (j.status === 'running' || j.status === 'queued'));

// ── Toast / Confirm ──────────────────────────────────
function toast(msg, type = 'info', ms = 3200) {
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.innerHTML = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 320); }, ms);
}

function confirmBox(title, text) {
  return new Promise(resolve => {
    $('#confirmTitle').textContent = title;
    $('#confirmText').textContent = text;
    $('#confirmModal').hidden = false;
    const done = v => { $('#confirmModal').hidden = true; resolve(v); };
    $('#confirmOk').onclick = () => done(true);
    $('#confirmCancel').onclick = () => done(false);
  });
}

// ── 反馈弹窗：带用户反馈重新生成 ─────────────────────
function ensureFeedbackModal() {
  let m = $('#feedbackModal');
  if (m) return m;
  m = document.createElement('div');
  m.id = 'feedbackModal';
  m.className = 'modal-mask';
  m.hidden = true;
  m.innerHTML = `
    <div class="modal">
      <div class="modal-head">
        <h2 id="fbTitle">重新生成</h2>
        <button class="icon-btn" id="fbClose">✕</button>
      </div>
      <div class="modal-body">
        <p id="fbHint" class="muted" style="margin-bottom:14px"></p>
        <label class="field" id="fbVoiceWrap" style="margin:0 0 14px" hidden>
          <span>指定音色（可选，优先于文字反馈）</span>
          <select id="fbVoice"></select>
        </label>
        <label class="field" style="margin:0">
          <span>修改反馈（留空 = 按原样重新生成）</span>
          <textarea id="fbText" rows="3"></textarea>
        </label>
      </div>
      <div class="modal-foot">
        <button class="ghost-btn" id="fbCancel">取消</button>
        <button class="btn primary" id="fbSubmit">🚀 按反馈生成</button>
      </div>
    </div>`;
  document.body.appendChild(m);
  return m;
}

function askFeedback({ title, hint, placeholder, kind, options = {}, okMsg = '任务已提交', voicePicker = false }) {
  const m = ensureFeedbackModal();
  $('#fbTitle').textContent = title;
  $('#fbHint').textContent = hint || '';
  const vw = $('#fbVoiceWrap');
  const vs = $('#fbVoice');
  if (voicePicker) {
    vw.hidden = false;
    vs.innerHTML = `<option value="">不指定（按角色当前音色）</option>` +
      state.voices.map(v => `<option value="${v.id}">${esc(v.label)}</option>`).join('');
    vs.value = options.voice_type || '';
  } else {
    vw.hidden = true;
    vs.innerHTML = '';
  }
  const ta = $('#fbText');
  ta.value = '';
  ta.placeholder = placeholder || '描述你希望如何调整…';
  m.hidden = false;
  setTimeout(() => ta.focus(), 50);
  const close = () => { m.hidden = true; };
  $('#fbClose').onclick = close;
  $('#fbCancel').onclick = close;
  $('#fbSubmit').onclick = async () => {
    const feedback = ta.value.trim();
    const voice_type = voicePicker ? vs.value : '';
    close();
    await triggerJob(kind, { ...options, feedback, ...(voice_type ? { voice_type } : {}) }, okMsg);
  };
}

// ── SSE 事件流 ───────────────────────────────────────
function connectSSE() {
  const es = new EventSource('/api/events');
  es.onmessage = e => {
    const ev = JSON.parse(e.data);
    if (ev.type === 'hello') {
      ev.jobs.forEach(j => state.jobs.set(j.id, j));
      updateWorkerPill();
      if (!state.project) renderHomeJobsBar();
    } else if (ev.type === 'job') {
      state.jobs.set(ev.job.id, ev.job);
      if (ev.job.status === 'done') {
        toast(`✅ ${ev.job.title} 完成`, 'ok');
        if (ev.job.kind === 'create_project') {
          try { localStorage.removeItem('drama_concept_draft'); } catch {}
        }
        if (!state.project && ev.job.kind === 'create_project') {
          renderHome();                    // 首页项目列表自动出现新项目
        } else {
          maybeRefreshProject(ev.job);
        }
        if (state.project && state.stage === 'characters') loadProject();
      } else if (ev.job.status === 'error') {
        const errShort = (ev.job.error || '未知错误').slice(0, 90);
        toast(`❌ ${ev.job.title} 失败：${esc(errShort)}`, 'err', 7500);
        maybeRefreshProject(ev.job);
      } else if (state.project && state.stage === 'characters' && ev.job.kind === 'char_image') {
        loadProject();                    // 显示/取消"定妆照生成中"蒙层
      }
      updateWorkerPill();
      if (!state.project) renderHomeJobsBar();
      renderLogTabs();
    } else if (ev.type === 'log') {
      const arr = state.jobLogs.get(ev.job_id) || [];
      arr.push(ev.line);
      if (arr.length > 2000) arr.shift();
      state.jobLogs.set(ev.job_id, arr);
      if (state.logTab === ev.job_id) appendLogLine(ev.line);
      if ($('#logDrawer').classList.contains('open')) renderLogTabs();
    }
  };
  es.onerror = () => setTimeout(connectSSE, 3000);
}

let _refreshTimer = null;
function maybeRefreshProject(job) {
  if (!state.project || job.project_id !== state.project.id) return;
  clearTimeout(_refreshTimer);
  _refreshTimer = setTimeout(loadProject, 800);
}

function updateWorkerPill() {
  const all = [...state.jobs.values()];
  const busy = all.some(j => j.status === 'running' || j.status === 'queued');
  const errCount = all.filter(j => j.status === 'error').length;
  $('#workerStatus').classList.toggle('busy', busy);
  $('#workerLabel').textContent = busy ? '任务执行中' : (errCount ? `${errCount} 个失败任务` : '引擎就绪');
  const logBtn = $('#logToggle');
  if (logBtn) {
    logBtn.innerHTML = errCount ? `📜 日志<span class="log-badge">${errCount}</span>` : '📜 日志';
  }
}

async function retryJob(jobId) {
  try {
    const nj = await api(`/api/jobs/${jobId}/retry`, { method: 'POST' });
    state.jobs.set(nj.id, nj);
    toast(`🔄 已重新提交：${nj.title}`, 'ok');
    openLogDrawer(nj.id);
    updateWorkerPill();
    if (!state.project) renderHomeJobsBar();
  } catch (e) {
    toast(`重试失败：${e.message}`, 'err');
  }
}

function renderHomeJobsBar() {
  const box = $('#homeJobsBar');
  if (!box) return;
  const active = [...state.jobs.values()]
    .filter(j => j.status === 'running' || j.status === 'queued' || j.status === 'error')
    .reverse()
    .slice(0, 5);
  if (!active.length) {
    box.innerHTML = '';
    return;
  }
  box.innerHTML = `<div class="home-jobs">${active.map(j => `
    <div class="job-banner ${j.status}">
      <div class="jb-info">
        <div class="jb-title">${j.status === 'error' ? '🔴 失败' : j.status === 'running' ? '🟡 执行中' : '⚪ 排队中'} · ${esc(j.title)}</div>
        <div class="jb-sub">${j.status === 'error' ? esc(j.error || '执行出错，请查看日志') : '正在后台处理，完成后自动刷新项目列表…'}</div>
      </div>
      <div class="jb-acts">
        <button class="ghost-btn sm" data-open-log="${j.id}">📜 查看日志</button>
        ${j.status === 'error' && j.can_retry ? `<button class="btn primary sm" data-retry-job="${j.id}">🔄 一键重试</button>` : ''}
      </div>
    </div>`).join('')}</div>`;
  $$('[data-open-log]', box).forEach(b => b.onclick = () => openLogDrawer(b.dataset.openLog));
  $$('[data-retry-job]', box).forEach(b => b.onclick = () => retryJob(b.dataset.retryJob));
}

// ── 路由 ─────────────────────────────────────────────
function hashRoute() {
  const h = location.hash.replace(/^#\/?/, '');
  if (h.startsWith('project/')) {
    const [, id, stage] = h.split('/');
    state.stage = STAGES.some(s => s.key === stage) ? stage : 'script';
    openWorkspace(id);
  } else {
    state.project = null;
    renderHome();
  }
}
window.addEventListener('hashchange', hashRoute);

// ── 未保存修改跟踪 ───────────────────────────────────
function findSaveEl(target) {
  const scope = target.closest('.shot-card, .char-card, .panel') || $('#stageBody');
  return scope.querySelector('[data-save], #saveScript, [data-savechar]');
}

function markDirty(target, saveEl) {
  state.dirty = true;
  state.pendingSaveEl = saveEl || findSaveEl(target);
  renderDirtyBar();
  if (state.pendingSaveEl) state.pendingSaveEl.classList.add('needs-save');
}

function clearDirty() {
  state.dirty = false;
  $$('.needs-save').forEach(el => el.classList.remove('needs-save'));
  state.pendingSaveEl = null;
  renderDirtyBar();
}

$('#view').addEventListener('input', e => {
  if (e.target.closest('input, textarea, select')) markDirty(e.target);
});
$('#view').addEventListener('change', e => {
  if (e.target.closest('input, textarea, select')) markDirty(e.target);
});
$('#view').addEventListener('click', e => {
  if (e.target.closest('.chip')) markDirty(e.target);
});

function renderDirtyBar() {
  let bar = $('#dirtyBar');
  if (!state.dirty) { bar?.remove(); return; }
  if (!bar) {
    bar = document.createElement('div');
    bar.id = 'dirtyBar';
    bar.className = 'dirty-bar';
    bar.innerHTML = `
      <span>⚠️ 有未保存的修改</span>
      <button class="btn primary sm" id="dirtySave">💾 保存</button>
      <button class="ghost-btn sm" id="dirtyDiscard">放弃</button>`;
    document.body.appendChild(bar);
    $('#dirtySave').onclick = () => {
      const btn = state.pendingSaveEl || $('#stageBody [data-save], #saveScript, [data-savechar]');
      btn?.click();
    };
    $('#dirtyDiscard').onclick = async () => {
      clearDirty();
      if (state.project) await loadProject();
    };
  }
}

// Cmd/Ctrl + S 保存
document.addEventListener('keydown', e => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
    e.preventDefault();
    const btn = state.pendingSaveEl ||
      $('#stageBody [data-save], #saveScript, [data-savechar]');
    btn?.click();
  }
});

// 切换_page前，如果有未保存修改先确认
document.addEventListener('click', e => {
  const nav = e.target.closest('.step, .ws-crumb a, .brand, .project-card');
  if (!nav || !state.dirty) return;
  e.preventDefault();
  e.stopPropagation();
  let desired = '';
  if (nav.tagName === 'A') desired = nav.getAttribute('href');
  else {
    const m = (nav.getAttribute('onclick') || '').match(/location\.hash='([^']+)'/);
    desired = m ? m[1] : '';
  }
  confirmBox('有未保存的修改', '先保存当前修改吗？取消则留在本页。').then(ok => {
    if (ok) {
      const btn = state.pendingSaveEl ||
        $('#stageBody [data-save], #saveScript, [data-savechar]');
      btn?.click();
      setTimeout(() => { if (desired) location.hash = desired; }, 1000);
    }
  });
}, true);

window.addEventListener('beforeunload', e => {
  if (state.dirty) { e.preventDefault(); e.returnValue = ''; }
});

async function renderHome() {
  const projects = await api('/api/projects');
  const cards = projects.map(p => {
    const done = (p.shots || []).filter(s => s.video_file).length;
    const total = (p.shots || []).length;
    const pct = total ? Math.round(done / total * 100) : 0;
    return `
      <div class="project-card" onclick="location.hash='#/project/${p.id}/script'">
        <div>
          <div class="pc-title">${esc(p.name || '未命名')}</div>
          <div class="pc-concept">${esc(p.concept)}</div>
        </div>
        <div class="pc-foot">
          <div class="progress-bar"><i style="width:${pct}%"></i></div>
          <span class="badge ${p.status}">${done}/${total} · ${statusLabel(p.status)}</span>
        </div>
      </div>`;
  }).join('');

  $('#view').innerHTML = `
    <section class="hero">
      <h1>用 AI 拍一部<span>会讲故事</span>的短剧</h1>
      <p>创意 → 剧本 → 角色 → 分镜 → 视频片段 → 成片，每个环节都能人工干预、实时预览、逐条重做。</p>
      <button class="btn primary" id="newProjectBtn">✨ 新建短剧</button>
    </section>
    <div id="homeJobsBar"></div>
    <div class="section-head">
      <h2>📂 我的项目</h2>
    </div>
    ${projects.length ? `<div class="project-grid">${cards}</div>` : `
      <div class="empty-state"><div class="big">🎞️</div>还没有项目，点击上方按钮开始第一部短剧</div>`}
  `;
  $('#newProjectBtn').onclick = openCreateModal;
  renderHomeJobsBar();
}

function statusLabel(s) {
  return { created: '已创建', scripted: '剧本就绪', voiced: '准备就绪', generating: '片段生成',
    assembled: '已成片', failed: '失败', done: '已完成', pending: '待生成', running: '生成中' }[s] || s;
}
function shotBadge(s) {
  const cls = { done: 'assembled', failed: 'failed', running: 'generating' }[s] || '';
  return `<span class="badge ${cls}">${statusLabel(s)}</span>`;
}

// ── 新建项目弹窗 ─────────────────────────────────────
async function openCreateModal() {
  if (!state.artStyles.length) {
    try { state.artStyles = await api('/api/art_styles'); } catch (e) { state.artStyles = []; }
  }
  state.artSelected = '3d_cartoon';
  renderArtGrid($('#f_artgrid'), state.artStyles, state.artSelected);
  const ta = $('#f_concept');
  try {
    const savedDraft = localStorage.getItem('drama_concept_draft');
    if (savedDraft && !ta.value.trim()) ta.value = savedDraft;
  } catch {}
  ta.oninput = () => { try { localStorage.setItem('drama_concept_draft', ta.value); } catch {} };
  $('#createModal').hidden = false;
  ta.focus();
}
function artStyleLabel(id) {
  const s = (state.artStyles || []).find(x => x.id === id);
  return s ? `${s.icon} ${s.label}` : id;
}
const STYLE_LABEL = {
  gufeng: '古风武侠', dushi: '现代都市', xuanyi: '悬疑烧脑',
  zhiyu: '温暖治愈', kehuan: '科幻未来', epic: '史诗传奇',
};
function renderArtGrid(grid, list, selected) {
  if (!grid) return;
  grid.innerHTML = list.map(s => `
    <div class="art-card ${s.id === selected ? 'on' : ''}" data-art="${s.id}" title="${esc(s.desc)}">
      <span class="art-icon">${s.icon}</span>
      <span class="art-name">${esc(s.label)}</span>
      <span class="art-desc">${esc(s.desc)}</span>
    </div>`).join('');
}
$('#createModal').addEventListener('click', e => {
  const card = e.target.closest('[data-art]');
  if (!card) return;
  state.artSelected = card.dataset.art;
  $$('#f_artgrid .art-card').forEach(el =>
    el.classList.toggle('on', el.dataset.art === state.artSelected));
});
$$('#createModal [data-close]').forEach(b => b.onclick = () => $('#createModal').hidden = true);
$('#f_shots').oninput = e => $('#f_shots_val').textContent = e.target.value;

$('#createSubmit').onclick = async () => {
  const concept = $('#f_concept').value.trim();
  if (concept.length < 2) return toast('请先填写一句话创意', 'err');
  const body = {
    concept,
    shots: +$('#f_shots').value,
    ratio: $('#f_ratio').value,
    resolution: $('#f_resolution').value,
    style: $('#f_style').value,
    art_style: state.artSelected,
  };
  $('#createModal').hidden = true;
  try {
    const job = await api('/api/projects', { method: 'POST', body: JSON.stringify(body) });
    toast('🚀 已开始创作，可在右下角日志查看进度', 'info', 5000);
    openLogDrawer(job.id);
  } catch (e) { toast('创建失败：' + e.message, 'err'); }
};

// ── 工作区 ──────────────────────────────────────────
async function openWorkspace(id) {
  try {
    state.project = await api(`/api/projects/${id}`);
    if (!state.voices.length) state.voices = await api('/api/voices');
    if (!state.artStyles.length) {
      try { state.artStyles = await api('/api/art_styles'); } catch (e) {}
    }
    renderWorkspace();
  } catch (e) {
    $('#view').innerHTML = `<div class="empty-state"><div class="big>⚠️</div>${esc(e.message)}</div>`;
  }
}

async function loadProject() {
  if (!state.project) return;
  try {
    state.project = await api(`/api/projects/${state.project.id}`);
    renderWorkspace();
  } catch {}
}

function stepState(p, key) {
  switch (key) {
    case 'concept': return true;
    case 'script': return !!p.script;
    case 'characters':
      return (p.script.characters || []).every(c => c.ref_image);
    case 'shots': return (p.shots || []).length > 0;
    case 'segments': return (p.shots || []).every(s => s.video_file);
    case 'final': return !!p.final_video;
  }
  return false;
}

function renderWorkspace() {
  const p = state.project;
  const busy = projBusy();

  const stepsHtml = STAGES.map((s, i) => {
    const done = stepState(p, s.key);
    const active = s.key === state.stage;
    return `
      ${i ? `<div class="step-line ${stepState(p, STAGES[i - 1].key) ? 'done' : ''}"></div>` : ''}
      <div class="step ${active ? 'active' : ''} ${done ? 'done' : ''}"
           onclick="location.hash='#/project/${p.id}/${s.key}'">
        <span class="s-icon">${done ? '✓' : s.icon}</span>
        <span class="s-label">${s.label}</span>
      </div>`;
  }).join('');

  $('#view').innerHTML = `
    <div class="ws-head">
      <div class="ws-crumb"><a href="#/home">📂 项目</a> / ${esc(p.name)}</div>
      <div class="ws-title-row">
        <div>
          <h1>${esc(p.name)}</h1>
          <div class="ws-meta">
            <span class="badge ${p.status}">${statusLabel(p.status)}</span>
            <span class="badge art-badge">${esc(artStyleLabel(p.art_style))}</span>
            <span class="badge">${p.ratio}</span>
            <span class="badge">${p.resolution}</span>
            <span class="badge">${(p.shots || []).length} 镜</span>
          </div>
        </div>
        <div class="ws-actions">
          <button class="btn violet" id="btnRunAll" ${busy ? 'disabled' : ''}>⚡ 一键补齐并合成</button>
        </div>
      </div>
    </div>
    <div class="stepper">${stepsHtml}</div>
    <div class="stage" id="stageBody"></div>
  `;

  $('#btnRunAll').onclick = async () => {
    if (!await confirmBox('一键补齐并合成？', '将自动生成缺失的视频片段并合成成片（保留视频原声），耗时较长。')) return;
    await triggerJob('run_remaining', {}, '已开始自动流程');
  };

  renderStage();
}

async function triggerJob(kind, options = {}, okMsg = '任务已提交') {
  const p = state.project;
  try {
    const job = await api(`/api/projects/${p.id}/jobs`, {
      method: 'POST', body: JSON.stringify({ kind, options }),
    });
    toast(okMsg, 'ok');
    openLogDrawer(job.id);
    return job;
  } catch (e) { toast('提交失败：' + e.message, 'err'); }
}

// ── 各环节渲染 ───────────────────────────────────────
function renderStage() {
  const p = state.project;
  const el = $('#stageBody');
  switch (state.stage) {
    case 'concept': el.innerHTML = viewConcept(p); bindScript(); break;
    case 'script': el.innerHTML = viewScript(p); bindScript(p); break;
    case 'characters': el.innerHTML = viewCharacters(p); bindCharacters(p); break;
    case 'shots': el.innerHTML = viewShots(p); bindShots(p); break;
    case 'segments': el.innerHTML = viewSegments(p); break;
    case 'final': el.innerHTML = viewFinal(p); break;
  }
}

// 创意
function viewConcept(p) {
  return `
    <div class="panel">
      <div class="panel-title"><h3>💡 核心创意</h3></div>
      <p style="font-size:18px;line-height:1.9">${esc(p.concept)}</p>
      <div class="grid-2" style="margin-top:22px">
        <div class="field"><span>题材风格</span><input value="${esc(STYLE_LABEL[p.style] || p.style)}" disabled /></div>
        <div class="field"><span>分镜数量</span><input value="${p.num_shots}" disabled /></div>
        <div class="field"><span>画面比例</span><input value="${p.ratio}" disabled /></div>
        <div class="field"><span>美术画风</span><input value="${esc(artStyleLabel(p.art_style))}" disabled /></div>
        <div class="field"><span>分辨率</span><input value="${p.resolution}" disabled /></div>
      </div>
    </div>
    <div class="panel">
      <div class="panel-title"><h3>🎨 更换美术画风</h3></div>
      <p class="muted">选择一种新的非真人画风：将重写全片视觉基调、重新生成角色定妆照，已有视频片段和成片会作废，需要重新生成。</p>
      <div class="art-grid" id="changeArtGrid" style="margin-top:14px"></div>
    </div>
    <div class="panel">
      <div class="panel-title"><h3>♻️ 重新开始</h3></div>
      <p class="muted">对当前剧本不满意？可让 AI 依据同一创意重新生成剧本、分镜与角色定妆照。</p>
      <div style="margin-top:14px">
        <button class="btn danger" id="btnReScript">🗯 AI 重新生成剧本</button>
      </div>
    </div>`;
}

// 剧本
function viewScript(p) {
  const s = p.script || {};
  return `
    <div class="panel">
      <div class="panel-title">
        <h3>📖 剧本设定</h3>
        <button class="btn primary sm" id="saveScript">💾 保存修改</button>
      </div>
      <div class="grid-2">
        <label class="field"><span>片名</span><input id="s_title" value="${esc(s.title)}" /></label>
        <label class="field"><span>题材</span><input id="s_genre" value="${esc(s.genre)}" /></label>
      </div>
      <label class="field"><span>一句话梗概</span><input id="s_logline" value="${esc(s.logline)}" /></label>
      <label class="field"><span>核心主题</span><input id="s_theme" value="${esc(s.theme)}" /></label>
      <label class="field"><span>风格锚点（全片视觉基调，会前置到每个镜头 prompt）</span>
        <textarea id="s_style_anchor" rows="3">${esc(s.style_anchor)}</textarea></label>
      <div class="field">
        <span>背景音乐 BGM（可选 · 支持上传自备音频）</span>
        ${p.bgm_file ? `
          <div class="bgm-row">
            <audio controls preload="none" src="${p.bgm_file}"></audio>
            <div class="bgm-info">
              <span class="bgm-name">🎵 ${esc(p.bgm_name || '已上传 BGM')}</span>
              <div class="bgm-actions">
                <button type="button" class="ghost-btn sm" id="bgmReplace">🔄 更换</button>
                <button type="button" class="ghost-btn sm danger-text" id="bgmRemove">🗑 移除</button>
              </div>
            </div>
          </div>` : `
          <label class="bgm-upload" id="bgmUploadLabel">
            <input type="file" id="bgmFile" accept="audio/*,.mp3,.m4a,.aac,.wav,.flac,.ogg" hidden />
            <span class="bgm-plus">＋</span>
            <span class="bgm-up-text">点击上传 BGM<br/><small>支持 mp3 / m4a / wav / flac / ogg，≤50MB</small></span>
          </label>`}
      </div>
    </div>`;
}

function bindScript() {
  const saveBtn = $('#saveScript');
  if (saveBtn) saveBtn.onclick = async () => {
      const body = {
        title: $('#s_title').value,
        genre: $('#s_genre').value,
        logline: $('#s_logline').value,
        theme: $('#s_theme').value,
        style_anchor: $('#s_style_anchor').value,
      };
      try {
        state.project = await api(`/api/projects/${state.project.id}/script`, {
          method: 'PUT', body: JSON.stringify(body),
        });
        toast('剧本已保存', 'ok');
        clearDirty();
        renderWorkspace();
      } catch (e) { toast(e.message, 'err'); }
    };
  const btn = $('#btnReScript');
  if (btn) btn.onclick = () => askFeedback({
    title: '🗯 AI 重新生成剧本',
    hint: '按你的反馈调整剧本与分镜，并重新生成角色定妆照；已生成的片段不受影响但可能不再匹配。',
    placeholder: '例如：结局改成大团圆；女主性格再强势一些；中段加一个反转；分镜减到5个…',
    kind: 'regenerate_script',
    okMsg: '剧本调整中',
  });
  // 更换美术画风
  // BGM 上传 / 更换 / 移除
  const uploadBgm = async file => {
    if (!file) return;
    if (file.size > 50 * 1024 * 1024) return toast('BGM 文件不能超过 50MB', 'err');
    const fd = new FormData();
    fd.append('file', file);
    toast('🎵 正在上传 BGM…', 'info');
    try {
      state.project = await api(`/api/projects/${state.project.id}/bgm`, {
        method: 'POST', body: fd, raw: true,
      });
      toast('BGM 上传成功', 'ok');
      renderWorkspace();
    } catch (e) { toast('上传失败：' + e.message, 'err'); }
  };
  const bgmInput = $('#bgmFile');
  if (bgmInput) bgmInput.onchange = () => uploadBgm(bgmInput.files[0]);
  $('#bgmReplace')?.addEventListener('click', () => $('#bgmFile')?.click());
  // “更换”在已有 BGM 时页面没有 input，需动态创建
  if (!bgmInput) {
    $('#bgmReplace')?.addEventListener('click', () => {
      const inp = document.createElement('input');
      inp.type = 'file';
      inp.accept = 'audio/*,.mp3,.m4a,.aac,.wav,.flac,.ogg';
      inp.onchange = () => uploadBgm(inp.files[0]);
      inp.click();
    });
  }
  $('#bgmRemove')?.addEventListener('click', async () => {
    if (!await confirmBox('移除已上传的 BGM？', '移除后合成成片将只保留视频原始音频。')) return;
    try {
      state.project = await api(`/api/projects/${state.project.id}/bgm`, { method: 'DELETE' });
      toast('BGM 已移除', 'ok');
      renderWorkspace();
    } catch (e) { toast('移除失败：' + e.message, 'err'); }
  });
  const chgGrid = $('#changeArtGrid');
  if (chgGrid) {
    if (!state.artStyles.length) {
      api('/api/art_styles').then(list => {
        state.artStyles = list;
        renderArtGrid(chgGrid, list, state.project.art_style);
      }).catch(() => {});
    } else {
      renderArtGrid(chgGrid, state.artStyles, state.project.art_style);
    }
    chgGrid.onclick = async e => {
      const card = e.target.closest('[data-art]');
      if (!card) return;
      const id = card.dataset.art;
      if (id === state.project.art_style) return toast('已经是当前画风', 'info');
      const ok = await confirmBox(
        `更换为「${artStyleLabel(id)}」画风？`,
        '将重新生成全部角色定妆照，已有视频片段和成片会作废（文件保留），需重新生成片段后再合成。');
      if (!ok) return;
      try {
        const job = await api(
          `/api/projects/${state.project.id}/art_style`,
          { method: 'POST', body: JSON.stringify({ art_style: id }) });
        toast('🎨 画风更换任务已提交', 'ok');
        openLogDrawer(job.id);
      } catch (e) { toast('提交失败：' + e.message, 'err'); }
    };
  }
}

// 角色
function viewCharacters(p) {
  const chars = (p.script.characters || []);
  const busyNames = new Set(
    [...state.jobs.values()]
      .filter(j => (j.status === 'running' || j.status === 'queued') && j.kind === 'char_image')
      .map(j => j.title.replace(/^定妆照：/, ''))
  );
  return `
    <div class="panel-title" style="padding:0 2px">
      <h3>🎭 角色设定（外观描述用于锁定每个镜头的人物一致性）</h3>
    </div>
    <datalist id="voiceList">
      ${state.voices.map(v => `<option value="${v.id}">${v.label}</option>`).join('')}
    </datalist>
    <div class="char-grid">
      ${chars.map((c, i) => `
        <div class="char-card">
          <div class="char-img-wrap">
            ${c.ref_image
              ? `<img class="char-img" src="${c.ref_image}" alt="${esc(c.name)}"
                   data-preview="${c.ref_image}" data-name="${esc(c.name)}" title="点击放大预览" />`
              : `<div class="char-img-placeholder">👤</div>`}
            ${busyNames.has(c.name) ? `
              <div class="img-loading">
                <span class="spinner"></span>
                <span>定妆照生成中…</span>
              </div>` : ''}
            ${c.ref_image && !busyNames.has(c.name) ? `<div class="img-zoom-hint">🔍 点击放大</div>` : ''}
          </div>
          <div class="char-body">
            <h4>${esc(c.name)}</h4>
            <div class="role">${esc(c.role || '')} · ${esc(c.tag || '')}</div>
            <label class="field"><span>记忆点标签</span><input data-cf="tag" data-i="${i}" value="${esc(c.tag)}" /></label>
            <label class="field"><span>外观锁定描述</span>
              <textarea data-cf="appearance" data-i="${i}" rows="4">${esc(c.appearance)}</textarea></label>
            <label class="field"><span>音色 ID</span>
              <input data-cf="voice_type" data-i="${i}" value="${esc(c.voice_type)}"
                list="voiceList" /></label>
            <div class="char-actions">
              <button class="btn primary sm" data-savechar="${i}">💾 保存</button>
              <button class="ghost-btn sm" data-reimg="${i}">🖼 重生成定妆照</button>
            </div>
          </div>
        </div>`).join('')}
    </div>`;
}

function bindCharacters() {
  const p = state.project;
  const busyNames = new Set(
    [...state.jobs.values()]
      .filter(j => (j.status === 'running' || j.status === 'queued') && j.kind === 'char_image')
      .map(j => j.title.replace(/^定妆照：/, ''))
  );
  $$('[data-savechar]').forEach(btn => {
    btn.onclick = async () => {
      const i = +btn.dataset.savechar;
      const name = p.script.characters[i].name;
      const body = {};
      $$(`[data-cf][data-i="${i}"]`).forEach(inp => body[inp.dataset.cf] = inp.value);
      try {
        state.project = await api(`/api/projects/${p.id}/characters/${encodeURIComponent(name)}`, {
          method: 'PUT', body: JSON.stringify(body),
        });
        toast('角色已保存，镜头 prompt 已同步更新', 'ok');
        clearDirty();
        renderWorkspace();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
  $$('[data-reimg]').forEach(btn => {
    btn.onclick = () => {
      const i = +btn.dataset.reimg;
      const name = p.script.characters[i].name;
      if (busyNames.has(name)) return toast('该角色定妆照正在生成中', 'err');
      if (projBusy()) return toast('请等待当前任务完成', 'err');
      askFeedback({
        title: `🖼 重生成「${name}」定妆照`,
        hint: '按你的反馈重新出图，仍保持单人胸像构图。',
        placeholder: '例如：更年轻一些；换成白色衣服；笑容再明显一点；背景换成室外…',
        kind: 'char_image',
        options: { name },
        okMsg: '定妆照生成中',
      });
    };
  });
}

// ── 图片灯箱预览（点击定妆照放大） ───────────────────
document.addEventListener('click', e => {
  const img = e.target.closest('[data-preview]');
  if (img) openLightbox(img.dataset.preview, img.dataset.name);
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') closeLightbox();
});

function openLightbox(src, name) {
  let box = $('#lightbox');
  if (!box) {
    box = document.createElement('div');
    box.id = 'lightbox';
    box.className = 'lightbox';
    box.innerHTML = `
      <div class="lightbox-bar">
        <span id="lightboxName"></span>
        <button class="icon-btn" id="lightboxClose" title="关闭 (Esc)">✕</button>
      </div>
      <img id="lightboxImg" alt="preview" />`;
    document.body.appendChild(box);
    box.onclick = ev => { if (ev.target === box || ev.target.id === 'lightboxClose') closeLightbox(); };
  }
  $('#lightboxName').textContent = name || '';
  $('#lightboxImg').src = src;
  box.classList.add('open');
}

function closeLightbox() {
  $('#lightbox')?.classList.remove('open');
}

const CAMERA_PRESETS = [
  '中景缓推至近景特写',
  '广角建立后缓慢横摇',
  '低角度仰拍跟拍',
  '360度环绕运镜',
  '固定机位人物特写',
  '过肩双人对话镜头',
];

// 分镜
function viewShots(p) {
  const chars = p.script.characters || [];
  const kfReady = (p.shots || []).filter(s => s.keyframe_image).length;
  return `
    <div class="panel-title" style="padding:0 2px">
      <h3>🎬 分镜脚本（Seedance 时间轴 Prompt · 支持先出首帧再图生视频）</h3>
      <div class="shot-tools">
        <button class="ghost-btn sm" id="genAllKfBtn">🖼 批量生成首帧 (${kfReady}/${p.shots.length})</button>
        <button class="btn violet sm" id="addShotBtn">➕ 添加镜头</button>
      </div>
    </div>
    <div class="seedance-tip">
      <div>✨ <b>Seedance 出片提效建议：</b>单镜推荐 <b>5–8 秒</b>；先点「生成首帧」锁定构图与场景，再生成视频（自动走 <code>first_frame</code> I2V + 角色参考图），可大幅减少漂移与废片。</div>
    </div>
    ${p.shots.map((s, i) => {
      const idx = i + 1;
      return `
      <div class="shot-card" data-shot="${i}">
        <div class="shot-head">
          <h4><span class="shot-idx">${idx}</span>
            <button type="button" class="drag-handle" data-drag title="按住拖动排序">⠿</button>
            <input data-f="title" value="${esc(s.title)}"
              style="background:transparent;border:none;color:inherit;font:inherit;font-weight:700;width:240px;outline:none" />
          </h4>
          ${shotBadge(s.video_file && s.status === 'pending' ? 'done' : s.status)}
        </div>
        <div class="shot-top-grid">
          <div class="kf-box">
            ${s.keyframe_image
              ? `<img src="${s.keyframe_image}" alt="镜头${idx}首帧" data-preview="${s.keyframe_image}" data-name="镜头 ${idx} 首帧 · ${esc(s.title)}" title="点击放大预览首帧" />
                 <span class="kf-tag">✓ I2V 首帧已锁</span>`
              : `<div class="kf-empty"><span class="ic">🖼</span>未生成首帧<br/>可先出图再生成视频</div>`}
          </div>
          <div>
            <div class="grid-2">
              <label class="field"><span>场景</span><textarea data-f="scene" rows="2">${esc(s.scene)}</textarea></label>
              <label class="field"><span>动作 / 表演细节</span><textarea data-f="action" rows="2">${esc(s.action)}</textarea></label>
              <label class="field"><span>情绪</span><input data-f="emotion" value="${esc(s.emotion)}" /></label>
              <label class="field"><span>时长(秒，推荐 5-8s)</span><input data-f="duration" type="number" min="4" max="10" value="${s.duration || 6}" /></label>
            </div>
            <label class="field" style="margin-bottom:8px">
              <span>景别与运镜（Seedance 运镜指令）</span>
              <input data-f="camera" value="${esc(s.camera || '')}" placeholder="例如：中景缓推至近景特写" />
              <div class="cam-chips">
                ${CAMERA_PRESETS.map(cp => `<button type="button" class="cam-chip" data-cam-preset="${esc(cp)}">+ ${cp}</button>`).join('')}
              </div>
            </label>
          </div>
        </div>
        <div class="field">
          <span>出场角色</span>
          <div class="char-chips">
            ${chars.map(c => `
              <button type="button" class="chip ${(s.characters || []).includes(c.name) ? 'on' : ''}"
                data-char="${esc(c.name)}">${esc(c.name)}</button>`).join('')}
          </div>
        </div>
        <div class="field">
          <span>对白（原生音画同步按时间点触发）</span>
          <div class="dialogues">
            ${(s.dialogues || []).map(d => dialogueRow(d, chars)).join('')}
          </div>
          <button type="button" class="ghost-btn sm" data-add-dialogue style="margin-top:6px;align-self:flex-start">➕ 添加对白</button>
        </div>
        <div class="prompt-box">
          <b>Seedance 视频 Prompt：</b>${esc(s.prompt || '保存后自动生成')}
        </div>
        <div class="shot-tools" style="margin-top:16px">
          <button class="btn primary sm" data-save>💾 保存镜头</button>
          <button class="ghost-btn sm" data-kf>🖼 ${s.keyframe_image ? '重绘首帧' : '生成首帧'}</button>
          <button class="ghost-btn sm" data-video>🎥 ${s.video_file ? '重新生成视频' : '生成视频'}${s.keyframe_image ? ' (I2V)' : ''}</button>
          <button class="ghost-btn sm" data-video-mute title="关闭 Seedance 原声，适合外挂配音/纯配乐">🔇 生成静音版</button>
          <button class="ghost-btn sm danger-text" data-del>🗑 删除镜头</button>
        </div>
      </div>`;
    }).join('')}`;
}

function dialogueRow(d, chars) {
  return `
    <div class="dialogue-row">
      <select data-d="character">
        ${chars.map(c => `<option ${d.character === c.name ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}
      </select>
      <input data-d="text" value="${esc(d.text)}" placeholder="对白内容" />
      <input data-d="start_offset" type="number" step="0.5" min="0" max="9" value="${d.start_offset ?? 2.5}" title="镜头开始后几秒" />
      <button type="button" class="icon-btn" data-del-dialogue title="删除">✕</button>
    </div>`;
}

// 添加镜头：先描述需求 → AI 自动生成场景 → 可编辑确认后追加
function openAddShotModal() {
  const p = state.project;
  const chars = p.script.characters || [];
  let draft = null;

  const mask = document.createElement('div');
  mask.className = 'modal-mask';
  document.body.appendChild(mask);
  const close = () => mask.remove();

  // 删除对白的事件委托：mask 只创建一次，避免 innerHTML 重渲染后重复绑定
  mask.addEventListener('click', e => {
    if (e.target.matches('[data-del-dialogue]')) e.target.closest('.dialogue-row').remove();
  });

  function viewInput() {
    return `
      <div class="modal">
        <div class="modal-head">
          <h2>➕ 添加镜头</h2>
          <button class="icon-btn" id="asClose">✕</button>
        </div>
        <div class="modal-body">
          <label class="field" style="margin:0">
            <span>描述你想要的镜头，AI 会结合本片风格与角色自动生成场景/动作/对白</span>
            <textarea id="asPrompt" rows="4"
              placeholder="例如：雨夜，两人在天台对峙，气氛紧张但不动手；男主转头望向城市灯火，平静地说出心里话…"></textarea>
          </label>
          <p class="muted as-tip">💡 描述越具体（时间/地点/人物/情绪/动作），生成效果越好；不需要对白可注明「无对白」。</p>
        </div>
        <div class="modal-foot">
          <button class="ghost-btn" id="asBlank">空白镜头</button>
          <button class="btn primary" id="asGenerate">✨ AI 自动生成场景</button>
        </div>
      </div>`;
  }

  function viewEdit(shot) {
    return `
      <div class="modal">
        <div class="modal-head">
          <h2>➕ 添加镜头 · 确认内容</h2>
          <button class="icon-btn" id="asClose">✕</button>
        </div>
        <div class="modal-body">
          <label class="field"><span>标题</span>
            <input data-asf="title" value="${esc(shot.title)}" /></label>
          <div class="grid-2">
            <label class="field"><span>场景</span><textarea data-asf="scene" rows="2">${esc(shot.scene)}</textarea></label>
            <label class="field"><span>动作 / 镜头运动</span><textarea data-asf="action" rows="2">${esc(shot.action)}</textarea></label>
            <label class="field"><span>情绪</span><input data-asf="emotion" value="${esc(shot.emotion)}" /></label>
            <label class="field"><span>时长(秒)</span><input data-asf="duration" type="number" min="4" max="10" value="${shot.duration || 10}" /></label>
          </div>
          <div class="field">
            <span>出场角色</span>
            <div class="char-chips">
              ${chars.map(c => `
                <button type="button" class="chip ${(shot.characters || []).includes(c.name) ? 'on' : ''}"
                  data-char="${esc(c.name)}">${esc(c.name)}</button>`).join('')}
            </div>
          </div>
          <div class="field">
            <span>对白</span>
            <div class="dialogues" id="asDialogues">
              ${(shot.dialogues || []).map(d => dialogueRow(d, chars)).join('')}
            </div>
            <button type="button" class="ghost-btn sm" id="asAddDialogue" style="margin-top:6px;align-self:flex-start">➕ 添加对白</button>
          </div>
        </div>
        <div class="modal-foot">
          <button class="ghost-btn" id="asBack">↩ 重新描述</button>
          <button class="btn primary" id="asConfirm">➕ 确认添加</button>
        </div>
      </div>`;
  }

  function bindEdit() {
    $('#asClose').onclick = close;
    $('#asBack').onclick = () => { draft = null; render(); };

    $$('.chip', mask).forEach(chip => chip.onclick = () => chip.classList.toggle('on'));
    $('#asAddDialogue').onclick = () => {
      const d = { character: (chars[0] || {}).name || '', text: '', start_offset: 2.5 };
      $('#asDialogues').insertAdjacentHTML('beforeend', dialogueRow(d, chars));
    };

    $('#asConfirm').onclick = async () => {
      const body = {
        title: $('[data-asf="title"]', mask).value,
        scene: $('[data-asf="scene"]', mask).value,
        action: $('[data-asf="action"]', mask).value,
        emotion: $('[data-asf="emotion"]', mask).value,
        duration: +$('[data-asf="duration"]', mask).value || 10,
        characters: $$('.chip.on', mask).map(c => c.dataset.char),
        dialogues: $$('.dialogue-row', mask).map(row => ({
          character: $('[data-d="character"]', row).value,
          text: $('[data-d="text"]', row).value,
          start_offset: +$('[data-d="start_offset"]', row).value,
        })).filter(d => d.text.trim()),
      };
      const btn = $('#asConfirm');
      btn.disabled = true;
      try {
        state.project = await api(`/api/projects/${p.id}/shots`, {
          method: 'POST', body: JSON.stringify(body),
        });
        close();
        renderWorkspace();
        toast('镜头已添加，prompt 已生成', 'ok');
      } catch (e) {
        btn.disabled = false;
        toast(e.message, 'err');
      }
    };
  }

  function render() {
    mask.innerHTML = draft === null ? viewInput() : viewEdit(draft);
    if (draft === null) {
      $('#asClose').onclick = close;
      $('#asBlank').onclick = () => {
        draft = { title: '新增镜头', scene: '', action: '', emotion: '自然',
                  duration: 10, characters: [], dialogues: [] };
        render();
      };
      $('#asGenerate').onclick = async () => {
        const prompt = $('#asPrompt').value.trim();
        if (prompt.length < 2) { toast('请先描述想要的镜头', 'err'); return; }
        const btn = $('#asGenerate');
        btn.disabled = true;
        btn.textContent = '⏳ AI 生成中…';
        try {
          draft = await api(`/api/projects/${p.id}/shots/generate`, {
            method: 'POST', body: JSON.stringify({ prompt }),
          });
          render();
        } catch (e) {
          btn.disabled = false;
          btn.textContent = '✨ AI 自动生成场景';
          toast(e.message, 'err');
        }
      };
      $('#asPrompt').focus();
    } else {
      bindEdit();
    }
  }

  render();
}

function bindShots() {
  const p = state.project;

  $('#addShotBtn')?.addEventListener('click', () => openAddShotModal());
  $('#genAllKfBtn')?.addEventListener('click', () => triggerJob(
    'keyframe', { scope: 'all', force: false }, '批量生成首帧关键帧已提交'
  ));

  $$('.shot-card').forEach(card => {
    const i = +card.dataset.shot;

    $$('.chip', card).forEach(chip => chip.onclick = () => chip.classList.toggle('on'));
    $$('[data-cam-preset]', card).forEach(btn => {
      btn.onclick = () => {
        const inp = $('[data-f="camera"]', card);
        if (inp) {
          inp.value = btn.dataset.camPreset;
          inp.dispatchEvent(new Event('input', { bubbles: true }));
        }
      };
    });

    // 拖拽排序：仅从手柄起拖；有未保存修改时阻止
    const dragHandle = $('[data-drag]', card);
    dragHandle?.addEventListener('mousedown', () => { card.draggable = true; });
    card.addEventListener('dragstart', e => {
      if (state.dirty) {
        e.preventDefault();
        card.draggable = false;
        toast('请先保存当前修改，再拖动排序', 'err');
        return;
      }
      card.classList.add('dragging');
      e.dataTransfer.effectAllowed = 'move';
      try { e.dataTransfer.setData('text/plain', String(i)); } catch { /* Firefox */ }
    });
    card.addEventListener('dragover', e => {
      if (!$$('.shot-card').some(c => c.classList.contains('dragging'))) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      const rect = card.getBoundingClientRect();
      const before = e.clientY < rect.top + rect.height / 2;
      card.classList.toggle('drop-before', before);
      card.classList.toggle('drop-after', !before);
    });
    card.addEventListener('dragleave', () => {
      card.classList.remove('drop-before', 'drop-after');
    });
    card.addEventListener('drop', e => {
      const draggingCard = $$('.shot-card').find(c => c.classList.contains('dragging'));
      if (!draggingCard) return;
      e.preventDefault();
      if (draggingCard === card) {
        $$('.shot-card').forEach(c => c.classList.remove('drop-before', 'drop-after', 'dragging'));
        card.draggable = false;
        return;
      }
      const from = +draggingCard.dataset.shot;
      const n = p.shots.length;
      const rect = card.getBoundingClientRect();
      const before = e.clientY < rect.top + rect.height / 2;

      const order = [...Array(n).keys()];
      order.splice(from, 1);
      let to = from < i ? i - 1 : i;
      if (!before) to += 1;
      to = Math.max(0, Math.min(n - 1, to));
      order.splice(to, 0, from);

      $$('.shot-card').forEach(c => c.classList.remove('drop-before', 'drop-after', 'dragging'));
      card.draggable = false;

      (async () => {
        try {
          state.project = await api(`/api/projects/${p.id}/shots/reorder`, {
            method: 'POST', body: JSON.stringify({ order: order.map(x => x + 1) }),
          });
          renderWorkspace();
          toast('镜头顺序已更新', 'ok');
        } catch (err) {
          toast(err.message, 'err');
          await loadProject();
        }
      })();
    });
    card.addEventListener('dragend', () => {
      card.draggable = false;
      card.classList.remove('dragging', 'drop-before', 'drop-after');
    });

    $('[data-add-dialogue]', card).onclick = () => {
      const d = { character: (p.script.characters[0] || {}).name || '', text: '', start_offset: 2.5 };
      $('.dialogues', card).insertAdjacentHTML('beforeend', dialogueRow(d, p.script.characters));
    };

    card.addEventListener('click', e => {
      if (e.target.matches('[data-del-dialogue]')) e.target.closest('.dialogue-row').remove();
    });

    $('[data-save]', card).onclick = async () => {
      const body = {
        title: $('[data-f="title"]', card).value,
        camera: ($('[data-f="camera"]', card)?.value || '').trim(),
        scene: $('[data-f="scene"]', card).value,
        action: $('[data-f="action"]', card).value,
        emotion: $('[data-f="emotion"]', card).value,
        duration: +$('[data-f="duration"]', card).value,
        characters: $$('.chip.on', card).map(c => c.dataset.char),
        dialogues: $$('.dialogue-row', card).map(row => ({
          character: $('[data-d="character"]', row).value,
          text: $('[data-d="text"]', row).value,
          start_offset: +$('[data-d="start_offset"]', row).value,
        })).filter(d => d.text.trim()),
      };
      try {
        state.project = await api(`/api/projects/${p.id}/shots/${i + 1}`, {
          method: 'PUT', body: JSON.stringify(body),
        });
        toast('镜头已保存，Seedance Prompt 已重建', 'ok');
        clearDirty();
        renderWorkspace();
      } catch (e) { toast(e.message, 'err'); }
    };

    $('[data-kf]', card)?.addEventListener('click', () => askFeedback({
      title: `🖼 ${p.shots[i].keyframe_image ? '重绘' : '生成'}镜头 ${i + 1} 首帧关键帧`,
      hint: '先出 2K 分镜静帧图确认构图与光影，满意后再生成视频可大幅提升 Seedance 稳定度。',
      placeholder: '例如：人物改为侧脸特写；背景换成雨夜霓虹；光线更温暖…（留空按分镜自动出图）',
      kind: 'keyframe',
      options: { scope: 'shot', shot: i + 1 },
      okMsg: '首帧图生成中',
    }));

    $('[data-video]', card).onclick = () => askFeedback({
      title: `🎥 ${p.shots[i].video_file ? '重新生成' : '生成'}镜头 ${i + 1} 视频`,
      hint: p.shots[i].keyframe_image
        ? '已检测到首帧图，将自动以 Seedance I2V（first_frame）+ 角色参考图模式生成，并保留历史 Take 供 A/B 对比。'
        : '反馈会追加到该镜头的视频生成 prompt；角色外观保持一致。',
      placeholder: '例如：镜头再拉近一些；动作慢一点；人物表情再激动…',
      kind: 'video',
      options: { scope: 'shot', shot: i + 1, force: !!p.shots[i].video_file, generate_audio: true },
      okMsg: '视频生成中',
    });

    $('[data-video-mute]', card)?.addEventListener('click', () => askFeedback({
      title: `🔇 生成镜头 ${i + 1} 静音视频`,
      hint: '关闭 Seedance 原生音频（generate_audio=false），适合后期使用外挂配音或纯 BGM。',
      placeholder: '可选调整反馈…',
      kind: 'video',
      options: { scope: 'shot', shot: i + 1, force: true, generate_audio: false },
      okMsg: '静音视频生成中',
    }));

    $('[data-del]', card).onclick = async () => {
      if (!await confirmBox('删除该镜头？', '删除后后续镜头序号将前移，对应素材文件会保留在磁盘上。')) return;
      try {
        state.project = await api(`/api/projects/${p.id}/shots/${i + 1}`, { method: 'DELETE' });
        renderWorkspace();
      } catch (e) { toast(e.message, 'err'); }
    };
  });
}

// 视频片段（迷你时间轴 + 首帧预览 + Take A/B 切换 + 放大弹窗）
function viewSegments(p) {
  const ratio = (p.ratio || '16:9').replace(':', ' / ');
  const [rw, rh] = ratio.split('/').map(Number);
  const cols = rw < rh
    ? 'repeat(auto-fill, minmax(240px, 1fr))'
    : 'repeat(auto-fill, minmax(320px, 1fr))';
  const totalSec = (p.shots || []).reduce((acc, s) => acc + (+s.duration || 6), 0);
  return `
    <div class="panel-title" style="padding:0 2px">
      <h3>🎥 视频片段 <span class="muted" style="font-weight:400;font-size:13px">（共 ${p.shots.length} 镜 · 预计 ${totalSec}s）</span></h3>
      <button class="btn primary sm" id="genAllSeg">🎥 全部生成片段</button>
    </div>
    <div class="timeline-strip">
      ${p.shots.map((s, i) => `
        <div class="tl-item ${s.video_file ? 'done' : s.keyframe_image ? 'kf' : ''}" data-scroll-seg="${i}" title="点击定位镜头 ${i + 1}">
          <div class="tl-head"><span>#${i + 1}</span><span>${s.duration || 6}s</span></div>
          <div class="tl-title">${esc(s.title || '未命名')}</div>
        </div>`).join('')}
    </div>
    <div class="seg-grid" style="--shot-ratio:${ratio};grid-template-columns:${cols}">
      ${p.shots.map((s, i) => {
        const takes = s.takes || [];
        const activeIdx = typeof s.active_take === 'number' ? s.active_take : (takes.length - 1);
        return `
        <div class="seg-card" id="segCard_${i}">
          <div class="seg-media">
            ${s.video_file
              ? `<video controls preload="metadata" playsinline src="${s.video_file}#t=0.1" data-seg-zoom="${esc(s.video_file)}" data-seg-title="镜头 ${i + 1} · ${esc(s.title)}"></video>
                 <button class="seg-zoom-btn" data-seg-zoom="${esc(s.video_file)}" data-seg-title="镜头 ${i + 1} · ${esc(s.title)}" title="放大观看">⤢</button>`
              : s.keyframe_image
                ? `<img src="${s.keyframe_image}" alt="首帧" style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:.85" data-preview="${s.keyframe_image}" data-name="镜头 ${i + 1} 首帧" />
                   <span class="kf-tag">✓ 首帧已就绪 · 待出视频</span>`
                : `<div class="seg-empty"><span style="font-size:32px">🎞</span><span>镜头 ${i + 1} 尚未生成</span></div>`}
          </div>
          <div class="seg-meta">
            <h5><span title="镜头 ${i + 1} · ${esc(s.title)}">镜头 ${i + 1} · ${esc(s.title)}</span>${shotBadge(s.status)}</h5>
            <div class="seg-desc">${esc(s.camera ? `[${s.camera}] ` : '')}${esc(s.scene || s.action || '点击生成该分镜视频片段')}</div>
            ${takes.length > 1 ? `
              <div class="take-bar">
                ${takes.map((tk, ti) => `
                  <button class="take-pill ${ti === activeIdx ? 'on' : ''}" data-pick-take="${i}:${ti}" title="${esc(tk.via || '')}">
                    Take ${ti + 1}${tk.via ? ` · ${esc(tk.via)}` : ''}
                  </button>`).join('')}
              </div>` : ''}
            <div class="seg-actions">
              <button class="ghost-btn sm" data-seg-gen="${i}" data-force="${s.video_file ? 1 : 0}">
                ${s.video_file ? '🔄 再抽一版' : '🎬 生成'}</button>
            </div>
          </div>
        </div>`;
      }).join('')}
    </div>`;
}

function openVideoLightbox(url, title) {
  let m = $('#segLightbox');
  if (!m) {
    m = document.createElement('div');
    m.id = 'segLightbox';
    m.className = 'modal-mask';
    m.innerHTML = `<div class="vid-modal-box">
      <div class="modal-head" style="padding:0 4px 10px"><h2 id="segLbTitle" style="font-size:15px"></h2><button class="icon-btn" id="segLbClose">✕</button></div>
      <video id="segLbVid" controls autoplay></video>
    </div>`;
    document.body.appendChild(m);
    const close = () => { $('#segLbVid').pause(); m.hidden = true; };
    $('#segLbClose').onclick = close;
    m.onclick = e => { if (e.target === m) close(); };
  }
  $('#segLbTitle').textContent = title || '视频预览';
  $('#segLbVid').src = url;
  m.hidden = false;
}

$('#view').addEventListener('click', e => {
  if (!state.project) return;
  if (e.target.id === 'genAllSeg') askFeedback({
    title: '🎥 全部视频片段',
    hint: '反馈会追加到每一个镜头的生成 prompt；已存在的片段也会按反馈重生成。',
    placeholder: '例如：整体色调再暖一点；镜头都放慢一些（留空则只补齐缺失片段）',
    kind: 'video',
    okMsg: '全部片段任务已提交',
  });
  const tlBtn = e.target.closest('[data-scroll-seg]');
  if (tlBtn) {
    $(`#segCard_${tlBtn.dataset.scrollSeg}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    return;
  }
  const takeBtn = e.target.closest('[data-pick-take]');
  if (takeBtn) {
    const [si, ti] = takeBtn.dataset.pickTake.split(':').map(Number);
    api(`/api/projects/${state.project.id}/shots/${si + 1}/select_take`, {
      method: 'POST', body: JSON.stringify({ take_index: ti }),
    }).then(proj => {
      state.project = proj;
      renderWorkspace();
      toast(`已切换到镜头 ${si + 1} · Take ${ti + 1}`, 'ok');
    }).catch(err => toast(err.message, 'err'));
    return;
  }
  const zb = e.target.closest('.seg-zoom-btn');
  if (zb) {
    openVideoLightbox(zb.dataset.segZoom, zb.dataset.segTitle);
    return;
  }
  const b = e.target.closest('[data-seg-gen]');
  if (b) askFeedback({
    title: `🎥 镜头 ${+b.dataset.segGen + 1} 视频`,
    hint: '反馈会追加到该镜头的视频生成 prompt。',
    placeholder: '例如：镜头再拉近；改成雨夜；动作再激烈一点…',
    kind: 'video',
    options: { scope: 'shot', shot: +b.dataset.segGen + 1, force: b.dataset.force === '1' },
    okMsg: '片段任务已提交',
  });
});

$('#view').addEventListener('dblclick', e => {
  const v = e.target.closest('.seg-media video[data-seg-zoom]');
  if (v) {
    v.pause();
    openVideoLightbox(v.dataset.segZoom, v.dataset.segTitle);
  }
});

// 成片
function viewFinal(p) {
  return `
    <div class="panel-title" style="padding:0 2px"><h3>🏆 最终成片</h3></div>
    ${p.final_video
      ? `<video class="final-video" controls src="${p.final_video}#t=0.1"></video>
         <p class="muted" style="margin-top:14px">📁 ${esc(p.final_video)}</p>`
      : `<div class="final-empty">
           <div class="big">🎬</div>
           <p class="muted" style="margin-bottom:20px">还没有成片。所有片段就绪后即可合成（片头片尾 + 转场；可在剧本页上传自备 BGM）。</p>
           <button class="btn primary" id="btnCompose" style="margin-right:10px">🎞 合成成片</button>
           <button class="btn violet" id="btnComposeAll">⚡ 补齐缺失并合成</button>
         </div>`}`;
}

$('#view').addEventListener('click', e => {
  if (!state.project) return;
  if (e.target.id === 'btnCompose') triggerJob('compose', {}, '合成任务已提交');
  if (e.target.id === 'btnComposeAll') triggerJob('run_remaining', {}, '自动流程已启动');
});

// ── 日志抽屉 ─────────────────────────────────────────
$('#logToggle').onclick = () => openLogDrawer();
$('#logClose').onclick = () => $('#logDrawer').classList.remove('open');

function openLogDrawer(jobId) {
  $('#logDrawer').classList.add('open');
  if (jobId) state.logTab = jobId;
  renderLogTabs();
}

function renderLogTabs() {
  const recent = [...state.jobs.values()].reverse().slice(0, 12);
  if (!state.logTab && recent[0]) state.logTab = recent[0].id;
  $('#logTabs').innerHTML = recent.map(j => `
    <button class="log-tab ${j.id === state.logTab ? 'active' : ''}" data-job="${j.id}">
      ${j.status === 'running' ? '🟡' : j.status === 'done' ? '🟢' : j.status === 'error' ? '🔴' : '⚪'}
      ${esc(j.title.slice(0, 12))}</button>`).join('');
  $$('#logTabs .log-tab').forEach(t => t.onclick = () => selectLogTab(t.dataset.job));
  selectLogTab(state.logTab, true);
}

async function selectLogTab(jobId, keepScroll) {
  if (!jobId) return;
  state.logTab = jobId;
  $$('#logTabs .log-tab').forEach(t => t.classList.toggle('active', t.dataset.job === jobId));
  let lines = state.jobLogs.get(jobId);
  if (!lines || lines.length < 50) {
    try {
      const full = await api(`/api/jobs/${jobId}`);
      lines = full.logs;
      state.jobLogs.set(jobId, lines);
    } catch { lines = lines || []; }
  }
  const body = $('#logBody');
  const job = state.jobs.get(jobId);
  let errBar = $('#logErrBar');
  if (job && job.status === 'error') {
    if (!errBar) {
      errBar = document.createElement('div');
      errBar.id = 'logErrBar';
      errBar.className = 'log-err-bar';
      body.parentNode.insertBefore(errBar, body);
    }
    errBar.innerHTML = `
      <div class="log-err-msg">❌ ${esc(job.error || '任务执行失败')}</div>
      <div class="log-err-acts">
        ${job.can_retry ? `<button class="btn primary sm" id="logRetryBtn">🔄 一键重试该任务</button>` : ''}
        <button class="ghost-btn sm" id="logCopyErrBtn">📋 复制错误</button>
      </div>`;
    const rb = $('#logRetryBtn');
    if (rb) rb.onclick = () => retryJob(job.id);
    $('#logCopyErrBtn').onclick = () => {
      navigator.clipboard?.writeText(job.error || '').then(() => toast('已复制错误信息', 'ok'));
    };
  } else if (errBar) {
    errBar.remove();
  }
  const stick = body.scrollHeight - body.scrollTop - body.clientHeight < 80;
  body.innerHTML = lines.map(l =>
    `<div class="log-line"><span class="t">${new Date(l.t * 1000).toLocaleTimeString('zh-CN')}</span>${esc(l.msg)}</div>`
  ).join('');
  if (stick || !keepScroll) body.scrollTop = body.scrollHeight;
}

function appendLogLine(line) {
  const body = $('#logBody');
  const stick = body.scrollHeight - body.scrollTop - body.clientHeight < 80;
  body.insertAdjacentHTML('beforeend',
    `<div class="log-line"><span class="t">${new Date(line.t * 1000).toLocaleTimeString('zh-CN')}</span>${esc(line.msg)}</div>`);
  if (stick) body.scrollTop = body.scrollHeight;
}

// ── 启动 ─────────────────────────────────────────────
api('/api/jobs').then(js => {
  js.forEach(j => state.jobs.set(j.id, j));
  updateWorkerPill();
  if (!state.project) renderHomeJobsBar();
});
connectSSE();
hashRoute();
