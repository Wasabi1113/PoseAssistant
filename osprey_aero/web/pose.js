// How the car moves when the numbers change.
//
// The geometry in the viewer already has one pose baked into it, whatever the
// assembly was in when it was captured. Everything here is a move RELATIVE to
// that: roll, then pitch and heave, then yaw, the same order the assembly
// applies them. Pressing Apply and capturing again re-bakes it exactly, so
// this is a fast preview, not the final answer.

import * as THREE from "three";

export const RAD = Math.PI / 180;

// Positive pitch is nose up. Matches maths.pitch_angle in the Python side.
export function pitchDeg(v) {
  const L = v.frame_length;
  if (!L || L <= 0) return null;
  const f = v.front_ride_height - (v.frh_height || 0);
  const r = v.rear_ride_height - (v.rrh_height || 0);
  return Math.atan((f - r) / L) / RAD;
}

export function levelRear(v) {
  return v.front_ride_height - (v.frh_height || 0) + (v.rrh_height || 0);
}

export function extremeDeg(v) {
  const L = v.frame_length;
  if (!L || L <= 0) return null;
  return Math.atan((v.front_ride_height - v.rear_ride_height) / L) / RAD;
}

function about(pivot, axis, angle) {
  const m = new THREE.Matrix4().makeTranslation(pivot.x, pivot.y, pivot.z);
  m.multiply(new THREE.Matrix4().makeRotationAxis(axis, angle));
  m.multiply(new THREE.Matrix4().makeTranslation(-pivot.x, -pivot.y, -pivot.z));
  return m;
}

export function aboutPoint(pivot, axis, angle) { return about(pivot, axis, angle); }

// Everything the viewer needs that depends on how the car is laid out.
export function frameOf(o, setup) {
  const U = new THREE.Vector3(...o.up);
  const F = new THREE.Vector3(...o.fwd);
  const R = new THREE.Vector3().crossVectors(F, U).normalize();
  const front = new THREE.Vector3(...o.frontPoint);
  const rear = new THREE.Vector3(...o.rearPoint);
  const s = Object.assign({ cog_horizontal: 43, cog_vertical: 20, frh_height: 0, roll_axis_height: -10 }, setup || {});

  const alongF = front.dot(F) - s.cog_horizontal;
  const latC = o.lateralCentre;
  const lateralAxisVec = new THREE.Vector3(Math.abs(R.x) > 0.5 ? 1 : 0, Math.abs(R.y) > 0.5 ? 1 : 0, Math.abs(R.z) > 0.5 ? 1 : 0);
  const upC = front.dot(U) - (s.frh_height || 0) + s.cog_vertical;

  const at = (along, lat, up) => new THREE.Vector3()
    .addScaledVector(F, along)
    .addScaledVector(lateralAxisVec, lat)
    .addScaledVector(U, up);

  return {
    U, F, R, front, rear,
    cog: at(alongF, latC, upC),
    rollPivot: at(alongF, latC, upC + s.roll_axis_height),
    yawPivot: at(alongF, latC, front.dot(U)),
    pitchPivot: front.clone(),
  };
}

export function poseMatrix(o, base, cur, setup, flags) {
  const fr = frameOf(o, setup);
  const f = flags || {};
  const rollSign = f.flipRoll ? -1 : 1;
  const yawSign = f.flipYaw ? -1 : 1;

  const full = (v) => Object.assign({}, setup, v);
  const p0 = pitchDeg(full(base)) ?? 0;
  const p1 = pitchDeg(full(cur)) ?? 0;

  const dRoll = ((cur.roll_angle || 0) - (base.roll_angle || 0)) * rollSign * RAD;
  const dPitch = (p1 - p0) * RAD;
  const heave = (cur.front_ride_height || 0) - (base.front_ride_height || 0);
  // Positive yaw turns the nose to the right, which is a negative turn about up.
  const dYaw = -((cur.yaw_angle || 0) - (base.yaw_angle || 0)) * yawSign * RAD;

  const roll = about(fr.rollPivot, fr.F, dRoll);
  const pitch = about(fr.pitchPivot, fr.R, dPitch);
  const lift = new THREE.Matrix4().makeTranslation(fr.U.x * heave, fr.U.y * heave, fr.U.z * heave);
  const yaw = about(fr.yawPivot, fr.U, dYaw);

  return new THREE.Matrix4().multiplyMatrices(yaw, new THREE.Matrix4().multiplyMatrices(lift, new THREE.Matrix4().multiplyMatrices(pitch, roll)));
}

// Height of the floor along up, from the definition of ride height: ground to
// the extreme front frame point.
export function groundLevel(o, baseFront) {
  const U = new THREE.Vector3(...o.up);
  return new THREE.Vector3(...o.frontPoint).dot(U) - (baseFront || 0);
}
