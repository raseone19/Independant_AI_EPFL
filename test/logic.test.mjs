// Unit tests for logic.js. Run with:  npm test   (or: node --test)
import test from 'node:test';
import assert from 'node:assert/strict';
import * as L from '../logic.js';

const FPS = 30;
const frameTimes = (fromMs, toMs) => {
  const out = [];
  for (let k = Math.ceil((fromMs * FPS) / 1000); (k * 1000) / FPS <= toMs; k++) out.push((k * 1000) / FPS);
  return out;
};

// Deterministic pseudo-random noise in [-1, 1].
function noise(seed) {
  let s = seed;
  return () => {
    s = (s * 1664525 + 1013904223) % 4294967296;
    return (s / 4294967296) * 2 - 1;
  };
}

// ------------------------------------------------------------ synthetic pose

// World landmarks (metres) for a person seen side-on, plus their image projection.
function makePose({ knee = 175, lean = 0, wrists = 'chest', aspect = 16 / 9, vis = 0.99, s = 0.4 } = {}) {
  const w = Array.from({ length: 33 }, () => ({ x: 0, y: 0, z: 0 }));
  const thigh = 0.45, shank = 0.42, torso = 0.5;
  const th = (knee * Math.PI) / 180;
  for (const [hip, kn, ank, heel, toe, z] of [[23, 25, 27, 29, 31, 0.1], [24, 26, 28, 30, 32, -0.1]]) {
    w[hip] = { x: 0, y: 0, z };
    w[kn] = { x: 0, y: thigh, z };
    w[ank] = { x: shank * Math.sin(th), y: thigh - shank * Math.cos(th), z };
    w[heel] = { x: w[ank].x - 0.05, y: w[ank].y + 0.05, z };
    w[toe] = { x: w[ank].x + 0.15, y: w[ank].y + 0.06, z };
  }
  const lr = (lean * Math.PI) / 180;
  const sMid = { x: torso * Math.sin(lr), y: -torso * Math.cos(lr), z: 0 };
  w[11] = { ...sMid, z: 0.18 };
  w[12] = { ...sMid, z: -0.18 };
  w[0] = { x: sMid.x, y: sMid.y - 0.2, z: 0 };
  if (wrists === 'chest') {
    w[15] = { x: sMid.x + 0.08, y: sMid.y + 0.15, z: 0.05 };
    w[16] = { x: sMid.x + 0.08, y: sMid.y + 0.15, z: -0.05 };
  } else {
    w[15] = { x: 0.3, y: 0.05, z: 0.2 };
    w[16] = { x: 0.3, y: 0.05, z: -0.2 };
  }
  const cx = 0.5 * aspect, cy = 0.45;
  const lm = w.map((p) => ({ x: (cx + p.x * s) / aspect, y: cy + p.y * s, z: p.z, visibility: vis }));
  return { lm, wlm: w.map((p) => ({ ...p, visibility: vis })), aspect };
}

// Feature object as extractFeatures returns it, for driving the test state machines.
function baseFeet(dx = 0) {
  return {
    lAnkle: { x: 1.0 + dx, y: 0.8, z: 0 }, rAnkle: { x: 1.02 + dx, y: 0.8, z: 0 },
    lHeel: { x: 0.98 + dx, y: 0.82, z: 0 }, rHeel: { x: 1.0 + dx, y: 0.82, z: 0 },
    lToe: { x: 1.06 + dx, y: 0.83, z: 0 }, rToe: { x: 1.08 + dx, y: 0.83, z: 0 },
  };
}
const feat = (o = {}) => ({
  ok: true, visibility: 0.95, kneeAngle: 90, trunkLeanDeg: 10, wristsAwayRatio: 0.4,
  hipX: 1.0, hipY: 0.6, legLen: 0.35, torsoLen: 0.2, feet: baseFeet(), ...o,
});

// ------------------------------------------------------------ geometry and filters

test('angleAt gives right and straight angles', () => {
  assert.equal(Math.round(L.angleAt({ x: 0, y: -1 }, { x: 0, y: 0 }, { x: 1, y: 0 })), 90);
  assert.equal(Math.round(L.angleAt({ x: 0, y: -1 }, { x: 0, y: 0 }, { x: 0, y: 1 })), 180);
  assert.ok(Number.isNaN(L.angleAt({ x: 0, y: 0 }, { x: 0, y: 0 }, { x: 1, y: 0 })));
});

test('tiltFromVertical: upright is 0 degrees, horizontal is 90', () => {
  assert.equal(Math.round(L.tiltFromVertical({ x: 0, y: -1, z: 0 })), 0);
  assert.equal(Math.round(L.tiltFromVertical({ x: 1, y: 0, z: 0 })), 90);
});

test('OneEuro keeps a constant, reduces noise and follows a step', () => {
  const f = new L.OneEuro(L.CONFIG.filters.angle);
  for (const t of frameTimes(0, 1000)) assert.ok(Math.abs(f.filter(100, t) - 100) < 1e-9);

  const g = new L.OneEuro(L.CONFIG.filters.angle);
  const rnd = noise(7);
  const raw = [], out = [];
  for (const t of frameTimes(0, 3000)) {
    const x = 120 + 4 * rnd();
    raw.push(x);
    out.push(g.filter(x, t));
  }
  assert.ok(L.std(out.slice(30)) < L.std(raw.slice(30)) * 0.6, 'filtered noise should be clearly smaller');

  const h = new L.OneEuro(L.CONFIG.filters.angle);
  let y = 0;
  for (const t of frameTimes(0, 1500)) y = h.filter(t < 500 ? 90 : 170, t);
  assert.ok(y > 165, `after 1 s the filter should have followed the step (got ${y.toFixed(1)})`);
});

test('extractFeatures recovers knee angle, trunk lean and arm position', () => {
  for (const knee of [90, 120, 175]) {
    const { lm, wlm, aspect } = makePose({ knee });
    const f = L.extractFeatures(lm, wlm, aspect);
    assert.ok(f.ok);
    assert.ok(Math.abs(f.kneeAngle - knee) < 0.5, `knee ${knee} -> ${f.kneeAngle}`);
  }
  const lean = L.extractFeatures(...Object.values(makePose({ lean: 30 })));
  assert.ok(Math.abs(lean.trunkLeanDeg - 30) < 0.5);

  const chest = L.extractFeatures(...Object.values(makePose({ wrists: 'chest' })));
  const thighs = L.extractFeatures(...Object.values(makePose({ wrists: 'thighs' })));
  assert.ok(chest.wristsAwayRatio < L.CONFIG.chairStand.armsAwayRatio);
  assert.ok(thighs.wristsAwayRatio > L.CONFIG.chairStand.armsAwayRatio);

  const hidden = makePose({ vis: 0.2 });
  assert.equal(L.extractFeatures(hidden.lm, hidden.wlm, hidden.aspect).ok, false);
  assert.equal(L.extractFeatures(null).ok, false);
});

test('framingCheck reasons and FramingGate hold time', () => {
  const { lm } = makePose();
  assert.deepEqual(L.framingCheck(lm), { ok: true, reason: 'ok' });
  assert.equal(L.framingCheck(null).reason, 'no_person');

  const noFeet = lm.map((p, i) => (i === 27 ? { ...p, visibility: 0.1 } : p));
  assert.equal(L.framingCheck(noFeet).reason, 'feet_hidden');

  const edge = lm.map((p, i) => (i === 11 ? { ...p, x: 0.005 } : p));
  assert.equal(L.framingCheck(edge).reason, 'at_edge');

  const small = makePose({ s: 0.1 }).lm;
  assert.equal(L.framingCheck(small).reason, 'too_far');

  const gate = new L.FramingGate();
  assert.equal(gate.update(true, 0), false);
  assert.equal(gate.update(true, 600), false);
  assert.equal(gate.update(true, 1000), true);
  assert.equal(gate.update(false, 1100), false);
  assert.equal(gate.update(true, 1200), false);
});

// ------------------------------------------------------------ chair stand

// Hips not measured here, so these runs check the knee-angle fallback.
function runChair(angleAt, { okAt = () => true, wristsAt = () => 0.4 } = {}) {
  const test = new L.ChairStandTest();
  test.start(0);
  let result = null;
  for (const t of frameTimes(0, 31000)) {
    const f = okAt(t) ? feat({ kneeAngle: angleAt(t), hipY: NaN, wristsAwayRatio: wristsAt(t), trunkLeanDeg: 35 }) : { ok: false };
    result = test.update(f, t) ?? result;
    if (result) break;
  }
  return result;
}

test('chair stand counts 10 stands at 3 s per cycle, despite noise', () => {
  const rnd = noise(42);
  const r = runChair((t) => 132.5 - 42.5 * Math.cos((2 * Math.PI * t) / 3000) + 3 * rnd());
  assert.equal(r.stands, 10);
  assert.equal(r.partialStandCounted, false);
  assert.equal(r.reliable, true);
  assert.ok(Math.abs(r.secondsPerStand - 3) < 0.1);
  assert.equal(r.maxTrunkLeanDeg, 35);
});

test('chair stand applies the CDC halfway rule at 30 s', () => {
  const T = 30000 / 9.35; // 9 full stands, the 10th is past halfway when time runs out
  const r = runChair((t) => 132.5 - 42.5 * Math.cos((2 * Math.PI * t) / T));
  assert.equal(r.stands, 10);
  assert.equal(r.partialStandCounted, true);
});

test('chair stand flags wrists leaving the chest', () => {
  const sine = (t) => 132.5 - 42.5 * Math.cos((2 * Math.PI * t) / 3000);
  assert.equal(runChair(sine).armsUsedSuspected, false);
  const r = runChair(sine, { wristsAt: (t) => (t > 10000 && t < 11000 ? 1.2 : 0.4) });
  assert.equal(r.armsUsedSuspected, true);
});

test('chair stand is not reliable when tracking drops too often', () => {
  const sine = (t) => 132.5 - 42.5 * Math.cos((2 * Math.PI * t) / 3000);
  const r = runChair(sine, { okAt: (t) => Math.floor(t / 1000) % 3 !== 0 }); // 1 s lost every 3 s
  assert.equal(r.reliable, false);
});

// Field failures this covers: (1) camera facing an older adult whose knees never read as straight,
// so nothing counted; (2) a fixed seat height taken from one bad frame, so 2 of 15 stands counted.
function runChairHips({ kneeAt = () => 135, riseAt, torsoAt = () => 0.2, shiftAt = () => 0 }) {
  const test = new L.ChairStandTest();
  test.start(0);
  let result = null;
  for (const t of frameTimes(0, 31000)) {
    const dy = shiftAt(t); // the whole picture moving, as with a hand-held phone
    const feet = baseFeet();
    for (const k of Object.keys(feet)) feet[k] = { ...feet[k], y: feet[k].y + dy };
    result = test.update(feat({ kneeAngle: kneeAt(t), hipY: 0.6 + dy - riseAt(t) * 0.2, torsoLen: torsoAt(t), feet }), t) ?? result;
    if (result) break;
  }
  return result;
}
const hipCycle = (t, T = 3000, top = 0.85) => (top / 2) * (1 - Math.cos((2 * Math.PI * t) / T));

test('chair stand counts from the hips when the knees never read as straight', () => {
  const rnd = noise(7);
  const r = runChairHips({ kneeAt: () => 135 + 6 * rnd(), riseAt: (t) => hipCycle(t) + 0.02 * rnd() });
  assert.equal(r.stands, 10);
});

test('chair stand counts 15 fast stands', () => {
  const r = runChairHips({ riseAt: (t) => hipCycle(t, 2000) });
  assert.equal(r.stands, 15);
});

test('chair stand keeps counting after bad frames (hips far too low, torso far too long)', () => {
  const r = runChairHips({
    riseAt: (t) => (t > 4400 && t < 4500 ? -0.8 : hipCycle(t, 2000)),
    torsoAt: (t) => (t > 7000 && t < 7100 ? 0.6 : 0.2),
  });
  assert.ok(Math.abs(r.stands - 15) <= 1, `counted ${r.stands}`);
});

test('chair stand counts small stands (hips rise half a torso)', () => {
  const r = runChairHips({ riseAt: (t) => hipCycle(t, 3000, 0.5) });
  assert.equal(r.stands, 10);
});

test('chair stand counts the same with a hand-held phone that drifts', () => {
  const r = runChairHips({ riseAt: (t) => hipCycle(t), shiftAt: (t) => 0.1 * Math.sin(t / 2500) });
  assert.equal(r.stands, 10);
});

test('chair stand counts when the person starts standing', () => {
  const r = runChairHips({ riseAt: (t) => 0.85 - hipCycle(t) });
  assert.ok(r.stands >= 9 && r.stands <= 10, `counted ${r.stands}`);
});

test('chair stand applies the halfway rule from the hips too', () => {
  const r = runChairHips({ riseAt: (t) => hipCycle(t, 30000 / 9.2) }); // 9 full stands, the 10th past halfway
  assert.equal(r.stands, 10);
  assert.equal(r.partialStandCounted, true);
});

test('chair stand counts nothing when the person only leans or shifts on the seat', () => {
  const r = runChairHips({ kneeAt: () => 100, riseAt: (t) => 0.2 * Math.sin((2 * Math.PI * t) / 2000) ** 2 });
  assert.equal(r.stands, 0);
});

// Timings per stand: rise over upMs, stand still, sit over downMs, stay seated. h = 1 + rise (see runChairHips).
function rampCycle({ ups, downs, top = 0.85, hold = 400 }) {
  const segs = []; let t0 = 300;
  for (let i = 0; i < ups.length; i++) {
    segs.push([t0, t0 + ups[i], 0, top]); t0 += ups[i] + hold;
    segs.push([t0, t0 + downs[i], top, 0]); t0 += downs[i] + hold;
  }
  return (t) => {
    for (const [a, b, h0, h1] of segs) {
      if (t < a) return h0;
      if (t <= b) return h0 + ((t - a) / (b - a)) * (h1 - h0);
    }
    return 0;
  };
}

test('chair stand times each stand up and sit down (10% to 90% of the travel)', () => {
  const ups = [1000, 1000, 1000, 1000, 1000, 1000], downs = [800, 800, 800, 800, 800, 800];
  const r = runChairHips({ riseAt: rampCycle({ ups, downs }) });
  assert.equal(r.stands, 6);
  assert.equal(r.reps.length, 6);
  for (const rep of r.reps) {
    assert.ok(Math.abs(rep.upS - 0.8) <= 0.05, `up ${rep.upS}`); // 80% of a 1 s linear rise
    assert.ok(Math.abs(rep.downS - 0.64) <= 0.05, `down ${rep.downS}`);
  }
});

test('chair stand replay: events in order and the state at any moment', () => {
  const ups = [1000, 1000, 1000], downs = [800, 800, 800];
  const r = runChairHips({ riseAt: rampCycle({ ups, downs }) });
  const ev = L.replayEvents(r);
  for (let i = 1; i < ev.length; i++) assert.ok(ev[i].t >= ev[i - 1].t);
  assert.deepEqual(ev.filter((e) => e.n === 1).map((e) => e.kind).sort(), ['count', 'downEnd', 'downStart', 'upEnd', 'upStart']);
  const x = r.reps[0];
  assert.ok(x.upFrom < x.upTo && x.upTo < x.downFrom && x.downFrom < x.downTo);
  assert.ok(r.standTimesS[0] >= x.upFrom && r.standTimesS[0] <= x.upTo + 0.5); // counted while rising
  assert.deepEqual(L.stateAt(r, (x.upFrom + x.upTo) / 2), { kind: 'up', n: 1 });
  assert.deepEqual(L.stateAt(r, (x.downFrom + x.downTo) / 2), { kind: 'down', n: 1 });
  assert.equal(L.stateAt(r, (x.upTo + x.downFrom) / 2).kind, 'still');
  assert.equal(L.stateAt(r, -1).kind, 'before');
  assert.equal(L.stateAt(r, 31).kind, 'after');
});

test('chair stand timings hold when the torso looks shorter while leaning forward', () => {
  const ups = [1000, 1000, 1000, 1000, 1000, 1000], downs = [800, 800, 800, 800, 800, 800];
  const riseAt = rampCycle({ ups, downs });
  // torso 30% shorter in the picture while the hips are between the seat and standing
  const torsoAt = (t) => { const x = riseAt(t) / 0.85; return 0.2 * (1 - 0.3 * Math.sin(Math.PI * x)); };
  const r = runChairHips({ riseAt, torsoAt });
  assert.equal(r.stands, 6);
  for (const rep of r.reps) {
    assert.ok(Math.abs(rep.upS - 0.8) <= 0.05, `up ${rep.upS}`);
    assert.ok(Math.abs(rep.downS - 0.64) <= 0.05, `down ${rep.downS}`);
    assert.ok(rep.upTo <= rep.downFrom);
  }
});

test('chair stand shows fatigue: last stands slower than the first ones', () => {
  const ups = [900, 900, 1000, 1100, 1300, 1500, 1600, 1700], downs = ups.map(() => 700);
  const r = runChairHips({ riseAt: rampCycle({ ups, downs, hold: 300 }) });
  assert.equal(r.stands, 8);
  assert.ok(r.pace.lastUpS > r.pace.firstUpS + 0.4, JSON.stringify(r.pace));
});

test('chair stand sees someone dropping into the chair: sit-down much shorter than stand-up', () => {
  const ups = [1200, 1200, 1200, 1200, 1200], downs = [400, 400, 400, 400, 400];
  const r = runChairHips({ riseAt: rampCycle({ ups, downs }) });
  assert.ok(r.pace.meanDownS < r.pace.meanUpS / 2, JSON.stringify(r.pace));
});

test('chair stand timings ignore pauses seated and standing', () => {
  const ups = [1000, 1000, 1000, 1000], downs = [1000, 1000, 1000, 1000];
  const r = runChairHips({ riseAt: rampCycle({ ups, downs, hold: 2500 }) });
  for (const rep of r.reps) assert.ok(Math.abs(rep.upS - 0.8) <= 0.05, `up ${rep.upS}`);
});

// ------------------------------------------------------------ balance

function runStage(stage, feetAt, { okAt = () => true } = {}) {
  const s = new L.BalanceStageTest(stage);
  s.start(0);
  let result = null;
  for (const t of frameTimes(0, 11000)) {
    result = s.update(okAt(t) ? feat({ feet: feetAt(t) }) : { ok: false }, t) ?? result;
    if (result) break;
  }
  return result;
}

test('balance stage: still feet pass with 10 s', () => {
  const rnd = noise(3);
  const r = runStage(2, () => {
    const f = baseFeet();
    for (const k of Object.keys(f)) f[k] = { x: f[k].x + 0.002 * rnd(), y: f[k].y + 0.002 * rnd(), z: 0 };
    return f;
  });
  assert.equal(r.passed, true);
  assert.equal(r.heldS, 10);
});

test('balance stage: a foot moving at 6 s ends the hold at 6 s', () => {
  const r = runStage(2, (t) => {
    const f = baseFeet();
    if (t >= 6000) f.lAnkle = { ...f.lAnkle, x: f.lAnkle.x + 0.06 };
    return f;
  });
  assert.equal(r.passed, false);
  assert.equal(r.heldS, 6);
});

test('balance stage: a 100 ms glitch does not end the hold', () => {
  const r = runStage(1, (t) => {
    const f = baseFeet();
    if (t >= 4000 && t < 4100) f.rToe = { ...f.rToe, x: f.rToe.x + 0.08 };
    return f;
  });
  assert.equal(r.passed, true);
});

test('balance one-leg stage: touchdown of the lifted foot ends the hold', () => {
  const r = runStage(3, (t) => {
    const f = baseFeet();
    if (t < 4000) {
      for (const k of ['rAnkle', 'rHeel', 'rToe']) f[k] = { ...f[k], y: f[k].y - 0.05 };
    }
    return f;
  });
  assert.equal(r.liftedFoot, 'r');
  assert.equal(r.passed, false);
  assert.equal(r.heldS, 4);
});

test('balance test stops at the first stage failed', () => {
  const b = new L.BalanceTest();
  const feetMoveAt = (ms) => (t) => {
    const f = baseFeet();
    if (t >= ms) f.lAnkle = { ...f.lAnkle, x: f.lAnkle.x + 0.06 };
    return f;
  };
  let t0 = 0;
  for (const moveAt of [99999, 99999, 6000]) {
    assert.notEqual(b.startStage(t0), null);
    for (const dt of frameTimes(0, 11000)) {
      if (b.update(feat({ feet: feetMoveAt(moveAt)(dt) }), t0 + dt)) break;
    }
    t0 += 20000;
  }
  assert.equal(b.finished, true);
  assert.equal(b.startStage(t0), null);
  const s = b.summary();
  assert.deepEqual(s.seconds, { side_by_side: 10, semi_tandem: 10, tandem: 6, one_leg: null });
  assert.equal(s.tandemHeld10, false);
  assert.equal(s.stagesPassed, 2);
});

// ------------------------------------------------------------ Timed Up and Go

const lerp = (a, b, u) => a + (b - a) * Math.min(1, Math.max(0, u));

function tugFrame(t) {
  const s = t / 1000;
  let knee, hipX, hipY;
  if (s < 1) [knee, hipX, hipY] = [90, 1.0, 0.62];
  else if (s < 2) [knee, hipX, hipY] = [lerp(90, 175, s - 1), 1.0, lerp(0.62, 0.45, s - 1)];
  else if (s < 9) {
    // walk out (2-5 s), turn (5-6 s), walk back (6-9 s); knee dips to 112 deg at each step
    knee = 143.5 + 31.5 * Math.cos(2 * Math.PI * (s - 2));
    hipX = s < 5 ? lerp(1.0, 1.6, (s - 2) / 3) : s < 6 ? 1.6 : lerp(1.6, 1.0, (s - 6) / 3);
    hipY = 0.45 + 0.01 * Math.sin(4 * Math.PI * s);
  } else if (s < 10) [knee, hipX, hipY] = [lerp(175, 90, s - 9), 1.0, lerp(0.45, 0.62, s - 9)];
  else [knee, hipX, hipY] = [90, 1.0, 0.62];
  return feat({ kneeAngle: knee, hipX, hipY });
}

test('TUG stops when the person sits back down after walking', () => {
  const tug = new L.TugTest();
  tug.start(0);
  let r = null;
  for (const t of frameTimes(0, 15000)) {
    r = tug.update(tugFrame(t), t);
    if (r) break;
  }
  assert.ok(r, 'TUG should finish');
  assert.equal(r.stoppedBy, 'auto');
  assert.ok(r.timeS >= 9.5 && r.timeS <= 10.0, `time ${r.timeS}`);
  assert.equal(r.walkDetected, true);
  assert.equal(r.reliable, true);
  assert.equal(r.aboveCutoff, false);
});

test('TUG: standing up and sitting down without walking does not stop the clock', () => {
  const tug = new L.TugTest();
  tug.start(0);
  let r = null;
  for (const t of frameTimes(0, 61000)) {
    const s = t / 1000;
    const knee = s < 1 ? 90 : s < 2 ? lerp(90, 175, s - 1) : s < 3 ? lerp(175, 90, s - 2) : 90;
    const hipY = s < 1 ? 0.62 : s < 2 ? lerp(0.62, 0.45, s - 1) : s < 3 ? lerp(0.45, 0.62, s - 2) : 0.62;
    r = tug.update(feat({ kneeAngle: knee, hipY }), t);
    if (r) break;
  }
  assert.equal(r.stoppedBy, 'timeout');
  assert.equal(r.reliable, false);
});

test('TUG manual stop', () => {
  const tug = new L.TugTest();
  tug.start(1000);
  const r = tug.manualStop(13300);
  assert.equal(r.timeS, 12.3);
  assert.equal(r.stoppedBy, 'manual');
  assert.equal(r.reliable, true);
});

// ------------------------------------------------------------ references, levels, report

test('CDC chair stand reference values', () => {
  assert.equal(L.chairStandReference('75-79', 'F'), 10);
  assert.equal(L.chairStandReference('60-64', 'M'), 14);
  assert.equal(L.chairStandReference('90-94', 'F'), 4);
  assert.equal(L.chairStandReference('95-99', 'F'), null);
});

test('target levels from test results', () => {
  const base = { ageBand: '75-79', sex: 'F' };
  assert.equal(L.targetLevels({ ...base, chair: { reliable: true, stands: 9 } }).sit_to_stand, 2);
  assert.equal(L.targetLevels({ ...base, chair: { reliable: true, stands: 12 } }).sit_to_stand, 3);
  assert.equal(L.targetLevels({ ...base, chair: { reliable: true, stands: 12, armsUsedConfirmed: true } }).sit_to_stand, 1);
  assert.equal(L.targetLevels({ ...base, chair: { reliable: false, stands: 12 } }).sit_to_stand, null);
  const bal = (seconds) => L.targetLevels({ ...base, balance: { reliable: true, seconds } }).balance;
  assert.equal(bal({ side_by_side: 10, semi_tandem: 10, tandem: 6, one_leg: null }), 1);
  assert.equal(bal({ side_by_side: 10, semi_tandem: 10, tandem: 10, one_leg: 4 }), 3);
  assert.equal(bal({ side_by_side: 10, semi_tandem: 10, tandem: 10, one_leg: 10 }), 4);
});

test('proposed levels move one step per visit and default heel raises to level 1', () => {
  const first = L.proposeLevels({ sit_to_stand: 2, heel_raises: null, balance: 1 });
  assert.equal(first.sit_to_stand.level, 2);
  assert.equal(first.sit_to_stand.change, 'start');
  assert.equal(first.heel_raises.level, 1);
  assert.equal(first.balance.prescription, 'Tandem, hold support, 10 s');

  const later = L.proposeLevels({ sit_to_stand: 3, heel_raises: null, balance: 1 }, { sit_to_stand: 1, heel_raises: 2, balance: 3 });
  assert.deepEqual([later.sit_to_stand.level, later.sit_to_stand.change], [2, 'up']);
  assert.deepEqual([later.balance.level, later.balance.change], [2, 'down']);
  assert.deepEqual([later.heel_raises.level, later.heel_raises.change], [2, 'same']);

  assert.deepEqual(L.levelsFromSession({ routine: [{ exercise: 'balance', level: 3 }, { exercise: 'x', level: 2 }] }), { balance: 3 });
});

test('report rows: flags, trend and "not measured"', () => {
  const session = {
    age_band: '75-79',
    sex: 'F',
    tests: {
      tug: { timeS: 14.2, reliable: true },
      chair_stand_30s: { stands: 9, reliable: true },
      balance_4stage: { reliable: true, tandemHeld10: false, seconds: { side_by_side: 10, semi_tandem: 10, tandem: 6, one_leg: null } },
    },
  };
  const previous = {
    tests: {
      tug: { timeS: 15.0, reliable: true },
      chair_stand_30s: { stands: 8, reliable: true },
      balance_4stage: { reliable: true, seconds: { side_by_side: 10, semi_tandem: 10, tandem: 4, one_leg: null } },
    },
  };
  const rows = Object.fromEntries(L.reportRows(session, previous).map((r) => [r.key, r]));
  assert.equal(rows.tug.flag, 'above cut-off');
  assert.equal(rows.tug.trend, 'better');
  assert.equal(rows.chair.flag, 'below CDC reference');
  assert.equal(rows.chair.reference, '10 or more');
  assert.equal(rows.chair.trend, 'better');
  assert.equal(rows.balance.today, 'tandem 6 s');
  assert.equal(rows.balance.flag, 'tandem under 10 s');

  session.tests.chair_stand_30s.reliable = false;
  const r2 = L.reportRows(session).find((r) => r.key === 'chair');
  assert.equal(r2.today, 'not measured');
  assert.equal(r2.flag, 'check');
});

// ---------------------------------------------------------------- result screen wording
test('conclusion: within at the reference, below under it, null without numbers', () => {
  assert.equal(L.chairStandConclusion(10, 10), 'within');
  assert.equal(L.chairStandConclusion(9, 10), 'below');
  assert.equal(L.chairStandConclusion(0, 8), 'below');
  assert.equal(L.chairStandConclusion(null, 10), null);
  assert.equal(L.chairStandConclusion(10, null), null);
});

test('progress: first, up, same and down with a margin of 1', () => {
  assert.deepEqual(L.progressMessage(9, null), { kind: 'first', delta: null });
  assert.deepEqual(L.progressMessage(11, 9), { kind: 'up', delta: 2 });
  assert.deepEqual(L.progressMessage(10, 9), { kind: 'same', delta: 1 });
  assert.deepEqual(L.progressMessage(8, 9), { kind: 'same', delta: -1 });
  assert.deepEqual(L.progressMessage(7, 9), { kind: 'down', delta: -2 });
  assert.equal(L.progressMessage(null, 9), null);
});

test('patient code: normalised, names refused', () => {
  assert.equal(L.normalizeCode('C-001'), 'C-001');
  assert.equal(L.normalizeCode(' c001 '), 'C-001');
  assert.equal(L.normalizeCode('c-1234'), 'C-1234');
  assert.equal(L.normalizeCode('Maria Rossi'), null);
  assert.equal(L.normalizeCode('C-1'), null);
  assert.equal(L.normalizeCode(''), null);
  assert.equal(L.normalizeCode(undefined), null);
});

test('chart points: last 10, oldest first, today last', () => {
  const hist = Array.from({ length: 14 }, (_, i) => ({ measured_at: `d${14 - i}`, stands: 14 - i })); // newest first
  const pts = L.chartPoints(hist, 15);
  assert.equal(pts.length, 10);
  assert.deepEqual(pts.slice(-2).map((p) => p.stands), [14, 15]);
  assert.equal(pts[9].today, true);
  assert.equal(pts[0].stands, 6);
  assert.equal(L.chartPoints(hist).length, 10);
  assert.deepEqual(L.chartPoints([], 7).map((p) => p.stands), [7]);
});

test('trend summary: counts every test, first ever to latest', () => {
  const recap = { total: 14, first: { measured_at: '2026-09-07', stands: 5 }, sessions: [{ measured_at: 'x', stands: 11 }] };
  assert.deepEqual(L.trendSummary(recap, 12), { n: 15, firstAt: '2026-09-07', from: 5, to: 12 });
  assert.deepEqual(L.trendSummary(recap), { n: 14, firstAt: '2026-09-07', from: 5, to: 11 });
  assert.equal(L.trendSummary({ total: 0, sessions: [] }), null);
  assert.deepEqual(L.trendSummary({ total: 0, sessions: [] }, 8), { n: 1, firstAt: null, from: 8, to: 8 });
});

test('voice: native language only, most natural first', () => {
  const V = (name, lang, localService = true) => ({ name, lang, localService });
  const list = [V('Samantha', 'en-US'), V('Google UK English Female', 'en-GB', false), V('Daniel (Enhanced)', 'en-GB'),
    V('Thomas', 'fr-FR'), V('Microsoft Denise Online (Natural) - French (France)', 'fr-FR', false), V('Albert', 'en-US'), V('Amélie', 'fr-CA')];
  assert.equal(L.pickBestVoice(list, 'en').name, 'Daniel (Enhanced)');
  assert.equal(L.pickBestVoice(list, 'fr').name, 'Microsoft Denise Online (Natural) - French (France)');
  // never an English voice for French, even if it is the only one
  assert.equal(L.pickBestVoice([V('Daniel', 'en-GB'), V('Samantha', 'en-US')], 'fr'), null);
  assert.equal(L.pickBestVoice([V('Thomas', 'fr-FR')], 'en'), null);
  // novelty voices are never used
  assert.equal(L.pickBestVoice([V('Albert', 'en-US')], 'en'), null);
  // region order when quality is equal: en-GB before en-US, fr-FR before fr-CA
  assert.equal(L.pickBestVoice([V('A', 'en-US'), V('B', 'en-GB')], 'en').name, 'B');
  assert.equal(L.pickBestVoice([V('A', 'fr-CA'), V('B', 'fr_FR')], 'fr').name, 'B');
  assert.equal(L.pickBestVoice([], 'en'), null);
});
