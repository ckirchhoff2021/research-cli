/* =========================================================
 * English Studio · 前端逻辑
 * 首页统计 / SRS 闪卡 / 四款游戏 / 拼读微课 / AI 记忆魔法
 * ========================================================= */
"use strict";

/* ---------------- 工具 ---------------- */
const $  = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const DAY = 86400000;
const GOAL = 20;                       // 每日复习目标（张）
const NEW_PER_SESSION = 10;            // 每组新学单词上限

function shuffle(a){ a = a.slice(); for(let i = a.length - 1; i > 0; i--){ const j = Math.floor(Math.random()*(i+1)); [a[i],a[j]]=[a[j],a[i]]; } return a; }
function sample(a, n){ return shuffle(a).slice(0, n); }
function esc(s){ return String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
function pad2(n){ return String(n).padStart(2,"0"); }
function dstr(d){ return `${d.getFullYear()}-${pad2(d.getMonth()+1)}-${pad2(d.getDate())}`; }
const now = new Date();
const TODAY = dstr(now);
const YESTERDAY = dstr(new Date(now.getTime() - DAY));

const WORD_OF = {};
DECKS.forEach(d => d.words.forEach(w => { WORD_OF[w.w] = w; }));
const TOTAL_WORDS = DECKS.reduce((n, d) => n + d.words.length, 0);

/* ---------------- 本地存档 ---------------- */
const STORE_KEY = "english_studio_v1";
function defaultStore(){
  return {
    words: {},                 // word -> {s:0新/1学习/2掌握, e:ease, iv:间隔天, due:ts, reps, lapses}
    xp: 0,
    streak: { last: "", count: 0 },
    heat: {},                  // "YYYY-MM-DD" -> 学习动作数
    day: { date: "", reviewed: 0, known: 0 },
    settings: { deck: DECKS[0].id, gameDeck: DECKS[0].id, storyDeck: DECKS[0].id, quizDeck: DECKS[0].id },
  };
}
let store;
try { store = Object.assign(defaultStore(), JSON.parse(localStorage.getItem(STORE_KEY) || "{}")); }
catch { store = defaultStore(); }
// 补全缺失字段
store.settings = Object.assign(defaultStore().settings, store.settings || {});
if(!store.day) store.day = { date: "", reviewed: 0, known: 0 };
function save(){ try { localStorage.setItem(STORE_KEY, JSON.stringify(store)); } catch {} }

function rec(w){
  if(!store.words[w]) store.words[w] = { s:0, e:2.5, iv:0, due:0, reps:0, lapses:0 };
  return store.words[w];
}

/* 打卡 & 经验 */
function touchStreak(){
  if(store.streak.last !== TODAY){
    store.streak.count = (store.streak.last === YESTERDAY) ? store.streak.count + 1 : 1;
    store.streak.last = TODAY;
  }
  store.heat[TODAY] = (store.heat[TODAY] || 0) + 1;
}
function addXP(n){ store.xp += n; renderPills(); }
function ensureDay(){
  if(store.day.date !== TODAY) store.day = { date: TODAY, reviewed: 0, known: 0 };
}

/* ---------------- 发音 / 音效 / 提示 ---------------- */
let enVoice = null;
function pickVoice(){
  const vs = speechSynthesis.getVoices();
  enVoice = vs.find(v => v.lang === "en-US") || vs.find(v => v.lang && v.lang.startsWith("en")) || null;
}
if("speechSynthesis" in window){ pickVoice(); speechSynthesis.onvoiceschanged = pickVoice; }
function speak(text, rate = 0.85){
  if(!("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "en-US"; u.rate = rate;
  if(enVoice) u.voice = enVoice;
  speechSynthesis.speak(u);
}

let AC = null;
function blip(ok){
  try{
    AC = AC || new (window.AudioContext || window.webkitAudioContext)();
    const o = AC.createOscillator(), g = AC.createGain();
    o.type = "triangle";
    o.frequency.value = ok ? 880 : 200;
    g.gain.value = 0.05;
    o.connect(g); g.connect(AC.destination);
    o.start();
    g.gain.exponentialRampToValueAtTime(0.0001, AC.currentTime + 0.2);
    o.stop(AC.currentTime + 0.22);
  }catch {}
}

let toastTimer = null;
function toast(msg, ms = 2200){
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), ms);
}

function confetti(n = 46){
  const colors = ["#5b5bd6","#9b6de0","#ef6f9e","#f4a83c","#34b58a","#4a90e2"];
  for(let i = 0; i < n; i++){
    const el = document.createElement("div");
    el.className = "confetti";
    el.style.left = (Math.random()*100) + "vw";
    el.style.background = colors[i % colors.length];
    el.style.width = el.style.height = (7 + Math.random()*7) + "px";
    const dur = 2.2 + Math.random()*2;
    el.style.animationDuration = dur + "s";
    document.body.appendChild(el);
    setTimeout(() => el.remove(), dur*1000 + 300);
  }
}

/* ---------------- SRS 评分 ----------------
 * g=2 认识 / g=1 模糊 / g=0 不认识 */
function grade(word, g){
  const r = rec(word), t = Date.now();
  ensureDay();
  if(g === 2){
    r.reps++;
    r.e = Math.min(3.0, r.e + 0.05);
    r.iv = (r.iv === 0) ? 1 : Math.min(60, Math.max(r.iv + 1, Math.round(r.iv * r.e)));
    r.s = (r.reps >= 3) ? 2 : 1;
    r.due = t + r.iv * DAY;
    addXP(10);
    store.day.known++;
  } else if(g === 1){
    r.e = Math.max(1.4, r.e - 0.15);
    r.iv = (r.iv > 1) ? Math.max(1, Math.round(r.iv / 2)) : 1;
    r.s = 1;
    r.due = t + r.iv * DAY;
    addXP(5);
  } else {
    r.lapses++; r.reps = 0; r.e = Math.max(1.3, r.e - 0.2); r.iv = 0; r.s = 1;
    r.due = t + 10 * 60 * 1000;   // 10 分钟后再见
  }
  store.day.reviewed++;
  touchStreak();
  save();
}
/* 游戏答错：标记为需要复习（今天到期），不破坏原有进度 */
function markForReview(word){
  const r = rec(word);
  if(r.s > 0) r.due = Math.min(r.due || Date.now(), Date.now());
  save();
}

/* ---------------- 词库工具 ---------------- */
const deckById = id => DECKS.find(d => d.id === id) || DECKS[0];
function deckDue(d){ return d.words.filter(w => { const r = store.words[w.w]; return r && r.s > 0 && r.due <= Date.now(); }); }
function deckNew(d){ return d.words.filter(w => !store.words[w.w] || store.words[w.w].s === 0); }
function statusClass(w){
  const r = store.words[w];
  if(!r || r.s === 0) return "new";
  return r.s === 2 ? "mastered" : "learning";
}

/* ---------------- 导航 ---------------- */
function showView(v){
  $$("nav.tabs button").forEach(b => b.classList.toggle("active", b.dataset.view === v));
  $$(".view").forEach(x => x.classList.toggle("show", x.id === "view-" + v));
  if(v === "home") renderHome();
  if(v !== "games") stopMeteor();
  if(location.hash.slice(1) !== v) history.replaceState(null, "", "#" + v);
}

function renderPills(){
  $("#xpN").textContent = store.xp;
  $("#streakN").textContent = store.streak.count;
}

/* ---------------- 首页 ---------------- */
function setRing(circle, textEl, ratio, text){
  const C = 207.3;
  circle.style.transition = "stroke-dashoffset .6s ease";
  circle.style.strokeDashoffset = String(C * (1 - Math.max(0, Math.min(1, ratio))));
  textEl.textContent = text;
}

function renderHeatmap(){
  const box = $("#heatmap");
  box.innerHTML = "";
  const end = new Date(now);
  end.setDate(end.getDate() - end.getDay());           // 本周日
  const start = new Date(end);
  start.setDate(start.getDate() - 14 * 7);
  for(let c = 0; c < 15; c++){
    const col = document.createElement("div");
    col.className = "heat-col";
    for(let r = 0; r < 7; r++){
      const d = new Date(start);
      d.setDate(d.getDate() + c * 7 + r);
      if(d > now){ const blank = document.createElement("div"); blank.className = "heat-cell"; blank.style.visibility = "hidden"; col.appendChild(blank); continue; }
      const n = store.heat[dstr(d)] || 0;
      const cell = document.createElement("div");
      cell.className = "heat-cell " + (n >= 10 ? "l4" : n >= 6 ? "l3" : n >= 3 ? "l2" : n >= 1 ? "l1" : "");
      cell.title = `${dstr(d)}：${n} 次学习`;
      col.appendChild(cell);
    }
    box.appendChild(col);
  }
}

function renderHome(){
  ensureDay();
  const hour = now.getHours();
  const greet = hour < 6 ? "夜深了" : hour < 11 ? "早上好" : hour < 14 ? "中午好" : hour < 18 ? "下午好" : "晚上好";
  $("#helloTitle").textContent = `${greet}，小小单词侠！`;

  const records = Object.values(store.words);
  const learned = records.filter(r => r.s > 0).length;
  const mastered = records.filter(r => r.s === 2).length;
  $("#stLearned").textContent = learned;
  $("#stMastered").textContent = mastered;
  $("#stStreak").textContent = store.streak.count;
  $("#stXp").textContent = store.xp;

  setRing($("#ringToday"), $("#ringTodayV"), store.day.reviewed / GOAL, `${Math.min(store.day.reviewed, GOAL)}/${GOAL}`);
  const ratio = mastered / TOTAL_WORDS;
  setRing($("#ringMaster"), $("#ringMasterV"), ratio, `${Math.round(ratio * 100)}%`);

  // 到期横幅
  let dueTotal = 0, bestDeck = null, bestN = 0;
  DECKS.forEach(d => {
    const n = deckDue(d).length;
    dueTotal += n;
    if(n > bestN){ bestN = n; bestDeck = d; }
  });
  if(dueTotal > 0){
    $("#dueEmoji").textContent = "⏰";
    $("#dueTitle").textContent = `今天有 ${dueTotal} 个单词到复习时间啦`;
    $("#dueSub").textContent = "间隔复习刚好到期，趁热打铁记得牢，只要几分钟。";
    $("#dueBtn").textContent = "开始复习 →";
    $("#dueBtn").onclick = () => {
      $("#deckSelect").value = bestDeck.id;
      store.settings.deck = bestDeck.id; save();
      startStudy();
      showView("study");
    };
  } else {
    $("#dueEmoji").textContent = "🌟";
    $("#dueTitle").textContent = "今天没有到期的复习，太棒了！";
    $("#dueSub").textContent = "可以学一组新词，或者去游戏里热热身。";
    $("#dueBtn").textContent = "学一组新词 →";
    $("#dueBtn").onclick = () => { renderStudyIntro(); showView("study"); };
  }

  renderHeatmap();
  renderDeckGrid();
  renderPills();
}

function renderDeckGrid(){
  $("#deckGrid").innerHTML = DECKS.map(d => {
    const total = d.words.length;
    const learned = d.words.filter(w => (store.words[w.w]?.s || 0) > 0).length;
    const mastered = d.words.filter(w => store.words[w.w]?.s === 2).length;
    const pct = Math.round(learned / total * 100);
    return `<button class="deck-card" data-deck="${d.id}">
      <div class="ic">${d.icon}</div>
      <h4>${esc(d.name)}</h4>
      <p>${esc(d.desc)}</p>
      <div class="meta"><span>${total} 词 · 已学 ${learned}</span><span>🏆 ${mastered}</span></div>
      <div class="bar"><i style="width:${pct}%"></i></div>
    </button>`;
  }).join("");
  $$("#deckGrid .deck-card").forEach(c => c.onclick = () => {
    const id = c.dataset.deck;
    $("#deckSelect").value = id;
    store.settings.deck = id; save();
    renderStudyIntro();
    showView("study");
  });
}

/* ---------------- 闪卡学习 ---------------- */
let S = null;   // 当前学习会话

function fillDeckSelects(){
  const opts = DECKS.map(d => `<option value="${d.id}">${d.icon} ${esc(d.name)}（${d.words.length} 词）</option>`).join("");
  ["#deckSelect", "#gameDeck", "#storyDeck", "#quizDeck"].forEach(id => { $(id).innerHTML = opts; });
  $("#deckSelect").value = store.settings.deck;
  $("#gameDeck").value = store.settings.gameDeck;
  $("#storyDeck").value = store.settings.storyDeck;
  $("#quizDeck").value = store.settings.quizDeck;
}

function renderStudyIntro(){
  S = null;
  const d = deckById($("#deckSelect").value);
  const dueN = deckDue(d).length, freshN = deckNew(d).length;
  $("#studyBar").style.width = "0";
  $("#studyStat").textContent = "准备开始";
  $("#studyArea").innerHTML = `<div class="card done-panel">
    <div class="em">🎯</div>
    <h2>准备好今天的单词挑战了吗？</h2>
    <p class="sub">${d.icon} ${esc(d.name)}：待复习 <b style="color:var(--amber)">${dueN}</b> 个 · 新学 <b style="color:var(--indigo)">${Math.min(freshN, NEW_PER_SESSION)}</b> 个，约 3-5 分钟</p>
    <button class="btn" id="startStudyBtn" style="margin-top:8px">${(dueN + freshN) ? "开始学习 →" : "换个词库吧"}</button>
  </div>`;
  const btn = $("#startStudyBtn");
  if(dueN + freshN === 0) btn.disabled = true;
  btn.onclick = startStudy;
}

function startStudy(){
  const d = deckById($("#deckSelect").value);
  const q = shuffle([...deckDue(d), ...deckNew(d).slice(0, NEW_PER_SESSION)]);
  if(q.length === 0){ renderStudyIntro(); toast("这个词库暂时没有要学的词啦 🎉"); return; }
  S = { deck: d, q: q.map(w => ({ w, fails: 0 })), pos: 0, done: 0, known: 0, total: q.length, req: 0, flipped: false };
  renderCard();
}

function renderCard(){
  const c = S.q[S.pos], w = c.w;
  S.flipped = false;
  $("#studyBar").style.width = `${Math.round(S.done / (S.total + S.req) * 100)}%`;
  $("#studyStat").textContent = `第 ${S.done + 1} 张 · 已认识 ${S.known}`;
  $("#studyArea").innerHTML = `
    <div class="flash-stage">
      <div class="flashcard" id="flashcard">
        <div class="face front">
          <div class="em">${w.emoji}</div>
          <div class="word">${esc(w.w)}</div>
          <div class="ph">${esc(w.ph)}</div>
          <div class="pos">${esc(w.pos)}</div>
          <button class="speak-btn" title="听发音">🔊</button>
          <div class="flip-hint">点击卡片翻面看答案 👆</div>
        </div>
        <div class="face back">
          <div class="word">${esc(w.w)}</div>
          <div class="zh">${esc(w.zh)}</div>
          <div class="ex">“${esc(w.ex)}”</div>
          <div class="exzh">${esc(w.exZh)}</div>
          <button class="speak-btn" title="听发音">🔊</button>
          <div class="flip-hint">大声读出来，再给自己打分吧</div>
        </div>
      </div>
    </div>
    <div class="grade-row">
      <button class="grade g0" data-g="0">😖 不认识<span class="d">10 分钟后再见</span></button>
      <button class="grade g1" data-g="1">🤔 模糊<span class="d">明天再复习</span></button>
      <button class="grade g2" data-g="2">😎 认识<span class="d">按记忆曲线安排</span></button>
    </div>`;
  const card = $("#flashcard");
  card.onclick = e => {
    if(!e.target.closest("button")){ card.classList.add("flipped"); S.flipped = true; }
  };
  $$(".speak-btn", card).forEach(b => b.onclick = e => { e.stopPropagation(); speak(w.w); });
  $$(".grade").forEach(b => b.onclick = () => doGrade(+b.dataset.g));
  setTimeout(() => speak(w.w), 300);
}

function doGrade(g){
  const c = S.q[S.pos];
  if(!S.flipped){ $("#flashcard").classList.add("flipped"); S.flipped = true; toast("先翻面对个答案，再打分哦"); return; }
  grade(c.w.w, g);
  blip(g === 2);
  S.done++;
  if(g === 2) S.known++;
  if(g === 0){
    c.fails++;
    if(c.fails < 2){ S.q.push(c); S.req++; }   // 本轮重排到队尾，最多 1 次
  }
  S.pos++;
  if(S.pos >= S.q.length) renderStudyDone();
  else renderCard();
}

function renderStudyDone(){
  $("#studyBar").style.width = "100%";
  $("#studyStat").textContent = "本组完成 🎉";
  const rate = S.known / S.done;
  if(rate >= 0.6) confetti();
  $("#studyArea").innerHTML = `<div class="card done-panel">
    <div class="em">${rate >= 0.8 ? "🏆" : rate >= 0.5 ? "🎉" : "💪"}</div>
    <h2>${rate >= 0.8 ? "太厉害啦，这一组拿下！" : rate >= 0.5 ? "完成！明天记得回来复习" : "第一次见面很正常，多复习几轮"}</h2>
    <p class="sub">共学习 ${S.done} 张 · 一眼认识 ${S.known} 张 · 获得经验奖励</p>
    <div style="margin-top:14px;display:flex;gap:10px;justify-content:center;flex-wrap:wrap">
      <button class="btn green" id="againBtn">🚀 再学一组新词</button>
      <button class="btn ghost" id="practiceBtn">🎮 去游戏巩固</button>
      <button class="btn ghost" id="homeBtn2">返回首页</button>
    </div>
  </div>`;
  $("#againBtn").onclick = startStudy;
  $("#practiceBtn").onclick = () => showView("games");
  $("#homeBtn2").onclick = () => showView("home");
  save();
}

/* ---------------- 游戏框架 ---------------- */
let G = null;            // 当前游戏状态
let curGameKey = null;

function openGame(){
  $("#gameArea").classList.remove("hidden");
  $("#gameGrid").classList.add("hidden");
  $("#gameHomeTop").classList.add("hidden");
}
function closeGame(){
  stopMeteor();
  G = null; curGameKey = null;
  $("#gameArea").classList.add("hidden");
  $("#gameArea").innerHTML = "";
  $("#gameGrid").classList.remove("hidden");
  $("#gameHomeTop").classList.remove("hidden");
}
function gameShell(hudHTML, bodyHTML){
  $("#gameArea").innerHTML = `
    <button class="btn ghost sm game-back" id="gameBack">← 返回游戏中心</button>
    <div class="card game-wrap">
      <div class="game-hud">${hudHTML}</div>
      ${bodyHTML}
    </div>`;
  $("#gameBack").onclick = closeGame;
}
function gameFinish(emoji, title, sub){
  stopMeteor();
  $("#gameArea").innerHTML = `<div class="card done-panel">
    <div class="em">${emoji}</div>
    <h2>${title}</h2>
    <p class="sub">${sub}</p>
    <div style="margin-top:14px;display:flex;gap:10px;justify-content:center;flex-wrap:wrap">
      <button class="btn green" id="replayBtn">🔁 再玩一次</button>
      <button class="btn ghost" id="backGamesBtn">换个游戏</button>
    </div>
  </div>`;
  $("#replayBtn").onclick = () => GAMES[curGameKey].start(deckById($("#gameDeck").value));
  $("#backGamesBtn").onclick = closeGame;
}

/* —— 游戏 1：看词选义 —— */
function startMeaning(deck){
  G = { kind:"meaning", deck, pool: sample(deck.words, Math.min(10, deck.words.length)), i:0, score:0, locked:false };
  renderMeaning();
}
function renderMeaning(){
  const w = G.pool[G.i];
  const opts = shuffle([w, ...sample(G.deck.words.filter(x => x.w !== w.w), 3)]);
  gameShell(
    `<span class="hud-pill">第 ${G.i + 1} / ${G.pool.length} 题</span>
     <span class="hud-pill">⭐ ${G.score}</span><div class="sp"></div>
     <button class="btn ghost sm" id="gQuit">退出</button>`,
    `<div class="quiz-emoji">${w.emoji}</div>
     <div class="quiz-word">${esc(w.w)}</div>
     <div class="quiz-ph">${esc(w.ph)} <button class="speak-btn" id="qSpeak">🔊</button></div>
     <div class="opts">
       ${opts.map(o => `<button class="opt" data-w="${esc(o.w)}">${esc(o.zh)}</button>`).join("")}
     </div>`
  );
  $("#gQuit").onclick = closeGame;
  $("#qSpeak").onclick = () => speak(w.w);
  $$(".opt").forEach(b => b.onclick = () => {
    if(G.locked) return;
    G.locked = true;
    const ok = b.dataset.w === w.w;
    b.classList.add(ok ? "correct" : "wrong");
    if(ok){ G.score++; addXP(5); blip(true); }
    else {
      markForReview(w.w); blip(false);
      const c = $(`.opt[data-w="${CSS.escape(w.w)}"]`);
      if(c) c.classList.add("correct");
    }
    setTimeout(() => {
      G.i++;
      if(G.i >= G.pool.length){
        const s = G.score;
        if(s >= 8) confetti();
        gameFinish(s >= 8 ? "🏆" : s >= 5 ? "🎉" : "💪", `答对 ${s} / ${G.pool.length} 题`, "答错的单词已经悄悄加入今日复习，等会儿去闪卡里再见一面吧。");
      } else { G.locked = false; renderMeaning(); }
    }, 950);
  });
}

/* —— 游戏 2：拼单词 —— */
function startSpell(deck){
  G = { kind:"spell", deck, pool: sample(deck.words, Math.min(8, deck.words.length)), i:0, score:0, busy:false };
  renderSpell();
}
function renderSpell(){
  const w = G.pool[G.i];
  G.bank = shuffle(w.w.split("").map((ch, i) => ({ ch, i })));
  G.picked = [];
  gameShell(
    `<span class="hud-pill">第 ${G.i + 1} / ${G.pool.length} 题</span>
     <span class="hud-pill">⭐ ${G.score}</span><div class="sp"></div>
     <button class="btn ghost sm" id="gQuit">退出</button>`,
    `<div class="quiz-emoji">${w.emoji}</div>
     <div style="text-align:center;font-size:24px;font-weight:800">${esc(w.zh)}</div>
     <div class="spell-slots" id="spellSlots"></div>
     <div style="text-align:center;margin-bottom:6px">
       <button class="btn ghost sm" id="spellHear">🔊 听一听</button>
       <button class="btn ghost sm" id="spellClear">🔄 清空</button>
     </div>
     <div class="letter-bank" id="letterBank"></div>`
  );
  $("#gQuit").onclick = closeGame;
  $("#spellHear").onclick = () => speak(w.w);
  $("#spellClear").onclick = () => { G.picked = []; paintSpell(false); };
  paintSpell();
}
function paintSpell(bad){
  const w = G.pool[G.i];
  $("#spellSlots").innerHTML = w.w.split("").map((_, idx) =>
    `<div class="slot-box ${bad ? "bad" : ""}">${esc(G.picked[idx]?.ch || "")}</div>`).join("");
  $("#letterBank").innerHTML = G.bank.map(t =>
    `<button class="letter-tile ${G.picked.some(p => p.i === t.i) ? "used" : ""}" data-i="${t.i}">${esc(t.ch)}</button>`).join("");
  $$("#letterBank .letter-tile").forEach(b => b.onclick = () => spellPick(+b.dataset.i));
}
function spellPick(i){
  if(G.busy) return;
  if(G.picked.some(p => p.i === i)) return;
  const t = G.bank.find(x => x.i === i);
  G.picked.push(t);
  if(G.picked.length === G.pool[G.i].w.length){
    const ans = G.picked.map(p => p.ch).join("");
    if(ans === G.pool[G.i].w){
      G.busy = true;
      G.score++; addXP(5);
      $("#spellSlots").innerHTML = G.pool[G.i].w.split("").map(ch => `<div class="slot-box ok">${esc(ch)}</div>`).join("");
      speak(G.pool[G.i].w); blip(true); confetti(14);
      setTimeout(spellNext, 1000);
      return;
    }
    markForReview(G.pool[G.i].w); blip(false);
    paintSpell(true);
    setTimeout(() => { G.picked = []; paintSpell(false); }, 650);
    return;
  }
  blip(true);
  paintSpell(false);
}
function spellNext(){
  G.i++;
  if(G.i >= G.pool.length){
    const s = G.score;
    gameFinish(s >= 6 ? "🧩" : "💪", `拼对 ${s} / ${G.pool.length} 个单词`, "拼错的词已经标记复习，明天再来一定更熟。");
  } else { G.busy = false; renderSpell(); }
}

/* —— 游戏 3：中英连连看 —— */
function startMatch(deck){
  const set = sample(deck.words, 6);
  G = { kind:"match", deck, set, en: shuffle(set), zh: shuffle(set), selEn:null, selZh:null, matched:0, errors:0, t0: Date.now(), lock:false, timer:null };
  renderMatch();
}
function renderMatch(){
  gameShell(
    `<span class="hud-pill">已配对 ${G.matched} / 6</span>
     <span class="hud-pill">❌ ${G.errors}</span>
     <span class="hud-pill" id="matchTime">⏱ 0s</span><div class="sp"></div>
     <button class="btn ghost sm" id="gQuit">退出</button>`,
    `<div class="match-board">
       <div class="match-col">
         ${G.en.map(w => `<button class="mchip" data-side="en" data-w="${esc(w.w)}">${w.emoji} ${esc(w.w)}</button>`).join("")}
       </div>
       <div class="match-col">
         ${G.zh.map(w => `<button class="mchip" data-side="zh" data-w="${esc(w.zh)}">${esc(w.zh)}</button>`).join("")}
       </div>
     </div>`
  );
  $("#gQuit").onclick = closeGame;
  G.timer = setInterval(() => { const el = $("#matchTime"); if(el) el.textContent = `⏱ ${Math.round((Date.now() - G.t0)/1000)}s`; }, 500);
  $$(".mchip").forEach(c => c.onclick = () => {
    if(G.lock || c.classList.contains("ok")) return;
    const side = c.dataset.side, w = c.dataset.w;
    $$(`.mchip[data-side="${side}"]`).forEach(x => x.classList.remove("sel"));
    c.classList.add("sel");
    if(side === "en"){ G.selEn = w; speak(w); } else G.selZh = w;
    if(G.selEn && G.selZh){
      G.lock = true;
      const enEl = $(`.mchip[data-side="en"][data-w="${CSS.escape(G.selEn)}"]`);
      const zhEl = $(`.mchip[data-side="zh"][data-w="${CSS.escape(G.selZh)}"]`);
      if(G.selEn === G.selZh){
        enEl.classList.add("ok"); zhEl.classList.add("ok");
        enEl.classList.remove("sel"); zhEl.classList.remove("sel");
        G.matched++; addXP(5); blip(true);
        G.selEn = G.selZh = null; G.lock = false;
        if(G.matched === 6){
          clearInterval(G.timer);
          const secs = Math.round((Date.now() - G.t0)/1000);
          addXP(20); confetti();
          setTimeout(() => gameFinish("🔗", `全部配对成功！用时 ${secs} 秒`, `失误 ${G.errors} 次，额外奖励 20 XP，眼疾手快！`), 500);
        }
      } else {
        G.errors++; markForReview(G.selEn); blip(false);
        enEl.classList.add("bad"); zhEl.classList.add("bad");
        const a = G.selEn, b = G.selZh;
        setTimeout(() => {
          const e = $(`.mchip[data-side="en"][data-w="${CSS.escape(a)}"]`);
          const z = $(`.mchip[data-side="zh"][data-w="${CSS.escape(b)}"]`);
          if(e) e.classList.remove("bad","sel");
          if(z) z.classList.remove("bad","sel");
          G.selEn = G.selZh = null; G.lock = false;
        }, 550);
      }
    }
  });
}

/* —— 游戏 4：打字流星 —— */
let meteorTimer = null;
let M = null;
function stopMeteor(){
  if(meteorTimer){ clearInterval(meteorTimer); meteorTimer = null; }
  M = null;
}
function startMeteor(deck){
  stopMeteor();
  M = { deck, meteors: [], lives: 3, score: 0, ticks: 0, nextSpawn: 12, over:false, speed:0.42 };
  $("#gameArea").classList.remove("hidden");
  $("#gameArea").innerHTML = `
    <button class="btn ghost sm game-back" id="gameBack">← 返回游戏中心</button>
    <div id="meteorZone">
      <div class="stars">${Array.from({length:22}, () => {
        const x = Math.random()*100, y = Math.random()*100, s = 1+Math.random()*2.5;
        return `<span style="left:${x}%;top:${y}%;width:${s}px;height:${s}px;opacity:${.3+Math.random()*.6}"></span>`;
      }).join("")}</div>
      <div class="meteor-hud">⭐ <span id="mScore">0</span></div>
      <div class="meteor-life" id="mLives">❤️❤️❤️</div>
      <input id="meteorInput" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="在这里打字，击碎流星！">
    </div>`;
  $("#gameBack").onclick = closeGame;
  const input = $("#meteorInput"), zone = $("#meteorZone");
  input.focus();
  zone.onclick = () => input.focus();
  input.addEventListener("input", () => {
    const v = input.value.trim().toLowerCase();
    if(!v || !M) return;
    const hit = M.meteors.find(m => m.word === v);
    if(hit){
      hit.el.classList.add("explode");
      M.meteors = M.meteors.filter(m => m !== hit);
      setTimeout(() => hit.el.remove(), 260);
      M.score += 10; addXP(5); blip(true);
      $("#mScore").textContent = M.score;
      input.value = "";
    }
  });
  meteorTimer = setInterval(meteorTick, 90);
}
function meteorSpawn(){
  const active = new Set(M.meteors.map(m => m.word));
  const pool = M.deck.words.filter(w => !active.has(w.w));
  const w = pool[Math.floor(Math.random()*pool.length)] || M.deck.words[0];
  const el = document.createElement("div");
  el.className = "meteor";
  el.textContent = w.w;
  el.style.left = (4 + Math.random()*66) + "%";
  el.style.top = "-9%";
  $("#meteorZone").appendChild(el);
  M.meteors.push({ word: w.w, el, y: -9 });
}
function meteorTick(){
  if(!M || M.over) return;
  M.ticks++;
  const spawnEvery = Math.max(13, 26 - Math.floor(M.score / 20));   // 越快越多
  if(M.ticks >= M.nextSpawn){
    meteorSpawn();
    M.nextSpawn = M.ticks + spawnEvery;
  }
  const fall = M.speed + Math.min(0.55, M.score / 1200);
  const lost = [];
  M.meteors.forEach(m => {
    m.y += fall;
    m.el.style.top = m.y + "%";
    m.el.classList.toggle("danger", m.y > 72);
    if(m.y > 102) lost.push(m);
  });
  if(lost.length){
    lost.forEach(m => { m.el.remove(); M.meteors = M.meteors.filter(x => x !== m); });
    M.lives -= lost.length; blip(false);
    $("#mLives").textContent = M.lives > 0 ? "❤️".repeat(M.lives) + "🖤".repeat(3 - M.lives) : "💥";
    if(M.lives <= 0) meteorOver();
  }
}
function meteorOver(){
  M.over = true;
  clearInterval(meteorTimer); meteorTimer = null;
  const score = M.score, deck = M.deck;
  const over = document.createElement("div");
  over.className = "meteor-over";
  over.innerHTML = `
    <div style="font-size:60px">☄️</div>
    <h2>游戏结束</h2>
    <p style="font-size:18px">本轮得分 <b>${score}</b>，${score >= 60 ? "打字速度惊人！" : score >= 30 ? "继续练习会更快！" : "多玩几次就能上手！"}</p>
    <div style="display:flex;gap:10px;margin-top:6px">
      <button class="btn green" id="mRetry">🔁 再来一局</button>
      <button class="btn ghost" style="background:#fff" id="mBack">返回</button>
    </div>`;
  $("#meteorZone").appendChild(over);
  $("#mRetry").onclick = () => startMeteor(deck);
  $("#mBack").onclick = closeGame;
}

const GAMES = {
  meaning: { start: startMeaning },
  spell:   { start: startSpell },
  match:   { start: startMatch },
  meteor:  { start: startMeteor },
};

/* ---------------- 拼读微课 ---------------- */
const mqState = {};   // 每节课的小测状态
function renderLessons(){
  $("#lessonList").innerHTML = LESSONS.map((l, i) => `
    <div class="card lesson-card" data-i="${i}">
      <div class="lesson-head">
        <div class="li">${l.icon}</div>
        <div><h3>${esc(l.title)}</h3></div>
        <div class="arrow">▾</div>
      </div>
      <div class="lesson-body">
        <div class="rule-box">${esc(l.rule)}</div>
        <div class="pair-grid">
          ${l.pairs.map(p =>
            `<button class="pair" data-w="${esc(p[0])}">${esc(p[0])}</button>
             <span style="color:var(--muted);align-self:center">→</span>
             <button class="pair" data-w="${esc(p[1])}"><b>${esc(p[1])}</b></button>`
          ).join("")}
        </div>
        <div class="tip-box">💡 ${esc(l.tip)}</div>
        <div class="miniquiz" id="mq${i}">
          <button class="btn sm pink" data-mq="${i}" style="margin-top:12px">🎧 随堂听力小测（听音选词）</button>
        </div>
      </div>
    </div>`).join("");

  $$("#lessonList .lesson-head").forEach(h => h.onclick = () => h.parentElement.classList.toggle("open"));
  $$("#lessonList .pair").forEach(b => b.onclick = () => speak(b.dataset.w));
  $$("#lessonList [data-mq]").forEach(b => b.onclick = () => startMQ(+b.dataset.mq));
}

function startMQ(i){
  const words = [...new Set(LESSONS[i].pairs.flat())];
  const rounds = Math.min(5, words.length);
  mqState[i] = { words, order: sample(words, rounds), round: 0, score: 0, locked: false };
  renderMQ(i);
}
function renderMQ(i){
  const st = mqState[i], box = $("#mq" + i);
  if(st.round >= st.order.length){
    const s = st.score;
    addXP(15);
    box.innerHTML = `<div class="rule-box" style="margin-top:12px">
      🎉 小测完成：答对 <b>${s} / ${st.order.length}</b>，+15 XP！
      <button class="btn sm pink" style="margin-left:10px" data-mq="${i}">再测一次</button>
    </div>`;
    box.querySelector("[data-mq]").onclick = () => startMQ(i);
    if(s === st.order.length) confetti(24);
    return;
  }
  const target = st.order[st.round];
  const opts = sample(st.words, Math.min(4, st.words.length));
  if(!opts.includes(target)) opts[0] = target;
  shuffle(opts);
  box.innerHTML = `
    <div class="mq-stat">🎧 第 ${st.round + 1} / ${st.order.length} 题 · 已对 ${st.score}</div>
    <div style="display:flex;align-items:center;gap:10px">
      <button class="btn sm" id="mqPlay">🔊 播放</button>
      <span style="color:var(--muted);font-size:14px">选出你听到的单词</span>
    </div>
    <div class="mq-opts">
      ${opts.map(o => `<button class="opt" data-w="${esc(o)}" style="padding:13px;font-size:19px">${esc(o)}</button>`).join("")}
    </div>`;
  const play = () => speak(target);
  $("#mqPlay").onclick = play;
  setTimeout(play, 350);
  $$(".opt", box).forEach(b => b.onclick = () => {
    if(st.locked) return;
    st.locked = true;
    const ok = b.dataset.w === target;
    b.classList.add(ok ? "correct" : "wrong");
    if(ok){ st.score++; addXP(3); blip(true); }
    else {
      blip(false);
      const c = $(`.opt[data-w="${CSS.escape(target)}"]`, box);
      if(c) c.classList.add("correct");
    }
    setTimeout(() => { st.round++; st.locked = false; renderMQ(i); }, 1000);
  });
}

/* ---------------- AI 魔法 ---------------- */
async function api(path, body){
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if(!res.ok){
    let msg = "";
    try { msg = (await res.json()).detail; } catch {}
    throw new Error(msg || ("服务暂时不可用（HTTP " + res.status + "）"));
  }
  return (await res.json()).data;
}
async function withSpin(btn, fn){
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spin">🌀</span> 生成中…`;
  try { await fn(); }
  catch(e){ toast("❌ " + e.message, 3600); }
  finally { btn.disabled = false; btn.innerHTML = old; }
}

function initAI(){
  $("#mnBtn").onclick = () => withSpin($("#mnBtn"), async () => {
    const word = $("#mnInput").value.trim().toLowerCase();
    if(!word){ toast("先输入一个单词吧 ✍️"); return; }
    const d = await api("/api/mnemonic", { word });
    addXP(5);
    $("#mnResult").innerHTML = `
      <div class="mn-grid">
        <div class="mn-item"><div class="k">🔊 发音 / 词性</div><div class="vv">
          <b style="font-size:22px;font-family:var(--hand)">${esc(d.word)}</b>
          <button class="speak-btn" id="mnSpeak" style="width:38px;height:38px;font-size:17px;margin-left:8px">🔊</button>
          <div style="color:var(--muted);margin-top:4px">${esc(d.phonetic || "")} ${esc(d.pos || "")}</div>
        </div></div>
        <div class="mn-item"><div class="k">📖 中文意思</div><div class="vv">${esc(d.zh || "—")}</div></div>
        <div class="mn-item"><div class="k">🗣️ 谐音联想</div><div class="vv">${esc(d.homophone || "—")}</div></div>
        <div class="mn-item"><div class="k">🧩 词根 / 拼写规律</div><div class="vv">${esc(d.root || "—")}</div></div>
        <div class="mn-item" style="grid-column:1/-1"><div class="k">🎬 夸张画面联想</div><div class="vv">${esc(d.image || "—")}</div></div>
        <div class="mn-item" style="grid-column:1/-1"><div class="k">✏️ 例句（点击可听）</div>
          <div class="vv" id="mnEx" style="cursor:pointer">${esc(d.example || "")}
            <div style="color:var(--muted);font-size:13.5px">${esc(d.exampleZh || "")}</div></div></div>
      </div>`;
    $("#mnSpeak").onclick = () => speak(d.word);
    if(d.example) $("#mnEx").onclick = () => speak(d.example, 0.8);
    toast("🧠 记忆法生成成功，+5 XP");
  });
  $("#mnInput").addEventListener("keydown", e => { if(e.key === "Enter") $("#mnBtn").click(); });

  /* 故事：词库 + 选词 */
  const storySel = new Set();
  function pickDefaultStory(){
    storySel.clear();
    const d = deckById($("#storyDeck").value);
    sample([...deckDue(d), ...deckNew(d)], 6).forEach(w => storySel.add(w.w));
  }
  function renderStoryChips(){
    const d = deckById($("#storyDeck").value);
    $("#storyChips").innerHTML = d.words.map(w =>
      `<button class="wordchip ${statusClass(w.w)} ${storySel.has(w.w) ? "on" : ""}" data-w="${esc(w.w)}">
         ${w.emoji} ${esc(w.w)} <span class="ck">${storySel.has(w.w) ? "✓" : ""}</span></button>`).join("");
    $$("#storyChips .wordchip").forEach(c => c.onclick = () => {
      const w = c.dataset.w;
      if(storySel.has(w)) storySel.delete(w);
      else { if(storySel.size >= 10){ toast("最多选 10 个词哦"); return; } storySel.add(w); }
      renderStoryChips();
    });
  }
  pickDefaultStory();
  renderStoryChips();
  $("#storyDeck").onchange = () => { store.settings.storyDeck = $("#storyDeck").value; save(); pickDefaultStory(); renderStoryChips(); };
  $("#storyPick").onclick = () => {
    storySel.clear();
    sample(deckById($("#storyDeck").value).words, 6).forEach(w => storySel.add(w.w));
    renderStoryChips();
  };
  $("#storyBtn").onclick = () => withSpin($("#storyBtn"), async () => {
    if(storySel.size < 2){ toast("至少选 2 个单词才能编故事"); return; }
    const d = await api("/api/story", { words: [...storySel], level: "A1" });
    addXP(10);
    $("#storyResult").innerHTML = `
      <div class="story-title">📖 ${esc(d.title || "My Story")}
        <button class="speak-btn" id="stTitleSpeak" style="width:38px;height:38px;font-size:16px">🔊</button>
      </div>
      ${(d.lines || []).map(l => `
        <div class="story-line">
          <div class="en">${esc(l.en)}</div>
          <div class="zh">${esc(l.zh || "")}</div>
        </div>`).join("")}`;
    $("#stTitleSpeak").onclick = () => speak(d.title, 0.8);
    $$("#storyResult .story-line").forEach(el => el.onclick = () => speak(el.querySelector(".en").textContent, 0.8));
    toast("📖 故事写好了，点句子可以听发音");
  });

  /* AI 测验 */
  $("#quizDeck").onchange = () => { store.settings.quizDeck = $("#quizDeck").value; save(); };
  $("#quizBtn").onclick = () => withSpin($("#quizBtn"), async () => {
    const d = deckById($("#quizDeck").value);
    const qs = await api("/api/quiz", { words: d.words.map(w => w.w) });
    if(!Array.isArray(qs) || !qs.length) throw new Error("AI 没有返回有效题目，再试一次");
    const answers = new Array(qs.length).fill(null);
    const paint = () => {
      const done = answers.every(a => a !== null);
        const score = answers.filter((a, i) => a === Number(qs[i].answer)).length;
      $("#quizResult").innerHTML = qs.map((q, i) => `
        <div class="ai-q">
          <div class="qt">${i + 1}. ${esc(q.q)}</div>
          ${(q.options || []).map((o, j) => {
            let cls = "ai-opt";
            if(answers[i] !== null){
              if(j === Number(q.answer)) cls += " ok";
              else if(j === answers[i]) cls += " no";
            }
            return `<button class="${cls}" data-i="${i}" data-j="${j}" ${answers[i] !== null ? "disabled" : ""}>${esc(o)}</button>`;
          }).join("")}
          ${answers[i] !== null ? `<div class="ai-why">💡 ${esc(q.why || "")}</div>` : ""}
        </div>`).join("") +
        (done
          ? `<div class="card done-panel" style="padding:26px"><div class="em">${score >= 4 ? "🏆" : "📝"}</div>
             <h2>测验完成：答对 ${score} / ${qs.length} 题</h2>
             <p class="sub">${score >= 4 ? "太棒了，这些词已经是你的啦！" : "错的题可以到闪卡里再巩固一下。"}</p></div>`
          : "");
      $$("#quizResult .ai-opt").forEach(b => b.onclick = () => {
        const i = +b.dataset.i, j = +b.dataset.j;
        if(answers[i] !== null) return;
        answers[i] = j;
        if(j === Number(qs[i].answer)){ addXP(4); blip(true); } else blip(false);
        paint();
      });
    };
    paint();
    toast("🪄 测验已生成，加油！");
  });
}

/* ---------------- 全局事件 & 初始化 ---------------- */
function bindGlobal(){
  $$("nav.tabs button").forEach(b => b.onclick = () => showView(b.dataset.view));

  $("#deckSelect").onchange = () => { store.settings.deck = $("#deckSelect").value; save(); renderStudyIntro(); };
  $("#gameDeck").onchange = () => { store.settings.gameDeck = $("#gameDeck").value; save(); };

  $$("#gameGrid .game-card").forEach(c => c.onclick = () => {
    curGameKey = c.dataset.game;
    openGame();
    GAMES[curGameKey].start(deckById($("#gameDeck").value));
  });

  // 拼写游戏的物理键盘支持
  window.addEventListener("keydown", e => {
    if(!G || G.kind !== "spell") return;
    if(!$("#view-games").classList.contains("show")) return;
    if(/^[a-zA-Z]$/.test(e.key)){
      const ch = e.key.toLowerCase();
      const t = G.bank.find(x => x.ch === ch && !G.picked.some(p => p.i === x.i));
      if(t) spellPick(t.i);
    } else if(e.key === "Backspace"){
      G.picked.pop();
      paintSpell(false);
    }
  });
}

fillDeckSelects();
renderPills();
renderStudyIntro();
renderLessons();
initAI();
bindGlobal();
renderHome();
if(location.hash){
  const h = location.hash.slice(1);
  if($(`nav.tabs button[data-view="${h}"]`)) showView(h);
}
window.addEventListener("hashchange", () => {
  const h = location.hash.slice(1) || "home";
  const cur = $("nav.tabs button.active")?.dataset.view;
  if(h !== cur && $(`nav.tabs button[data-view="${h}"]`)) showView(h);
});
