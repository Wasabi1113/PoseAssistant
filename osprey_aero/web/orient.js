// Works out which way is up, which way is forward and where the nose is,
// from the geometry alone. No three.js in here, so it can be tested on its own.
//
// SOLIDWORKS puts Y up by default and the STEP keeps that, so Y is tried
// first. Z up is tried next, then X. A candidate is accepted when the car is
// longer than it is tall and its sideways axis is centred on zero, which a
// car is and a standing slab is not.

const AXES = ["x", "y", "z"];

function spanOf(parts) {
  const lo = [Infinity, Infinity, Infinity];
  const hi = [-Infinity, -Infinity, -Infinity];
  for (const p of parts) {
    const a = p.positions;
    for (let i = 0; i < a.length; i += 3) {
      for (let k = 0; k < 3; k++) {
        const v = a[i + k];
        if (v < lo[k]) lo[k] = v;
        if (v > hi[k]) hi[k] = v;
      }
    }
  }
  return { lo, hi, span: hi.map((h, k) => h - lo[k]), mid: hi.map((h, k) => (h + lo[k]) / 2) };
}

function layoutFor(up, b) {
  const rest = [0, 1, 2].filter((k) => k !== up);
  const len = b.span[rest[0]] >= b.span[rest[1]] ? rest[0] : rest[1];
  const lat = rest[0] === len ? rest[1] : rest[0];
  const symmetry = Math.abs(b.mid[lat]) / Math.max(b.span[lat], 1e-9);
  const longer = b.span[len] > b.span[up] * 1.0;
  return { up, len, lat, symmetry, longer };
}

export function detectOrientation(parts, noseOverride) {
  const b = spanOf(parts);
  const tried = [1, 2, 0].map((u) => layoutFor(u, b));
  let pick = tried.find((t) => t.longer && t.symmetry < 0.2);
  let why = "SOLIDWORKS default (Y up)";
  if (pick && pick.up !== 1) why = AXES[pick.up].toUpperCase() + " up, because Y up did not look like a car";
  if (!pick) {
    pick = tried.slice().sort((a, c) => a.symmetry - c.symmetry)[0];
    why = "best guess, check it";
  }

  const { up, len, lat } = pick;
  const heightOf = (a, i) => a[i + up];

  // Which end is the rear. The engine is the surest sign, then the highest
  // point, which on a Formula SAE car is the main hoop behind the driver.
  let rearSign = 0, noseWhy = "";
  const engine = parts.find((p) => /engine/i.test(p.name || ""));
  if (engine) {
    let s = 0, n = 0;
    for (let i = 0; i < engine.positions.length; i += 3) { s += engine.positions[i + len]; n++; }
    rearSign = (s / n) >= b.mid[len] ? 1 : -1;
    noseWhy = "the engine sits toward the rear";
  } else {
    let hiTop = -Infinity;
    for (const p of parts) for (let i = 0; i < p.positions.length; i += 3) hiTop = Math.max(hiTop, heightOf(p.positions, i));
    const cut = hiTop - b.span[up] * 0.05;
    let s = 0, n = 0;
    for (const p of parts) {
      for (let i = 0; i < p.positions.length; i += 3) {
        if (heightOf(p.positions, i) >= cut) { s += p.positions[i + len]; n++; }
      }
    }
    rearSign = n && (s / n) >= b.mid[len] ? 1 : -1;
    noseWhy = "the highest point, the main hoop, sits toward the rear";
  }
  let noseSign = -rearSign;
  if (noseOverride === 1 || noseOverride === -1) { noseSign = noseOverride; noseWhy = "set by you with Flip nose"; }

  const dir = [0, 0, 0]; dir[len] = noseSign;
  const upv = [0, 0, 0]; upv[up] = 1;

  // The extreme front and rear points of the frame, the ones ride height is
  // measured at. Furthest along the car, lowest if several tie.
  // Only the frame counts. A front wing or an engine sticks out past it and
  // would drag the ride height point off the chassis.
  // A part can arrive with no vertices at all (an empty shell in the STEP),
  // so only parts that really have geometry are considered. Each fallback
  // widens the pool until some point is found.
  const solid = (p) => p.positions && p.positions.length >= 3;
  const real = parts.filter(solid);
  const framey = real.filter((p) => /frame|chassis|tub/i.test(p.name || ""));
  const rideParts = framey.length ? framey : real.filter((p) => !/engine|wheel|tyre|tire|wing|body|aero/i.test(p.name || ""));
  let ridePool = rideParts.length ? rideParts : real;

  const extreme = (sign) => {
    let best = null, bestAlong = -Infinity, bestUp = Infinity;
    const tol = b.span[len] * 0.004;
    for (const p of ridePool) {
      const a = p.positions;
      for (let i = 0; i < a.length; i += 3) {
        const along = a[i + len] * sign;
        if (!Number.isFinite(along) || !Number.isFinite(a[i + up])) continue;
        if (along > bestAlong + tol) { bestAlong = along; bestUp = a[i + up]; best = [a[i], a[i + 1], a[i + 2]]; }
        else if (along >= bestAlong - tol && a[i + up] < bestUp) { bestUp = a[i + up]; best = [a[i], a[i + 1], a[i + 2]]; if (along > bestAlong) bestAlong = along; }
      }
    }
    return best;
  };

  let frontPoint = extreme(noseSign), rearPoint = extreme(-noseSign);
  if (!frontPoint || !rearPoint) {
    ridePool = real;
    frontPoint = extreme(noseSign);
    rearPoint = extreme(-noseSign);
  }
  if (!frontPoint || !rearPoint) {
    // Nothing usable at all: fall back to the ends of the bounding box.
    const at = (sign) => { const q = [b.mid[0], b.lo[1], b.mid[2]]; q[len] = sign > 0 ? b.hi[len] : b.lo[len]; q[up] = b.lo[up]; return q; };
    frontPoint = at(noseSign);
    rearPoint = at(-noseSign);
  }

  return {
    upAxis: AXES[up], lengthAxis: AXES[len], lateralAxis: AXES[lat],
    up: upv, fwd: dir,
    noseSign, upWhy: why, noseWhy,
    bounds: b,
    lateralCentre: b.mid[lat],
    frontPoint,
    rearPoint,
    ridePoints: ridePool.map((p) => p.name),
  };
}
