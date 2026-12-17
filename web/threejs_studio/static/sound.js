/**
 * 轻量级 Web Audio API 物理音效 + 内置电音节拍合成器（无需外部音频文件）。
 */
export class SoundEngine {
  constructor() {
    this.enabled = true;
    this.ctx = null;
    this.lastHitTime = 0;
    this.beatTimer = null;
    this.beatStep = 0;
    this.beatRunning = false;
  }

  _ensureCtx() {
    if (!this.enabled) return null;
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      this.ctx = new AudioCtx();
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  playCollision(speed = 2.0, material = "matte") {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const now = ctx.currentTime;
    if (now - this.lastHitTime < 0.032) return;
    this.lastHitTime = now;

    const intensity = Math.min(1, Math.max(0.08, (speed - 1.1) / 14));
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();

    const baseFreq =
      material === "metal" ? 560 :
      material === "glass" ? 980 :
      material === "rubber" ? 210 :
      material === "neon" ? 440 : 280;

    osc.type = material === "metal" || material === "glass" ? "triangle" : "sine";
    osc.frequency.setValueAtTime(baseFreq * (0.85 + Math.random() * 0.35), now);
    osc.frequency.exponentialRampToValueAtTime(Math.max(60, baseFreq * 0.45), now + 0.09);

    gain.gain.setValueAtTime(intensity * 0.16, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.11);

    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.12);
  }

  playCannon() {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(165, now);
    osc.frequency.exponentialRampToValueAtTime(36, now + 0.22);
    gain.gain.setValueAtTime(0.28, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.24);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.25);
  }

  playBlaster() {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    const startF = 520 + Math.random() * 260;
    osc.frequency.setValueAtTime(startF, now);
    osc.frequency.exponentialRampToValueAtTime(180, now + 0.07);
    gain.gain.setValueAtTime(0.11, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.08);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.085);
  }

  playShockwave() {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sawtooth";
    osc.frequency.setValueAtTime(220, now);
    osc.frequency.exponentialRampToValueAtTime(42, now + 0.38);
    gain.gain.setValueAtTime(0.2, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.4);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.42);
  }

  playPop() {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(340, now);
    osc.frequency.exponentialRampToValueAtTime(680, now + 0.07);
    gain.gain.setValueAtTime(0.14, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.08);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.09);
  }

  playVictory() {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const notes = [523.25, 659.25, 783.99, 1046.5];
    notes.forEach((freq, i) => {
      const now = ctx.currentTime + i * 0.09;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(freq, now);
      gain.gain.setValueAtTime(0.18, now);
      gain.gain.exponentialRampToValueAtTime(0.001, now + 0.28);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.3);
    });
  }

  // ── 内置 122 BPM 赛博电音节拍器 ─────────────────────
  startBeat(onBeat) {
    if (this.beatRunning) return;
    this.beatRunning = true;
    this.beatStep = 0;
    const bassNotes = [110, 110, 130.81, 146.83, 110, 164.81, 146.83, 130.81];
    const stepMs = 245; // ~122 BPM eighth-note groove

    const tick = () => {
      if (!this.beatRunning) return;
      const step = this.beatStep++;
      const isKick = step % 2 === 0;
      const isHeavy = step % 4 === 0;

      const ctx = this._ensureCtx();
      if (ctx) {
        const now = ctx.currentTime;
        if (isKick) {
          const kOsc = ctx.createOscillator();
          const kGain = ctx.createGain();
          kOsc.type = "sine";
          kOsc.frequency.setValueAtTime(isHeavy ? 140 : 115, now);
          kOsc.frequency.exponentialRampToValueAtTime(42, now + 0.14);
          kGain.gain.setValueAtTime(isHeavy ? 0.24 : 0.16, now);
          kGain.gain.exponentialRampToValueAtTime(0.001, now + 0.16);
          kOsc.connect(kGain);
          kGain.connect(ctx.destination);
          kOsc.start(now);
          kOsc.stop(now + 0.17);
        }
        // Synth bass pluck
        const bOsc = ctx.createOscillator();
        const bGain = ctx.createGain();
        bOsc.type = "sawtooth";
        bOsc.frequency.setValueAtTime(bassNotes[step % bassNotes.length], now);
        bGain.gain.setValueAtTime(0.055, now);
        bGain.gain.exponentialRampToValueAtTime(0.001, now + 0.18);
        bOsc.connect(bGain);
        bGain.connect(ctx.destination);
        bOsc.start(now);
        bOsc.stop(now + 0.19);
      }

      if (onBeat) {
        onBeat({ isKick, isHeavy, step, energy: isHeavy ? 1.0 : isKick ? 0.65 : 0.3 });
      }
      this.beatTimer = setTimeout(tick, stepMs);
    };
    tick();
  }

  stopBeat() {
    this.beatRunning = false;
    if (this.beatTimer) {
      clearTimeout(this.beatTimer);
      this.beatTimer = null;
    }
  }
}
