import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import * as CANNON from "cannon-es";
import { SoundEngine } from "./sound.js";
import { HandTracker } from "./hand_tracker.js";

// ── 主题配置 ──────────────────────────────────────────
const THEMES = {
  studio_dark: {
    bg: 0x0b1020,
    fog: 0x0b1020,
    floor: 0x151e34,
    grid1: 0x38bdf8,
    grid2: 0x1e293b,
    ambient: 0xcbd5e1,
    ambientInt: 0.75,
    dirColor: 0xffffff,
    dirInt: 1.4,
    accent1: 0x38bdf8,
    accent2: 0xa855f7,
    stars: false,
  },
  cyber_neon: {
    bg: 0x090418,
    fog: 0x090418,
    floor: 0x130b2e,
    grid1: 0xf43f5e,
    grid2: 0x3b0764,
    ambient: 0xc084fc,
    ambientInt: 0.65,
    dirColor: 0x38bdf8,
    dirInt: 1.25,
    accent1: 0xec4899,
    accent2: 0x22d3ee,
    stars: true,
  },
  deep_space: {
    bg: 0x030712,
    fog: 0x030712,
    floor: 0x0a1024,
    grid1: 0x6366f1,
    grid2: 0x111827,
    ambient: 0x94a3b8,
    ambientInt: 0.6,
    dirColor: 0xfef3c7,
    dirInt: 1.3,
    accent1: 0x38bdf8,
    accent2: 0xf59e0b,
    stars: true,
  },
  sunset_lab: {
    bg: 0x1f1224,
    fog: 0x1f1224,
    floor: 0x2a1830,
    grid1: 0xfb923c,
    grid2: 0x4c1d3d,
    ambient: 0xfde68a,
    ambientInt: 0.8,
    dirColor: 0xfdba74,
    dirInt: 1.45,
    accent1: 0xfb7185,
    accent2: 0xfacc15,
    stars: false,
  },
  pastel_day: {
    bg: 0xe2e8f0,
    fog: 0xe2e8f0,
    floor: 0xcbd5e1,
    grid1: 0x64748b,
    grid2: 0x94a3b8,
    ambient: 0xffffff,
    ambientInt: 1.15,
    dirColor: 0xfffbeb,
    dirInt: 1.35,
    accent1: 0x38bdf8,
    accent2: 0xf472b6,
    stars: false,
  },
};

const PALETTE = [
  "#38bdf8", "#f43f5e", "#facc15", "#34d399",
  "#a855f7", "#fb923c", "#f472b6", "#e2e8f0",
];

// ── 全局状态 ──────────────────────────────────────────
const state = {
  tool: "cannon",
  spawnShape: "box",
  spawnMat: "neon",
  spawnColor: "#38bdf8",
  aiMode: "scene",
  theme: "studio_dark",
  paused: false,
  bloomEnabled: true,
  recording: false,
  timeScale: 1.0,
  gravity: [0, -9.8, 0],
  currentSceneSpec: null,
  presets: [],
  ideas: [],
  attractor: { enabled: false, pos: new THREE.Vector3(0, 4.2, 0), strength: 16 },
  tornado: { enabled: false, angle: 0, pos: new THREE.Vector3(0, 0, 0) },
  musicBounce: { enabled: false, pulse: 0 },
  fx: { fireworks: false, snow: false, fire: false, trails: false, fwTimer: 0 },
  blaster: { firing: false, lastShot: 0, colorIdx: 0 },
  vortexPointer: { active: false, repel: false, pos: new THREE.Vector3(0, 2, 0) },
  hand: { visible: false, gesture: "none", pos: new THREE.Vector3(0, 3, 0), grabbed: null },
  challenge: null, // { type, title, shotsLeft, targets: [{body, startPos}], won }
};

const sound = new SoundEngine();

// ── Three.js 场景初始化 ──────────────────────────────
const viewport = document.getElementById("viewport");
const scene = new THREE.Scene();
scene.background = new THREE.Color(THEMES.studio_dark.bg);
scene.fog = new THREE.FogExp2(THEMES.studio_dark.fog, 0.018);

const camera = new THREE.PerspectiveCamera(48, window.innerWidth / window.innerHeight, 0.1, 180);
camera.position.set(0, 6.5, 14.5);

const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.15;
viewport.appendChild(renderer.domElement);

// 后期霓虹泛光（UnrealBloomPass）
const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));
const bloomPass = new UnrealBloomPass(
  new THREE.Vector2(window.innerWidth, window.innerHeight),
  0.52,
  0.45,
  0.72
);
composer.addPass(bloomPass);

// 录屏状态
let mediaRecorder = null;
let recordChunks = [];

const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.dampingFactor = 0.07;
controls.maxPolarAngle = Math.PI * 0.49;
controls.minDistance = 4;
controls.maxDistance = 42;
controls.target.set(0, 2.5, 0);
controls.update();

// 灯光
const ambientLight = new THREE.AmbientLight(0xcbd5e1, 0.75);
scene.add(ambientLight);

const dirLight = new THREE.DirectionalLight(0xffffff, 1.4);
dirLight.position.set(10, 18, 12);
dirLight.castShadow = true;
dirLight.shadow.mapSize.set(2048, 2048);
dirLight.shadow.camera.near = 2;
dirLight.shadow.camera.far = 50;
const d = 14;
dirLight.shadow.camera.left = -d;
dirLight.shadow.camera.right = d;
dirLight.shadow.camera.top = d;
dirLight.shadow.camera.bottom = -d;
dirLight.shadow.bias = -0.0005;
scene.add(dirLight);

const accentLight1 = new THREE.PointLight(0x38bdf8, 18, 28, 1.6);
accentLight1.position.set(-8, 7, -6);
scene.add(accentLight1);

const accentLight2 = new THREE.PointLight(0xa855f7, 18, 28, 1.6);
accentLight2.position.set(8, 6, 6);
scene.add(accentLight2);

// 地板与网格
const floorGeo = new THREE.PlaneGeometry(46, 46);
const floorMat = new THREE.MeshStandardMaterial({
  color: THEMES.studio_dark.floor,
  roughness: 0.78,
  metalness: 0.15,
});
const floorMesh = new THREE.Mesh(floorGeo, floorMat);
floorMesh.rotation.x = -Math.PI / 2;
floorMesh.receiveShadow = true;
scene.add(floorMesh);

let gridHelper = new THREE.GridHelper(32, 32, THEMES.studio_dark.grid1, THEMES.studio_dark.grid2);
gridHelper.position.y = 0.01;
gridHelper.material.opacity = 0.35;
gridHelper.material.transparent = true;
scene.add(gridHelper);

// 星空粒子背景
const starGeo = new THREE.BufferGeometry();
const starCount = 700;
const starPos = new Float32Array(starCount * 3);
for (let i = 0; i < starCount; i++) {
  starPos[i * 3] = (Math.random() - 0.5) * 90;
  starPos[i * 3 + 1] = Math.random() * 45 + 2;
  starPos[i * 3 + 2] = (Math.random() - 0.5) * 90;
}
starGeo.setAttribute("position", new THREE.BufferAttribute(starPos, 3));
const starPoints = new THREE.Points(
  starGeo,
  new THREE.PointsMaterial({ color: 0xe2e8f0, size: 0.18, transparent: true, opacity: 0.75 })
);
starPoints.visible = false;
scene.add(starPoints);

// ❄️ 3D 星尘雪花粒子系统
const snowCount = 900;
const snowGeo = new THREE.BufferGeometry();
const snowPos = new Float32Array(snowCount * 3);
for (let i = 0; i < snowCount; i++) {
  snowPos[i * 3] = (Math.random() - 0.5) * 32;
  snowPos[i * 3 + 1] = Math.random() * 18;
  snowPos[i * 3 + 2] = (Math.random() - 0.5) * 32;
}
snowGeo.setAttribute("position", new THREE.BufferAttribute(snowPos, 3));
const snowPoints = new THREE.Points(
  snowGeo,
  new THREE.PointsMaterial({ color: 0xbae6fd, size: 0.16, transparent: true, opacity: 0.85 })
);
snowPoints.visible = false;
scene.add(snowPoints);

// 黑洞引力场可视化球
const attractorGroup = new THREE.Group();
const attractorCore = new THREE.Mesh(
  new THREE.SphereGeometry(0.45, 24, 24),
  new THREE.MeshBasicMaterial({ color: 0x020617 })
);
const attractorRing = new THREE.Mesh(
  new THREE.TorusGeometry(0.95, 0.06, 16, 48),
  new THREE.MeshBasicMaterial({ color: 0xa855f7, transparent: true, opacity: 0.85 })
);
attractorRing.rotation.x = Math.PI / 2.6;
attractorGroup.add(attractorCore, attractorRing);
attractorGroup.visible = false;
scene.add(attractorGroup);

// 3D 龙卷风漏斗可视化组
const tornadoGroup = new THREE.Group();
const tornadoRings = [];
for (let i = 0; i < 8; i++) {
  const r = 0.55 + i * 0.36;
  const ring = new THREE.Mesh(
    new THREE.TorusGeometry(r, 0.045, 10, 32),
    new THREE.MeshBasicMaterial({
      color: i % 2 === 0 ? 0x38bdf8 : 0x22d3ee,
      transparent: true,
      opacity: 0.55 - i * 0.04,
    })
  );
  ring.rotation.x = Math.PI / 2;
  ring.position.y = 0.4 + i * 1.1;
  tornadoGroup.add(ring);
  tornadoRings.push(ring);
}
tornadoGroup.visible = false;
scene.add(tornadoGroup);

// 手势 3D 发光力场球
const handOrb = new THREE.Mesh(
  new THREE.SphereGeometry(0.48, 24, 24),
  new THREE.MeshStandardMaterial({
    color: 0x38bdf8,
    emissive: 0x38bdf8,
    emissiveIntensity: 1.8,
    transparent: true,
    opacity: 0.78,
  })
);
handOrb.visible = false;
scene.add(handOrb);

// 冲击波 & 粒子火花列表
const shockwaves = [];
const sparks = [];
const sparkGeo = new THREE.BoxGeometry(0.14, 0.14, 0.14);

function spawnSparks(pos, colorHex = "#facc15", count = 14, speed = 8) {
  if (sparks.length > 260) return;
  const col = new THREE.Color(colorHex);
  for (let i = 0; i < count; i++) {
    const mat = new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 1 });
    const mesh = new THREE.Mesh(sparkGeo, mat);
    mesh.position.set(pos.x, pos.y, pos.z);
    scene.add(mesh);
    const theta = Math.random() * Math.PI * 2;
    const phi = Math.random() * Math.PI * 0.75;
    const v = speed * (0.4 + Math.random() * 0.85);
    sparks.push({
      mesh,
      vel: new THREE.Vector3(
        Math.sin(phi) * Math.cos(theta) * v,
        Math.cos(phi) * v + 2.2,
        Math.sin(phi) * Math.sin(theta) * v
      ),
      age: 0,
      maxAge: 0.45 + Math.random() * 0.45,
    });
  }
}

function spawnConfetti() {
  for (let i = 0; i < 6; i++) {
    spawnSparks(
      new THREE.Vector3((Math.random() - 0.5) * 6, 4 + Math.random() * 3, (Math.random() - 0.5) * 4),
      PALETTE[i % PALETTE.length],
      22,
      11
    );
  }
}

// ── Cannon-es 物理世界 ────────────────────────────────
const world = new CANNON.World();
world.gravity.set(0, -9.8, 0);
world.broadphase = new CANNON.SAPBroadphase(world);
world.allowSleep = true;

const defaultPhysMat = new CANNON.Material("default");
const bouncyPhysMat = new CANNON.Material("bouncy");
world.addContactMaterial(new CANNON.ContactMaterial(defaultPhysMat, defaultPhysMat, {
  friction: 0.42,
  restitution: 0.35,
}));
world.addContactMaterial(new CANNON.ContactMaterial(bouncyPhysMat, defaultPhysMat, {
  friction: 0.25,
  restitution: 0.88,
}));
world.addContactMaterial(new CANNON.ContactMaterial(bouncyPhysMat, bouncyPhysMat, {
  friction: 0.2,
  restitution: 0.92,
}));

const groundBody = new CANNON.Body({ mass: 0, material: defaultPhysMat });
groundBody.addShape(new CANNON.Plane());
groundBody.quaternion.setFromEuler(-Math.PI / 2, 0, 0);
world.addBody(groundBody);

const wallDist = 14;
[
  { pos: [0, 6, -wallDist], rot: [0, 0, 0] },
  { pos: [0, 6, wallDist], rot: [0, Math.PI, 0] },
  { pos: [-wallDist, 6, 0], rot: [0, Math.PI / 2, 0] },
  { pos: [wallDist, 6, 0], rot: [0, -Math.PI / 2, 0] },
].forEach(({ pos, rot }) => {
  const wb = new CANNON.Body({ mass: 0, material: defaultPhysMat });
  wb.addShape(new CANNON.Plane());
  wb.position.set(...pos);
  wb.quaternion.setFromEuler(...rot);
  world.addBody(wb);
});

const entities = [];
const pendulums = []; // { anchorBody, bobEnt, constraint, line }

const dragBody = new CANNON.Body({ mass: 0 });
dragBody.type = CANNON.Body.KINEMATIC;
dragBody.collisionFilterGroup = 0;
dragBody.collisionFilterMask = 0;
world.addBody(dragBody);
let dragConstraint = null;
const dragPlane = new THREE.Plane();

// ── 工具函数 ──────────────────────────────────────────
let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2500);
}

function makeMaterial(type, colorHex) {
  const color = new THREE.Color(colorHex || "#38bdf8");
  switch (type) {
    case "neon":
      return new THREE.MeshStandardMaterial({
        color,
        emissive: color,
        emissiveIntensity: 0.72,
        roughness: 0.22,
        metalness: 0.15,
      });
    case "metal":
      return new THREE.MeshStandardMaterial({
        color,
        roughness: 0.2,
        metalness: 0.88,
      });
    case "glass":
      return new THREE.MeshPhysicalMaterial({
        color,
        roughness: 0.08,
        metalness: 0.05,
        transmission: 0.65,
        transparent: true,
        opacity: 0.82,
        ior: 1.45,
      });
    case "rubber":
      return new THREE.MeshStandardMaterial({
        color,
        roughness: 0.52,
        metalness: 0.04,
      });
    case "wood":
      return new THREE.MeshStandardMaterial({
        color,
        roughness: 0.85,
        metalness: 0.02,
      });
    default:
      return new THREE.MeshStandardMaterial({
        color,
        roughness: 0.65,
        metalness: 0.08,
      });
  }
}

function createEntity(spec) {
  const shape = spec.shape || "box";
  const size = spec.size || [0.8, 0.8, 0.8];
  const pos = spec.pos || [0, 3, 0];
  const rot = spec.rot || [0, 0, 0];
  const mass = spec.mass ?? 1.2;
  const matType = spec.material || "matte";
  const color = spec.color || "#38bdf8";
  const restitution = spec.restitution ?? (matType === "rubber" ? 0.9 : 0.4);
  const spin = spec.spin || null;

  let geometry;
  let cannonShape;

  if (shape === "sphere") {
    const r = size[0] || 0.55;
    geometry = new THREE.SphereGeometry(r, 24, 24);
    cannonShape = new CANNON.Sphere(r);
  } else if (shape === "cylinder") {
    const r = size[0] || 0.45;
    const h = size[1] || 1.2;
    geometry = new THREE.CylinderGeometry(r, r, h, 22);
    cannonShape = new CANNON.Cylinder(r, r, h, 14);
  } else if (shape === "cone") {
    const r = size[0] || 0.55;
    const h = size[1] || 1.1;
    geometry = new THREE.ConeGeometry(r, h, 20);
    cannonShape = new CANNON.Cylinder(0.05, r, h, 12);
  } else if (shape === "torus") {
    const r = size[0] || 0.55;
    const tube = r * 0.34;
    geometry = new THREE.TorusGeometry(r, tube, 16, 28);
    cannonShape = new CANNON.Cylinder(r + tube, r + tube, tube * 2.1, 14);
  } else if (shape === "octahedron") {
    const r = size[0] || 0.6;
    geometry = new THREE.OctahedronGeometry(r, 0);
    cannonShape = new CANNON.Sphere(r * 0.88);
  } else {
    const [w, h, d] = [size[0] || 0.8, size[1] || 0.8, size[2] || 0.8];
    geometry = new THREE.BoxGeometry(w, h, d);
    cannonShape = new CANNON.Box(new CANNON.Vec3(w / 2, h / 2, d / 2));
  }

  const mesh = new THREE.Mesh(geometry, makeMaterial(matType, color));
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  mesh.position.set(pos[0], pos[1], pos[2]);
  mesh.rotation.set(rot[0], rot[1], rot[2]);
  scene.add(mesh);

  const physMat = restitution >= 0.72 ? bouncyPhysMat : defaultPhysMat;
  const body = new CANNON.Body({
    mass: spin ? 0 : mass,
    type: spin ? CANNON.Body.KINEMATIC : mass === 0 ? CANNON.Body.STATIC : CANNON.Body.DYNAMIC,
    material: physMat,
    linearDamping: 0.05,
    angularDamping: 0.08,
  });
  body.addShape(cannonShape);
  body.position.set(pos[0], pos[1], pos[2]);
  body.quaternion.setFromEuler(rot[0], rot[1], rot[2]);

  if (spin && Array.isArray(spin)) {
    body.angularVelocity.set(spin[0] || 0, spin[1] || 0, spin[2] || 0);
  }
  if (spec.vel && Array.isArray(spec.vel)) {
    body.velocity.set(spec.vel[0] || 0, spec.vel[1] || 0, spec.vel[2] || 0);
  }

  body.addEventListener("collide", (e) => {
    const speed = Math.abs(e.contact.getImpactVelocityAlongNormal());
    if (speed > 2.2) {
      sound.playCollision(speed, matType);
    }
    if (speed > 6.5) {
      spawnSparks(
        { x: body.position.x, y: body.position.y, z: body.position.z },
        color,
        Math.min(14, Math.floor(speed)),
        Math.min(10, speed * 0.65)
      );
    }
  });

  world.addBody(body);
  const ent = {
    mesh,
    body,
    spec: { shape, size: [...size], color, material: matType, mass, restitution, ...(spin ? { spin } : {}) },
  };
  mesh.userData.entity = ent;
  entities.push(ent);
  updateHudStats();
  return ent;
}

function createPendulum(p) {
  const anchor = p.anchor || [0, 9, 0];
  const bobPos = p.bob_pos || [-5, 6, 0];
  const r = p.radius || 1.0;

  const anchorBody = new CANNON.Body({ mass: 0 });
  anchorBody.position.set(anchor[0], anchor[1], anchor[2]);
  world.addBody(anchorBody);

  const bobEnt = createEntity({
    shape: "sphere",
    pos: bobPos,
    size: [r, r, r],
    color: p.color || "#fbbf24",
    material: p.material || "metal",
    mass: p.mass || 18.0,
    restitution: 0.4,
  });

  const dist = Math.hypot(
    bobPos[0] - anchor[0],
    bobPos[1] - anchor[1],
    bobPos[2] - anchor[2]
  );
  const constraint = new CANNON.DistanceConstraint(anchorBody, bobEnt.body, dist);
  world.addConstraint(constraint);

  const lineGeo = new THREE.BufferGeometry().setFromPoints([
    new THREE.Vector3(...anchor),
    new THREE.Vector3(...bobPos),
  ]);
  const line = new THREE.Line(
    lineGeo,
    new THREE.LineBasicMaterial({ color: 0xfbbf24, linewidth: 2 })
  );
  scene.add(line);
  pendulums.push({ anchorBody, bobEnt, constraint, line });
}

function clearEntities() {
  releaseGrab();
  for (const p of pendulums) {
    world.removeConstraint(p.constraint);
    world.removeBody(p.anchorBody);
    scene.remove(p.line);
    p.line.geometry.dispose();
    p.line.material.dispose();
  }
  pendulums.length = 0;

  for (const ent of entities) {
    scene.remove(ent.mesh);
    ent.mesh.geometry.dispose();
    ent.mesh.material.dispose();
    world.removeBody(ent.body);
  }
  entities.length = 0;
  updateHudStats();
}

function applyTheme(themeKey) {
  const t = THEMES[themeKey] || THEMES.studio_dark;
  state.theme = themeKey in THEMES ? themeKey : "studio_dark";
  scene.background = new THREE.Color(t.bg);
  scene.fog = new THREE.FogExp2(t.fog, 0.017);
  floorMat.color.setHex(t.floor);

  scene.remove(gridHelper);
  gridHelper = new THREE.GridHelper(32, 32, t.grid1, t.grid2);
  gridHelper.position.y = 0.01;
  gridHelper.material.opacity = 0.35;
  gridHelper.material.transparent = true;
  scene.add(gridHelper);

  ambientLight.color.setHex(t.ambient);
  ambientLight.intensity = t.ambientInt;
  dirLight.color.setHex(t.dirColor);
  dirLight.intensity = t.dirInt;
  accentLight1.color.setHex(t.accent1);
  accentLight2.color.setHex(t.accent2);
  starPoints.visible = Boolean(t.stars);

  document.querySelectorAll("#themePresets .chip").forEach((b) => {
    b.classList.toggle("active", b.dataset.theme === state.theme);
  });
}

function setGravity(gVec) {
  state.gravity = [gVec[0] || 0, gVec[1] ?? -9.8, gVec[2] || 0];
  world.gravity.set(state.gravity[0], state.gravity[1], state.gravity[2]);
  for (const ent of entities) ent.body.wakeUp();

  const gy = state.gravity[1];
  document.getElementById("gravitySlider").value = gy;
  document.getElementById("gravityVal").textContent = gy.toFixed(1);
  document.getElementById("statGravity").textContent = `重力 ${gy.toFixed(1)}`;
  document.querySelectorAll("#gravityPresets .chip").forEach((b) => {
    b.classList.toggle("active", Math.abs(parseFloat(b.dataset.g) - gy) < 0.15);
  });
}

function setTimeScale(scale) {
  state.timeScale = Math.max(0.1, Math.min(2.0, scale));
  document.querySelectorAll("#timePresets .chip").forEach((b) => {
    b.classList.toggle("active", Math.abs(parseFloat(b.dataset.scale) - state.timeScale) < 0.08);
  });
}

function setAttractor(enabled, pos = null, strength = 16) {
  state.attractor.enabled = Boolean(enabled);
  if (pos) state.attractor.pos.set(pos[0], pos[1], pos[2]);
  state.attractor.strength = strength;
  attractorGroup.visible = state.attractor.enabled;
  attractorGroup.position.copy(state.attractor.pos);
  document.getElementById("btnAttractor").classList.toggle("active", state.attractor.enabled);
}

function setTornado(enabled) {
  state.tornado.enabled = Boolean(enabled);
  tornadoGroup.visible = state.tornado.enabled;
  const btn = document.getElementById("btnTornado");
  if (btn) btn.classList.toggle("active", state.tornado.enabled);
}

function setParticleFx(key, enabled) {
  state.fx[key] = Boolean(enabled);
  const map = { fireworks: "btnFxFireworks", snow: "btnFxSnow", fire: "btnFxFire", trails: "btnFxTrails" };
  const btn = document.getElementById(map[key]);
  if (btn) btn.classList.toggle("active", state.fx[key]);
  if (key === "snow") snowPoints.visible = state.fx.snow;
}

function setMusicBounce(enabled) {
  state.musicBounce.enabled = Boolean(enabled);
  const btn = document.getElementById("btnMusicBounce");
  if (btn) btn.classList.toggle("active", state.musicBounce.enabled);
  if (state.musicBounce.enabled) {
    sound.startBeat(({ isHeavy, energy, step }) => {
      if (state.paused) return;
      state.musicBounce.pulse = energy;
      // 每个鼓点给场景内可动物体施加有节奏的向上弹跳冲量
      for (let i = 0; i < entities.length; i++) {
        const ent = entities[i];
        if (ent.body.mass === 0) continue;
        if (isHeavy || (i + step) % 2 === 0) {
          ent.body.wakeUp();
          const hop = (isHeavy ? 6.2 : 3.4) * ent.body.mass;
          ent.body.applyImpulse(
            new CANNON.Vec3((Math.random() - 0.5) * 0.8, hop, (Math.random() - 0.5) * 0.8),
            new CANNON.Vec3(0, 0, 0)
          );
        }
      }
      if (isHeavy) {
        spawnSparks(new THREE.Vector3(0, 0.5, 0), PALETTE[step % PALETTE.length], 10, 9);
      }
    });
  } else {
    sound.stopBeat();
  }
}

function triggerShockwave(posVec3, strength = 22, radius = 12) {
  sound.playShockwave();
  spawnSparks(posVec3, "#38bdf8", 22, 12);
  const ring = new THREE.Mesh(
    new THREE.RingGeometry(0.2, 0.55, 40),
    new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.9,
    })
  );
  ring.rotation.x = -Math.PI / 2;
  ring.position.set(posVec3.x, Math.max(0.12, posVec3.y), posVec3.z);
  scene.add(ring);
  shockwaves.push({ mesh: ring, age: 0, maxAge: 0.55, maxScale: radius * 1.1 });

  for (const ent of entities) {
    if (ent.body.mass === 0) continue;
    const dx = ent.body.position.x - posVec3.x;
    const dy = ent.body.position.y - posVec3.y + 0.65;
    const dz = ent.body.position.z - posVec3.z;
    const dist = Math.hypot(dx, dy, dz);
    if (dist < radius && dist > 0.001) {
      const falloff = 1 - dist / radius;
      const imp = strength * falloff * ent.body.mass;
      ent.body.wakeUp();
      ent.body.applyImpulse(
        new CANNON.Vec3((dx / dist) * imp, (dy / dist) * imp * 1.1, (dz / dist) * imp),
        new CANNON.Vec3(0, 0, 0)
      );
    }
  }
}

function rainToys({ count = 18, shape = "mixed", material = "neon", colors = PALETTE } = {}) {
  const shapes = ["box", "sphere", "cylinder", "cone", "torus", "octahedron"];
  const palette = colors?.length ? colors : PALETTE;
  for (let i = 0; i < count; i++) {
    const sh = shape === "mixed" ? shapes[i % shapes.length] : shape;
    createEntity({
      shape: sh,
      pos: [(Math.random() - 0.5) * 9, 6.5 + Math.random() * 7.5, (Math.random() - 0.5) * 7],
      rot: [Math.random() * 3, Math.random() * 3, Math.random() * 3],
      size: [0.55, 0.55, 0.55],
      color: palette[i % palette.length],
      material,
      mass: 1.0,
      restitution: material === "rubber" ? 0.92 : 0.5,
    });
  }
  sound.playPop();
}

function fireCannonAt(dirVec, speed = 26, color = "#fbbf24", radius = 0.52, mass = 6.0, isBlaster = false) {
  const spawnPos = camera.position.clone().addScaledVector(dirVec, 1.8);
  createEntity({
    shape: "sphere",
    pos: [spawnPos.x, Math.max(0.6, spawnPos.y), spawnPos.z],
    size: [radius, radius, radius],
    color,
    material: isBlaster ? "neon" : "metal",
    mass,
    restitution: isBlaster ? 0.85 : 0.45,
    vel: [dirVec.x * speed, dirVec.y * speed, dirVec.z * speed],
  });
  if (isBlaster) {
    sound.playBlaster();
  } else {
    sound.playCannon();
  }
}

function setChallengeBanner(text = "") {
  const banner = document.getElementById("challengeBanner");
  if (!banner) return;
  if (!text) {
    banner.classList.add("hidden");
  } else {
    banner.textContent = text;
    banner.classList.remove("hidden");
  }
}

function startChallenge(kind) {
  if (kind === "castle3") {
    const castle = state.presets.find((p) => p.id === "castle_demolition") || state.presets[0];
    loadSceneSpec(castle, false);
    selectTool("cannon");
    state.challenge = {
      type: "castle3",
      shotsLeft: 3,
      won: false,
      targets: entities
        .filter((e) => e.body.mass > 0)
        .map((e) => ({ body: e.body, start: e.body.position.clone() })),
    };
    setChallengeBanner("🎯 3 炮拆塔挑战：剩余 3 炮 · 击倒 ≥75% 积木通关！");
    showToast("🎯 3 炮拆塔挑战开始！左键瞄准发射");
  } else if (kind === "bowling") {
    const bowl = state.presets.find((p) => p.id === "cyber_bowling");
    if (!bowl) return;
    // 移除自动滚出的球，让玩家自己瞄准一击全中
    const custom = JSON.parse(JSON.stringify(bowl));
    custom.objects = custom.objects.filter((o) => o.shape === "cylinder");
    custom.title = "🎳 保龄球全中挑战";
    loadSceneSpec(custom, false);
    selectTool("cannon");
    state.challenge = {
      type: "bowling",
      shotsLeft: 2,
      won: false,
      targets: entities
        .filter((e) => e.body.mass > 0)
        .map((e) => ({ body: e.body, start: e.body.position.clone() })),
    };
    setChallengeBanner("🎳 保龄球全中挑战：剩余 2 球 · 击倒全部 10 支霓虹瓶！");
    showToast("🎳 瞄准保龄球瓶点击发射重球！");
  }
}

function updateChallengeProgress() {
  const ch = state.challenge;
  if (!ch || ch.won) return;
  let knocked = 0;
  for (const t of ch.targets) {
    const dist = t.body.position.distanceTo(t.start);
    if (dist > 1.35 || t.body.position.y < 0.45) knocked++;
  }
  const ratio = ch.targets.length ? knocked / ch.targets.length : 0;
  const pct = Math.round(ratio * 100);
  const goal = ch.type === "bowling" ? 0.99 : 0.75;

  if (ratio >= goal) {
    ch.won = true;
    sound.playVictory();
    spawnConfetti();
    setChallengeBanner(`🏆 挑战通关！击倒 ${knocked}/${ch.targets.length} (${pct}%) · 太强了！`);
    showToast("🏆 恭喜通关！彩带礼花已发射！");
  } else {
    const label = ch.type === "bowling" ? "🎳 保龄球挑战" : "🎯 3 炮拆塔挑战";
    setChallengeBanner(`${label}：剩余 ${ch.shotsLeft} 发 · 已击倒 ${knocked}/${ch.targets.length} (${pct}%)`);
  }
}

function loadSceneSpec(spec, clearChallenge = true) {
  state.currentSceneSpec = JSON.parse(JSON.stringify(spec));
  if (clearChallenge) {
    state.challenge = null;
    setChallengeBanner("");
  }
  clearEntities();
  applyTheme(spec.theme || "studio_dark");
  setGravity(spec.gravity || [0, -9.8, 0]);
  setTimeScale(1.0);
  setAttractor(false);
  setTornado(false);
  setMusicBounce(false);
  setParticleFx("fireworks", false);
  setParticleFx("snow", false);
  setParticleFx("fire", false);
  setParticleFx("trails", false);

  if (spec.camera?.pos) camera.position.set(...spec.camera.pos);
  if (spec.camera?.target) controls.target.set(...spec.camera.target);
  controls.update();

  for (const obj of spec.objects || []) createEntity(obj);
  for (const p of spec.pendulums || []) createPendulum(p);
  for (const ef of spec.effects || []) {
    if (ef.type === "attractor") {
      setAttractor(true, ef.pos || [0, 4.2, 0], ef.strength || 16);
    } else if (ef.type === "tornado") {
      setTornado(ef.enabled !== false);
    } else if (ef.type === "music_bounce") {
      setMusicBounce(ef.enabled !== false);
    } else if (ef.type === "fireworks") {
      setParticleFx("fireworks", ef.enabled !== false);
    } else if (ef.type === "snow") {
      setParticleFx("snow", ef.enabled !== false);
    } else if (ef.type === "fire_fountain") {
      setParticleFx("fire", ef.enabled !== false);
    } else if (ef.type === "trails") {
      setParticleFx("trails", ef.enabled !== false);
    }
  }

  document.getElementById("sceneTitle").textContent = spec.title || "Three.js 3D 场景";
  updateHudStats();
}

function exportCurrentScene(customTitle = "") {
  return {
    title: customTitle.trim() || state.currentSceneSpec?.title || "我的 3D 物理作品",
    description: state.currentSceneSpec?.description || "Three.js Studio 保存的物理场景",
    theme: state.theme,
    gravity: [...state.gravity],
    camera: {
      pos: [
        Number(camera.position.x.toFixed(2)),
        Number(camera.position.y.toFixed(2)),
        Number(camera.position.z.toFixed(2)),
      ],
      target: [
        Number(controls.target.x.toFixed(2)),
        Number(controls.target.y.toFixed(2)),
        Number(controls.target.z.toFixed(2)),
      ],
    },
    objects: entities.slice(0, 65).map((e) => {
      const euler = new THREE.Euler().setFromQuaternion(e.mesh.quaternion);
      return {
        ...e.spec,
        pos: [
          Number(e.body.position.x.toFixed(3)),
          Number(e.body.position.y.toFixed(3)),
          Number(e.body.position.z.toFixed(3)),
        ],
        rot: [
          Number(euler.x.toFixed(3)),
          Number(euler.y.toFixed(3)),
          Number(euler.z.toFixed(3)),
        ],
      };
    }),
    effects: [
      ...(state.attractor.enabled
        ? [{
            type: "attractor",
            pos: [state.attractor.pos.x, state.attractor.pos.y, state.attractor.pos.z],
            strength: state.attractor.strength,
          }]
        : []),
      ...(state.tornado.enabled ? [{ type: "tornado", enabled: true }] : []),
    ],
  };
}

function updateHudStats() {
  document.getElementById("statObjects").textContent = `物体 ${entities.length}`;
}

function selectTool(toolName) {
  state.tool = toolName;
  controls.enabled = true;
  document.querySelectorAll(".tool-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tool === toolName);
  });
}

// ── 鼠标交互 ──────────────────────────────────────────
const raycaster = new THREE.Raycaster();
const pointerNDC = new THREE.Vector2();

function setNDC(e) {
  const rect = renderer.domElement.getBoundingClientRect();
  pointerNDC.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  pointerNDC.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
}

function getWorldPointOnFloor(ndc) {
  raycaster.setFromCamera(ndc, camera);
  const hits = raycaster.intersectObjects([floorMesh, ...entities.map((e) => e.mesh)], false);
  if (hits.length > 0) return hits[0].point;
  const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
  const pt = new THREE.Vector3();
  raycaster.ray.intersectPlane(plane, pt);
  return pt;
}

function releaseGrab() {
  if (dragConstraint) {
    world.removeConstraint(dragConstraint);
    dragConstraint = null;
    controls.enabled = true;
  }
}

renderer.domElement.addEventListener("pointerdown", (e) => {
  if (e.button !== 0 || state.tool === "orbit") return;
  setNDC(e);
  raycaster.setFromCamera(pointerNDC, camera);

  if (state.tool === "cannon") {
    if (state.challenge && !state.challenge.won) {
      if (state.challenge.shotsLeft <= 0) {
        showToast("弹药已用尽！点击右上角「↺ 重置」或重新开始挑战");
        return;
      }
      state.challenge.shotsLeft--;
    }
    fireCannonAt(raycaster.ray.direction.clone().normalize(), 26, state.spawnColor);
  } else if (state.tool === "blaster") {
    state.blaster.firing = true;
    controls.enabled = false;
  } else if (state.tool === "spawn") {
    const pt = getWorldPointOnFloor(pointerNDC);
    createEntity({
      shape: state.spawnShape,
      pos: [pt.x, Math.max(0.8, pt.y + 1.2), pt.z],
      size: state.spawnShape === "box" ? [0.9, 0.9, 0.9] : [0.58, 1.1, 0.58],
      color: state.spawnColor,
      material: state.spawnMat,
      mass: 1.3,
      restitution: state.spawnMat === "rubber" ? 0.92 : 0.45,
    });
    sound.playPop();
  } else if (state.tool === "shockwave") {
    const pt = getWorldPointOnFloor(pointerNDC);
    triggerShockwave(pt, 24, 12);
  } else if (state.tool === "grab") {
    const hits = raycaster.intersectObjects(entities.map((ent) => ent.mesh), false);
    if (hits.length > 0) {
      const hit = hits[0];
      const ent = hit.object.userData.entity;
      if (ent && ent.body.mass > 0) {
        ent.body.wakeUp();
        dragBody.position.set(hit.point.x, hit.point.y, hit.point.z);
        const localPivot = ent.body.pointToLocalFrame(new CANNON.Vec3(hit.point.x, hit.point.y, hit.point.z));
        dragConstraint = new CANNON.PointToPointConstraint(ent.body, localPivot, dragBody, new CANNON.Vec3(0, 0, 0));
        world.addConstraint(dragConstraint);
        const camDir = new THREE.Vector3();
        camera.getWorldDirection(camDir);
        dragPlane.setFromNormalAndCoplanarPoint(camDir.negate(), hit.point);
        controls.enabled = false;
      }
    }
  } else if (state.tool === "vortex") {
    const pt = getWorldPointOnFloor(pointerNDC);
    state.vortexPointer.active = true;
    state.vortexPointer.repel = e.shiftKey;
    state.vortexPointer.pos.set(pt.x, Math.max(1.5, pt.y + 1.4), pt.z);
    controls.enabled = false;
  }
});

renderer.domElement.addEventListener("pointermove", (e) => {
  setNDC(e);
  if (!dragConstraint && !state.vortexPointer.active) return;
  raycaster.setFromCamera(pointerNDC, camera);
  if (dragConstraint) {
    const pt = new THREE.Vector3();
    if (raycaster.ray.intersectPlane(dragPlane, pt)) {
      dragBody.position.set(pt.x, Math.max(0.5, pt.y), pt.z);
    }
  } else if (state.vortexPointer.active) {
    const pt = getWorldPointOnFloor(pointerNDC);
    state.vortexPointer.repel = e.shiftKey;
    state.vortexPointer.pos.set(pt.x, Math.max(1.5, pt.y + 1.4), pt.z);
  }
});

window.addEventListener("pointerup", () => {
  releaseGrab();
  if (state.vortexPointer.active) {
    state.vortexPointer.active = false;
    controls.enabled = true;
  }
  if (state.blaster.firing) {
    state.blaster.firing = false;
    controls.enabled = true;
  }
});

// ── AI 导演执行器 ─────────────────────────────────────
function executeAiActions(actions) {
  for (const act of actions || []) {
    switch (act.type) {
      case "set_gravity":
        setGravity(act.gravity || [0, -9.8, 0]);
        break;
      case "set_time_scale":
        setTimeScale(act.scale ?? 1.0);
        break;
      case "set_theme":
        applyTheme(act.theme || "studio_dark");
        break;
      case "explosion": {
        const p = act.pos || [0, 1.5, 0];
        triggerShockwave(new THREE.Vector3(p[0], p[1], p[2]), act.strength || 24, act.radius || 12);
        break;
      }
      case "attractor":
        setAttractor(act.enabled !== false, act.pos || [0, 4.2, 0], act.strength || 18);
        break;
      case "tornado":
        setTornado(act.enabled !== false);
        break;
      case "music_bounce":
        setMusicBounce(act.enabled !== false);
        break;
      case "clear":
        clearEntities();
        break;
      case "rain_toys":
        rainToys(act);
        break;
      case "fire_cannon": {
        const n = act.count || 3;
        const baseDir = controls.target.clone().sub(camera.position).normalize();
        for (let i = 0; i < n; i++) {
          setTimeout(() => {
            const jitter = new THREE.Vector3(
              (Math.random() - 0.5) * 0.14,
              (Math.random() - 0.5) * 0.08,
              (Math.random() - 0.5) * 0.14
            );
            fireCannonAt(baseDir.clone().add(jitter).normalize(), act.speed || 26, act.color || "#fbbf24");
          }, i * 160);
        }
        break;
      }
      case "spawn_objects":
        for (const obj of act.objects || []) createEntity(obj);
        sound.playPop();
        break;
    }
  }
}

async function runAiDirector(overridePrompt = null, overrideMode = null) {
  const promptEl = document.getElementById("aiPrompt");
  const statusEl = document.getElementById("aiStatus");
  const btn = document.getElementById("btnAiRun");
  const prompt = (overridePrompt ?? promptEl.value).trim();
  const mode = overrideMode ?? state.aiMode;
  if (!prompt) {
    showToast("请先输入你的 3D 创意描述");
    return;
  }

  btn.disabled = true;
  statusEl.textContent = mode === "scene" ? "🤖 AI 正在编排 3D 物理场景..." : "🎬 AI 正在解析并执行导演指令...";
  try {
    if (mode === "scene") {
      const resp = await fetch("/api/ai/scene", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.detail || "场景生成失败");
      loadSceneSpec(data.scene);
      statusEl.textContent = `✅ ${data.scene.title}（${data.scene.objects.length} 个物体）· ${data.scene.description}`;
      showToast(`已生成：${data.scene.title}`);
    } else {
      const summary = `物体数=${entities.length}, 重力Y=${state.gravity[1]}, 主题=${state.theme}`;
      const resp = await fetch("/api/ai/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt, scene_summary: summary }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.detail || "指令执行失败");
      executeAiActions(data.actions);
      statusEl.textContent = `🎬 ${data.explanation}`;
      showToast(data.explanation);
    }
  } catch (err) {
    statusEl.textContent = `⚠️ ${err.message}`;
    showToast(`AI 调用失败：${err.message}`);
  } finally {
    btn.disabled = false;
  }
}

// ── 手势控物集成 ──────────────────────────────────────
const handTracker = new HandTracker({
  videoEl: document.getElementById("handVideo"),
  canvasEl: document.getElementById("handCanvas"),
  badgeEl: document.getElementById("handGestureBadge"),
  onHandUpdate: ({ visible, gesture, x, y, z }) => {
    state.hand.visible = visible;
    state.hand.gesture = gesture;
    state.hand.pos.lerp(new THREE.Vector3(x, y, z), 0.35);
    handOrb.visible = visible;
    if (visible) {
      handOrb.position.copy(state.hand.pos);
      const col = gesture === "fist" ? 0xa855f7 : gesture === "pinch" ? 0xfacc15 : 0x38bdf8;
      handOrb.material.color.setHex(col);
      handOrb.material.emissive.setHex(col);
    }
    if (!visible || gesture !== "pinch") {
      state.hand.grabbed = null;
    }
  },
});

function stepHandForce() {
  if (!state.hand.visible) return;
  const hp = state.hand.pos;

  if (state.hand.gesture === "fist") {
    for (const ent of entities) {
      if (ent.body.mass === 0) continue;
      const dx = hp.x - ent.body.position.x;
      const dy = hp.y - ent.body.position.y;
      const dz = hp.z - ent.body.position.z;
      const dist = Math.max(0.8, Math.hypot(dx, dy, dz));
      const f = (24 * ent.body.mass) / (0.6 + dist * 0.25);
      ent.body.wakeUp();
      ent.body.applyForce(new CANNON.Vec3((dx / dist) * f, (dy / dist) * f, (dz / dist) * f));
    }
  } else if (state.hand.gesture === "pinch") {
    if (!state.hand.grabbed) {
      let best = null;
      let bestD = 4.5;
      for (const ent of entities) {
        if (ent.body.mass === 0) continue;
        const dist = hp.distanceTo(ent.mesh.position);
        if (dist < bestD) {
          bestD = dist;
          best = ent;
        }
      }
      state.hand.grabbed = best;
    }
    if (state.hand.grabbed) {
      const b = state.hand.grabbed.body;
      b.wakeUp();
      b.velocity.set((hp.x - b.position.x) * 8, (hp.y - b.position.y) * 8, (hp.z - b.position.z) * 8);
    }
  } else if (state.hand.gesture === "open") {
    for (const ent of entities) {
      if (ent.body.mass === 0) continue;
      const dx = ent.body.position.x - hp.x;
      const dy = ent.body.position.y - hp.y;
      const dz = ent.body.position.z - hp.z;
      const dist = Math.hypot(dx, dy, dz);
      if (dist < 2.8 && dist > 0.05) {
        const push = (1 - dist / 2.8) * 32 * ent.body.mass;
        ent.body.wakeUp();
        ent.body.applyForce(new CANNON.Vec3((dx / dist) * push, (dy / dist) * push + 4, (dz / dist) * push));
      }
    }
  }
}

// ── 场景画廊 API ──────────────────────────────────────
async function saveCurrentToGallery(title = "") {
  const payload = {
    scene: exportCurrentScene(title),
    thumbnail: renderer.domElement.toDataURL("image/png"),
  };
  const resp = await fetch("/api/scenes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await resp.json();
  if (!resp.ok || !data.ok) throw new Error(data.detail || "保存失败");
  showToast("已保存到 outputs/29_3D物理AI工作室/scenes");
  await refreshGallery();
}

async function refreshGallery() {
  const listEl = document.getElementById("galleryList");
  try {
    const resp = await fetch("/api/scenes");
    const data = await resp.json();
    const scenes = data.scenes || [];
    if (!scenes.length) {
      listEl.innerHTML = `<div class="empty-tip">暂无保存的场景，点击右上角「💾 保存」留住你的 3D 作品</div>`;
      return;
    }
    listEl.innerHTML = "";
    for (const item of scenes) {
      const row = document.createElement("div");
      row.className = "gallery-item";
      const thumbSrc = item.has_thumb ? `/api/scenes/${item.id}/thumb` : "";
      row.innerHTML = `
        ${thumbSrc ? `<img class="gallery-thumb" src="${thumbSrc}" alt="" />` : `<div class="gallery-thumb"></div>`}
        <div class="gallery-meta">
          <div class="gallery-title">${item.title}</div>
          <div class="gallery-sub">${item.count} 个物体 · ${item.theme}</div>
        </div>
        <div class="gallery-ops">
          <button class="mini-btn load">载入</button>
          <button class="mini-btn del">删</button>
        </div>
      `;
      row.querySelector(".load").onclick = async () => {
        const r = await fetch(`/api/scenes/${item.id}`);
        const d = await r.json();
        if (d.ok) {
          loadSceneSpec(d.scene);
          showToast(`已载入：${item.title}`);
        }
      };
      row.querySelector(".del").onclick = async () => {
        await fetch(`/api/scenes/${item.id}`, { method: "DELETE" });
        await refreshGallery();
        showToast("已删除作品");
      };
      listEl.appendChild(row);
    }
  } catch {
    listEl.innerHTML = `<div class="empty-tip">画廊加载失败</div>`;
  }
}

// ── UI 事件绑定 ───────────────────────────────────────
function bindUI() {
  document.getElementById("btnTogglePanel").onclick = () => {
    document.getElementById("sidebar").classList.toggle("collapsed");
  };

  document.querySelectorAll(".tab").forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
      if (btn.dataset.tab === "gallery") refreshGallery();
    };
  });

  document.getElementById("btnAudio").onclick = (e) => {
    sound.enabled = !sound.enabled;
    e.currentTarget.classList.toggle("active", sound.enabled);
    e.currentTarget.textContent = sound.enabled ? "🔊 音效" : "🔇 静音";
  };
  document.getElementById("btnBloom").onclick = (e) => {
    state.bloomEnabled = !state.bloomEnabled;
    e.currentTarget.classList.toggle("active", state.bloomEnabled);
    showToast(state.bloomEnabled ? "✨ 霓虹泛光特效已开启" : "已关闭泛光特效");
  };
  document.getElementById("btnRecord").onclick = (e) => {
    const btn = e.currentTarget;
    if (state.recording && mediaRecorder) {
      mediaRecorder.stop();
      return;
    }
    try {
      const stream = renderer.domElement.captureStream(30);
      const mime = MediaRecorder.isTypeSupported("video/webm;codecs=vp9")
        ? "video/webm;codecs=vp9"
        : "video/webm";
      recordChunks = [];
      mediaRecorder = new MediaRecorder(stream, { mimeType: mime });
      mediaRecorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) recordChunks.push(ev.data);
      };
      mediaRecorder.onstop = async () => {
        state.recording = false;
        btn.classList.remove("active");
        btn.textContent = "⏺️ 录屏";
        const blob = new Blob(recordChunks, { type: "video/webm" });
        if (blob.size < 100) return;
        try {
          const r = await fetch("/api/recordings", {
            method: "POST",
            headers: { "Content-Type": "video/webm" },
            body: blob,
          });
          const d = await r.json();
          if (r.ok && d.ok) {
            showToast(`🎬 录屏已保存到 ${d.path}`);
          }
        } catch {
          // 忽略上传失败，直接触发本地下载
        }
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `threejs_${Date.now()}.webm`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 5000);
      };
      mediaRecorder.start();
      state.recording = true;
      btn.classList.add("active");
      btn.textContent = "⏹️ 停止录屏";
      showToast("⏺️ 正在录制 3D 画面（WebM），再次点击停止并保存");
    } catch (err) {
      showToast(`当前浏览器不支持录屏：${err.message}`);
    }
  };
  document.getElementById("btnPause").onclick = (e) => {
    state.paused = !state.paused;
    e.currentTarget.classList.toggle("active", state.paused);
    e.currentTarget.textContent = state.paused ? "▶ 继续" : "⏸️ 暂停";
  };
  document.getElementById("btnReset").onclick = () => {
    if (state.challenge) {
      startChallenge(state.challenge.type);
    } else if (state.currentSceneSpec) {
      loadSceneSpec(state.currentSceneSpec);
      showToast("场景已重置");
    }
  };
  document.getElementById("btnSaveQuick").onclick = () => saveCurrentToGallery();
  document.getElementById("btnSaveGallery").onclick = () => {
    const title = document.getElementById("saveTitleInput").value;
    saveCurrentToGallery(title);
    document.getElementById("saveTitleInput").value = "";
  };
  document.getElementById("btnRefreshGallery").onclick = refreshGallery;

  document.querySelectorAll(".tool-btn").forEach((btn) => {
    btn.onclick = () => {
      selectTool(btn.dataset.tool);
      showToast(`当前工具：${btn.innerText.trim()}`);
    };
  });

  document.querySelectorAll("#shapeChips .chip").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll("#shapeChips .chip").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.spawnShape = b.dataset.shape;
    };
  });
  document.querySelectorAll("#materialChips .chip").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll("#materialChips .chip").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.spawnMat = b.dataset.mat;
    };
  });
  const paletteEl = document.getElementById("colorPalette");
  PALETTE.forEach((hex, idx) => {
    const dot = document.createElement("button");
    dot.className = `color-dot${idx === 0 ? " active" : ""}`;
    dot.style.background = hex;
    dot.onclick = () => {
      paletteEl.querySelectorAll(".color-dot").forEach((x) => x.classList.remove("active"));
      dot.classList.add("active");
      state.spawnColor = hex;
    };
    paletteEl.appendChild(dot);
  });

  document.querySelectorAll("#gravityPresets .chip").forEach((b) => {
    b.onclick = () => setGravity([0, parseFloat(b.dataset.g), 0]);
  });
  document.getElementById("gravitySlider").oninput = (e) => {
    setGravity([0, parseFloat(e.target.value), 0]);
  };
  document.querySelectorAll("#timePresets .chip").forEach((b) => {
    b.onclick = () => setTimeScale(parseFloat(b.dataset.scale));
  });
  document.querySelectorAll("#themePresets .chip").forEach((b) => {
    b.onclick = () => applyTheme(b.dataset.theme);
  });

  // 快捷减压特效
  document.getElementById("btnRain").onclick = () => rainToys({ count: 20, shape: "mixed", material: state.spawnMat });
  document.getElementById("btnShockwave").onclick = () => triggerShockwave(new THREE.Vector3(0, 1.5, 0), 25, 13);
  document.getElementById("btnAttractor").onclick = () => {
    setAttractor(!state.attractor.enabled, [0, 4.2, 0], 18);
    showToast(state.attractor.enabled ? "黑洞引力已开启" : "黑洞引力已关闭");
  };
  document.getElementById("btnTornado").onclick = () => {
    setTornado(!state.tornado.enabled);
    showToast(state.tornado.enabled ? "🌪️ 3D 龙卷风风暴已召唤！" : "龙卷风已消散");
  };
  document.getElementById("btnMusicBounce").onclick = () => {
    setMusicBounce(!state.musicBounce.enabled);
    showToast(state.musicBounce.enabled ? "🎵 电音律动派对开启！" : "已关闭音乐律动");
  };
  document.getElementById("btnClear").onclick = () => {
    clearEntities();
    state.challenge = null;
    setChallengeBanner("");
    showToast("已清空所有 3D 物体");
  };

  // 粒子特效按钮
  document.getElementById("btnFxFireworks").onclick = () => {
    setParticleFx("fireworks", !state.fx.fireworks);
    showToast(state.fx.fireworks ? "🎆 3D 烟花秀已开启！" : "已关闭烟花秀");
  };
  document.getElementById("btnFxSnow").onclick = () => {
    setParticleFx("snow", !state.fx.snow);
    showToast(state.fx.snow ? "❄️ 星尘雪花飘落已开启！" : "已关闭星尘雪花");
  };
  document.getElementById("btnFxFire").onclick = () => {
    setParticleFx("fire", !state.fx.fire);
    showToast(state.fx.fire ? "🔥 火焰熔岩喷泉已开启！" : "已关闭火焰喷泉");
  };
  document.getElementById("btnFxTrails").onclick = () => {
    setParticleFx("trails", !state.fx.trails);
    showToast(state.fx.trails ? "✨ 物体运动粒子拖尾已开启！" : "已关闭运动拖尾");
  };

  // 迷你挑战赛按钮
  document.getElementById("btnChallengeCastle").onclick = () => startChallenge("castle3");
  document.getElementById("btnChallengeBowling").onclick = () => startChallenge("bowling");

  // AI 导演
  document.querySelectorAll(".mode-btn").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll(".mode-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.aiMode = b.dataset.aimode;
      document.getElementById("aiPrompt").placeholder =
        state.aiMode === "scene"
          ? "例如：搭一座8层赛博霓虹玻璃塔，然后发射2颗金色金属炮弹轰塌它..."
          : "例如：开启龙卷风并下场发光球雨，或者开启音乐律动派对...";
    };
  });
  document.getElementById("btnAiRun").onclick = () => runAiDirector();
  document.getElementById("aiPrompt").addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") runAiDirector();
  });

  // 摄像头手势控物
  const btnHand = document.getElementById("btnHandTrack");
  const handPreview = document.getElementById("handPreview");
  btnHand.onclick = async () => {
    if (handTracker.active) {
      handTracker.stop();
      handPreview.classList.add("hidden");
      btnHand.classList.remove("active");
      btnHand.textContent = "📷 开启摄像头手势控物";
      showToast("已关闭手势控物");
      return;
    }
    try {
      handPreview.classList.remove("hidden");
      btnHand.textContent = "⏳ 正在启动摄像头...";
      await handTracker.start();
      btnHand.classList.add("active");
      btnHand.textContent = "🛑 关闭摄像头手势控物";
      showToast("手势控物已就绪，举起单手试试！");
    } catch (err) {
      handPreview.classList.add("hidden");
      btnHand.textContent = "📷 开启摄像头手势控物";
      showToast(`无法开启摄像头：${err.message}`);
    }
  };
}

// ── 加载预设与初始化 ──────────────────────────────────
async function bootstrap() {
  bindUI();
  try {
    const resp = await fetch("/api/presets");
    const data = await resp.json();
    state.presets = data.presets || [];
    state.ideas = data.ideas || [];

    const presetList = document.getElementById("presetList");
    state.presets.forEach((p, idx) => {
      const card = document.createElement("button");
      card.className = `preset-card${idx === 0 ? " active" : ""}`;
      card.innerHTML = `<div class="preset-card-title">${p.title}</div><div class="preset-card-desc">${p.description}</div>`;
      card.onclick = () => {
        presetList.querySelectorAll(".preset-card").forEach((c) => c.classList.remove("active"));
        card.classList.add("active");
        loadSceneSpec(p);
        showToast(`已切换：${p.title}`);
      };
      presetList.appendChild(card);
    });

    const ideasEl = document.getElementById("aiIdeas");
    state.ideas.forEach((idea) => {
      const btn = document.createElement("button");
      btn.className = "idea-btn";
      btn.innerHTML = `<span>${idea.label}</span><span class="idea-tag">${idea.mode === "scene" ? "新场景" : "指令"}</span>`;
      btn.onclick = () => {
        document.getElementById("aiPrompt").value = idea.prompt;
        document.querySelectorAll(".mode-btn").forEach((x) => {
          x.classList.toggle("active", x.dataset.aimode === idea.mode);
        });
        state.aiMode = idea.mode;
        runAiDirector(idea.prompt, idea.mode);
      };
      ideasEl.appendChild(btn);
    });

    if (state.presets.length > 0) {
      loadSceneSpec(state.presets[0]);
    }
  } catch (err) {
    showToast(`预设加载失败：${err.message}`);
  }
}

// ── 主渲染与物理循环 ──────────────────────────────────
let lastTime = performance.now();
let fpsFrames = 0;
let fpsAcc = 0;

function animate(now) {
  requestAnimationFrame(animate);
  const rawDt = Math.min(0.05, (now - lastTime) / 1000);
  lastTime = now;

  fpsFrames++;
  fpsAcc += rawDt;
  if (fpsAcc >= 0.5) {
    document.getElementById("statFps").textContent = `${Math.round(fpsFrames / fpsAcc)} FPS`;
    fpsFrames = 0;
    fpsAcc = 0;
  }

  // 连发彩虹机枪
  if (state.blaster.firing && now - state.blaster.lastShot > 95 && entities.length < 130) {
    state.blaster.lastShot = now;
    raycaster.setFromCamera(pointerNDC, camera);
    const col = PALETTE[state.blaster.colorIdx++ % PALETTE.length];
    fireCannonAt(raycaster.ray.direction.clone().normalize(), 29, col, 0.34, 2.2, true);
  }

  // 音乐律动灯光脉冲衰减
  if (state.musicBounce.pulse > 0.01) {
    state.musicBounce.pulse *= 0.88;
    accentLight1.intensity = 18 + state.musicBounce.pulse * 32;
    accentLight2.intensity = 18 + state.musicBounce.pulse * 32;
  } else {
    accentLight1.intensity = 18;
    accentLight2.intensity = 18;
  }

  if (!state.paused) {
    // 黑洞常驻引力
    if (state.attractor.enabled) {
      attractorRing.rotation.z += rawDt * 2.4;
      const ap = state.attractor.pos;
      for (const ent of entities) {
        if (ent.body.mass === 0) continue;
        const dx = ap.x - ent.body.position.x;
        const dy = ap.y - ent.body.position.y;
        const dz = ap.z - ent.body.position.z;
        const dist = Math.max(0.7, Math.hypot(dx, dy, dz));
        const f = (state.attractor.strength * ent.body.mass) / (0.6 + dist * 0.25);
        ent.body.wakeUp();
        ent.body.applyForce(new CANNON.Vec3((dx / dist) * f, (dy / dist) * f, (dz / dist) * f));
      }
    }

    // 3D 游走龙卷风风暴
    if (state.tornado.enabled) {
      state.tornado.angle += rawDt * 0.75;
      const tx = Math.sin(state.tornado.angle) * 4.2;
      const tz = Math.sin(state.tornado.angle * 2) * 2.8;
      state.tornado.pos.set(tx, 0, tz);
      tornadoGroup.position.set(tx, 0, tz);
      tornadoRings.forEach((ring, i) => {
        ring.rotation.z += rawDt * (4.5 + i * 0.6);
        ring.position.x = Math.sin(now * 0.005 + i) * 0.18;
      });
      for (const ent of entities) {
        if (ent.body.mass === 0) continue;
        const dx = tx - ent.body.position.x;
        const dz = tz - ent.body.position.z;
        const horizDist = Math.max(0.5, Math.hypot(dx, dz));
        if (horizDist < 9.5) {
          const factor = (1 - horizDist / 9.5) * ent.body.mass;
          // 向心吸力 + 切向旋转 + 向上升力
          const pull = 28 * factor;
          const swirl = 36 * factor;
          const lift = (ent.body.position.y < 8.5 ? 24 : -6) * factor;
          ent.body.wakeUp();
          ent.body.applyForce(
            new CANNON.Vec3(
              (dx / horizDist) * pull - (dz / horizDist) * swirl,
              lift,
              (dz / horizDist) * pull + (dx / horizDist) * swirl
            )
          );
        }
      }
    }

    // 鼠标引力漩涡工具
    if (state.vortexPointer.active) {
      const vp = state.vortexPointer.pos;
      const sign = state.vortexPointer.repel ? -1 : 1;
      for (const ent of entities) {
        if (ent.body.mass === 0) continue;
        const dx = vp.x - ent.body.position.x;
        const dy = vp.y - ent.body.position.y;
        const dz = vp.z - ent.body.position.z;
        const dist = Math.max(0.8, Math.hypot(dx, dy, dz));
        const f = sign * (26 * ent.body.mass) / (0.5 + dist * 0.2);
        ent.body.wakeUp();
        ent.body.applyForce(new CANNON.Vec3((dx / dist) * f, (dy / dist) * f, (dz / dist) * f));
      }
    }

    stepHandForce();

    world.step(1 / 60, rawDt * state.timeScale, 4);
    for (const ent of entities) {
      ent.mesh.position.copy(ent.body.position);
      ent.mesh.quaternion.copy(ent.body.quaternion);
    }

    // 更新摆锤锁链连线
    for (const p of pendulums) {
      const posAttr = p.line.geometry.attributes.position;
      posAttr.setXYZ(0, p.anchorBody.position.x, p.anchorBody.position.y, p.anchorBody.position.z);
      posAttr.setXYZ(1, p.bobEnt.body.position.x, p.bobEnt.body.position.y, p.bobEnt.body.position.z);
      posAttr.needsUpdate = true;
    }

    if (state.challenge) updateChallengeProgress();
  }

  // 更新冲击波圆环
  for (let i = shockwaves.length - 1; i >= 0; i--) {
    const sw = shockwaves[i];
    sw.age += rawDt;
    const p = sw.age / sw.maxAge;
    if (p >= 1) {
      scene.remove(sw.mesh);
      sw.mesh.geometry.dispose();
      sw.mesh.material.dispose();
      shockwaves.splice(i, 1);
    } else {
      const s = 1 + p * sw.maxScale;
      sw.mesh.scale.set(s, s, 1);
      sw.mesh.material.opacity = (1 - p) * 0.85;
    }
  }

  // 更新 3D 粒子特效（烟花 / 星尘雪 / 火焰喷泉 / 物体运动拖尾）
  if (state.fx.fireworks) {
    state.fx.fwTimer += rawDt;
    if (state.fx.fwTimer > 0.72) {
      state.fx.fwTimer = 0;
      const fxPos = new THREE.Vector3((Math.random() - 0.5) * 12, 6 + Math.random() * 5, (Math.random() - 0.5) * 8);
      spawnSparks(fxPos, PALETTE[Math.floor(Math.random() * PALETTE.length)], 24, 11);
      sound.playPop();
    }
  }
  if (state.fx.snow) {
    const arr = snowGeo.attributes.position.array;
    for (let i = 0; i < snowCount; i++) {
      arr[i * 3 + 1] -= rawDt * (1.5 + (i % 5) * 0.25);
      arr[i * 3] += Math.sin(now * 0.0015 + i) * rawDt * 0.5;
      if (arr[i * 3 + 1] < 0.1) arr[i * 3 + 1] = 17.5;
    }
    snowGeo.attributes.position.needsUpdate = true;
  }
  if (state.fx.fire && Math.random() < 0.75) {
    const fc = Math.random() < 0.5 ? "#f97316" : "#facc15";
    spawnSparks(new THREE.Vector3((Math.random() - 0.5) * 0.6, 3.6, (Math.random() - 0.5) * 0.6), fc, 3, 7);
  }
  if (state.fx.trails) {
    for (let i = 0; i < entities.length; i++) {
      const ent = entities[i];
      if (ent.body.mass > 0 && ent.body.velocity.length() > 3.2 && Math.random() < 0.35) {
        spawnSparks(ent.mesh.position, ent.spec.color || "#38bdf8", 1, 1.4);
      }
    }
  }

  // 更新 3D 粒子火花
  for (let i = sparks.length - 1; i >= 0; i--) {
    const sp = sparks[i];
    sp.age += rawDt;
    if (sp.age >= sp.maxAge) {
      scene.remove(sp.mesh);
      sp.mesh.material.dispose();
      sparks.splice(i, 1);
    } else {
      sp.vel.y -= 16 * rawDt;
      sp.mesh.position.addScaledVector(sp.vel, rawDt);
      sp.mesh.rotation.x += rawDt * 8;
      sp.mesh.rotation.y += rawDt * 6;
      const life = 1 - sp.age / sp.maxAge;
      sp.mesh.scale.setScalar(life);
      sp.mesh.material.opacity = life;
    }
  }

  controls.update();
  if (state.bloomEnabled) {
    composer.render();
  } else {
    renderer.render(scene, camera);
  }
}

window.addEventListener("resize", () => {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
  composer.setSize(window.innerWidth, window.innerHeight);
});

bootstrap();
requestAnimationFrame(animate);
