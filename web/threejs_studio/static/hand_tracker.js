/**
 * AI 摄像头手势隔空控物模块（按需加载 MediaPipe Hands）。
 * 识别三种手势：
 * - open（张掌）：移动 3D 发光力场球并推开附近物体
 * - pinch（拇指+食指捏合）：隔空抓取并拖拽/甩飞 3D 物体
 * - fist（握拳）：在手心位置召唤黑洞引力漩涡
 */
export class HandTracker {
  constructor({ videoEl, canvasEl, badgeEl, onHandUpdate }) {
    this.videoEl = videoEl;
    this.canvasEl = canvasEl;
    this.badgeEl = badgeEl;
    this.onHandUpdate = onHandUpdate;
    this.active = false;
    this.stream = null;
    this.hands = null;
    this.rafId = null;
    this._busy = false;
  }

  async _loadMediaPipe() {
    if (window.Hands) return;
    await new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = "https://cdn.jsdelivr.net/npm/@mediapipe/hands@0.4.1675469240/hands.js";
      s.crossOrigin = "anonymous";
      s.onload = resolve;
      s.onerror = () => reject(new Error("无法加载 MediaPipe Hands CDN"));
      document.head.appendChild(s);
    });
  }

  async start() {
    if (this.active) return;
    this.badgeEl.textContent = "正在加载 MediaPipe 手势模型...";
    await this._loadMediaPipe();

    this.stream = await navigator.mediaDevices.getUserMedia({
      video: { width: 320, height: 240, facingMode: "user" },
      audio: false,
    });
    this.videoEl.srcObject = this.stream;
    await this.videoEl.play();

    this.hands = new window.Hands({
      locateFile: (file) => `https://cdn.jsdelivr.net/npm/@mediapipe/hands@0.4.1675469240/${file}`,
    });
    this.hands.setOptions({
      maxNumHands: 1,
      modelComplexity: 0,
      minDetectionConfidence: 0.65,
      minTrackingConfidence: 0.6,
    });
    this.hands.onResults((results) => this._handleResults(results));

    this.active = true;
    this.badgeEl.textContent = "手势追踪已开启 · 请举起单手";
    this._loop();
  }

  stop() {
    this.active = false;
    if (this.rafId) cancelAnimationFrame(this.rafId);
    this.rafId = null;
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    this.videoEl.srcObject = null;
    this.onHandUpdate({ visible: false, gesture: "none", x: 0, y: 0, z: 0 });
  }

  async _loop() {
    if (!this.active) return;
    if (!this._busy && this.videoEl.readyState >= 2) {
      this._busy = true;
      try {
        await this.hands.send({ image: this.videoEl });
      } catch {
        // 忽略单帧错误
      } finally {
        this._busy = false;
      }
    }
    this.rafId = requestAnimationFrame(() => this._loop());
  }

  _handleResults(results) {
    const ctx = this.canvasEl.getContext("2d");
    this.canvasEl.width = this.videoEl.videoWidth || 320;
    this.canvasEl.height = this.videoEl.videoHeight || 240;
    ctx.clearRect(0, 0, this.canvasEl.width, this.canvasEl.height);

    const lm = results.multiHandLandmarks?.[0];
    if (!lm) {
      this.badgeEl.textContent = "未检测到手部";
      this.onHandUpdate({ visible: false, gesture: "none", x: 0, y: 0, z: 0 });
      return;
    }

    // 绘制极简手部关节点
    ctx.fillStyle = "#38bdf8";
    for (const pt of lm) {
      ctx.beginPath();
      ctx.arc(pt.x * this.canvasEl.width, pt.y * this.canvasEl.height, 3, 0, Math.PI * 2);
      ctx.fill();
    }

    const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y, (a.z - b.z) * 0.5);
    const pinchDist = dist(lm[4], lm[8]);
    // 判断四指是否弯曲（指尖靠近掌心 lm[0]）
    const curled = [8, 12, 16, 20].filter((i) => dist(lm[i], lm[0]) < dist(lm[i - 2], lm[0]) * 1.05).length;

    let gesture = "open";
    let label = "✋ 张掌 · 发光力场推力";
    if (curled >= 3) {
      gesture = "fist";
      label = "✊ 握拳 · 黑洞引力漩涡";
    } else if (pinchDist < 0.075) {
      gesture = "pinch";
      label = "🤏 捏合 · 隔空抓取物体";
    }
    this.badgeEl.textContent = label;

    // 映射掌心坐标（镜像 X，Y 翻转到 3D 空间）
    const palm = lm[9];
    const worldX = (0.5 - palm.x) * 14;
    const worldY = Math.max(0.8, (1 - palm.y) * 9.5);
    const worldZ = Math.max(-5, Math.min(5, -palm.z * 26));
    this.onHandUpdate({ visible: true, gesture, x: worldX, y: worldY, z: worldZ });
  }
}
