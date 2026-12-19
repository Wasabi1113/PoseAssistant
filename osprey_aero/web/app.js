import { CarViewer } from "./viewer.js";
import { pitchDeg, levelRear, extremeDeg } from "./pose.js";

const TOKEN = document.querySelector('meta[name="osprey-token"]').content;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

const S = {
  cfg: null, settings: {}, values: {}, viewer: null, calc: null,
  logSince: 0, handled: 0, busy: false, polling: null, geoRev: null,
  done: {}, shots: null, saveTimer: null, calcTimer: null,
};
window.__S = S;

// ------------------------------------------------------------------ api
async function api(path, body) {
  const opt = { headers: { "X-Token": TOKEN } };
  if (body !== undefined) {
    opt.method = "POST";
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(body);
  }
  const r = await fetch(path, opt);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(data.error || ("HTTP " + r.status)); e.status = r.status; throw e; }
  return data;
}

function saveSettings(patch) {
  Object.assign(S.settings, patch);
  api("/api/settings", patch).catch(() => {});
}
function saveValuesSoon() {
  clearTimeout(S.saveTimer);
  S.saveTimer = setTimeout(() => saveSettings({ values: S.values }), 700);
}

// ----------------------------------------------------------- small bits
const fmt = (x, d = 2) => (x === null || x === undefined || Number.isNaN(x)) ? "--" : Number(x).toFixed(d);
const signed = (x, d = 3) => (x === null || x === undefined) ? "--" : (x >= 0 ? "+" : "") + Number(x).toFixed(d);
const word = (p) => p === null ? "" : Math.abs(p) < 1e-9 ? "level" : p > 0 ? "nose up" : "nose down";
const yawLimits = (off) => [-(off - 1), 180 - off - 1];
const rollAxisLimits = (head) => [-(head - 1), 20];

function modal(title, body) {
  $("#modalTitle").textContent = title;
  $("#modalBody").textContent = body;
  $("#modal").hidden = false;
}
$("#modalOk").onclick = () => { $("#modal").hidden = true; };

function toast(text) { $("#busyText").textContent = text; clearTimeout(toast.t); toast.t = setTimeout(() => { if (!S.busy) $("#busyText").textContent = ""; }, 5000); }

// ----------------------------------------------------------------- nav
const PAGES = [
  ["guide", "Guide", '<path d="M4 5h11a3 3 0 0 1 3 3v11H7a3 3 0 0 1-3-3z M8 9h6 M8 13h6" />'],
  ["assembly", "Assembly", '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z M12 12l8-4.5 M12 12v9 M12 12L4 7.5" />'],
  ["setup", "Set up the car", '<path d="M4 7h10 M18 7h2 M4 17h2 M10 17h10" /><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>'],
  ["pose", "Pose", '<path d="M3 15l17-8-5 12-3-5z" />'],
  ["export", "Export", '<path d="M12 4v11 M7.5 10.5L12 15l4.5-4.5 M5 19h14" />'],
  ["log", "Run log", '<path d="M5 6h14 M5 12h14 M5 18h9" />'],
];

function buildNav() {
  const nav = $("#nav");
  nav.innerHTML = '<div class="cap">MODULES</div>';
  for (const [key, label, icon] of PAGES) {
    const a = document.createElement("a");
    a.dataset.page = key;
    a.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + icon + "</svg><span>" + label + "</span>";
    a.onclick = () => show(key);
    nav.appendChild(a);
  }
  const foot = document.createElement("div");
  foot.className = "foot";
  foot.textContent = S.cfg.version;
  const up = document.createElement("a");
  up.className = "uplink";
  up.textContent = "Check for updates";
  up.onclick = () => checkUpdates(true);
  foot.appendChild(up);
  const rm = document.createElement("a");
  rm.className = "uplink rmlink";
  rm.textContent = "Uninstall";
  rm.title = "Remove Pose Assistant and everything it saved or downloaded";
  rm.onclick = uninstallEverything;
  foot.appendChild(rm);
  const ft = document.createElement("label");
  ft.className = "funtoggle";
  ft.innerHTML = '<input type="checkbox" id="funToggle"><span>FUN STUFF</span>';
  ft.title = "The hidden cats and the sleeping cats. The loader car is always on.";
  foot.appendChild(ft);
  nav.appendChild(foot);
  $("#funToggle").checked = S.settings.fun === true;
  document.body.classList.toggle("nofun", S.settings.fun !== true);
  $("#funToggle").addEventListener("change", (e) => {
    saveSettings({ fun: e.target.checked });
    document.body.classList.toggle("nofun", !e.target.checked);
  });
  if (window.__cats && !window.__catsDone) { window.__catsDone = true; window.__cats(); }
}

function show(name) {
  for (const p of $$(".page")) p.classList.toggle("on", p.dataset.page === name);
  for (const a of $$("#nav a")) a.classList.toggle("on", a.dataset.page === name);
  S.page = name;
  refreshNext();
  if (name === "pose" && S.viewer) setTimeout(() => S.viewer._fit && S.viewer._fit(), 30);
  if (name === "log") renderLog();
}

const STEPS = [
  ["connect", "Point it at your assembly", "assembly", "Browse to the Dynamic assembly, the top one that holds the Track, then press Connect. It reads every variable out of the file and fills the rest of the program in. Nothing is written by this step."],
  ["setup", "Check the car is described right", "setup", "Where the datum sits, where the COG sits, how far the two ride height points are above the datum, the frame length. If Connect worked these are already correct. Only press Write if you changed one."],
  ["capture", "Capture the car once", "pose", "Press Capture geometry. SOLIDWORKS writes out a STEP of the car and the model on the Pose page becomes the real thing. Do it again whenever you add or change a part."],
  ["pose", "Change the pose", "pose", "Type a number, drag a slider, or drag the car itself. The model moves as you go. Press Apply pose and SOLIDWORKS catches up."],
  ["export", "Write the file for STAR", "export", "Sends the car out in whatever pose it is in, so it lands in STAR already positioned. Track and anything hidden stay out."],
];

function buildSteps() {
  const box = $("#steps");
  box.innerHTML = "";
  STEPS.forEach(([key, title, page, text], i) => {
    const d = document.createElement("div");
    d.className = "step"; d.dataset.key = key;
    d.innerHTML = '<div class="n">' + (i + 1) + '</div><div><div class="t">' + title + '</div><div class="d">' + text + '</div></div><button class="b">Open</button>';
    d.querySelector("button").onclick = () => show(page);
    box.appendChild(d);
  });
}
// One Next button for whichever page is open. It only lights up once that
// page's job is done, and nothing moves on by itself.
const NEXT = { guide: ["assembly", "Assembly", ""], assembly: ["setup", "Set up the car", "connect"], setup: ["pose", "Pose", "connect"], pose: ["export", "Export", "pose"] };
const NEXT_WHY = { connect: "Connect to the assembly first", pose: "Apply a pose first" };
function refreshNext() {
  const b = $("#nextBtn"), n = NEXT[S.page];
  if (!b) return;
  b.hidden = !n; if (!n) return;
  $("#nextText").textContent = "Next: " + n[1];
  const ready = !n[2] || !!S.done[n[2]];
  b.disabled = !ready || !!S.busy;
  b.title = ready ? "" : NEXT_WHY[n[2]] || "";
}
$("#nextBtn").onclick = () => { const n = NEXT[S.page]; if (n) { hideOk(); show(n[0]); } };
function hideOk() { const c = $("#okcard"); c.classList.remove("on"); clearTimeout(hideOk.t); hideOk.t = setTimeout(() => { c.hidden = true; }, 500); }
function showOk(title, text) {
  const c = $("#okcard"); $("#okTitle").textContent = title; $("#okText").textContent = text;
  clearTimeout(hideOk.t); clearTimeout(showOk.t); c.classList.remove("on"); c.hidden = false;
  requestAnimationFrame(() => requestAnimationFrame(() => c.classList.add("on")));
  showOk.t = setTimeout(hideOk, 8300);
}
$("#okcard").onclick = () => { clearTimeout(showOk.t); hideOk(); };

function markDone(key) {
  S.done[key] = true;
  refreshNext();
  const el = $('.step[data-key="' + key + '"]');
  if (el) { el.classList.add("done"); el.querySelector(".n").textContent = "✓"; }
}

// -------------------------------------------------------------- fields
function slider(key) {
  const [lo, hi] = rangeOf(key);
  return { lo, hi };
}
function cfgVar(key) { return (S.cfg && S.cfg.pose_vars.find((v) => v.key === key)) || null; }
function rangeOf(key) {
  const off = num($("#yaw_offset"));
  const v = cfgVar(key);
  let lo = v && v.minimum !== null ? v.minimum : 0, hi = v && v.maximum !== null ? v.maximum : 30;
  if (key === "yaw_angle") { const w = yawLimits(isFinite(off) ? off : 100); lo = Math.max(lo, w[0]); hi = Math.min(hi, w[1]); }
  return [lo, hi];
}
// Same rule the server enforces, from the measured limits in config.py.
function limitProblems(vals) {
  const out = [];
  for (const v of (S.cfg ? S.cfg.pose_vars : [])) {
    const x = vals[v.key];
    if (x === null || x === undefined) continue;
    if (v.minimum !== null && x < v.minimum) out.push(v.label + " " + x + " is below " + v.minimum + " " + v.unit + ".");
    if (v.maximum !== null && x > v.maximum) out.push(v.label + " " + x + " is above " + v.maximum + " " + v.unit + ".");
  }
  const y = vals.yaw_angle, r = vals.roll_angle;
  if (y !== null && y !== undefined && r !== null && r !== undefined) {
    const used = Math.abs(y) / S.cfg.yaw_max + Math.abs(r) / S.cfg.roll_max;
    if (used > 1.0000001) out.push("Yaw " + y + " with roll " + r + " together is past what the mates solve (" + used.toFixed(2) + ", must be 1 or less).");
  }
  return out;
}
function num(el) { const v = parseFloat(el.value); return Number.isFinite(v) ? v : NaN; }

function field(v, container, withSlider) {
  const row = document.createElement("div");
  row.className = "field" + (withSlider ? "" : " setup");
  row.dataset.key = v.key;
  const unit = v.unit === "deg" ? "deg" : "in";
  row.innerHTML = '<label for="f_' + v.key + '">' + v.label + '</label><input class="num" type="number" step="any" id="f_' + v.key + '"><span class="unit">' + unit + "</span>" + (withSlider ? '<input type="range" step="0.01" id="s_' + v.key + '">' : "<span></span>") + (withSlider ? ('<button type="button" class="reset" title="Back to the static stance" aria-label="Reset ' + v.label + ' to the static stance"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 12a8 8 0 1 1-2.6-5.9"/><path d="M20 4v5h-5"/></svg></button>') : "") + '<div class="hint">' + v.note + "</div>";
  container.appendChild(row);
  const input = $("input.num", row), sl = $("input[type=range]", row);
  input.addEventListener("focus", () => row.classList.add("focus"));
  input.addEventListener("blur", () => setTimeout(() => row.classList.remove("focus"), 250));   // short delay so a click on a button below is not missed when the hint collapses
  input.addEventListener("input", () => {
    S.values[v.key] = Number.isFinite(num(input)) ? num(input) : null;
    if (sl && S.values[v.key] !== null) sl.value = S.values[v.key];
    changed(v.key);
  });
  const rb = $("button.reset", row);
  if (rb) {
    rb.addEventListener("mousedown", (e) => e.preventDefault());   // keep focus so the hint text does not collapse and shift the layout mid click
    rb.addEventListener("click", () => setValue(v.key, staticValue(v.key)));
  }
  if (sl) sl.addEventListener("input", () => { input.value = sl.value; S.values[v.key] = parseFloat(sl.value); changed(v.key); });
}

function setValue(key, value, quiet) {
  S.values[key] = value;
  const input = $("#f_" + key);
  if (input) input.value = value === null ? "" : String(Math.round(value * 1e6) / 1e6);
  const sl = $("#s_" + key);
  if (sl && value !== null) { retarget(sl, key, value); sl.value = value; }
  if (!quiet) changed(key);
}
function retarget(sl, key, value) {
  let [lo, hi] = rangeOf(key);
  sl.min = lo; sl.max = hi;
}

// The parked, not moving stance. The reset buttons go back to it. It is not
// perfect out of the box, so every number can be changed and is remembered.
function staticValue(key) {
  const sp = S.settings.static_pose || {};
  if (typeof sp[key] === "number") return sp[key];
  const v = cfgVar(key);
  return v && typeof v.default === "number" ? v.default : 0;
}
function resetPoseToStatic() {
  const keys = S.cfg.pose_vars.map((v) => v.key);
  for (const k of keys) setValue(k, staticValue(k), true);
  changed(keys[0]);
  toast("Pose set to the static stance.");
}
function buildStatic(poseBox) {
  const old = $("#staticBox"); if (old) old.remove();
  const box = document.createElement("div");
  box.id = "staticBox"; box.className = "static";
  box.innerHTML = '<div class="row gap"><button type="button" id="resetAllStatic">Reset pose to static</button></div>' +
    '<details><summary>Static stance numbers (car not moving)</summary>' +
    '<p class="muted">What the reset buttons go back to. Change these until the car looks parked.</p>' +
    '<div class="sgrid"></div>' +
    '<div class="row gap"><button type="button" id="useAsStatic">Use current pose as static</button></div></details>';
  poseBox.after(box);
  const grid = $(".sgrid", box);
  for (const v of S.cfg.pose_vars) {
    const unit = v.unit === "deg" ? "deg" : "in";
    const lab = document.createElement("label"); lab.textContent = v.label; lab.htmlFor = "static_" + v.key;
    const inp = document.createElement("input"); inp.type = "number"; inp.step = "any"; inp.className = "num"; inp.id = "static_" + v.key;
    inp.value = String(Math.round(staticValue(v.key) * 1e6) / 1e6);
    inp.addEventListener("input", () => {
      const x = parseFloat(inp.value);
      const sp = Object.assign({}, S.settings.static_pose || {});
      if (Number.isFinite(x)) sp[v.key] = x; else delete sp[v.key];
      saveSettings({ static_pose: sp });
    });
    const u = document.createElement("span"); u.className = "unit"; u.textContent = unit;
    grid.append(lab, inp, u);
  }
  for (const id of ["#resetAllStatic", "#useAsStatic"]) $(id).addEventListener("mousedown", (e) => e.preventDefault());
  $("#resetAllStatic").onclick = resetPoseToStatic;
  $("#useAsStatic").onclick = () => {
    const sp = {};
    for (const v of S.cfg.pose_vars) {
      const x = S.values[v.key];
      if (typeof x === "number") { sp[v.key] = x; $("#static_" + v.key).value = String(Math.round(x * 1e6) / 1e6); }
    }
    saveSettings({ static_pose: sp });
    toast("Saved the current pose as the static stance.");
  };
}

function buildFields() {
  const poseBox = $("#poseFields");
  poseBox.innerHTML = "";
  for (const v of S.cfg.pose_vars) field(v, poseBox, true);
  buildStatic(poseBox);

  const groups = {};
  for (const v of S.cfg.setup_vars) (groups[v.group] = groups[v.group] || []).push(v);
  const gb = $("#setupGroups");
  gb.innerHTML = "";
  for (const [name, items] of Object.entries(groups)) {
    const p = document.createElement("div");
    p.className = "panel";
    p.innerHTML = "<h3>" + name + "</h3>";
    for (const v of items) field(v, p, false);
    gb.appendChild(p);
  }
  const saved = S.settings.values || {};
  for (const v of [...S.cfg.setup_vars, ...S.cfg.pose_vars]) {
    const x = saved[v.key];
    setValue(v.key, typeof x === "number" ? x : v.default, true);
  }
}

// --------------------------------------------------------------- calc
function derived() {
  const v = S.values;
  const ok = (k) => v[k] !== null && v[k] !== undefined;
  const full = { frame_length: v.frame_length, frh_height: v.frh_height || 0, rrh_height: v.rrh_height || 0, front_ride_height: v.front_ride_height, rear_ride_height: v.rear_ride_height };
  if (!ok("front_ride_height") || !ok("rear_ride_height") || !v.frame_length) return { pitch: null };
  return { pitch: pitchDeg(full), level: levelRear(full), extreme: extremeDeg(full) };
}

function changed(key) {
  if (key === "left_steer" || key === "right_steer") followSteer(key);
  refresh();
  if (S.viewer) { S.viewer.setValues(S.values, setupValues()); scheduleShots(); }
  saveValuesSoon();
  clearTimeout(S.calcTimer);
  S.calcTimer = setTimeout(serverCalc, 160);
  if (key === "yaw_offset" || key === "roll_headroom") refreshLimits();
}

function setupValues() {
  const v = S.values;
  return { frame_length: v.frame_length, frh_height: v.frh_height, rrh_height: v.rrh_height, cog_horizontal: v.cog_horizontal, cog_vertical: v.cog_vertical, roll_axis_height: v.roll_axis_height };
}

async function serverCalc() {
  try {
    const r = await api("/api/calc", { values: S.values, yaw_offset: num($("#yaw_offset")) || 100, roll_headroom: num($("#roll_headroom")) || 60 });
    S.calc = r;
    $("#warnBox").textContent = (r.warnings || []).join("\n");
    S.warnings = r.warnings || [];
  } catch (_) { /* the preview does not depend on it */ }
}

function refreshLimits() {
  const off = num($("#yaw_offset")), head = num($("#roll_headroom"));
  if (Number.isFinite(off)) { const [lo, hi] = yawLimits(off); $("#yawWin").textContent = "lets yaw run " + lo.toFixed(0) + " to " + hi.toFixed(0) + " deg"; }
  if (Number.isFinite(head)) { const [lo, hi] = rollAxisLimits(head); $("#rollWin").textContent = "lets the roll axis run " + lo.toFixed(0) + " to " + hi.toFixed(0) + " in"; }
  const yl = $("#s_yaw_angle");
  if (yl) retarget(yl, "yaw_angle", S.values.yaw_angle);
  refresh();
}

function refresh() {
  const v = S.values, d = derived();
  const lp = limitProblems(v);
  $("#limitNote").textContent = lp.length ? "Out of range, Apply is blocked:\n" + lp.join("\n") : "";
  $("#bigPitch").textContent = d.pitch === null ? "--" : signed(d.pitch) + "°";
  $("#chipPitch").textContent = d.pitch === null ? "pitch --" : "pitch " + signed(d.pitch) + "  " + word(d.pitch);
  $("#chipPose").textContent = "yaw " + fmt(v.yaw_angle, 1) + "  roll " + fmt(v.roll_angle, 1) + "  fr " + fmt(v.front_ride_height) + "  rr " + fmt(v.rear_ride_height);
  $("#levelRear").textContent = d.pitch === null ? "--" : d.level.toFixed(3) + " in";
  $("#extremeLine").textContent = d.pitch === null ? "--" : signed(d.extreme) + " deg";
  $("#stats").innerHTML = [["FRONT RIDE HEIGHT", fmt(v.front_ride_height), "in"], ["REAR RIDE HEIGHT", fmt(v.rear_ride_height), "in"], ["ROLL", fmt(v.roll_angle), "deg"], ["YAW", fmt(v.yaw_angle), "deg"], ["LEFT STEER", fmt(v.left_steer), "deg"], ["RIGHT STEER", fmt(v.right_steer), "deg"]]
    .map(([k, x, u]) => '<div><div class="k">' + k + '</div><div class="v">' + x + "<small>" + u + "</small></div></div>").join("");
  drawScales();
  drawAckermann();
  if (S.viewer && S.viewer.hasModel()) $("#viewHint").textContent = hintFor(S.viewer.viewName);
  const bad = Object.values(S.values).some((x) => x === null);
  for (const b of ["#applyTop"]) $(b).disabled = S.busy;
  void bad;
}


// Linked steering, the same maths as maths.linked_steer in Python.
function idealOuter(inner, wb, tw) {
  const cot = 1 / Math.tan(inner * Math.PI / 180);
  return Math.atan(1 / (cot + tw / wb)) * 180 / Math.PI;
}
function outerFromInner(inner, wb, tw, pct) {
  if (inner < 1e-9) return 0;
  return inner - (pct / 100) * (inner - idealOuter(inner, wb, tw));
}
function linkedSteer(driver, angle, wb, tw, pct) {
  if (!wb || !tw || Math.abs(angle) < 1e-9) return Math.abs(angle) < 1e-9 ? 0 : angle;
  pct = Math.max(0, Math.min(100, pct));
  const a = Math.abs(angle), right = angle > 0;
  const inside = (driver === "right") === right;
  let other;
  if (inside) other = outerFromInner(a, wb, tw, pct);
  else {
    let lo = a, hi = 89.999;
    if (outerFromInner(hi, wb, tw, pct) < a) other = hi;
    else { for (let k = 0; k < 80; k++) { const m = (lo + hi) / 2; if (outerFromInner(m, wb, tw, pct) < a) lo = m; else hi = m; } other = (lo + hi) / 2; }
  }
  return right ? other : -other;
}
function ackDims() { return [parseFloat($("#wheelbase").value), parseFloat($("#track_width").value)]; }
function linkOn() { return !!S.settings.linked_steer; }
// The wheel you touched drives, the other one follows. If the follower would
// run past its own limit, the driver is pulled back so both stay inside.
function followSteer(driverKey) {
  if (!linkOn()) return;
  const [wb, tw] = ackDims();
  if (!wb || !tw) return;
  const driver = driverKey === "left_steer" ? "left" : "right";
  const otherKey = driver === "left" ? "right_steer" : "left_steer";
  let ang = S.values[driverKey];
  if (ang === null || ang === undefined) return;
  const pct = Number.isFinite(S.settings.ack_pct) ? S.settings.ack_pct : 100;
  const [lo, hi] = rangeOf(otherKey);
  let other = linkedSteer(driver, ang, wb, tw, pct);
  if (other < lo || other > hi) {
    other = Math.max(lo, Math.min(hi, other));
    ang = linkedSteer(driver === "left" ? "right" : "left", other, wb, tw, pct);
    const [dlo, dhi] = rangeOf(driverKey);
    ang = Math.max(dlo, Math.min(dhi, ang));
    S.values[driverKey] = ang;
    const di = $("#f_" + driverKey), ds = $("#s_" + driverKey);
    if (di) di.value = String(Math.round(ang * 1e4) / 1e4);
    if (ds) ds.value = ang;
  }
  S.values[otherKey] = other;
  const oi = $("#f_" + otherKey), os = $("#s_" + otherKey);
  if (oi) oi.value = String(Math.round(other * 1e4) / 1e4);
  if (os) os.value = other;
}

function ackermann(left, right, wheelbase, track) {
  if (left === null || right === null || left === undefined || right === undefined || !wheelbase || !track) return null;
  if (Math.abs(left) < 1e-6 && Math.abs(right) < 1e-6) return null;
  const turnRight = left + right >= 0;
  const i = Math.abs(turnRight ? right : left), o = Math.abs(turnRight ? left : right);
  if (i < 1e-6) return null;
  const cot = (d) => 1 / Math.tan(d * Math.PI / 180);
  const idealO = Math.atan(1 / (cot(i) + track / wheelbase)) * 180 / Math.PI;
  const idealDiff = i - idealO, diff = i - o;
  return { inside: turnRight ? "right" : "left", inner: i, outer: o, idealO, diff, idealDiff, pct: idealDiff < 1e-6 ? null : 100 * diff / idealDiff };
}

function drawAckermann() {
  const v = S.values;
  const wb = parseFloat($("#wheelbase").value), tw = parseFloat($("#track_width").value);
  const r = ackermann(v.left_steer, v.right_steer, wb, tw);
  const set = (id, t) => { $(id).textContent = t; };
  if (!r) {
    for (const id of ["#ackInside", "#ackAngles", "#ackIdeal", "#ackDiff"]) set(id, "--");
    set("#ackPct", (!wb || !tw) ? "need wheelbase and track" : "straight");
    return;
  }
  set("#ackInside", r.inside);
  set("#ackAngles", r.inner.toFixed(2) + "\u00b0 / " + r.outer.toFixed(2) + "\u00b0");
  set("#ackIdeal", r.idealO.toFixed(2) + "\u00b0");
  set("#ackDiff", r.diff.toFixed(2) + "\u00b0 / " + r.idealDiff.toFixed(2) + "\u00b0");
  set("#ackPct", r.pct === null ? "--" : r.pct.toFixed(0) + " %");
}

function drawScales() {
  const v = S.values;
  const off = num($("#yaw_offset")) || 100;
  const spans = [["left_steer", "LEFT STEER", rangeOf("left_steer"), "deg"], ["right_steer", "RIGHT STEER", rangeOf("right_steer"), "deg"], ["yaw_angle", "YAW", rangeOf("yaw_angle"), "deg"], ["roll_angle", "ROLL", rangeOf("roll_angle"), "deg"], ["front_ride_height", "FRONT RIDE HEIGHT", rangeOf("front_ride_height"), "in"], ["rear_ride_height", "REAR RIDE HEIGHT", rangeOf("rear_ride_height"), "in"]];
  const box = $("#travel");
  if (!box.children.length) box.innerHTML = '<div class="cap2">TRAVEL</div>' + spans.map(([k]) => '<div class="scale" data-k="' + k + '"></div>').join("");
  for (const [k, label, [lo, hi], unit] of spans) {
    const el = $('.scale[data-k="' + k + '"]', box);
    const x = v[k];
    const out = x !== null && x !== undefined && (x < lo - 1e-9 || x > hi + 1e-9);
    const pct = (a) => Math.max(0, Math.min(100, (a - lo) / (hi - lo) * 100));
    const zero = pct(0), at = x === null || x === undefined ? zero : pct(x);
    el.className = "scale" + (out ? " out" : "");
    el.innerHTML = '<div class="top"><span>' + label + "</span><b>" + fmt(x) + " " + unit + '</b></div><div class="track"><div class="fill" style="left:' + Math.min(zero, at) + "%;width:" + Math.abs(at - zero) + '%"></div><div class="zero" style="left:' + zero + '%"></div><div class="dot" style="left:' + at + '%"></div></div><div class="ends"><span>' + lo.toFixed(0) + "</span><span>" + hi.toFixed(0) + "</span></div>";
  }
}

// ----------------------------------------------------------- settings UI
function bindSettings() {
  const st = S.settings;
  for (const el of $$("[id]")) {
    const key = el.id;
    if (!(key in st) || ["values", "poses"].includes(key)) continue;
    if (!["INPUT", "SELECT"].includes(el.tagName)) continue;
    if (el.type === "checkbox") el.checked = !!st[key]; else el.value = st[key] ?? "";
    el.addEventListener("change", () => {
      const val = el.type === "checkbox" ? el.checked : el.type === "number" ? parseFloat(el.value) : el.value;
      saveSettings({ [key]: val });
      if (key === "yaw_offset" || key === "roll_headroom") changed(key);
      if (["name", "stamp", "fmt"].includes(key)) exportPreview();
    });
  }
  $("#fmt").innerHTML = S.cfg.formats.map((f) => "<option>" + f + "</option>").join("");
  $("#fmt").value = st.fmt;
  $("#yaw_offset").value = st.yaw_offset;
  $("#roll_headroom").value = st.roll_headroom;
  for (const k of ["yaw_offset", "roll_headroom"]) $("#" + k).addEventListener("input", () => changed(k));
  const syncLink = () => {
    const on = linkOn();
    $("#linkSteer").checked = on;
    $("#ackPctRow").style.display = on ? "" : "none";
    $("#linkNote").textContent = on
      ? "One steering input. Move either wheel's angle and the other follows by Ackermann, so the two never fight. 100 is true Ackermann, 0 is parallel."
      : "The two wheels are free, each set by hand.";
  };
  $("#ackPctIn").value = Number.isFinite(st.ack_pct) ? st.ack_pct : 100;
  $("#linkSteer").addEventListener("change", () => {
    saveSettings({ linked_steer: $("#linkSteer").checked });
    syncLink();
    if (linkOn()) changed("left_steer");
  });
  $("#ackPctIn").addEventListener("input", () => {
    const x = Math.max(0, Math.min(100, parseFloat($("#ackPctIn").value)));
    if (!Number.isFinite(x)) return;
    saveSettings({ ack_pct: x });
    if (linkOn()) changed("left_steer");
  });
  S.syncLink = syncLink;
  syncLink();
  for (const k of ["wheelbase", "track_width"]) $("#" + k).addEventListener("input", () => {
    // Typing a number pins both; clearing both goes back to measuring.
    const empty = !$("#wheelbase").value.trim() && !$("#track_width").value.trim();
    saveSettings({ [k]: parseFloat($("#" + k).value) || null, dims_manual: !empty });
    if (linkOn()) changed("left_steer"); else refresh();
  });
  for (const k of ["flipNose", "flipRoll", "flipYaw", "flipSteer"]) {
    const key = { flipNose: "flip_nose", flipRoll: "flip_roll", flipYaw: "flip_yaw", flipSteer: "flip_steer" }[k];
    const el = $("#" + k);
    el.checked = !!st[key];
    el.addEventListener("change", () => { saveSettings({ [key]: el.checked }); applyFlags(); scheduleShots(); });
  }
}

function applyFlags() {
  if (!S.viewer) return;
  S.viewer.setFlags({ flipNose: $("#flipNose").checked, flipRoll: $("#flipRoll").checked, flipYaw: $("#flipYaw").checked, flipSteer: $("#flipSteer").checked });
}

function exportPreview() {
  const v = S.values;
  let name = ($("#name").value || "").trim() || "osprey_car";
  if ($("#stamp").checked) {
    name += "_yaw" + signedOne(v.yaw_angle) + "_roll" + signedOne(v.roll_angle) + "_fr" + (v.front_ride_height || 0).toFixed(2) + "_rr" + (v.rear_ride_height || 0).toFixed(2);
    name = name.replace(/\./g, "p").replace(/\+/g, "pos").replace(/-/g, "neg");
  }
  const m = $("#fmt").value.match(/\((\.[a-z0-9_]+)\)/);
  $("#exportPreview").textContent = name + (m ? m[1] : "");
}
const signedOne = (x) => ((x || 0) >= 0 ? "+" : "") + (x || 0).toFixed(1);

// ----------------------------------------------------------- saved poses
function poseKeys() { return S.cfg.pose_vars.map((v) => v.key); }
function renderPoses() {
  const sel = $("#poseSelect");
  const names = Object.keys(S.settings.poses || {});
  sel.innerHTML = names.length ? names.map((n) => "<option>" + n.replace(/</g, "&lt;") + "</option>").join("") : "<option value=''>no saved poses</option>";
}
$("#poseSave").onclick = () => {
  const name = $("#poseName").value.trim();
  if (!name) { toast("Give the pose a name first."); return; }
  const poses = Object.assign({}, S.settings.poses);
  poses[name] = Object.fromEntries(poseKeys().map((k) => [k, S.values[k]]));
  saveSettings({ poses }); renderPoses(); $("#poseSelect").value = name; $("#poseName").value = "";
  toast("Saved " + name);
};
$("#poseRecall").onclick = () => {
  const p = (S.settings.poses || {})[$("#poseSelect").value];
  if (!p) return;
  for (const k of poseKeys()) if (typeof p[k] === "number") setValue(k, p[k], true);
  changed();
};
$("#poseDelete").onclick = () => {
  const name = $("#poseSelect").value, poses = Object.assign({}, S.settings.poses);
  if (!(name in poses)) return;
  delete poses[name]; saveSettings({ poses }); renderPoses();
};

// -------------------------------------------------------------- jobs
// Road loader: the car cruises while a job runs, then launches off the right
// edge when it finishes. It stays at least half a second so a quick job still
// gets its launch.
const car = { since: 0, timer: null };
function carState(st) { $("#roadcar").dataset.state = st; }
function carRun(on) {
  const el = $("#roadcar"), road = $("#road");
  clearTimeout(car.timer);
  if (on) {
    road.classList.add("on");
    if (el.dataset.state !== "cruise") { if (car.anim) { car.anim.cancel(); car.anim = null; } carState("reset"); void el.getBoundingClientRect(); carState("cruise"); }
    car.since = Date.now();
    return;
  }
  if (el.dataset.state !== "cruise") { road.classList.remove("on"); return; }
  const wait = Math.max(0, 550 - (Date.now() - car.since));
  car.timer = setTimeout(() => {
    // Traction control off: rear wheels spin up in place and smoke, then it goes.
    carState("burnout");
    startSmoke(800 + 750);
    car.timer = setTimeout(() => {
      carState("launch");
      car.anim = el.animate([{ transform: "translateX(0)" }, { transform: "translateX(" + (window.innerWidth + 160) + "px)" }],
        { duration: 950, easing: "cubic-bezier(.3, 0, .8, .6)", fill: "forwards" });
      car.timer = setTimeout(() => {
        road.classList.remove("on"); carState("reset"); if (car.anim) car.anim.cancel(); car.anim = null; carState("idle");
      }, 1050);
    }, 800);
  }, wait);
}

// Tire smoke from the rear wheel. Puffs are plain elements that drift back and
// fade, so a quick job still gets a proper burnout.
const smoke = { raf: 0, until: 0, last: 0 };
function puff(x, y) {
  const d = document.createElement("div"), s = 14 + Math.random() * 18;
  d.className = "smoke";
  d.style.cssText = "left:" + (x - s / 2) + "px;top:" + (y - s / 2) + "px;width:" + s + "px;height:" + s + "px;--dx:" + (-(30 + Math.random() * 80)) + "px;--dy:" + (-(6 + Math.random() * 28)) + "px;--d:" + (0.7 + Math.random() * 0.6) + "s";
  document.body.appendChild(d);
  setTimeout(() => d.remove(), 1500);
}
function smokeStep() {
  const now = performance.now();
  if (now > smoke.until) { smoke.raf = 0; return; }
  if (now - smoke.last > 30) {
    smoke.last = now;
    const w = $("#roadcar g.wheel:last-of-type");
    const r = w && w.getBoundingClientRect();
    if (r && r.width) { puff(r.left + r.width * 0.3, r.bottom - r.height * 0.15); puff(r.left + r.width * 0.2, r.bottom - r.height * 0.1); }
  }
  smoke.raf = requestAnimationFrame(smokeStep);
}
function startSmoke(ms) {
  smoke.until = performance.now() + ms;
  if (!smoke.raf) smoke.raf = requestAnimationFrame(smokeStep);
}

S.carRun = carRun;
function setBusy(b, text) {
  S.busy = b;
  carRun(b);
  $("#progress").classList.toggle("on", b);
  $("#stopBtn").hidden = !b;
  if (b) $("#busyText").textContent = text || "Working";
  else if (!$("#busyText").dataset.keep) $("#busyText").textContent = "";
  for (const el of $$("button")) if (!el.classList.contains("ghost") && !el.closest(".viewbar") && el.id !== "modalOk" && el.id !== "nextBtn") el.disabled = b;
  refreshNext();
}

async function start(path, body, label) {
  if (S.busy) return;
  try {
    setBusy(true, label);
    S.polled = false;
    await api(path, body || {});
    poll();
  } catch (e) {
    setBusy(false);
    modal("Could not start", e.message);
  }
}

function poll() {
  clearTimeout(S.polling);
  const tick = async () => {
    try {
      const r = await api("/api/job?since=" + S.logSince);
      addLines(r.lines);
      const last = r.lines.length ? r.lines[r.lines.length - 1].text : null;
      if (last && r.job.busy) $("#busyText").textContent = last;
      if (!r.job.busy && r.job.result && r.job.result.id > S.handled) {
        S.handled = r.job.result.id;
        setBusy(false);
        await finished(r.job.result);
        return;
      }
      if (!r.job.busy && !r.job.result) { setBusy(false); return; }
    } catch (_) { /* server busy, try again */ }
    S.polling = setTimeout(tick, 450);
  };
  tick();
}

function addLines(lines) {
  for (const l of lines) { S.log.push(l); S.logSince = l.i + 1; }
  if (S.page === "log") renderLog();
}
function renderLog() {
  const box = $("#logBox");
  box.textContent = S.log.map((l) => new Date(l.t * 1000).toTimeString().slice(0, 8) + "  " + l.text).join("\n");
  box.scrollTop = box.scrollHeight;
}
$("#copyLog").onclick = () => navigator.clipboard && navigator.clipboard.writeText($("#logBox").textContent);

function globalsToValues(g) {
  const out = {};
  for (const v of [...S.cfg.setup_vars, ...S.cfg.pose_vars]) if (v.sw_name in g) out[v.key] = g[v.sw_name];
  return out;
}

$("#stopBtn").onclick = async () => {
  if (!S.busy) return;
  try { await api("/api/abort", {}); } catch (_) { /* the poll below reports it */ }
};

async function finished(res) {
  if (!res.ok && res.aborted) { $("#busyText").textContent = ""; toast("Stopped."); return; }
  if (!res.ok) {
    $("#busyText").textContent = "";
    modal(({ connect: "Connect failed", pose: "Apply failed", setup: "Apply failed", capture: "Capture failed", export: "Export failed", diagnose: "Diagnosis failed" })[res.name] || "Failed", res.error || "Unknown error");
    if (res.name === "connect") { $("#chipLink").textContent = "OFFLINE"; $("#chipLink").className = "chip bad"; }
    return;
  }
  const d = res.data || {};
  if (res.name === "connect") onConnected(d);
  else if (res.name === "pose" || res.name === "setup") await onApplied(res.name, d);
  else if (res.name === "capture") await onCaptured(d);
  else if (res.name === "export") onExported(d);
  else if (res.name === "diagnose") onDiagnosed(d);
}

function fillCars(comps) {
  const sel = $("#car_component");
  const keep = S.settings.car_component || "";
  sel.innerHTML = '<option value="">Whole assembly, minus the leave-out list</option>' +
    comps.map((c) => "<option>" + c.name.replace(/</g, "&lt;") + "</option>").join("");
  sel.value = keep;
}

function takeGlobals(g) {
  const vals = globalsToValues(g);
  for (const [k, x] of Object.entries(vals)) setValue(k, x, true);
  changed();
}

function onConnected(d) {
  takeGlobals(d.found);
  $("#chipLink").textContent = "LINKED  " + Object.keys(d.found).length + " vars";
  $("#chipLink").className = "chip ok";
  $("#chipFile").textContent = ($("#assembly").value.split(/[\\/]/).pop() || "assembly").slice(0, 38);
  const c = d.constants || {}, picked = [];
  if (c.yaw_offset !== undefined && c.yaw_offset !== null) { $("#yaw_offset").value = c.yaw_offset; saveSettings({ yaw_offset: c.yaw_offset }); picked.push("yaw offset"); }
  if (c.roll_headroom !== undefined && c.roll_headroom !== null) { $("#roll_headroom").value = c.roll_headroom; saveSettings({ roll_headroom: c.roll_headroom }); picked.push("roll headroom"); }
  $("#sketchSrc").textContent = picked.length ? "Read " + picked.join(" and ") + " straight out of the sketches." : "Could not find these in the equations, so the numbers above are whatever was last saved. Check them against your sketches.";
  refreshLimits();

  const known = new Set(S.cfg.setup_vars.concat(S.cfg.pose_vars).map((v) => v.sw_name));
  const lines = ["GLOBAL VARIABLES IN THE ASSEMBLY", ""];
  for (const name of Object.keys(d.found).sort()) lines.push((known.has(name) ? "  " : " ?") + " " + name.padEnd(28) + d.found[name].toFixed(4).padStart(12));
  if (d.missing.length) lines.push("", "EXPECTED BUT NOT FOUND", ...d.missing.map((n) => "   " + n));
  if (c.yaw_offset !== undefined && c.yaw_offset !== null) { const [lo, hi] = yawLimits(c.yaw_offset); lines.push("", "CONSTANTS FOUND IN THE SKETCHES", "   yaw offset     " + c.yaw_offset.toFixed(2).padStart(8) + "   yaw may run " + lo.toFixed(0) + " to " + hi.toFixed(0)); }
  if (c.roll_headroom !== undefined && c.roll_headroom !== null) { const [lo, hi] = rollAxisLimits(c.roll_headroom); lines.push("   roll headroom  " + c.roll_headroom.toFixed(2).padStart(8) + "   axis may run " + lo.toFixed(0) + " to " + hi.toFixed(0)); }
  if (d.components.length) lines.push("", "TOP LEVEL COMPONENTS", ...d.components.map((c2) => "   " + c2.name.padEnd(36) + (c2.hidden ? "hidden" : "")));
  lines.push("", "A ? marks a variable the program does not drive.");
  $("#foundBox").textContent = lines.join("\n");
  fillCars(d.components);
  markDone("connect");
  toast("Read " + Object.keys(d.found).length + " variables.");
  // Everything read cleanly: say so. The Next button lights up; nothing
  // moves on by itself.
  if (S.page === "assembly" && !d.missing.length && Object.keys(d.found).length) {
    showOk("Assembly read, all clear", "Read " + Object.keys(d.found).length + " variables. Press Next when you are ready.");
  }
}

async function onApplied(what, d) {
  if (d.globals) takeGlobals(d.globals);
  if (d.missing && d.missing.length) {
    modal("Not found", "These global variables are not in the assembly:\n\n" + d.missing.join("\n") + "\n\nFix the spelling in config.py to match your equation table.");
    return;
  }
  markDone(what === "setup" ? "setup" : "pose");
  toast("Applied. Pitch " + (d.pitch === null || d.pitch === undefined ? "--" : signed(d.pitch) + " deg"));
  if (what === "pose" && $("#auto_capture").checked) { start("/api/capture", {}, "Refreshing the model"); }
}

async function onCaptured(d) {
  markDone("capture");
  const st = await api("/api/state");
  await loadGeometry(st.geometry);
  toast("Model refreshed.");
}

function onExported(d) {
  const mb = d.size ? "   " + (d.size / 1048576).toFixed(1) + " MB" : "";
  $("#exportBox").textContent = ["WROTE", "   " + d.path + mb, "", "LEFT OUT", ...(d.left_out.length ? d.left_out.map((n) => "   " + n) : ["   nothing"]), "", "Everything else went in, in the pose it is in now.", "Mesh it, then save the sim into the same folder for the cluster to pick up."].join("\n");
  markDone("export");
  toast("File written.");
}

function onDiagnosed(d) {
  const mark = { true: "  ok  ", false: " FAIL ", null: "  --  " };
  const lines = ["DIAGNOSIS", ""];
  for (const r of d.rows) lines.push(mark[String(r.ok)] + " " + r.label.padEnd(28) + " " + r.detail);
  const bad = d.rows.filter((r) => r.ok === false);
  lines.push("", bad.length ? "First thing to fix: " + bad[0].label : "Nothing failed outright. If Connect is still slow, it is the shared drive. The first open of a big assembly can take minutes.");
  $("#foundBox").textContent = lines.join("\n");
  show("assembly");
}

// ------------------------------------------------------------- buttons
function poseValuesOk() {
  const missing = S.cfg.pose_vars.filter((v) => S.values[v.key] === null || S.values[v.key] === undefined).map((v) => v.label);
  if (missing.length) { modal("Pose", "These boxes are empty or not numbers:\n\n" + missing.join("\n")); return false; }
  const bad = limitProblems(S.values);
  if (bad.length) { modal("Out of range", "Not applied. SOLIDWORKS would fail to rebuild and stay broken until you close it without saving.\n\n" + bad.join("\n")); return false; }
  const warn = (S.warnings || []);
  if (warn.length && !confirm("These look unsafe:\n\n" + warn.join("\n") + "\n\nApply anyway?")) return false;
  return true;
}

function applyPose() {
  if (S.busy) return;
  if (!$("#assembly").value.trim()) { modal("Assembly", "Pick your assembly first."); show("assembly"); return; }
  if (!poseValuesOk()) return;
  show("pose");
  start("/api/apply", { what: "pose", keys: poseKeys(), values: S.values }, "Applying pose");
}
$("#applyTop").onclick = applyPose;
document.addEventListener("keydown", (e) => { if (e.ctrlKey && e.key === "Enter") { e.preventDefault(); applyPose(); } });
$("#helpBtn").onclick = () => show("guide");

$("#connectBtn").onclick = () => {
  if (!$("#assembly").value.trim()) { modal("Assembly", "Pick your assembly first."); return; }
  start("/api/connect", {}, "Reading the assembly");
};
$("#diagBtn").onclick = () => start("/api/diagnose", {}, "Running diagnosis");
$("#reloadSetup").onclick = () => $("#connectBtn").click();
$("#writeSetup").onclick = () => {
  if (!$("#assembly").value.trim()) { modal("Assembly", "Pick your assembly first."); show("assembly"); return; }
  start("/api/apply", { what: "setup", keys: S.cfg.setup_vars.map((v) => v.key), values: S.values }, "Writing the setup");
};
$("#sendGame").onclick = async () => {
  let out;
  try { if (!S.viewer) throw new Error("There is no car on screen yet."); out = S.viewer.gameExport(); } catch (e) { modal("Send to Driver View", String(e.message || e)); return; }
  $("#sendGame").disabled = true;
  try {
    const r = await fetch("/api/game/car?t=" + encodeURIComponent(TOKEN), { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-Token": TOKEN }, body: out.buffer });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || !j.ok) throw new Error(j.error || "The file could not be written.");
    toast("Sent to Driver View: " + out.parts + " parts, " + (out.buffer.byteLength / 1048576).toFixed(1) + " MB, " + out.size[2].toFixed(2) + " m long.");
  } catch (e) { modal("Send to Driver View", String(e.message || e)); }
  $("#sendGame").disabled = false;
};

$("#captureBtn").onclick = () => {
  if (!$("#assembly").value.trim()) { modal("Assembly", "Pick your assembly first."); show("assembly"); return; }
  start("/api/capture", {}, "Capturing geometry");
};
$("#exportBtn").onclick = () => {
  if (!$("#assembly").value.trim()) { modal("Assembly", "Pick your assembly first."); show("assembly"); return; }
  start("/api/export", { values: S.values }, "Exporting");
};
$("#browseAsm").onclick = async () => {
  const b = $("#browseAsm"), t = b.textContent;
  b.textContent = "Opening the picker"; b.disabled = true;
  setTimeout(() => { b.textContent = t; b.disabled = false; }, 600000);
  const r = await api("/api/browse", { kind: "file", start: $("#assembly").value.replace(/[^\\/]*$/, "") }).catch((e) => ({ error: e.message }));
  b.textContent = t; b.disabled = false;
  if (r.path) { $("#assembly").value = r.path; saveSettings({ assembly: r.path }); }
  else if (r.error) modal("Browse", r.error);
};
$("#pickDir").onclick = async () => {
  const r = await api("/api/browse", { kind: "folder", start: $("#export_dir").value }).catch((e) => ({ error: e.message }));
  if (r.path) { $("#export_dir").value = r.path; saveSettings({ export_dir: r.path }); }
  else if (r.error) modal("Pick", r.error);
};

// ---------------------------------------------------------------- viewer
const HINTS = { side: "drag the nose or the tail up and down to set a ride height", rear: "drag sideways to roll", top: "drag sideways to yaw", front: "front view", iso: "drag to orbit · wheel to zoom · right drag to pan" };
const hintFor = (v) => HINTS[v] || "";

function makeViewer() {
  try {
    S.viewer = new CarViewer($("#viewerHost"), {
      onStatus: (t) => { $("#viewerStatus").textContent = t; },
      onOrientation: showOrientation,
      onVehicle: (d) => {
        if (!d) return;
        if (!S.settings.dims_manual) {
          $("#wheelbase").value = d.wheelbase.toFixed(2); $("#track_width").value = d.track.toFixed(2);
          saveSettings({ wheelbase: +d.wheelbase.toFixed(2), track_width: +d.track.toFixed(2) });
        }
        $("#ackSrc").textContent = "Measured from the tires in the model: " + d.wheelbase.toFixed(1) + " in wheelbase, " + d.track.toFixed(1) + " in front track, " + d.rearTrack.toFixed(1) + " in rear track." + (S.settings.dims_manual ? " Using the numbers you typed. Clear both boxes to measure again." : " Type your own to override.");
        refresh();
      },
      yawLimits: () => yawLimits(num($("#yaw_offset")) || 100),
      onDrag: (key, value, final) => {
        setValue(key, value, true);
        refresh(); saveValuesSoon();
        if (final) { clearTimeout(S.calcTimer); S.calcTimer = setTimeout(serverCalc, 50); scheduleShots(); }
      },
    });
    showEmptyHelp();
    S.viewer.setValues(S.values, setupValues());
    applyFlags();
  } catch (e) {
    $("#viewerHost").innerHTML = '<div class="viewer-empty" style="display:flex"><div><b>The 3D view could not start</b>' + String(e.message || e) + "<br>It needs WebGL, which Edge normally has.</div></div>";
  }
}

function showEmptyHelp() {
  S.viewer.showEmpty("<div><b>No car loaded yet</b>Press <b style='display:inline;color:var(--accent)'>Capture geometry</b> and SOLIDWORKS will write a STEP of the car,<br>or press Load STEP to open one you already have.</div>");
  $("#viewerStatus").textContent = "no geometry yet";
}

function showOrientation(o) {
  if (!o) { $("#orientChip").textContent = ""; return; }
  $("#orientChip").innerHTML = o.up + " up,  length " + o.length + ",  nose " + o.nose + "<br><span style='color:var(--dim)'>" + o.noseWhy + ". " + o.size.join(" x ") + " in</span>";
}

async function loadGeometry(geo) {
  if (!geo || !S.viewer) return;
  S.geoRev = geo.rev;
  try {
    const r = await fetch("/geometry/" + encodeURIComponent(geo.name) + "?t=" + encodeURIComponent(TOKEN) + "&rev=" + geo.rev);
    if (!r.ok) throw new Error("The captured file is no longer there.");
    const buf = await r.arrayBuffer();
    await showBuffer(buf, geo.name, geo.globals);
  } catch (e) {
    $("#viewerStatus").textContent = "could not load the model";
    modal("Model", String(e.message || e));
  }
}

function applySceneryRules() {
  if (!S.viewer) return;
  const r = parseFloat($("#scenery_ratio").value);
  const list = S.viewer.setSceneryRules({ ratio: Number.isFinite(r) ? r : 2.2, forced: S.settings.scenery_forced || {} });
  if (list) { renderParts(list); scheduleShots(); }
}
$("#scenery_ratio").addEventListener("change", () => { saveSettings({ scenery_ratio: parseFloat($("#scenery_ratio").value) }); applySceneryRules(); });

async function showBuffer(buf, name, globals) {
  const r0 = parseFloat($("#scenery_ratio").value);
  S.viewer.rules = { ratio: Number.isFinite(r0) ? r0 : 2.2, forced: S.settings.scenery_forced || {} };
  const info = await S.viewer.loadBuffer(buf, name, $("#quality").value);
  const base = Object.assign({}, S.values, globals ? globalsToValues(globals) : {});
  S.viewer.setBaseline(base, Object.assign(setupValues(), { frame_length: base.frame_length, frh_height: base.frh_height, rrh_height: base.rrh_height, cog_horizontal: base.cog_horizontal, cog_vertical: base.cog_vertical, roll_axis_height: base.roll_axis_height }));
  S.viewer.setValues(S.values, setupValues());
  renderParts(info.parts);
  $("#viewerStatus").textContent = info.parts.length + " parts,  " + info.parts.reduce((a, p) => a + p.tris, 0).toLocaleString() + " triangles,  read in " + (info.ms / 1000).toFixed(1) + " s";
  S.viewer.setView(S.viewer.viewName);
  $("#viewHint").textContent = hintFor(S.viewer.viewName);
  scheduleShots();
  return info;
}

$("#loadStep").onclick = () => $("#stepFile").click();
$("#stepFile").onchange = async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  try { await showBuffer(await f.arrayBuffer(), f.name, null); } catch (err) { modal("Model", String(err.message || err)); }
  e.target.value = "";
};
$("#quality").onchange = async () => {
  if (S.viewer && S.viewer.rawStep && S.viewer.hasModel() && S.geoRev !== null) {
    const st = await api("/api/state"); await loadGeometry(st.geometry);
  }
};

$("#viewBar").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || !S.viewer) return;
  if (b.dataset.v) {
    S.viewer.goView(b.dataset.v);
    for (const x of $$("#viewBar [data-v]")) x.classList.toggle("on", x === b);
    $("#viewHint").textContent = hintFor(b.dataset.v);
    scheduleShots();
  } else if (b.dataset.t === "ghost") { b.classList.toggle("on"); S.viewer.setGhost(b.classList.contains("on")); }
  else if (b.dataset.t === "guides") { b.classList.toggle("on"); S.viewer.setGuides(b.classList.contains("on")); }
  else if (b.dataset.a === "shot") {
    const a = document.createElement("a");
    a.href = S.viewer.png(); a.download = "osprey_model.png"; a.click();
  }
});

function renderParts(list) {
  const box = $("#partsBar");
  box.innerHTML = "";
  const groups = new Map();
  for (const p of list) { if (!groups.has(p.group)) groups.set(p.group, { colour: p.colour, items: [] }); groups.get(p.group).items.push(p); }
  for (const [name, g] of groups) {
    const el = document.createElement("div");
    el.className = "pgroup";
    el.innerHTML = '<div class="ph"><span class="sw" style="background:' + g.colour + '"></span>' + name.toUpperCase() + '<span class="cnt">' + g.items.length + "</span></div>" + g.items.map((p) => '<div class="pi"><label><input type="checkbox" data-i="' + p.index + '" checked><span>' + p.name.replace(/</g, "&lt;") + '</span></label><button class="scn' + (p.env ? " on" : p.unsprung ? " wh" : "") + '" data-n="' + encodeURIComponent(p.raw) + '" title="Click to cycle: car, wheel (stays on the ground), scenery">' + (p.env ? "SCENERY" : p.unsprung ? "WHEEL" : "CAR") + "</button></div>").join("");
    el.querySelector(".ph").onclick = () => {
      const boxes = $$("input", el), any = boxes.some((b) => b.checked);
      boxes.forEach((b) => { b.checked = !any; S.viewer.setPartVisible(+b.dataset.i, !any); });
      el.classList.toggle("off", any);
    };
    for (const b of $$("button.scn", el)) b.onclick = () => {
      const raw = decodeURIComponent(b.dataset.n);
      const forced = Object.assign({}, S.settings.scenery_forced);
      // car -> wheel -> scenery -> car
      forced[raw] = b.classList.contains("on") ? false : b.classList.contains("wh") ? true : "wheel";
      saveSettings({ scenery_forced: forced });
      applySceneryRules();
    };
    for (const b of $$("input", el)) b.onchange = () => { S.viewer.setPartVisible(+b.dataset.i, b.checked); scheduleShots(); };
    box.appendChild(el);
  }
}

function scheduleShots() {
  clearTimeout(S.shotTimer);
  S.shotTimer = setTimeout(() => {
    if (!S.viewer || !S.viewer.hasModel() || S.viewer.drag) return;
    const pair = S.viewer.snapshotPair(560);
    if (!pair) return;
    for (const [id, url] of [["#shotBefore", pair.before], ["#shotAfter", pair.after]]) {
      const el = $(id); el.style.backgroundImage = "url(" + url + ")"; el.classList.add("has");
    }
  }, 420);
}

// --------------------------------------------------------------- updates
// Always the person's choice: nothing installs until Update now is pressed.
function updateBar() {
  let bar = $("#updateBar");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "updateBar";
    bar.className = "updatebar";
    document.body.appendChild(bar);
  }
  return bar;
}

async function checkUpdates(manual) {
  let info;
  try { info = await api("/api/update/check", { force: !!manual }); }
  catch (e) { if (manual) toast("Could not check for updates."); return; }
  if (info.available) {
    if (!manual && S.updateLater === info.latest) return;
    showUpdate(info);
  } else if (manual) {
    toast(info.ok ? "You are on the newest version (" + info.current + ")." : (info.error || "Could not check for updates."));
  }
}

function showUpdate(info) {
  const bar = updateBar();
  const notes = (info.notes || "").trim();
  bar.innerHTML = '<div class="ut">Version ' + info.latest + ' is ready</div>' +
    '<div class="us">You have ' + info.current + '. Updating keeps your settings and saved poses.</div>' +
    (notes ? '<details><summary>What is new</summary><pre></pre></details>' : "") +
    '<div class="ub"><button class="primary" id="updNow">Update now</button><button class="ghost" id="updLater">Later</button></div>';
  if (notes) bar.querySelector("pre").textContent = notes;
  bar.hidden = false;
  $("#updLater").onclick = () => { S.updateLater = info.latest; bar.hidden = true; };
  $("#updNow").onclick = async () => {
    bar.innerHTML = '<div class="ut">Downloading update</div><div class="us" id="updProg">Starting...</div>';
    try { await api("/api/update/install", {}); } catch (e) { bar.innerHTML = '<div class="ut">Update failed</div><div class="us">' + e.message + "</div>"; return; }
    const timer = setInterval(async () => {
      let st; try { st = await api("/api/update/status"); } catch (_) { return; }   // the program closing is expected
      if (st.state === "downloading") {
        const pct = st.total ? Math.round(100 * st.done / st.total) : null;
        $("#updProg").textContent = pct === null ? Math.round(st.done / 1048576) + " MB" : pct + "%";
      } else if (st.state === "installing") {
        $("#updProg").textContent = "Installing. The program will close and open again by itself.";
      } else if (st.state === "error") {
        clearInterval(timer);
        bar.innerHTML = '<div class="ut">Update failed</div><div class="us">' + st.error + '</div><div class="ub"><button class="ghost" id="updClose">Close</button></div>';
        $("#updClose").onclick = () => { bar.hidden = true; };
      }
    }, 600);
  };
}

// ------------------------------------------------------------------ boot
async function boot() {
  S.log = [];
  const st = await api("/api/state");
  S.cfg = st; S.settings = st.settings;
  buildNav(); buildSteps(); buildFields(); bindSettings(); renderPoses();
  S.log = []; addLines(st.log);
  makeViewer();
  refreshLimits(); refresh(); exportPreview();
  serverCalc();
  show("guide");
  if ($("#assembly").value) $("#chipFile").textContent = $("#assembly").value.split(/[\\/]/).pop().slice(0, 38);
  setInterval(() => api("/api/ping").catch(() => {}), 3000);
  setTimeout(() => checkUpdates(false), 2500);
  if (st.geometry) loadGeometry(st.geometry);
  window.__osprey = { S, api, show, setValue, changed, loadGeometry, showBuffer, scheduleShots };
}
boot().catch((e) => { document.body.insertAdjacentHTML("afterbegin", '<pre style="color:#e36b52;padding:20px">Could not start: ' + String(e.message || e) + "</pre>"); });


// ------------------------------------------------------ cat speech bubbles
// The text pops up right beside the cat that was clicked.
function bubble(anchor, text) {
  $$(".catbubble").forEach((b) => b.remove());
  const r = anchor.getBoundingClientRect();
  const b = document.createElement("div");
  b.className = "catbubble"; b.textContent = text;
  document.body.appendChild(b);
  const bw = b.offsetWidth, bh = b.offsetHeight;
  let left = r.right + 10, side = "r";
  if (left + bw > window.innerWidth - 8) { left = r.left - bw - 10; side = "l"; }
  const top = Math.max(8, Math.min(window.innerHeight - bh - 8, r.top + r.height / 2 - bh / 2));
  b.style.left = Math.max(8, left) + "px"; b.style.top = top + "px"; b.dataset.side = side;
  clearTimeout(bubble.t);
  bubble.t = setTimeout(() => b.remove(), 3800 + text.length * 45);
}

// Aero jokes, shuffled so none repeats until all have been told.
const JOKES = [
  "Downforce is just the car being clingy.",
  "My mesh has forty million cells and I still blame the first layer.",
  "Drag is the air telling the car to slow down.",
  "Laminar flow is when nothing has gone wrong yet.",
  "The solver converged. The residuals are lying.",
  "A race car wing is an airplane wing that flipped and hit the gym.",
  "Boundary layer: the only thing in my life that sticks to the wall.",
  "Y plus is the only plus I get in this job.",
  "Cat in loaf mode: drag coefficient 0.95, zero regrets.",
  "Flow separation: when the air needs some space.",
  "Yaw is how the car says it is going sideways, politely.",
  "Ride height: how close the splitter gets to meeting the road in person.",
  "The undertray sucks. On purpose. That is the whole point.",
  "Ground effect: the only relationship where staying low helps.",
  "Endplates are just the wing's tiny picket fence.",
  "Porpoising is the car learning to swim.",
  "Every sim is perfect until the wind tunnel gets a vote.",
  "I put a Gurney flap on my homework. Same grade, more downforce.",
  "Remeshing is the aero engineer's cardio.",
  "Vortex generators are tiny tornado hobbyists.",
  "A diffuser is a hallway for air that wants to slow down gracefully.",
  "Bernoulli walked so my sim could run for fourteen hours.",
  "Dirty air: the car in front, still leaving a mess.",
  "Fast air, low pressure. Cat on keyboard, high pressure.",
  "Stall is bad on a wing. On a Tuesday it is called a nap.",
  "Turbulence model: pick one, then argue about it.",
  "Reynolds number: why the scale model never wins the argument.",
  "A wake is where the air goes to feel bad about the car.",
  "If it is not in the CFD, it is a rumor.",
  "Lift to drag ratio: how a cat describes its nap schedule.",
  "Angle of attack: how hard the wing is trying.",
  "A slot gap is a wing that learned to share.",
];
let jokeBag = [], lastJoke = -1;
function nextJoke() {
  if (!jokeBag.length) {
    jokeBag = JOKES.map((_, i) => i);
    for (let i = jokeBag.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [jokeBag[i], jokeBag[j]] = [jokeBag[j], jokeBag[i]]; }
    if (jokeBag[jokeBag.length - 1] === lastJoke) jokeBag.unshift(jokeBag.pop());
  }
  lastJoke = jokeBag.pop();
  return JOKES[lastJoke];
}

// ------------------------------------------------------------ hidden cats
window.__cats = function cats() {
  const spots = [
    ["#nav .foot", "right:14px;bottom:2px"],
    ["#steerCard", "right:34px;top:-17px"],
    ['.page[data-page="export"] .panel:nth-of-type(2)', "right:22px;top:-17px"],
    ['.page[data-page="log"] .panel', "left:40px;top:-17px", true],
    [".brand", "right:-26px;bottom:2px", true],
  ];
  const KEY = "osprey_cats";
  let found = new Set();
  try { found = new Set(JSON.parse(localStorage.getItem(KEY) || "[]")); } catch (_) {}
  const lines = ["meow.", "mrrp?", "purrrr", "a cat. it stares.", "knocks your pen off the desk."];
  const say = (t) => {
    const d = document.createElement("div"); d.className = "cat-toast"; d.textContent = t;
    document.body.appendChild(d); setTimeout(() => d.remove(), 2700);
  };
  const reward = () => document.body.classList.toggle("catdriver", found.size >= spots.length);
  spots.forEach(([sel, pos, flip], i) => {
    const host = document.querySelector(sel); if (!host) return;
    if (getComputedStyle(host).position === "static") host.style.position = "relative";
    const c = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    c.setAttribute("class", "cat" + (flip ? " flip" : "") + (found.has(i) ? " found" : ""));
    c.setAttribute("style", pos);
    c.innerHTML = '<use href="#cat"/>';
    c.addEventListener("click", (e) => {
      e.stopPropagation();
      found.add(i); c.classList.add("found");
      try { localStorage.setItem(KEY, JSON.stringify([...found])); } catch (_) {}
      bubble(c, found.size >= spots.length ? "All " + spots.length + " cats found. One drives the car now." : lines[i % lines.length] + "  (" + found.size + "/" + spots.length + ")");
      reward();
    });
    host.appendChild(c);
  });
  reward();
  $$("main h1").forEach((h, i) => {
    if (h.querySelector(".sleepcat")) return;
    const c = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    c.setAttribute("class", "sleepcat");
    c.setAttribute("viewBox", "-2 -14 44 32");
    c.innerHTML = '<use href="#catsleep" x="0" y="0" width="40" height="18"/><text class="zz" x="34" y="-1">z</text><text class="zz b" x="38" y="-6">z</text>';
    c.addEventListener("click", (e) => { e.stopPropagation(); bubble(c, nextJoke()); });
    h.appendChild(c);
  });
};

async function uninstallEverything() {
  const yes = await new Promise((done) => {
    $("#askTitle").textContent = "Uninstall Pose Assistant?";
    $("#askBody").innerHTML = "<ul><li>Removes the program and everything it saved or downloaded: your settings, your saved poses, the car cache and downloaded updates.</li>" +
      '<li class="keep">Files you exported are not touched.</li><li class="keep">Your shared workspace folder is not touched.</li></ul><div class="fine">This cannot be undone.</div>';
    const end = (v) => { $("#ask").hidden = true; done(v); };
    $("#askYes").onclick = () => end(true); $("#askNo").onclick = () => end(false);
    $("#ask").hidden = false;
  });
  if (!yes) return;
  let r;
  try { r = await api("/api/uninstall", {}); } catch (e) { r = { ok: false, error: String(e.message || e) }; }
  if (!r.ok) { modal("Could not uninstall", r.error || "Could not uninstall."); return; }
  document.body.innerHTML = '<div style="display:grid;place-items:center;height:100vh;color:#e8edf3;font:16px system-ui;text-align:center">' +
    "<div><div style=\"font-size:22px;font-weight:700;margin-bottom:8px\">Removing Pose Assistant</div>" +
    "<div style=\"color:#7f8fa3\">This window closes by itself in a moment.</div></div></div>";
  setTimeout(() => { try { window.close(); } catch (_) { /* the cleanup closes it */ } }, 1200);
}
