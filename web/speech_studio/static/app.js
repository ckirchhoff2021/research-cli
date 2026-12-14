const state = {
  voices: [],
  selectedVoiceId: "",
  cloneRefBlob: null,
  cloneRefName: "",
  cloneAudioRel: "",
  sttBlob: null,
  sttFileName: "",
  lastSttAudioRel: "",
  ttsModel: "cosyvoice3",
  aiStyle: "podcast",
  aiLength: "medium",
  aiStyles: [],
  history: [],
};

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function toast(msg, isErr = false) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.toggle("err", isErr);
  el.classList.remove("hidden");
  clearTimeout(window._t);
  window._t = setTimeout(() => el.classList.add("hidden"), 3400);
}

async function api(url, opts = {}) {
  const isForm = opts.body instanceof FormData;
  const headers = isForm ? (opts.headers || {}) : { "Content-Type": "application/json", ...(opts.headers || {}) };
  const res = await fetch(url, { ...opts, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `请求失败 (${res.status})`);
  return data;
}

// ── 麦克风录音器（优先浏览器 MediaRecorder，WKWebView 受限时自动降级为本机直录）──
function createMicRecorder({ btnEl, textEl, timerEl, idleLabel, onRecorded, onServerRecorded }) {
  let recorder = null;
  let stream = null;
  let chunks = [];
  let timer = null;
  let sec = 0;
  let mode = null; // "browser" | "native"

  function startTimer() {
    sec = 0;
    btnEl.classList.add("recording");
    textEl.textContent = "录音中… 点击停止";
    timerEl.textContent = "00:00";
    timerEl.classList.remove("hidden");
    timer = setInterval(() => {
      sec++;
      const m = String(Math.floor(sec / 60)).padStart(2, "0");
      const s = String(sec % 60).padStart(2, "0");
      timerEl.textContent = `${m}:${s}`;
    }, 1000);
  }

  function resetUI() {
    clearInterval(timer);
    btnEl.classList.remove("recording");
    textEl.textContent = idleLabel;
    timerEl.classList.add("hidden");
    mode = null;
  }

  async function toggle() {
    if (mode === "browser" && recorder && recorder.state === "recording") {
      recorder.stop();
      return;
    }
    if (mode === "native") {
      try {
        const res = await api("/api/mic/stop", { method: "POST" });
        resetUI();
        if (onServerRecorded) onServerRecorded(res);
      } catch (e) {
        resetUI();
        toast(e.message, true);
      }
      return;
    }

    // 1. 尝试浏览器原生 getUserMedia
    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
          ? "audio/webm;codecs=opus"
          : (MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "");
        recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
        chunks = [];
        recorder.ondataavailable = (e) => { if (e.data.size > 0) chunks.push(e.data); };
        recorder.onstop = () => {
          resetUI();
          stream.getTracks().forEach((t) => t.stop());
          const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
          const ext = (recorder.mimeType || "").includes("mp4") ? "m4a" : "webm";
          onRecorded(blob, `mic_${Date.now()}.${ext}`);
        };
        mode = "browser";
        recorder.start();
        startTimer();
        return;
      } catch (e) {
        // 浏览器/WKWebView 禁止时自动降级到本机直录
      }
    }

    // 2. 自动降级：调用后端本机 Mac 麦克风直录
    try {
      await api("/api/mic/start", { method: "POST" });
      mode = "native";
      startTimer();
      toast("🎙 已启用本机麦克风直录，说完后点击停止");
    } catch (err) {
      resetUI();
      toast(err.message, true);
    }
  }

  btnEl.onclick = toggle;
}

// ── 模型部署状态轮询 ─────────────────────────────────────────
async function refreshServices() {
  try {
    const res = await api("/api/services/status");
    if (res.ai_styles && !state.aiStyles.length) {
      state.aiStyles = res.ai_styles;
      renderAiStyles();
    }
    const stt = res.stt;
    const tts = res.tts;

    $("sttDot").className = `dot ${stt.state}`;
    const sttLoaded = stt.health?.payload?.loaded;
    $("sttSub").textContent =
      stt.state === "running"
        ? (sttLoaded ? "常驻 GPU 就绪 · :8101" : "服务在线（待加载）")
        : stt.state === "starting"
          ? "正在加载 SenseVoiceSmall…"
          : "未部署 · .venv-tts";
    $("btnSttStart").classList.toggle("hidden", stt.state !== "stopped");
    $("btnSttStop").classList.toggle("hidden", !stt.managed);

    $("ttsDot").className = `dot ${tts.state}`;
    const loadedModels = tts.health?.payload?.loaded_models || [];
    $("ttsSub").textContent =
      tts.state === "running"
        ? (loadedModels.length ? `已常驻: ${loadedModels.join(", ")}` : "服务在线（首次调用加载）")
        : tts.state === "starting"
          ? "正在加载 CosyVoice3…"
          : "未部署 · .venv-cosyvoice";
    $("btnTtsStart").classList.toggle("hidden", tts.state !== "stopped");
    $("btnTtsStop").classList.toggle("hidden", !tts.managed);
    $("btnPreloadCv2").classList.toggle("hidden", tts.state !== "running" || loadedModels.includes("cosyvoice2"));
    $("btnPreloadCv3").classList.toggle("hidden", tts.state !== "running" || loadedModels.includes("cosyvoice3"));

    $("sttLogBox").textContent = (stt.logs || []).join("\n") || "暂无日志";
    $("ttsLogBox").textContent = (tts.logs || []).join("\n") || "暂无日志";
  } catch (e) {
    // ignore transient errors
  }
}

// ── 音色库 ───────────────────────────────────────────────────
async function loadVoices() {
  const res = await api("/api/voices");
  state.voices = res.voices || [];
  if (!state.selectedVoiceId && state.voices.length) {
    state.selectedVoiceId = state.voices[0].id;
  }
  renderVoices();
}

function renderVoices() {
  $("voiceCount").textContent = `${state.voices.length} 个音色`;
  const sel = state.voices.find((v) => v.id === state.selectedVoiceId);
  $("selectedVoiceBadge").textContent = sel
    ? `当前音色：${sel.name}`
    : (state.cloneRefBlob || state.cloneAudioRel ? "当前音色：临时参考音" : "未选择复刻音色");

  const list = $("voiceList");
  if (!state.voices.length) {
    list.innerHTML = `<div class="muted" style="padding:12px 2px">暂无已保存音色，可在上方录制 5 秒人声并保存复用</div>`;
    return;
  }
  list.innerHTML = state.voices
    .map((v) => `
      <div class="voice-item ${v.id === state.selectedVoiceId ? "active" : ""}" data-vid="${v.id}">
        <div class="vi-top">
          <span class="vi-name">🎙 ${esc(v.name)}</span>
          <button class="btn sm danger btn-del-voice" data-vid="${v.id}">删除</button>
        </div>
        <div class="vi-text" title="${esc(v.ref_text)}">「${esc(v.ref_text)}」</div>
        <audio controls preload="metadata" src="${v.audio_url}"></audio>
      </div>`)
    .join("");

  list.querySelectorAll("audio").forEach((a) => a.addEventListener("click", (e) => e.stopPropagation()));
  list.querySelectorAll(".voice-item").forEach((el) => {
    el.onclick = () => {
      state.selectedVoiceId = el.dataset.vid;
      renderVoices();
    };
  });
  list.querySelectorAll(".btn-del-voice").forEach((btn) => {
    btn.onclick = async (e) => {
      e.stopPropagation();
      await api(`/api/voices/${btn.dataset.vid}`, { method: "DELETE" });
      if (state.selectedVoiceId === btn.dataset.vid) state.selectedVoiceId = "";
      toast("已删除音色");
      await loadVoices();
    };
  });
}

// ── 历史记录 ─────────────────────────────────────────────────
async function loadHistory() {
  const res = await api("/api/history");
  state.history = res.items || [];
  renderHistory();
}

function renderHistory() {
  $("historyCount").textContent = `${state.history.length} 条记录`;
  const list = $("historyList");
  if (!state.history.length) {
    list.innerHTML = `<div class="muted" style="padding:10px 2px">还没有合成记录，输入文本并点击上方按钮即可生成</div>`;
    return;
  }
  list.innerHTML = state.history
    .map((h) => `
      <div class="hist-item">
        <div class="hi-head">
          <span><b>${esc(h.voice_name)}</b> · <span class="muted">${esc(h.model)} · ${h.duration_sec}s（耗时 ${h.elapsed_sec}s）</span></span>
          <div style="display:flex;gap:6px">
            <a class="btn sm" href="${h.audio_url}" download>⬇ 下载</a>
            <button class="btn sm danger btn-del-hist" data-id="${h.id}">✕</button>
          </div>
        </div>
        <div class="hi-text">${esc(h.text)}</div>
        <audio controls preload="metadata" src="${h.audio_url}"></audio>
      </div>`)
    .join("");

  list.querySelectorAll(".btn-del-hist").forEach((btn) => {
    btn.onclick = async () => {
      await api(`/api/history/${btn.dataset.id}`, { method: "DELETE" });
      await loadHistory();
    };
  });
}

function renderAiStyles() {
  $("aiStyleChips").innerHTML = state.aiStyles
    .map((s) => `<button class="chip ${s.id === state.aiStyle ? "active" : ""}" data-style="${s.id}" title="${esc(s.desc)}">${s.label}</button>`)
    .join("");
  $("aiStyleChips").querySelectorAll(".chip").forEach((btn) => {
    btn.onclick = () => {
      state.aiStyle = btn.dataset.style;
      renderAiStyles();
    };
  });
}

// ── 事件绑定 ─────────────────────────────────────────────────
function bind() {
  // 主 Tab 切换
  document.querySelectorAll(".main-tab").forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll(".main-tab").forEach((b) => b.classList.toggle("active", b === btn));
      $("tab-clone").classList.toggle("hidden", btn.dataset.tab !== "clone");
      $("tab-stt").classList.toggle("hidden", btn.dataset.tab !== "stt");
    };
  });

  // 模型部署按钮
  $("btnSttStart").onclick = async () => {
    try {
      await api("/api/services/stt/start", { method: "POST", body: JSON.stringify({}) });
      toast("正在后台部署 SenseVoiceSmall 常驻服务…");
      refreshServices();
    } catch (e) {
      toast(`STT 部署失败：${e.message}`, true);
    }
  };
  $("btnSttStop").onclick = async () => {
    try {
      await api("/api/services/stt/stop", { method: "POST" });
      toast("已停止 SenseVoice STT 服务");
      refreshServices();
    } catch (e) {
      toast(e.message, true);
    }
  };
  $("btnTtsStart").onclick = async () => {
    try {
      await api("/api/services/tts/start", { method: "POST", body: JSON.stringify({ preload: state.ttsModel }) });
      toast(`正在后台部署 CosyVoice 常驻服务（预加载 ${state.ttsModel}）…`);
      refreshServices();
    } catch (e) {
      toast(`TTS 部署失败：${e.message}`, true);
    }
  };
  $("btnTtsStop").onclick = async () => {
    try {
      await api("/api/services/tts/stop", { method: "POST" });
      toast("已停止 CosyVoice TTS 服务");
      refreshServices();
    } catch (e) {
      toast(e.message, true);
    }
  };
  $("btnPreloadCv2").onclick = async () => {
    toast("正在预加载 CosyVoice2 常驻内存…");
    await api("/api/services/tts/load", { method: "POST", body: JSON.stringify({ model: "cosyvoice2" }) });
    toast("✅ CosyVoice2 已常驻 GPU 内存");
    refreshServices();
  };
  $("btnPreloadCv3").onclick = async () => {
    toast("正在预加载 CosyVoice3 常驻内存…");
    await api("/api/services/tts/load", { method: "POST", body: JSON.stringify({ model: "cosyvoice3" }) });
    toast("✅ CosyVoice3 已常驻 GPU 内存");
    refreshServices();
  };

  $("btnLogs").onclick = () => { $("logsModal").classList.remove("hidden"); refreshServices(); };
  $("btnCloseLogs").onclick = () => $("logsModal").classList.add("hidden");

  // 声音复刻麦克风 & 上传
  function setCloneRefFile(blob, name) {
    state.cloneRefBlob = blob;
    state.cloneRefName = name;
    state.cloneAudioRel = "";
    state.selectedVoiceId = "";
    $("cloneRefAudio").src = URL.createObjectURL(blob);
    $("cloneRefPreview").classList.remove("hidden");
    renderVoices();
    toast(`已载入参考音频：${name}`);
  }

  createMicRecorder({
    btnEl: $("cloneMicBtn"),
    textEl: $("cloneMicText"),
    timerEl: $("cloneRecTimer"),
    idleLabel: "点击麦克风录音",
    onRecorded: setCloneRefFile,
    onServerRecorded: async (res) => {
      const resp = await fetch(res.audio_url);
      const blob = await resp.blob();
      state.cloneRefBlob = blob;
      state.cloneRefName = res.filename;
      state.cloneAudioRel = res.audio_rel;
      state.selectedVoiceId = "";
      $("cloneRefAudio").src = res.audio_url;
      $("cloneRefPreview").classList.remove("hidden");
      renderVoices();
      toast(`✅ 录音完成：${res.filename}`);
    },
  });

  const cdz = $("cloneDropzone"), cfi = $("cloneFileInp");
  cdz.onclick = () => cfi.click();
  cdz.ondragover = (e) => { e.preventDefault(); cdz.classList.add("dragover"); };
  cdz.ondragleave = () => cdz.classList.remove("dragover");
  cdz.ondrop = (e) => {
    e.preventDefault(); cdz.classList.remove("dragover");
    const f = e.dataTransfer.files?.[0];
    if (f) setCloneRefFile(f, f.name);
  };
  cfi.onchange = (e) => {
    const f = e.target.files?.[0];
    if (f) setCloneRefFile(f, f.name);
    cfi.value = "";
  };

  // SenseVoice 自动识别参考文本
  $("btnAutoRefText").onclick = async () => {
    if (!state.cloneRefBlob) return toast("请先录制或上传参考音频", true);
    const btn = $("btnAutoRefText");
    btn.textContent = "⏳ 识别中…";
    try {
      const fd = new FormData();
      fd.append("file", state.cloneRefBlob, state.cloneRefName || "ref.webm");
      fd.append("language", "auto");
      fd.append("use_itn", "true");
      const res = await api("/api/stt/transcribe", { method: "POST", body: fd });
      $("cloneRefText").value = res.text || "";
      state.cloneAudioRel = res.audio_rel;
      toast(`✅ 识别完成（${res.elapsed_sec}s）`);
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.textContent = "✨ SenseVoice 自动识别";
    }
  };

  // 保存为复刻音色
  $("btnSaveVoice").onclick = async () => {
    const name = $("voiceNameInp").value.trim();
    const refText = $("cloneRefText").value.trim();
    if (!name) return toast("请先填写音色名称", true);
    if (!refText) return toast("请填写或自动识别参考文本", true);
    const fd = new FormData();
    fd.append("name", name);
    fd.append("ref_text", refText);
    if (state.cloneAudioRel) fd.append("audio_rel", state.cloneAudioRel);
    else if (state.cloneRefBlob) fd.append("file", state.cloneRefBlob, state.cloneRefName || "ref.webm");
    else return toast("请先录制或上传参考音频", true);

    try {
      const res = await api("/api/voices", { method: "POST", body: fd });
      state.selectedVoiceId = res.voice.id;
      $("voiceNameInp").value = "";
      await loadVoices();
      toast(`✅ 已保存复刻音色「${res.voice.name}」`);
    } catch (e) {
      toast(e.message, true);
    }
  };

  // TTS 模型 / 语速 / AI 长度
  $("ttsModelSeg").querySelectorAll("button").forEach((b) => {
    b.onclick = () => {
      state.ttsModel = b.dataset.model;
      $("ttsModelSeg").querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
    };
  });
  $("ttsSpeed").oninput = (e) => ($("speedVal").textContent = `${Number(e.target.value).toFixed(2)}x`);
  $("aiLenSeg").querySelectorAll("button").forEach((b) => {
    b.onclick = () => {
      state.aiLength = b.dataset.len;
      $("aiLenSeg").querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
    };
  });
  $("synthText").oninput = (e) => ($("textCharCount").textContent = `${e.target.value.length} 字`);

  // AI 创作文案
  $("btnAiWrite").onclick = async () => {
    const topic = $("aiTopic").value.trim();
    if (topic.length < 2) return toast("请先输入创作主题", true);
    const btn = $("btnAiWrite");
    btn.disabled = true; btn.textContent = "⏳ 创作中…";
    try {
      const res = await api("/api/ai/write", {
        method: "POST",
        body: JSON.stringify({ topic, style: state.aiStyle, length: state.aiLength }),
      });
      $("synthText").value = res.text;
      $("textCharCount").textContent = `${res.text.length} 字`;
      toast("✨ AI 口播文案已生成，可直接点击下方合成语音");
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false; btn.textContent = "✨ AI 生成文本";
    }
  };

  // 执行声音复刻合成
  $("btnSynthesize").onclick = async () => {
    const text = $("synthText").value.trim();
    if (!text) return toast("请先输入待合成文本", true);
    const btn = $("btnSynthesize");
    btn.disabled = true; btn.textContent = `⏳ ${state.ttsModel} 合成中…`;
    try {
      // 如果未保存为音色但有临时录音，先自动上传到 uploads 拿 audio_rel
      let audioRel = state.cloneAudioRel;
      if (!state.selectedVoiceId && !audioRel && state.cloneRefBlob) {
        const fd = new FormData();
        fd.append("name", `临时音色_${Date.now().toString().slice(-4)}`);
        fd.append("ref_text", $("cloneRefText").value.trim() || "参考音频");
        fd.append("file", state.cloneRefBlob, state.cloneRefName || "ref.webm");
        const saved = await api("/api/voices", { method: "POST", body: fd });
        state.selectedVoiceId = saved.voice.id;
        await loadVoices();
      }
      const res = await api("/api/tts/synthesize", {
        method: "POST",
        body: JSON.stringify({
          model: state.ttsModel,
          text,
          voice_id: state.selectedVoiceId,
          audio_rel: audioRel,
          ref_text: $("cloneRefText").value.trim(),
          speed: Number($("ttsSpeed").value),
          lang_code: $("ttsLang").value,
        }),
      });
      const it = res.item;
      $("latestStage").classList.remove("hidden");
      $("latestStage").innerHTML = `
        <div class="hi-head">
          <span>✅ 最新成品：<b>${esc(it.voice_name)}</b> · ${esc(it.model)} · 时长 ${it.duration_sec}s（耗时 ${it.elapsed_sec}s）</span>
          <a class="btn sm primary" href="${it.audio_url}" download>⬇ 下载 WAV</a>
        </div>
        <audio controls autoplay src="${it.audio_url}"></audio>`;
      await loadHistory();
      toast(`🎉 合成完成（耗时 ${it.elapsed_sec}s）`);
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false; btn.textContent = "🔊 用复刻音色生成语音";
    }
  };

  // ── Tab 2：STT 麦克风 & 上传 ───────────────────────────────
  function setSttFile(blob, name) {
    state.sttBlob = blob;
    state.sttFileName = name;
    $("sttAudioPlayer").src = URL.createObjectURL(blob);
    $("sttAudioWrap").classList.remove("hidden");
    toast(`已载入待转写音频：${name}`);
  }

  createMicRecorder({
    btnEl: $("sttMicBtn"),
    textEl: $("sttMicText"),
    timerEl: $("sttRecTimer"),
    idleLabel: "按住或点击开始麦克风录音",
    onRecorded: setSttFile,
    onServerRecorded: async (res) => {
      const resp = await fetch(res.audio_url);
      const blob = await resp.blob();
      state.sttBlob = blob;
      state.sttFileName = res.filename;
      state.lastSttAudioRel = res.audio_rel;
      $("sttAudioPlayer").src = res.audio_url;
      $("sttAudioWrap").classList.remove("hidden");
      toast(`✅ 录音完成：${res.filename}，点击「立即转写」即可识别`);
    },
  });

  const sdz = $("sttDropzone"), sfi = $("sttFileInp");
  sdz.onclick = () => sfi.click();
  sdz.ondragover = (e) => { e.preventDefault(); sdz.classList.add("dragover"); };
  sdz.ondragleave = () => sdz.classList.remove("dragover");
  sdz.ondrop = (e) => {
    e.preventDefault(); sdz.classList.remove("dragover");
    const f = e.dataTransfer.files?.[0];
    if (f) setSttFile(f, f.name);
  };
  sfi.onchange = (e) => {
    const f = e.target.files?.[0];
    if (f) setSttFile(f, f.name);
    sfi.value = "";
  };

  $("btnTranscribe").onclick = async () => {
    if (!state.sttBlob) return toast("请先录音或上传音频文件", true);
    const btn = $("btnTranscribe");
    btn.disabled = true; btn.textContent = "⏳ SenseVoice 识别中…";
    try {
      const fd = new FormData();
      fd.append("file", state.sttBlob, state.sttFileName || "audio.webm");
      fd.append("language", $("sttLang").value);
      fd.append("use_itn", $("sttItn").value === "1" ? "true" : "false");
      const res = await api("/api/stt/transcribe", { method: "POST", body: fd });
      $("sttResultText").value = res.text || "";
      state.lastSttAudioRel = res.audio_rel;
      $("sttBadges").innerHTML = `
        <span class="stt-badge">语种: ${esc(res.language)}</span>
        <span class="stt-badge">情绪: ${esc(res.emotion)}</span>
        <span class="stt-badge">事件: ${esc(res.event)}</span>
        <span class="stt-badge">⚡ ${res.elapsed_sec}s</span>`;
      toast(`✅ 转写完成（${res.elapsed_sec}s）`);
    } catch (e) {
      toast(e.message, true);
    } finally {
      btn.disabled = false; btn.textContent = "⚡ 立即转写";
    }
  };

  $("btnCopyStt").onclick = () => {
    navigator.clipboard?.writeText($("sttResultText").value || "").then(() => toast("已复制转写文字"));
  };
  $("btnUseAsRef").onclick = () => {
    const txt = $("sttResultText").value.trim();
    if (!state.lastSttAudioRel || !txt) return toast("请先完成一次语音转写", true);
    state.cloneAudioRel = state.lastSttAudioRel;
    state.cloneRefBlob = state.sttBlob;
    state.cloneRefName = state.sttFileName;
    state.selectedVoiceId = "";
    $("cloneRefText").value = txt;
    $("cloneRefAudio").src = `/media/${state.lastSttAudioRel}`;
    $("cloneRefPreview").classList.remove("hidden");
    document.querySelector('.main-tab[data-tab="clone"]').click();
    renderVoices();
    toast("✅ 已将转写音频与文字填入声音复刻面板，起个名即可保存");
  };
  $("btnSendToSynth").onclick = () => {
    const txt = $("sttResultText").value.trim();
    if (!txt) return toast("转写内容为空", true);
    $("synthText").value = txt;
    $("textCharCount").textContent = `${txt.length} 字`;
    document.querySelector('.main-tab[data-tab="clone"]').click();
    toast("已填入待合成文本");
  };
}

(async function init() {
  bind();
  await Promise.all([refreshServices(), loadVoices(), loadHistory()]);
  setInterval(refreshServices, 5000);
})();
