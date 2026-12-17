/* EchoMate — 全离线本地语音伙伴前端逻辑 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const state = {
    engines: {},
    personas: [],
    voices: [],
    sessions: [],
    activePersonaId: "bedtime_story",
    activeSession: null,
    orbMode: "idle", // idle | listening | thinking | speaking
    isRecording: false,
    useNativeMic: false,
    isBusy: false,
    spaceHeld: false,
    activeLogKey: "stt",
    playingMsgId: null,
    // Voice clone modal state
    cloneBlob: null,
    cloneRecorder: null,
    cloneRecording: false,
  };

  // ── Web Audio & Recorder refs ──
  let mediaRecorder = null;
  let audioChunks = [];
  let micStream = null;
  let audioCtx = null;
  let micAnalyser = null;
  let playAnalyser = null;
  let playSourceConnected = false;

  const voicePlayer = $("#voicePlayer");
  const previewPlayer = $("#previewPlayer");

  const EMOTION_MAP = {
    HAPPY: "😊 开心",
    SAD: "😢 低落",
    ANGRY: "😠 激动",
    NEUTRAL: "🙂 平和",
    FEARFUL: "😨 紧张",
    DISGUSTED: "😒 无奈",
    SURPRISED: "😮 惊讶",
    neutral: "🙂 平和",
  };

  // ── Toast 通知 ──
  function toast(msg, type = "info", duration = 3200) {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    $("#toastContainer").appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(-6px)";
      el.style.transition = "all 0.25s ease";
      setTimeout(() => el.remove(), 260);
    }, duration);
  }

  async function api(url, opts = {}) {
    const resp = await fetch(url, opts);
    let data = null;
    try {
      data = await resp.json();
    } catch {
      data = { detail: await resp.text() };
    }
    if (!resp.ok) {
      throw new Error(data?.detail || data?.error || `请求失败 (${resp.status})`);
    }
    return data;
  }

  // ── 1. 动态声波光球 Canvas 渲染 ──
  const orbCanvas = $("#orbCanvas");
  const ctx = orbCanvas.getContext("2d");
  let orbPhase = 0;

  function ensureAudioContext() {
    if (!audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) audioCtx = new AC();
    }
    if (audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }
    return audioCtx;
  }

  function connectPlayerAnalyser() {
    if (playSourceConnected) return;
    const ac = ensureAudioContext();
    if (!ac) return;
    try {
      const src = ac.createMediaElementSource(voicePlayer);
      playAnalyser = ac.createAnalyser();
      playAnalyser.fftSize = 128;
      src.connect(playAnalyser);
      playAnalyser.connect(ac.destination);
      playSourceConnected = true;
    } catch {
      // Ignore if already connected or unsupported
    }
  }

  function getAudioEnergy() {
    const analyser =
      state.orbMode === "listening"
        ? micAnalyser
        : state.orbMode === "speaking"
        ? playAnalyser
        : null;
    if (!analyser) return 0;
    const buf = new Uint8Array(analyser.frequencyBinCount);
    analyser.getByteFrequencyData(buf);
    let sum = 0;
    for (let i = 0; i < buf.length; i++) sum += buf[i];
    return sum / (buf.length * 255);
  }

  function getAccentHex() {
    return getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#8b7cf6";
  }

  function renderOrb() {
    const w = orbCanvas.width;
    const h = orbCanvas.height;
    const cx = w / 2;
    const cy = h / 2;
    ctx.clearRect(0, 0, w, h);

    orbPhase += state.orbMode === "thinking" ? 0.065 : state.orbMode === "idle" ? 0.02 : 0.045;
    let energy = getAudioEnergy();
    if (state.orbMode === "listening" && !micAnalyser) {
      energy = 0.25 + 0.15 * Math.sin(orbPhase * 3.2);
    } else if (state.orbMode === "speaking" && energy < 0.02 && !voicePlayer.paused) {
      energy = 0.22 + 0.14 * Math.abs(Math.sin(orbPhase * 2.8));
    } else if (state.orbMode === "thinking") {
      energy = 0.2 + 0.08 * Math.sin(orbPhase * 2);
    }

    const baseR = 64;
    const pulseR = baseR + energy * 34 + Math.sin(orbPhase) * 4;

    let c1 = getAccentHex();
    let c2 = "#38bdf8";
    if (state.orbMode === "listening") {
      c1 = "#fb7185";
      c2 = "#fb923c";
    } else if (state.orbMode === "thinking") {
      c1 = "#818cf8";
      c2 = "#22d3ee";
    } else if (state.orbMode === "speaking") {
      c1 = "#34d399";
      c2 = "#38bdf8";
    }

    // 外层光晕
    const outerGrad = ctx.createRadialGradient(cx, cy, baseR * 0.4, cx, cy, pulseR + 48);
    outerGrad.addColorStop(0, c1 + "88");
    outerGrad.addColorStop(0.55, c2 + "33");
    outerGrad.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = outerGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, pulseR + 48, 0, Math.PI * 2);
    ctx.fill();

    // 声波环（32 段有机波形）
    const points = 48;
    ctx.save();
    ctx.beginPath();
    for (let i = 0; i <= points; i++) {
      const ang = (i / points) * Math.PI * 2;
      const wave =
        Math.sin(ang * 4 + orbPhase * 2.4) * (4 + energy * 18) +
        Math.cos(ang * 7 - orbPhase * 1.8) * (2 + energy * 10);
      const r = pulseR + wave;
      const x = cx + Math.cos(ang) * r;
      const y = cy + Math.sin(ang) * r;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.closePath();
    const coreGrad = ctx.createLinearGradient(cx - pulseR, cy - pulseR, cx + pulseR, cy + pulseR);
    coreGrad.addColorStop(0, c1);
    coreGrad.addColorStop(1, c2);
    ctx.fillStyle = coreGrad;
    ctx.globalAlpha = 0.88;
    ctx.fill();

    // 细亮描边
    ctx.strokeStyle = "rgba(255,255,255,0.42)";
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.restore();

    // 思考模式轨道粒子
    if (state.orbMode === "thinking") {
      for (let i = 0; i < 3; i++) {
        const a = orbPhase * 1.9 + (i * Math.PI * 2) / 3;
        const rx = cx + Math.cos(a) * (baseR + 34);
        const ry = cy + Math.sin(a) * (baseR + 34);
        ctx.beginPath();
        ctx.arc(rx, ry, 4.5, 0, Math.PI * 2);
        ctx.fillStyle = "#e0f2fe";
        ctx.fill();
      }
    }

    requestAnimationFrame(renderOrb);
  }

  function setOrbState(mode, statusText) {
    state.orbMode = mode;
    if (statusText) $("#orbStatusText").textContent = statusText;
  }

  // ── 2. 引擎状态管理 ──
  async function refreshEngines() {
    try {
      const data = await api("/api/engines/status");
      state.engines = data.engines || {};
      renderEngines();
      if (!$("#logsModal").classList.contains("hidden")) {
        renderLogs();
      }
    } catch {
      // ignore transient errors
    }
  }

  function renderEngines() {
    for (const key of ["stt", "llm", "tts"]) {
      const info = state.engines[key];
      const row = document.querySelector(`.engine-row[data-key="${key}"]`);
      if (!row || !info) continue;
      const dot = row.querySelector(".dot");
      const meta = row.querySelector(".engine-meta");
      const btn = row.querySelector("button");

      dot.className = `dot ${info.state}`;
      const stateText =
        info.state === "running"
          ? "已常驻就绪"
          : info.state === "starting"
          ? "加载模型中..."
          : "未启动";
      meta.textContent = `:${info.port} · ${stateText}`;

      if (info.state === "running" || info.state === "starting") {
        btn.textContent = "停止";
        btn.classList.add("stop");
      } else {
        btn.textContent = "启动";
        btn.classList.remove("stop");
      }
    }
  }

  function currentEnginePayload() {
    return {
      qwen_model: $("#qwenModelSelect").value,
      qwen_backend: "auto",
      thinking: false,
      tts_model: $("#ttsModelSelect").value,
    };
  }

  async function toggleEngine(key) {
    const info = state.engines[key];
    try {
      if (info && (info.state === "running" || info.state === "starting")) {
        await api(`/api/engines/${key}/stop`, { method: "POST" });
        toast(`已停止 ${info.title}`);
      } else {
        toast(`正在启动 ${info?.title || key}，首次加载约需 5~15 秒...`);
        await api(`/api/engines/${key}/start`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(currentEnginePayload()),
        });
      }
      await refreshEngines();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function startAllEngines() {
    try {
      toast("正在一键启动 SenseVoice + Qwen3.5 + CosyVoice 三引擎...", "info", 4200);
      await api("/api/engines/start_all", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(currentEnginePayload()),
      });
      await refreshEngines();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function renderLogs() {
    const info = state.engines[state.activeLogKey];
    const lines = info?.logs || [];
    $("#logViewer").textContent = lines.length
      ? lines.join("\n")
      : "暂无日志（引擎可能尚未由本工坊启动，或已由外部终端启动）。";
    $("#logViewer").scrollTop = $("#logViewer").scrollHeight;
  }

  // ── 3. 音色库管理 ──
  async function loadVoices(selectId = "") {
    try {
      const data = await api("/api/voices");
      state.voices = data.voices || [];
      const sel = $("#voiceSelect");
      const prev = selectId || sel.value;
      sel.innerHTML = "";
      if (!state.voices.length) {
        sel.innerHTML = `<option value="">暂无音色，请点击「录制克隆」</option>`;
        $("#voiceHint").textContent = "尚无复刻音色，点右上角录制 5 秒即可克隆";
        return;
      }
      for (const v of state.voices) {
        const opt = document.createElement("option");
        opt.value = v.id;
        opt.textContent = `🎤 ${v.name}`;
        sel.appendChild(opt);
      }
      if (prev && state.voices.some((v) => v.id === prev)) {
        sel.value = prev;
      }
      updateVoiceHint();
    } catch (err) {
      toast("加载音色库失败：" + err.message, "error");
    }
  }

  function updateVoiceHint() {
    const v = state.voices.find((x) => x.id === $("#voiceSelect").value);
    $("#voiceHint").textContent = v ? `参考原话：${v.ref_text}` : "自动复用 25_语音实验室 音色库";
  }

  // ── 4. 角色与场景管理 ──
  function getActivePersona() {
    return state.personas.find((p) => p.id === state.activePersonaId) || state.personas[0];
  }

  function applyPersonaTheme(persona) {
    if (!persona) return;
    document.documentElement.style.setProperty("--accent", persona.accent || "#8b7cf6");
    document.documentElement.style.setProperty(
      "--accent-glow",
      persona.accent_glow || "rgba(139, 124, 246, 0.35)"
    );
    $("#topbarIcon").textContent = persona.icon || "🎙️";
    $("#topbarTitle").textContent = persona.name;
    $("#topbarSub").textContent = persona.tagline || "";
    $("#orbCenterIcon").textContent = persona.icon || "🎙️";
    if (persona.speed) {
      $("#speedRange").value = String(persona.speed);
      $("#speedValue").textContent = `${Number(persona.speed).toFixed(2).replace(/0$/, "")}x`;
    }
  }

  async function loadPersonas() {
    const data = await api("/api/personas");
    state.personas = data.personas || [];
    renderPersonas();
  }

  function renderPersonas() {
    const box = $("#personaList");
    box.innerHTML = "";
    for (const p of state.personas) {
      const btn = document.createElement("button");
      btn.className = `persona-card ${p.id === state.activePersonaId ? "active" : ""}`;
      btn.innerHTML = `
        <span class="persona-icon">${p.icon || "🤖"}</span>
        <div class="persona-meta">
          <div class="persona-name">${escapeHtml(p.name)}</div>
          <div class="persona-tag">${escapeHtml(p.tagline || "")}</div>
        </div>
      `;
      btn.addEventListener("click", async () => {
        state.activePersonaId = p.id;
        applyPersonaTheme(p);
        renderPersonas();
        await createNewSession(p.id);
      });
      box.appendChild(btn);
    }
  }

  // ── 5. 会话管理 ──
  async function loadSessions() {
    const data = await api("/api/sessions");
    state.sessions = data.sessions || [];
    renderSessions();
  }

  function renderSessions() {
    const box = $("#sessionList");
    box.innerHTML = "";
    if (!state.sessions.length) {
      box.innerHTML = `<div style="font-size:11.5px;color:var(--text-dim);padding:6px;">暂无历史会话</div>`;
      return;
    }
    for (const s of state.sessions) {
      const div = document.createElement("div");
      div.className = `session-item ${state.activeSession?.id === s.id ? "active" : ""}`;
      div.innerHTML = `
        <span class="session-title">${escapeHtml(s.title)}</span>
        <button class="session-del" title="删除会话">✕</button>
      `;
      div.addEventListener("click", async (e) => {
        if (e.target.closest(".session-del")) {
          e.stopPropagation();
          await api(`/api/sessions/${s.id}`, { method: "DELETE" });
          await loadSessions();
          if (state.activeSession?.id === s.id) {
            await createNewSession(state.activePersonaId);
          }
          return;
        }
        await openSession(s.id);
      });
      box.appendChild(div);
    }
  }

  async function createNewSession(personaId) {
    const data = await api("/api/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        persona_id: personaId || state.activePersonaId,
        voice_id: $("#voiceSelect").value || "",
      }),
    });
    state.activeSession = data.session;
    state.activePersonaId = data.session.persona_id;
    applyPersonaTheme(getActivePersona());
    renderPersonas();
    renderChat();
    await loadSessions();
  }

  async function openSession(sid) {
    const data = await api(`/api/sessions/${sid}`);
    state.activeSession = data.session;
    state.activePersonaId = data.session.persona_id || "bedtime_story";
    applyPersonaTheme(getActivePersona());
    renderPersonas();
    renderChat();
    renderSessions();
  }

  // ── 6. 聊天消息与快捷选项渲染 ──
  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderChat() {
    const feed = $("#chatFeed");
    feed.innerHTML = "";
    const msgs = state.activeSession?.messages || [];
    const persona = getActivePersona();

    let latestChoices = [];
    let latestCaption = "";

    for (const m of msgs) {
      const isUser = m.role === "user";
      const row = document.createElement("div");
      row.className = `msg-row ${isUser ? "user" : "assistant"}`;

      const avatar = isUser ? "🧑" : persona?.icon || "🎙️";
      let footerHtml = "";

      if (isUser) {
        if (m.audio_url) {
          footerHtml += `<button class="audio-pill" data-play-url="${m.audio_url}" data-msg-id="${m.id}">▶ 我的语音</button>`;
        }
        if (m.emotion && EMOTION_MAP[m.emotion]) {
          footerHtml += `<span class="tag-badge">${EMOTION_MAP[m.emotion]}</span>`;
        }
        if (m.language) {
          footerHtml += `<span class="tag-badge">${escapeHtml(m.language)}</span>`;
        }
      } else {
        latestCaption = m.content || "";
        if (Array.isArray(m.choices) && m.choices.length) {
          latestChoices = m.choices;
        }
        const playingCls = state.playingMsgId === m.id ? "playing" : "";
        if (m.audio_url) {
          footerHtml += `<button class="audio-pill ${playingCls}" data-play-url="${m.audio_url}" data-msg-id="${m.id}">🔊 播放语音</button>`;
        } else {
          footerHtml += `<button class="audio-pill" data-speak-id="${m.id}">🎙️ 合成朗读</button>`;
        }
        const t = m.telemetry;
        if (t && (t.llm_sec || t.tts_sec || t.stt_sec)) {
          const parts = [];
          if (t.stt_sec) parts.push(`听 ${t.stt_sec}s`);
          if (t.llm_sec) parts.push(`想 ${t.llm_sec}s`);
          if (t.tts_sec) parts.push(`说 ${t.tts_sec}s`);
          footerHtml += `<span class="tag-badge">⚡ ${parts.join(" · ")}</span>`;
        }
        if (m.tts_warning) {
          footerHtml += `<span class="warn-badge">⚠ ${escapeHtml(m.tts_warning)}</span>`;
        }
      }

      const tipHtml = m.tip ? `<div class="msg-tip">💡 ${escapeHtml(m.tip)}</div>` : "";
      row.innerHTML = `
        <div class="msg-avatar">${avatar}</div>
        <div class="msg-body">
          <div class="msg-bubble">${escapeHtml(m.content)}</div>
          ${tipHtml}
          <div class="msg-footer">${footerHtml}</div>
        </div>
      `;
      feed.appendChild(row);
    }

    $("#immersiveCaption").textContent = latestCaption;
    renderQuickChoices(latestChoices);
    feed.scrollTop = feed.scrollHeight;
  }

  function renderQuickChoices(choices) {
    const bar = $("#quickChoicesBar");
    bar.innerHTML = "";
    if (!choices || !choices.length) return;
    for (const c of choices) {
      const btn = document.createElement("button");
      btn.className = "choice-chip";
      btn.textContent = c;
      btn.addEventListener("click", () => {
        if (!state.isBusy) sendMessageFlow(c);
      });
      bar.appendChild(btn);
    }
  }

  // ── 7. 音频播放控制 ──
  function playAudioUrl(url, msgId = null) {
    if (!url) return;
    connectPlayerAnalyser();
    state.playingMsgId = msgId;
    voicePlayer.src = url;
    setOrbState("speaking", "正在语音播报中...");
    voicePlayer.play().catch((err) => {
      setOrbState("idle", "就绪 · 点击音频按钮可手动播放");
      toast("浏览器拦截了自动播放，请点击消息下方「播放语音」", "info");
      console.warn(err);
    });
    renderChat();
  }

  voicePlayer.addEventListener("ended", () => {
    state.playingMsgId = null;
    if (!state.isBusy && !state.isRecording) {
      setOrbState("idle", "就绪 · 按住空格或点击下方麦克风继续说话");
    }
    renderChat();
  });

  voicePlayer.addEventListener("pause", () => {
    if (voicePlayer.ended) return;
    state.playingMsgId = null;
    if (state.orbMode === "speaking") {
      setOrbState("idle", "已暂停播报");
    }
  });

  // ── 8. 核心语音闭环：录音 -> STT -> Qwen3.5 -> CosyVoice ──
  async function startRecording() {
    if (state.isRecording || state.isBusy) return;
    voicePlayer.pause();

    // 优先使用浏览器 MediaRecorder（支持实时声波 FFT）；失败则无缝回退到本机 ffmpeg 录音
    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
      try {
        micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const ac = ensureAudioContext();
        if (ac) {
          const src = ac.createMediaStreamSource(micStream);
          micAnalyser = ac.createAnalyser();
          micAnalyser.fftSize = 128;
          src.connect(micAnalyser);
        }
        audioChunks = [];
        mediaRecorder = new MediaRecorder(micStream);
        mediaRecorder.ondataavailable = (e) => {
          if (e.data && e.data.size > 0) audioChunks.push(e.data);
        };
        mediaRecorder.onstop = async () => {
          const blob = new Blob(audioChunks, { type: mediaRecorder.mimeType || "audio/webm" });
          cleanupMicStream();
          await handleRecordedBlob(blob);
        };
        mediaRecorder.start();
        state.isRecording = true;
        state.useNativeMic = false;
        updateMicButtonUI(true);
        setOrbState("listening", "正在聆听... 松开或再次点击结束");
        return;
      } catch (err) {
        console.warn("Browser getUserMedia fallback to native mic:", err);
      }
    }

    // 兜底：macOS 本机 ffmpeg 直录
    try {
      await api("/api/mic/start", { method: "POST" });
      state.isRecording = true;
      state.useNativeMic = true;
      updateMicButtonUI(true);
      setOrbState("listening", "正在聆听（本机麦克风）... 再次点击结束");
    } catch (err) {
      toast("无法开启麦克风：" + err.message, "error");
    }
  }

  async function stopRecording() {
    if (!state.isRecording) return;
    state.isRecording = false;
    updateMicButtonUI(false);

    if (!state.useNativeMic && mediaRecorder && mediaRecorder.state !== "inactive") {
      mediaRecorder.stop();
      return;
    }

    // 停止本机直录并识别
    state.isBusy = true;
    setOrbState("thinking", "SenseVoice 正在识别语音...");
    try {
      const persona = getActivePersona();
      const lang = persona?.lang === "en" ? "auto" : "auto";
      const res = await api(`/api/mic/stop?language=${lang}`, { method: "POST" });
      if (!res.text) {
        toast("没有听清内容，请再试一次", "info");
        setOrbState("idle", "未识别到语音，请重试");
        state.isBusy = false;
        return;
      }
      state.isBusy = false;
      await sendMessageFlow(res.text, {
        user_audio_url: res.audio_url || "",
        user_emotion: res.emotion || "",
        user_language: res.language || "",
        stt_sec: res.stt_sec || 0,
      });
    } catch (err) {
      state.isBusy = false;
      setOrbState("idle", "识别失败，请检查引擎状态");
      toast(err.message, "error");
    }
  }

  function cleanupMicStream() {
    if (micStream) {
      micStream.getTracks().forEach((t) => t.stop());
      micStream = null;
    }
    micAnalyser = null;
  }

  function updateMicButtonUI(recording) {
    const btn = $("#micBtn");
    btn.classList.toggle("recording", recording);
    $("#micIcon").textContent = recording ? "⏹" : "🎙️";
    $("#micLabel").textContent = recording ? "结束并发送" : "点击说话";
  }

  async function handleRecordedBlob(blob) {
    if (!blob || blob.size < 800) {
      setOrbState("idle", "录音时间太短，请再试一次");
      return;
    }
    state.isBusy = true;
    setOrbState("thinking", "SenseVoice 正在离线识别...");
    try {
      const fd = new FormData();
      fd.append("file", blob, "speech.webm");
      fd.append("language", "auto");
      const stt = await api("/api/stt", { method: "POST", body: fd });
      if (!stt.text) {
        toast("未识别到清晰人声，请靠近麦克风再说一遍", "info");
        setOrbState("idle", "就绪 · 点击麦克风再试一次");
        state.isBusy = false;
        return;
      }
      state.isBusy = false;
      await sendMessageFlow(stt.text, {
        user_audio_url: stt.audio_url || "",
        user_emotion: stt.emotion || "",
        user_language: stt.language || "",
        stt_sec: stt.stt_sec || 0,
      });
    } catch (err) {
      state.isBusy = false;
      setOrbState("idle", "语音识别失败");
      toast(err.message, "error");
    }
  }

  async function sendMessageFlow(text, sttMeta = {}) {
    const clean = (text || "").trim();
    if (!clean || state.isBusy) return;
    if (!state.activeSession) {
      await createNewSession(state.activePersonaId);
    }

    state.isBusy = true;
    $("#sendBtn").disabled = true;
    $("#micBtn").disabled = true;

    // 乐观插入用户消息气泡，立刻反馈
    const tempUserMsg = {
      id: "tmp_" + Date.now(),
      role: "user",
      content: clean,
      audio_url: sttMeta.user_audio_url || "",
      emotion: sttMeta.user_emotion || "",
      language: sttMeta.user_language || "",
    };
    state.activeSession.messages.push(tempUserMsg);
    renderChat();

    const enableTTS = $("#toggleAutoTTS").checked;
    setOrbState(
      "thinking",
      enableTTS ? "Qwen3.5 思考中 · 随后将由 CosyVoice 语音播报..." : "Qwen3.5 本地思考中..."
    );

    try {
      const persona = getActivePersona();
      const res = await api("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: state.activeSession.id,
          text: clean,
          persona_id: state.activePersonaId,
          voice_id: $("#voiceSelect").value || "",
          tts_model: $("#ttsModelSelect").value || "cosyvoice3",
          enable_tts: enableTTS,
          speed: parseFloat($("#speedRange").value) || 1.0,
          lang_code: persona?.lang || "zh",
          user_audio_url: sttMeta.user_audio_url || "",
          user_emotion: sttMeta.user_emotion || "",
          user_language: sttMeta.user_language || "",
          stt_sec: sttMeta.stt_sec || 0,
        }),
      });

      // 用后端持久化消息替换临时消息并追加 AI 回复
      state.activeSession.messages.pop();
      state.activeSession.messages.push(res.user_message, res.assistant_message);
      state.activeSession.title = res.session_title || state.activeSession.title;
      renderChat();
      loadSessions();

      if (res.assistant_message.audio_url) {
        playAudioUrl(res.assistant_message.audio_url, res.assistant_message.id);
      } else {
        setOrbState("idle", "回复完成 · 按住空格或点击麦克风继续对话");
      }
    } catch (err) {
      state.activeSession.messages.pop();
      renderChat();
      setOrbState("idle", "请求未完成，请检查本地引擎是否已启动");
      toast(err.message, "error", 4500);
    } finally {
      state.isBusy = false;
      $("#sendBtn").disabled = false;
      $("#micBtn").disabled = false;
    }
  }

  // ── 9. 按需合成单条消息语音 ──
  async function speakMessageById(msgId) {
    const msg = (state.activeSession?.messages || []).find((m) => m.id === msgId);
    if (!msg) return;
    const persona = getActivePersona();
    setOrbState("thinking", "CosyVoice 正在复刻音色并合成语音...");
    try {
      const res = await api("/api/speak", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: msg.tts_text || msg.content,
          voice_id: $("#voiceSelect").value || "",
          tts_model: $("#ttsModelSelect").value || "cosyvoice3",
          speed: parseFloat($("#speedRange").value) || 1.0,
          lang_code: persona?.lang || "zh",
          session_id: state.activeSession?.id || "",
          message_id: msg.id,
        }),
      });
      msg.audio_url = res.audio_url;
      renderChat();
      playAudioUrl(res.audio_url, msg.id);
    } catch (err) {
      setOrbState("idle", "语音合成失败");
      toast(err.message, "error");
    }
  }

  // ── 10. 快速克隆音色弹窗逻辑 ──
  async function toggleCloneRecord() {
    const btn = $("#btnCloneRecord");
    if (state.cloneRecording && state.cloneRecorder) {
      state.cloneRecorder.stop();
      state.cloneRecording = false;
      btn.textContent = "🔴 重新录制（建议 5~8 秒）";
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks = [];
      const rec = new MediaRecorder(stream);
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.push(e.data);
      };
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        state.cloneBlob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
        const url = URL.createObjectURL(state.cloneBlob);
        $("#clonePreviewAudio").src = url;
        $("#clonePreviewBox").classList.remove("hidden");
      };
      rec.start();
      state.cloneRecorder = rec;
      state.cloneRecording = true;
      btn.textContent = "⏹ 停止录制";
    } catch (err) {
      toast("浏览器无法调用麦克风，请改用「上传音频」：" + err.message, "error");
    }
  }

  async function submitCloneVoice() {
    const name = $("#cloneName").value.trim();
    const fileInput = $("#cloneFileInput");
    const file = fileInput.files?.[0] || state.cloneBlob;
    if (!name) return toast("请输入音色名称", "error");
    if (!file) return toast("请先录制或上传一段音频", "error");

    const btn = $("#btnSubmitClone");
    btn.disabled = true;
    btn.textContent = "处理中...";
    try {
      const fd = new FormData();
      fd.append("name", name);
      fd.append("ref_text", $("#cloneRefText").value.trim());
      fd.append("file", file, file.name || `${name}.webm`);
      const res = await api("/api/voices/clone", { method: "POST", body: fd });
      toast(`音色「${res.voice.name}」克隆入库成功！`, "success");
      $("#cloneModal").classList.add("hidden");
      $("#cloneName").value = "";
      $("#cloneRefText").value = "";
      $("#cloneFileInput").value = "";
      state.cloneBlob = null;
      $("#clonePreviewBox").classList.add("hidden");
      await loadVoices(res.voice.id);
    } catch (err) {
      toast(err.message, "error", 4500);
    } finally {
      btn.disabled = false;
      btn.textContent = "保存到音色库";
    }
  }

  // ── 11. 事件绑定 ──
  function bindEvents() {
    $("#btnStartAll").addEventListener("click", startAllEngines);
    $("#engineList").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-action='toggle-engine']");
      if (btn) toggleEngine(btn.dataset.key);
    });

    $("#btnLogs").addEventListener("click", () => {
      $("#logsModal").classList.remove("hidden");
      renderLogs();
    });

    $$(".log-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        $$(".log-tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        state.activeLogKey = tab.dataset.logKey;
        renderLogs();
      });
    });

    $("#btnStopAllEngines").addEventListener("click", async () => {
      await api("/api/engines/stop_all", { method: "POST" });
      toast("已停止所有托管引擎");
      await refreshEngines();
    });

    $("#voiceSelect").addEventListener("change", updateVoiceHint);
    $("#btnPreviewVoice").addEventListener("click", () => {
      const v = state.voices.find((x) => x.id === $("#voiceSelect").value);
      if (!v) return toast("暂无可试听的音色", "info");
      previewPlayer.src = v.preview_url;
      previewPlayer.play().catch(() => {});
    });

    $("#btnOpenClone").addEventListener("click", () => $("#cloneModal").classList.remove("hidden"));
    $("#btnCloneRecord").addEventListener("click", toggleCloneRecord);
    $("#cloneFileInput").addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      state.cloneBlob = f;
      $("#clonePreviewAudio").src = URL.createObjectURL(f);
      $("#clonePreviewBox").classList.remove("hidden");
    });
    $("#btnSubmitClone").addEventListener("click", submitCloneVoice);

    $("#btnNewPersona").addEventListener("click", () => $("#personaModal").classList.remove("hidden"));
    $("#btnSavePersona").addEventListener("click", async () => {
      const name = $("#pName").value.trim();
      const prompt = $("#pPrompt").value.trim();
      if (!name || !prompt) return toast("请填写角色名称和人设提示词", "error");
      try {
        const res = await api("/api/personas", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name,
            icon: $("#pIcon").value.trim() || "🤖",
            lang: $("#pLang").value,
            accent: $("#pAccent").value,
            tagline: $("#pTagline").value.trim(),
            greeting: $("#pGreeting").value.trim(),
            system_prompt: prompt,
          }),
        });
        $("#personaModal").classList.add("hidden");
        await loadPersonas();
        state.activePersonaId = res.persona.id;
        applyPersonaTheme(res.persona);
        renderPersonas();
        await createNewSession(res.persona.id);
        toast(`已创建角色「${res.persona.name}」`, "success");
      } catch (err) {
        toast(err.message, "error");
      }
    });

    $$("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("#" + btn.dataset.closeModal).classList.add("hidden");
      });
    });

    $("#btnNewSession").addEventListener("click", () => createNewSession(state.activePersonaId));

    $("#speedRange").addEventListener("input", (e) => {
      $("#speedValue").textContent = `${Number(e.target.value).toFixed(2).replace(/0$/, "")}x`;
    });

    $("#btnImmersiveMode").addEventListener("click", () => {
      const stage = $("#mainStage");
      const active = stage.classList.toggle("immersive");
      $("#btnImmersiveMode").classList.toggle("active", active);
      $("#btnImmersiveMode").textContent = active ? "💬 返回对话" : "✨ 沉浸模式";
    });

    $("#btnExportSession").addEventListener("click", () => {
      if (!state.activeSession?.id) return;
      window.open(`/api/sessions/${state.activeSession.id}/export`, "_blank");
    });

    $("#btnToggleSidebar").addEventListener("click", () => {
      $("#sidebar").classList.toggle("open");
    });

    $("#micBtn").addEventListener("click", () => {
      if (state.isRecording) stopRecording();
      else startRecording();
    });

    $("#sendBtn").addEventListener("click", () => {
      const val = $("#textInput").value;
      if (!val.trim()) return;
      $("#textInput").value = "";
      sendMessageFlow(val);
    });

    $("#textInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        $("#sendBtn").click();
      }
    });

    // 消息区内播放 / 合成按钮事件委托
    $("#chatFeed").addEventListener("click", (e) => {
      const playBtn = e.target.closest("[data-play-url]");
      if (playBtn) {
        playAudioUrl(playBtn.dataset.playUrl, playBtn.dataset.msgId);
        return;
      }
      const speakBtn = e.target.closest("[data-speak-id]");
      if (speakBtn) {
        speakMessageById(speakBtn.dataset.speakId);
      }
    });

    // 按住空格键对讲（非输入状态下）
    window.addEventListener("keydown", (e) => {
      if (e.code !== "Space" || e.repeat) return;
      const tag = document.activeElement?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      e.preventDefault();
      state.spaceHeld = true;
      startRecording();
    });

    window.addEventListener("keyup", (e) => {
      if (e.code !== "Space" || !state.spaceHeld) return;
      state.spaceHeld = false;
      stopRecording();
    });
  }

  // ── 初始化 ──
  async function init() {
    bindEvents();
    requestAnimationFrame(renderOrb);
    await Promise.all([refreshEngines(), loadVoices(), loadPersonas(), loadSessions()]);

    if (state.sessions.length > 0) {
      await openSession(state.sessions[0].id);
    } else {
      await createNewSession(state.activePersonaId);
    }

    setInterval(refreshEngines, 2500);
  }

  init();
})();
