// The live model. Reads the STEP SOLIDWORKS wrote, draws it properly on the
// graphics card, and moves it as the numbers change.

import * as THREE from "three";
import { OrbitControls } from "./vendor/OrbitControls.js";
import { RoomEnvironment } from "./vendor/RoomEnvironment.js";
import { STLLoader } from "./vendor/STLLoader.js";
import { detectOrientation } from "./orient.js";
import { aboutPoint, RAD, poseMatrix, frameOf, groundLevel, pitchDeg } from "./pose.js";

const GROUPS = [
  ["Frame", /frame|chassis|tub/i, "#b4bfcc"],
  ["Powertrain", /engine|motor|powertrain|drivetrain|gearbox|diff/i, "#d9a05b"],
  ["Wheels", /wheel|tyre|tire|rim|hub/i, "#4a525c"],
  ["Aero", /wing|aero|diffuser|undertray|endplate|flap|shroud|sidepod|splitter/i, "#0096ff"],
  ["Body", /body|panel|nose|cone|fairing/i, "#d4dce3"],
  ["Suspension", /suspension|wishbone|arm|damper|upright|pushrod|pullrod/i, "#8fa7bd"],
  ["Driver", /driver|dummy|helmet/i, "#e0b48f"],
];
const OTHER = ["Other", null, "#9aa5af"];
// Things that stay put while the car moves. In SOLIDWORKS the track is fixed
// and the car moves over it, so these must never take the car's pose.
const TYRE_RE = /wheel|tyre|tire|\brim\b|\boz\b/i;
const NOT_TYRE_RE = /hub|rotor|upright|brake|caliper|nut|bolt|bearing|spindle/i;
const UNSPRUNG_RE = /wheel|tyre|tire|upright|knuckle|rotor|caliper|brake|hub|spindle|\boz\b/i;
const ENV_RE = /track|ground|road|asphalt|tarmac|domain|enclosure|wind.?tunnel|tunnel|boundary|fluid|\bair\b/i;

export function groupOf(name) {
  for (const g of GROUPS) if (g[1].test(name || "")) return g;
  return OTHER;
}

// "D15 Frame (Solid Tubing) 29OCT2026 FINAL" -> "D15 Frame"
export function prettyName(name) {
  return String(name || "Part").replace(/\s*\(.*?\)\s*/g, " ").replace(/\b\d{1,2}[A-Z]{3}\d{4}\b/g, "").replace(/\bFINAL\b/i, "").replace(/\s+/g, " ").trim() || "Part";
}

const FLAT_FOV = 3;
const QUALITY = { draft: 0.04, normal: 0.015, fine: 0.006 };

export class CarViewer {
  constructor(host, hooks) {
    this.host = host;
    this.hooks = hooks || {};
    this.parts = [];
    this.orient = null;
    this.base = null;
    this.values = null;
    this.setup = {};
    this.flags = { flipNose: false, flipRoll: false, flipYaw: false, flipSteer: false };
    this.viewName = "iso";
    this.ghostOn = false;
    this.guidesOn = true;
    this.dirty = true;
    this.ground = 0;
    this.matrix = new THREE.Matrix4();
    this.rawStep = null;
    this.drag = null;

    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.05;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.setClearColor(0x000000, 0);
    this.canvas = this.renderer.domElement;
    this.canvas.className = "viewer-canvas";
    host.appendChild(this.canvas);

    this.scene = new THREE.Scene();
    const pm = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pm.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environmentIntensity = 0.55;

    this.key = new THREE.DirectionalLight(0xffffff, 2.2);
    this.key.castShadow = true;
    this.key.shadow.mapSize.set(2048, 2048);
    this.key.shadow.bias = -0.0004;
    this.scene.add(this.key, this.key.target);
    this.scene.add(new THREE.HemisphereLight(0xcfe9ff, 0x1a2420, 0.55));

    this.carGroup = new THREE.Group();
    this.carGroup.matrixAutoUpdate = false;
    this.ghostGroup = new THREE.Group();
    this.ghostGroup.visible = false;
    this.floor = new THREE.Group();
    this.guides = new THREE.Group();
    this.envGroup = new THREE.Group();
    this.scene.add(this.floor, this.envGroup, this.carGroup, this.ghostGroup, this.guides);

    this.persp = new THREE.PerspectiveCamera(30, 1, 0.5, 4000);
    this.ortho = new THREE.OrthographicCamera(-50, 50, 50, -50, 0.5, 4000);
    this.camera = this.persp;
    this.controls = new OrbitControls(this.camera, this.canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.12;
    this.controls.addEventListener("change", () => { this.dirty = true; });

    this.overlay = document.createElement("div");
    this.overlay.className = "viewer-labels";
    host.appendChild(this.overlay);
    this.labels = {};
    for (const k of ["front", "rear", "cog", "nose"]) {
      const d = document.createElement("div");
      d.className = "vlabel vlabel-" + k;
      this.overlay.appendChild(d);
      this.labels[k] = d;
    }
    this.triad = document.createElement("canvas");
    this.triad.className = "viewer-triad";
    this.triad.width = this.triad.height = 120;
    host.appendChild(this.triad);

    this.empty = document.createElement("div");
    this.empty.className = "viewer-empty";
    host.appendChild(this.empty);

    this._wire();
    this._observe();
    this._loop = this._loop.bind(this);
    requestAnimationFrame(this._loop);
  }

  // ------------------------------------------------------------- loading
  say(text) { if (this.hooks.onStatus) this.hooks.onStatus(text); }

  showEmpty(html) {
    this.empty.innerHTML = html || "";
    this.empty.style.display = html ? "flex" : "none";
  }

  async loadBuffer(buffer, fileName, quality) {
    const isStl = /\.stl$/i.test(fileName || "");
    this.rawStep = buffer.slice(0);
    this.say("Reading " + fileName + ". A big assembly takes a few seconds.");
    const t0 = performance.now();
    let meshes;
    if (isStl) {
      const geo = new STLLoader().parse(buffer);
      meshes = [{ name: "Model", position: geo.attributes.position.array, normal: geo.attributes.normal ? geo.attributes.normal.array : null, index: null }];
    } else {
      meshes = await this._readStep(buffer, QUALITY[quality || "normal"] || QUALITY.normal);
    }
    this._meshes = meshes;
    this._build(meshes);
    const ms = Math.round(performance.now() - t0);
    this.say("Loaded " + this.parts.length + " parts in " + (ms / 1000).toFixed(1) + " s.");
    if (this.hooks.onVehicle) this.hooks.onVehicle(this.vehicleDims());
    return { parts: this.partList(), orientation: this.orientInfo(), ms };
  }

  _readStep(buffer, deflection) {
    return new Promise((resolve, reject) => {
      const w = new Worker("vendor/occt-worker.js");
      w.onmessage = (ev) => {
        w.terminate();
        if (ev.data.ok) resolve(ev.data.meshes);
        else reject(new Error(ev.data.error || "OpenCascade could not read that STEP file."));
      };
      w.onerror = (e) => { w.terminate(); reject(new Error("The STEP reader crashed: " + (e.message || e))); };
      w.postMessage({
        buffer, params: { linearUnit: "inch", linearDeflectionType: "bounding_box_ratio", linearDeflection: deflection, angularDeflection: 0.3 },
      }, [buffer]);
    });
  }

  _clearParts() {
    for (const grp of [this.carGroup, this.ghostGroup, this.envGroup]) {
      while (grp.children.length) {
        const c = grp.children.pop();
        c.traverse((n) => { if (n.geometry && !n.userData.shared) n.geometry.dispose(); if (n.material) n.material.dispose(); });
      }
    }
    this.parts = [];
  }

  _build(meshes) {
    this._clearParts();
    const info = [];
    const rules = this.rules || { ratio: 2.2, forced: {} };
    let envFlags = meshes.map((m) => ENV_RE.test(m.name || ""));
    // Unnamed parts (a track comes through as "Part") are caught by size:
    // anything much bigger than the frame is scenery, not the car.
    const diag = (m) => {
      const a = m.position; const lo = [1e30, 1e30, 1e30], hi = [-1e30, -1e30, -1e30];
      for (let i = 0; i < a.length; i += 3) for (let k = 0; k < 3; k++) { const v = a[i + k]; if (v < lo[k]) lo[k] = v; if (v > hi[k]) hi[k] = v; }
      return Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]);
    };
    const fi = meshes.findIndex((m, i) => !envFlags[i] && /frame|chassis|tub/i.test(m.name || ""));
    if (fi >= 0) {
      const fd = diag(meshes[fi]);
      if (rules.ratio > 0) meshes.forEach((m, i) => { if (i !== fi && diag(m) > fd * rules.ratio) envFlags[i] = true; });
    }
    // A very thin, very wide plate is a road or a ground plane, however it
    // is named and whatever the size rule is set to.
    const dims = (m) => {
      const a = m.position; const lo = [1e30, 1e30, 1e30], hi = [-1e30, -1e30, -1e30];
      for (let i = 0; i < a.length; i += 3) for (let k = 0; k < 3; k++) { const v = a[i + k]; if (v < lo[k]) lo[k] = v; if (v > hi[k]) hi[k] = v; }
      return [hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]].sort((p, q) => p - q);
    };
    if (fi >= 0) {
      const fd = diag(meshes[fi]);
      meshes.forEach((m, i) => { if (i === fi || envFlags[i]) return; const d = dims(m); if (d[2] > fd * 0.9 && d[0] < d[2] * 0.04) envFlags[i] = true; });
    }
    // Anything the person pinned by hand beats the rules. true = scenery,
    // false = car, "wheel" = unsprung (stays on the ground).
    const pinned = (m) => rules.forced[m.name];
    meshes.forEach((m, i) => { const f = pinned(m); if (f === true) envFlags[i] = true; else if (f === false || f === "wheel") envFlags[i] = false; });
    if (envFlags.every(Boolean)) envFlags = envFlags.map(() => false);
    meshes.forEach((m, i) => {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(m.position, 3));
      if (m.normal) geo.setAttribute("normal", new THREE.BufferAttribute(m.normal, 3));
      if (m.index) geo.setIndex(new THREE.BufferAttribute(m.index, 1));
      if (!m.normal) geo.computeVertexNormals();
      geo.computeBoundingBox();

      const env = envFlags[i];
      const [group, , colour] = env ? ["Environment", null, "#2c3a35"] : groupOf(m.name);
      const mat = env
        ? new THREE.MeshStandardMaterial({ color: colour, metalness: 0.1, roughness: 0.9, transparent: true, opacity: 0.55, side: THREE.DoubleSide })
        : new THREE.MeshStandardMaterial({ color: colour, metalness: 0.35, roughness: 0.42 });
      const mesh = new THREE.Mesh(geo, mat);
      mesh.castShadow = !env;
      mesh.receiveShadow = true;
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 38), new THREE.LineBasicMaterial({ color: 0x0a0f0d, transparent: true, opacity: env ? 0.15 : 0.38 }));
      mesh.add(edges);
      (env ? this.envGroup : this.carGroup).add(mesh);

      const ghost = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: 0x0096ff, wireframe: true, transparent: true, opacity: 0.16, depthWrite: false }));
      ghost.userData.shared = true;
      ghost.visible = !env;
      this.ghostGroup.add(ghost);

      const arr = m.position;
      const nm = m.name || "";
      const isWheel = !env && TYRE_RE.test(nm) && !NOT_TYRE_RE.test(nm);
      const f = pinned(m);
      const isUnsprung = !env && (f === "wheel" || (f !== false && (group === "Wheels" || UNSPRUNG_RE.test(nm))));
      if (isUnsprung) mesh.matrixAutoUpdate = false;
      const centre = new THREE.Vector3(); geo.boundingBox.getCenter(centre);
      this.parts.push({ isWheel, isUnsprung, centre, index: i, name: m.name, pretty: prettyName(m.name), group, colour, env, mesh, ghost, edges, visible: true, positions: arr, tris: m.index ? m.index.length / 3 : arr.length / 9 });
      info.push(m.name);
    });
    this._orientate();
    this._fitAll();
    this.showEmpty("");
  }

  // ------------------------------------------------- hand over to the game
  // The car as it is loaded (scenery left out, hidden parts left out), turned
  // into the game's frame: Y up from the ground, +Z to the nose, origin under
  // the middle, metres. Returns an ArrayBuffer in the car_mesh.bin layout, or
  // throws with a plain reason.
  gameExport(maxTris = 3000000) {
    const o = this.orient;
    const parts = this.parts.filter((p) => !p.env && p.visible && p.positions && p.positions.length >= 9);
    if (!o || !parts.length) throw new Error("There is no car on screen yet. Capture the geometry or load a STEP first.");
    const tris = parts.reduce((a, p) => a + p.tris, 0);
    if (tris > maxTris) throw new Error("The car has " + tris.toLocaleString() + " triangles, which is too heavy for the game. Set the mesh quality to Draft, capture again, then send it.");
    const up = o.up, fwd = o.fwd, side = [up[1] * fwd[2] - up[2] * fwd[1], up[2] * fwd[0] - up[0] * fwd[2], up[0] * fwd[1] - up[1] * fwd[0]];
    const dot = (a, x, y, z) => a[0] * x + a[1] * y + a[2] * z;
    let lo = [1e30, 1e30, 1e30], hi = [-1e30, -1e30, -1e30];
    for (const p of parts) { const a = p.positions; for (let i = 0; i < a.length; i += 3) { const v = [dot(side, a[i], a[i + 1], a[i + 2]), dot(up, a[i], a[i + 1], a[i + 2]), dot(fwd, a[i], a[i + 1], a[i + 2])]; for (let k = 0; k < 3; k++) { if (v[k] < lo[k]) lo[k] = v[k]; if (v[k] > hi[k]) hi[k] = v[k]; } } }
    // CAD comes in inches, millimetres or metres. A Formula SAE car is about 3 m long.
    const len = hi[2] - lo[2], scale = len > 500 ? 0.001 : len > 30 ? 0.0254 : 1;
    const mid = [(lo[0] + hi[0]) / 2, lo[1], (lo[2] + hi[2]) / 2];
    const conv = (x, y, z) => [(dot(side, x, y, z) - mid[0]) * scale, (dot(up, x, y, z) - mid[1]) * scale, (dot(fwd, x, y, z) - mid[2]) * scale];
    const head = { schema: 1, app: "pose-assistant", units: "m", size: [(hi[0] - lo[0]) * scale, (hi[1] - lo[1]) * scale, len * scale], parts: [] };
    const chunks = []; let bytes = 0;
    for (const p of parts) {
      const a = p.positions, out = new Float32Array(a.length);
      for (let i = 0; i < a.length; i += 3) { const v = conv(a[i], a[i + 1], a[i + 2]); out[i] = v[0]; out[i + 1] = v[1]; out[i + 2] = v[2]; }
      let idx = p.mesh.geometry.index ? p.mesh.geometry.index.array : null;
      if (!idx) { idx = new Uint32Array(a.length / 3); for (let i = 0; i < idx.length; i++) idx[i] = i; }
      const index = idx instanceof Uint32Array ? idx : Uint32Array.from(idx);
      const c = p.centre, spins = p.isWheel || (p.isUnsprung && p.group === "Wheels");
      head.parts.push({ name: String(p.pretty || p.name || "").slice(0, 60), colour: p.colour, wheel: !!spins, centre: conv(c.x, c.y, c.z).map((x) => +x.toFixed(4)), vcount: out.length / 3, icount: index.length });
      chunks.push(out, index); bytes += out.byteLength + index.byteLength;
    }
    const json = new TextEncoder().encode(JSON.stringify(head)), pad = (4 - (12 + json.length) % 4) % 4;
    const buf = new ArrayBuffer(12 + json.length + pad + bytes), dv = new DataView(buf), u8 = new Uint8Array(buf);
    u8.set([79, 67, 65, 82], 0); dv.setUint32(4, 1, true); dv.setUint32(8, json.length, true); u8.set(json, 12);
    let at = 12 + json.length + pad;
    for (const ch of chunks) { u8.set(new Uint8Array(ch.buffer, ch.byteOffset, ch.byteLength), at); at += ch.byteLength; }
    return { buffer: buf, parts: head.parts.length, tris, size: head.size, wheels: head.parts.filter((p) => p.wheel).length };
  }

  // --------------------------------------------------------- orientation
  _orientate() {
    let pts = this.parts.filter((p) => !p.env && p.positions && p.positions.length >= 3).map((p) => ({ name: p.name, positions: p.positions }));
    if (!pts.length) pts = this.parts.filter((p) => p.positions && p.positions.length >= 3).map((p) => ({ name: p.name, positions: p.positions }));
    if (!pts.length) { this.showEmpty("The STEP has no geometry in it. Capture again once SOLIDWORKS has loaded every part."); return; }
    let o = detectOrientation(pts);
    if (this.flags.flipNose) o = detectOrientation(pts, -o.noseSign);
    this.orient = o;
    const b = this.orient.bounds;
    this.centre = new THREE.Vector3(...b.mid);
    this.radius = Math.hypot(...b.span) / 2;
    this._buildFloor();
    this._applyPose();
    this.setView(this.viewName, true);
    if (this.hooks.onOrientation) this.hooks.onOrientation(this.orientInfo());
  }

  // ratio: parts bigger than this many frames across are scenery (0 = off).
  // forced: { partName: true (scenery) | false (car) } overrides the rules.
  setSceneryRules(rules) {
    this.rules = { ratio: Number.isFinite(rules.ratio) ? rules.ratio : 2.2, forced: rules.forced || {} };
    if (this._meshes && this.parts.length) { this._build(this._meshes); return this.partList(); }
    return null;
  }

  orientInfo() {
    const o = this.orient;
    if (!o) return null;
    const dirName = (v) => { const k = v.findIndex((x) => x !== 0); return (v[k] > 0 ? "+" : "-") + "XYZ"[k]; };
    return {
      up: "+" + o.upAxis.toUpperCase(), length: o.lengthAxis.toUpperCase(), nose: dirName(o.fwd),
      upWhy: o.upWhy, noseWhy: o.noseWhy,
      size: o.bounds.span.map((x) => +x.toFixed(1)),
      ridePoints: o.ridePoints,
    };
  }

  setFlags(flags) {
    const nose = !!this.flags.flipNose;
    Object.assign(this.flags, flags);
    if (this.parts.length && !!this.flags.flipNose !== nose) this._orientate();
    else this._applyPose();
  }

  // ---------------------------------------------------------- floor etc.
  _buildFloor() {
    while (this.floor.children.length) { const c = this.floor.children.pop(); if (c.geometry) c.geometry.dispose(); if (c.material) c.material.dispose(); }
    const o = this.orient, U = new THREE.Vector3(...o.up);
    this.ground = groundLevel(o, this.base ? this.base.front_ride_height : 0);
    const size = this.radius * 5;
    const grid = new THREE.GridHelper(size, Math.round(size / 6), 0x2f8a57, 0x1b2923);
    grid.material.transparent = true; grid.material.opacity = 0.45; grid.material.depthWrite = false;
    const shadow = new THREE.Mesh(new THREE.PlaneGeometry(size, size), new THREE.ShadowMaterial({ opacity: 0.38 }));
    shadow.rotation.x = -Math.PI / 2; shadow.receiveShadow = true; shadow.position.y = 0.01;
    const holder = new THREE.Group();
    holder.add(grid, shadow);
    const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), U);
    this.floor.quaternion.copy(q);
    const c = this.centre.clone();
    const onFloor = c.clone().addScaledVector(U, this.ground - c.dot(U));
    this.floor.position.copy(onFloor);
    this.floor.add(holder);

    this.key.position.copy(this.centre).addScaledVector(U, this.radius * 2.4).addScaledVector(new THREE.Vector3(...o.fwd), this.radius * 0.9).addScaledVector(new THREE.Vector3().crossVectors(new THREE.Vector3(...o.fwd), U), -this.radius * 1.2);
    this.key.target.position.copy(this.centre);
    const s = this.radius * 1.6;
    Object.assign(this.key.shadow.camera, { left: -s, right: s, top: s, bottom: -s, near: 1, far: this.radius * 8 });
    this.key.shadow.camera.updateProjectionMatrix();
    this._buildGuides();
  }

  _buildGuides() {
    while (this.guides.children.length) { const c = this.guides.children.pop(); if (c.geometry) c.geometry.dispose(); if (c.material) c.material.dispose(); }
    const mk = (colour, dash) => new THREE.LineDashedMaterial({ color: colour, dashSize: 1.2, gapSize: 0.8, depthTest: false, transparent: true, opacity: 0.9 });
    const line = (mat) => { const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(), new THREE.Vector3(0, 1, 0)]), mat); l.renderOrder = 10; l.frustumCulled = false; this.guides.add(l); return l; };
    this.gl = { front: line(mk(0x0096ff)), rear: line(mk(0x0096ff)), roll: line(mk(0xe0a24a)), yaw: line(mk(0xe0a24a)) };
    this.guides.visible = this.guidesOn;
  }

  _setLine(l, a, b) {
    l.geometry.setFromPoints([a, b]);
    l.computeLineDistances();
  }

  // ---------------------------------------------------------------- pose
  setBaseline(values, setup) {
    this.base = Object.assign({}, values);
    if (setup) this.setup = Object.assign({}, setup);
    if (this.orient) this._buildFloor();
    this._applyPose();
  }

  setValues(values, setup) {
    this.values = Object.assign({}, values);
    if (setup) this.setup = Object.assign({}, setup);
    this._applyPose();
  }

  hasModel() { return this.parts.length > 0; }

  _wheelSides() {
    const o = this.orient;
    const fr = frameOf(o, this.setup);
    const wheels = this.parts.filter((p) => p.isWheel);
    const info = wheels.map((p) => ({ p, along: p.centre.clone().sub(fr.cog).dot(fr.F), side: p.centre.clone().sub(fr.cog).dot(fr.R) }));
    return { fr, info };
  }

  // Parts under the springs stay on the ground when the chassis rolls or
  // heaves. They follow yaw, and the front ones turn with the steering about
  // the centre of the tire on their own corner.
  _placeUnsprung() {
    if (!this.orient || !this.values) return;
    const un = this.parts.filter((p) => p.isUnsprung);
    if (!un.length) return;
    const { fr, info } = this._wheelSides();
    const base = this.base || this.values, cur = this.values;
    const sign = this.flags.flipSteer ? -1 : 1;
    const dl = ((cur.left_steer || 0) - (base.left_steer || 0)) * sign * RAD;
    const dr = ((cur.right_steer || 0) - (base.right_steer || 0)) * sign * RAD;
    const still = Object.assign({}, cur, { roll_angle: base.roll_angle, front_ride_height: base.front_ride_height, rear_ride_height: base.rear_ride_height });
    const yawOnly = poseMatrix(this.orient, base, still, this.setup, this.flags);
    const inv = this.matrix.clone().invert();
    const toWorld = inv.multiply(yawOnly);
    const cogv = fr.cog;
    for (const p of un) {
      const rel = p.centre.clone().sub(cogv);
      const along = rel.dot(fr.F), side = rel.dot(fr.R);
      let ang = 0, pivot = p.centre;
      if (along > 0) {
        ang = side < 0 ? dl : dr;
        let best = null, bd = 1e30;
        for (const w of info) {
          if (w.along > 0 && (w.side < 0) === (side < 0)) { const d = w.p.centre.distanceToSquared(p.centre); if (d < bd) { bd = d; best = w; } }
        }
        if (best) pivot = best.p.centre;
      }
      const steer = Math.abs(ang) < 1e-9 ? new THREE.Matrix4() : aboutPoint(pivot, fr.U, -ang);
      p.mesh.matrix.multiplyMatrices(toWorld, steer);
      p.mesh.matrixWorldNeedsUpdate = true;
    }
  }

  // Wheelbase and front track, read off the wheel parts. Null if there are
  // not four wheels to measure.
  vehicleDims() {
    if (!this.orient) return null;
    const { info } = this._wheelSides();
    // A rim and its tire are separate parts, so average each corner.
    const corner = (front, left) => {
      const c = info.filter((w) => (w.along > 0) === front && (w.side < 0) === left);
      if (!c.length) return null;
      return { along: c.reduce((s, x) => s + x.along, 0) / c.length, side: c.reduce((s, x) => s + x.side, 0) / c.length };
    };
    const fl = corner(true, true), fr = corner(true, false), rl = corner(false, true), rr = corner(false, false);
    if (!fl || !fr || !rl || !rr) return null;
    return {
      wheelbase: (fl.along + fr.along) / 2 - (rl.along + rr.along) / 2,
      track: Math.abs(fl.side - fr.side),
      rearTrack: Math.abs(rl.side - rr.side),
    };
  }

  _applyPose() {
    if (!this.orient || !this.values) return;
    if (!this.base) this.base = Object.assign({}, this.values);
    this.matrix = poseMatrix(this.orient, this.base, this.values, this.setup, this.flags);
    this.carGroup.matrix.copy(this.matrix);
    this.carGroup.matrixWorldNeedsUpdate = true;
    this._placeUnsprung();
    this._updateGuides();
    this.dirty = true;
  }

  _updateGuides() {
    if (!this.gl) return;
    const o = this.orient, fr = frameOf(o, this.setup);
    const U = fr.U, g = this.ground;
    const down = (p) => p.clone().addScaledVector(U, g - p.dot(U));
    const fNow = fr.front.clone().applyMatrix4(this.matrix);
    const rNow = fr.rear.clone().applyMatrix4(this.matrix);
    this._setLine(this.gl.front, fNow, down(fNow));
    this._setLine(this.gl.rear, rNow, down(rNow));
    const len = this.radius * 1.5;
    const rp = fr.rollPivot;
    this._setLine(this.gl.roll, rp.clone().addScaledVector(fr.F, -len), rp.clone().addScaledVector(fr.F, len));
    const yp = fr.yawPivot;
    this._setLine(this.gl.yaw, yp.clone().addScaledVector(U, -(yp.dot(U) - g)), yp.clone().addScaledVector(U, this.radius * 1.3));
    this.pts = { front: fNow, rear: rNow, frontGround: down(fNow), rearGround: down(rNow), cog: fr.cog.clone().applyMatrix4(this.matrix), nose: fNow.clone().addScaledVector(fr.F, 3) };
  }

  // ---------------------------------------------------------------- view
  setView(name, keep) {
    this.viewName = name;
    if (!this.orient) { this._chrome(); return; }
    const o = this.orient;
    const U = new THREE.Vector3(...o.up), F = new THREE.Vector3(...o.fwd);
    const R = new THREE.Vector3().crossVectors(F, U).normalize();
    const c = this.centre, D = this.radius * 4;
    const span = (v) => Math.abs(v.x) * o.bounds.span[0] + Math.abs(v.y) * o.bounds.span[1] + Math.abs(v.z) * o.bounds.span[2];
    const L = span(F), W = span(R), H = span(U);
    const aspect = Math.max(this.canvas.clientWidth, 1) / Math.max(this.canvas.clientHeight, 1);
    const flat = { side: [R.clone().multiplyScalar(-1), U, L, H], rear: [F.clone().multiplyScalar(-1), U, W, H], front: [F.clone(), U, W, H], top: [U.clone(), F, W, L] }[name];

    if (flat) {
      const [pos, up, wide, tall] = flat;
      this.camera = this.ortho;
      const viewH = Math.max(tall * 1.55, (wide * 1.25) / aspect, this.radius * 0.5);
      this._viewH = viewH;
      this.ortho.up.copy(up);
      this.ortho.position.copy(c).addScaledVector(pos, D);
      this.ortho.zoom = 1;
      this._sizeOrtho();
      this.controls.object = this.ortho;
      this.controls.target.copy(c);
      this.ortho.lookAt(c);
      this.controls.enableRotate = false;
      this.controls.mouseButtons = { LEFT: null, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.PAN };
      this.canvas.style.cursor = "ns-resize";
    } else {
      this.camera = this.persp;
      this.persp.up.copy(U);
      const dir = new THREE.Vector3().addScaledVector(R, -0.8).addScaledVector(F, 1.0).addScaledVector(U, 0.62).normalize();
      this.persp.position.copy(c).addScaledVector(dir, this.radius * 3.9);
      this.controls.object = this.persp;
      this.controls.target.copy(c);
      this.persp.lookAt(c);
      this.controls.enableRotate = true;
      this.controls.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };
      this.canvas.style.cursor = "grab";
    }
    this.controls.update();
    this._chrome();
    this.dirty = true;
  }

  // Where the camera should end up for a view: direction, up, and how much
  // of the world it shows (h is half the visible height at the centre).
  _viewSpec(name) {
    const o = this.orient;
    const U = new THREE.Vector3(...o.up), F = new THREE.Vector3(...o.fwd);
    const R = new THREE.Vector3().crossVectors(F, U).normalize();
    const span = (v) => Math.abs(v.x) * o.bounds.span[0] + Math.abs(v.y) * o.bounds.span[1] + Math.abs(v.z) * o.bounds.span[2];
    const L = span(F), W = span(R), H = span(U);
    const aspect = Math.max(this.canvas.clientWidth, 1) / Math.max(this.canvas.clientHeight, 1);
    const flat = { side: [R.clone().multiplyScalar(-1), U, L, H], rear: [F.clone().multiplyScalar(-1), U, W, H], front: [F.clone(), U, W, H], top: [U.clone(), F, W, L] }[name];
    if (flat) {
      const [pos, up, wide, tall] = flat;
      const viewH = Math.max(tall * 1.55, (wide * 1.25) / aspect, this.radius * 0.5);
      return { dir: pos.clone().normalize(), up: up.clone(), h: viewH / 2, fov: FLAT_FOV };
    }
    const dir = new THREE.Vector3().addScaledVector(R, -0.8).addScaledVector(F, 1.0).addScaledVector(U, 0.62).normalize();
    const d = this.radius * 3.9;
    return { dir, up: U.clone(), h: d * Math.tan(15 * RAD), fov: 30 };
  }

  _camState() {
    const cam = this.camera, t = this.controls.target;
    const dir = cam.position.clone().sub(t).normalize();
    if (cam === this.ortho) return { dir, up: cam.up.clone(), h: (this._viewH || 100) / 2 / (cam.zoom || 1), fov: FLAT_FOV };
    const d = cam.position.distanceTo(t);
    return { dir, up: cam.up.clone(), h: d * Math.tan(cam.fov * RAD / 2), fov: cam.fov };
  }

  // Swing round to a view instead of jumping. Orbit the direction, ease the
  // zoom, and blend between perspective and flat the way a camera dolly does.
  goView(name) {
    if (!this.orient || !this.parts.length || name === this.viewName && !this.anim) { this.setView(name); return; }
    const from = this._camState(), to = this._viewSpec(name);
    const quat = (s) => new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().lookAt(s.dir, new THREE.Vector3(), s.up));
    const q0 = quat(from), q1 = quat(to);
    const angle = q0.angleTo(q1);
    const dur = 420 + Math.min(angle / Math.PI, 1) * 520;
    this.viewName = name;
    this.anim = { t0: performance.now(), dur, q0, q1, from, to, c0: this.controls.target.clone(), name };
    this.camera = this.persp;
    this.controls.object = this.persp;
    this.controls.enabled = false;
    this._chrome();
    this._stepAnim(performance.now());
  }

  _stepAnim(now) {
    const a = this.anim;
    if (!a) return false;
    const k = Math.min(1, (now - a.t0) / a.dur);
    const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
    const q = a.q0.clone().slerp(a.q1, e);
    const dir = new THREE.Vector3(0, 0, 1).applyQuaternion(q);
    const up = new THREE.Vector3(0, 1, 0).applyQuaternion(q);
    const h = Math.exp(Math.log(a.from.h) * (1 - e) + Math.log(a.to.h) * e);
    const fov = a.from.fov + (a.to.fov - a.from.fov) * e;
    const t = a.c0.clone().lerp(this.centre, e);
    const d = h / Math.tan(fov * RAD / 2);
    const p = this.persp;
    p.fov = fov; p.up.copy(up);
    p.near = Math.max(0.5, d - this.radius * 6); p.far = d + this.radius * 6;
    p.position.copy(t).addScaledVector(dir, d);
    p.lookAt(t);
    p.updateProjectionMatrix();
    this.controls.target.copy(t);
    this.dirty = true;
    if (k >= 1) {
      this.anim = null;
      this.controls.enabled = true;
      p.fov = 30; p.near = 0.5; p.far = 4000; p.updateProjectionMatrix();
      this.setView(a.name);
    }
    return true;
  }

  _fitAll() { this.setView(this.viewName === "iso" ? "iso" : this.viewName, true); }

  _sizeOrtho() {
    const aspect = Math.max(this.canvas.clientWidth, 1) / Math.max(this.canvas.clientHeight, 1);
    const h = this._viewH || 100;
    Object.assign(this.ortho, { left: -h * aspect / 2, right: h * aspect / 2, top: h / 2, bottom: -h / 2 });
    this.ortho.updateProjectionMatrix();
  }

  _chrome() {
    const flat = ["side", "rear", "top", "front"].includes(this.viewName);
    this.host.dataset.view = this.viewName;
    this.floor.visible = this.viewName !== "top";
    this.host.dataset.flat = flat ? "1" : "0";
    for (const k of ["front", "rear"]) this.labels[k].style.display = flat || this.viewName === "iso" ? "" : "none";
  }

  setGhost(on) { this.ghostOn = !!on; this.ghostGroup.visible = this.ghostOn && this.parts.length > 0; this.dirty = true; }
  setGuides(on) { this.guidesOn = !!on; this.guides.visible = this.guidesOn; this.overlay.style.display = this.guidesOn ? "" : "none"; this.dirty = true; }

  setPartVisible(i, on) {
    const p = this.parts[i]; if (!p) return;
    p.visible = !!on; p.mesh.visible = !!on; p.ghost.visible = !!on && !p.env; this.dirty = true;
  }

  partList() {
    return this.parts.map((p) => ({ index: p.index, name: p.pretty, raw: p.name, group: p.group, colour: p.colour, tris: Math.round(p.tris), visible: p.visible, env: !!p.env, unsprung: !!p.isUnsprung }));
  }

  // -------------------------------------------------------------- picking
  _wire() {
    const c = this.canvas;
    c.addEventListener("pointerdown", (e) => this._down(e));
    c.addEventListener("pointermove", (e) => this._move(e));
    c.addEventListener("pointerup", (e) => this._up(e));
    c.addEventListener("pointercancel", (e) => this._up(e));
    c.addEventListener("dblclick", () => this.setView(this.viewName));
  }

  _screen(p) {
    const v = p.clone().project(this.camera);
    const r = this.canvas.getBoundingClientRect();
    return { x: (v.x + 1) / 2 * r.width, y: (1 - v.y) / 2 * r.height };
  }

  unitsPerPixel() {
    return this._viewH / this.ortho.zoom / Math.max(this.canvas.clientHeight, 1);
  }

  _down(e) {
    if (e.button !== 0 || !this.orient || this.host.dataset.flat !== "1" || !this.values) return;
    const r = this.canvas.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    const name = this.viewName;
    let key = null;
    if (name === "side" || name === "front") {
      if (name === "front") return;
      const o = this.orient;
      const F = new THREE.Vector3(...o.fwd);
      const a = this._screen(this.centre), b = this._screen(this.centre.clone().add(F));
      const noseRight = b.x > a.x;
      const nearNose = noseRight ? x > a.x : x < a.x;
      key = nearNose ? "front_ride_height" : "rear_ride_height";
    } else if (name === "rear") key = "roll_angle";
    else if (name === "top") key = "yaw_angle";
    if (!key) return;
    this.drag = { key, x0: e.clientX, y0: e.clientY, v0: this.values[key] || 0, id: e.pointerId };
    this.canvas.setPointerCapture(e.pointerId);
    this.canvas.style.cursor = name === "side" ? "ns-resize" : "ew-resize";
    e.preventDefault();
  }

  _move(e) {
    if (!this.drag) return;
    const d = this.drag, dx = e.clientX - d.x0, dy = e.clientY - d.y0;
    let v;
    if (d.key.endsWith("ride_height")) v = Math.max(0, d.v0 - dy * this.unitsPerPixel());
    else if (d.key === "roll_angle") v = Math.max(-45, Math.min(45, d.v0 + dx * 0.22));
    else {
      const lim = this.hooks.yawLimits ? this.hooks.yawLimits() : [-99, 79];
      v = Math.max(lim[0], Math.min(lim[1], d.v0 + dx * 0.3));
    }
    v = Math.round(v * 100) / 100;
    this.values[d.key] = v;
    this._applyPose();
    if (this.hooks.onDrag) this.hooks.onDrag(d.key, v, false);
  }

  _up(e) {
    if (!this.drag) return;
    const key = this.drag.key;
    this.drag = null;
    try { this.canvas.releasePointerCapture(e.pointerId); } catch (_) { /* gone already */ }
    if (this.hooks.onDrag) this.hooks.onDrag(key, this.values[key], true);
  }

  // ------------------------------------------------------------ snapshot
  // The same camera twice: the car as captured, then the car as it is now.
  snapshotPair(width) {
    if (!this.parts.length) return null;
    const grab = (identity) => {
      const keep = this.carGroup.matrix.clone();
      const un = this.parts.filter((p) => p.isUnsprung), unKeep = un.map((p) => p.mesh.matrix.clone());
      if (identity) { this.carGroup.matrix.identity(); un.forEach((p) => p.mesh.matrix.identity()); }
      const ghost = this.ghostGroup.visible, guides = this.guides.visible;
      this.ghostGroup.visible = false; this.guides.visible = false;
      this.renderer.render(this.scene, this.camera);
      const out = document.createElement("canvas");
      const w = width || 520, h = Math.round(w * this.canvas.height / Math.max(this.canvas.width, 1));
      out.width = w; out.height = h;
      const g = out.getContext("2d");
      g.fillStyle = "#0c110f"; g.fillRect(0, 0, w, h);
      g.drawImage(this.canvas, 0, 0, w, h);
      const url = out.toDataURL("image/png");
      this.carGroup.matrix.copy(keep);
      un.forEach((p, i) => p.mesh.matrix.copy(unKeep[i]));
      this.ghostGroup.visible = ghost; this.guides.visible = guides;
      return url;
    };
    const before = grab(true), after = grab(false);
    this.dirty = true;
    return { before, after };
  }

  png() {
    this.renderer.render(this.scene, this.camera);
    return this.canvas.toDataURL("image/png");
  }

  // ----------------------------------------------------------------- loop
  _observe() {
    const fit = () => {
      const w = this.host.clientWidth, h = this.host.clientHeight;
      if (!w || !h) return;
      this.renderer.setSize(w, h, false);
      this.canvas.style.width = "100%"; this.canvas.style.height = "100%";
      this.persp.aspect = w / h; this.persp.updateProjectionMatrix();
      if (this.camera === this.ortho && this.orient && !this.anim) this.setView(this.viewName); else this._sizeOrtho();
      this.dirty = true;
    };
    this._fit = fit;
    new ResizeObserver(fit).observe(this.host);
    fit();
  }

  _loop() {
    requestAnimationFrame(this._loop);
    if (this.anim) this._stepAnim(performance.now());
    if (this.controls.update() || this.dirty) {
      this.dirty = false;
      this.renderer.render(this.scene, this.camera);
      this._drawLabels();
      this._drawTriad();
    }
  }

  _label(el, p, text, dx, dy) {
    if (!p || !this.guidesOn) { el.style.display = "none"; return; }
    const s = this._screen(p);
    el.style.display = "";
    el.style.transform = "translate(" + (s.x + (dx || 0)) + "px," + (s.y + (dy || 0)) + "px)";
    if (text !== undefined) el.textContent = text;
  }

  _drawLabels() {
    if (!this.pts || !this.values) return;
    const v = this.values;
    const f = Number(v.front_ride_height), r = Number(v.rear_ride_height);
    this._label(this.labels.front, this.pts.frontGround.clone().lerp(this.pts.front, 0.5), "FRONT " + (isFinite(f) ? f.toFixed(2) : "--") + " in", 10, -8);
    this._label(this.labels.rear, this.pts.rearGround.clone().lerp(this.pts.rear, 0.5), "REAR " + (isFinite(r) ? r.toFixed(2) : "--") + " in", 10, -8);
    this._label(this.labels.cog, this.pts.cog, "COG", 10, -6);
    this._label(this.labels.nose, this.pts.nose, "NOSE", 8, -16);
  }

  _drawTriad() {
    const c = this.triad, g = c.getContext("2d"), s = c.width;
    g.clearRect(0, 0, s, s);
    const m = new THREE.Matrix4().extractRotation(this.camera.matrixWorldInverse);
    const axes = [["X", [1, 0, 0], "#e35b5b"], ["Y", [0, 1, 0], "#5be37e"], ["Z", [0, 0, 1], "#5b9ce3"]];
    const cx = s / 2, cy = s / 2, L = s * 0.32;
    const items = axes.map(([n, a, col]) => { const v = new THREE.Vector3(...a).applyMatrix4(m); return { n, col, x: v.x, y: v.y, z: v.z }; }).sort((p, q) => p.z - q.z);
    g.lineWidth = 2.5; g.font = "600 13px Consolas, monospace"; g.textAlign = "center"; g.textBaseline = "middle";
    for (const it of items) {
      g.strokeStyle = it.col; g.fillStyle = it.col;
      g.beginPath(); g.moveTo(cx, cy); g.lineTo(cx + it.x * L, cy - it.y * L); g.stroke();
      g.fillText(it.n, cx + it.x * (L + 11), cy - it.y * (L + 11));
    }
  }
}
