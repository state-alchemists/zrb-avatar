// Pure pose math, clamping, springs, and VRM axis helpers (zero Three.js dependency).
import { RANGE } from './pose_vocab.js';

export const clamp = (value, [lo, hi]) => Math.min(hi, Math.max(lo, Number(value) || 0));

export const nums = (value, n) =>
  Array.isArray(value) && value.length === n && value.every(Number.isFinite) ? value : null;

// Critically damped spring: starts at zero velocity, accelerates smoothly, settles with no overshoot.
export function springStep(x, v, target, dt, omega) {
  const d = x - target;
  const e = Math.exp(-omega * dt);
  const c2 = v + omega * d;
  const nx = target + (d + c2 * dt) * e;
  const nv = (v - omega * c2 * dt) * e;
  if (Math.abs(nx - target) < 0.0005 && Math.abs(nv) < 0.0005) return [target, 0];
  return [nx, nv];
}

// VRM 0.x models natively face -Z and are rotated 180° around Y by VRMUtils.rotateVRM0(vrm), so
// every normalized bone's local +X and +Z point opposite to VRM 1.0.
export function vrmAxisSign(vrm) {
  if (vrm.meta?.metaVersion === '0') return -1;
  if (vrm.meta?.metaVersion === '1') return 1;
  const x = vrm.humanoid?.getNormalizedBoneNode('leftLowerArm')?.position.x;
  return Number.isFinite(x) && x < 0 ? -1 : 1;
}

// Clamp every joint number in *p* to the same natural limits applied by the solver.
export function clampedPose(p) {
  const one = (value, range) => (value == null || value === '' ? value : clamp(value, range));
  const list = (value, ranges) =>
    Array.isArray(value) && value.every(Number.isFinite)
      ? value.map((v, i) => (ranges[i] ? clamp(v, ranges[i]) : v))
      : value;
  const out = {};
  for (const side of ['left', 'right']) {
    out[`${side}Arm`] = list(p[`${side}Arm`], [RANGE.armRaise, RANGE.armForward]);
    out[`${side}Wrist`] = list(p[`${side}Wrist`], [RANGE.wristBend, RANGE.wristTwist]);
    out[`${side}Leg`] = list(p[`${side}Leg`], [RANGE.legForward, RANGE.legOut]);
    out[`${side}Elbow`] = one(p[`${side}Elbow`], RANGE.elbow);
    out[`${side}Shoulder`] = one(p[`${side}Shoulder`], RANGE.shrug);
    out[`${side}Knee`] = one(p[`${side}Knee`], RANGE.knee);
    out[`${side}Ankle`] = one(p[`${side}Ankle`], RANGE.ankle);
    out[`${side}Toe`] = one(p[`${side}Toe`], RANGE.toe);
    const fingers = p[`${side}Fingers`];
    out[`${side}Fingers`] = Array.isArray(fingers) && fingers.length === 5 && fingers.every(Number.isFinite)
      ? fingers.map(c => clamp(c, [0, 1]))
      : fingers;
  }
  out.spine = list(p.spine, [RANGE.spineBend, RANGE.spineTurn, RANGE.spineSide]);
  out.chest = list(p.chest, [RANGE.spineBend, RANGE.spineTurn, RANGE.spineSide]);
  out.neck = list(p.neck, [RANGE.nod, RANGE.turn, RANGE.tilt]);
  out.head = Array.isArray(p.head) ? list(p.head, [RANGE.nod, RANGE.turn, RANGE.tilt]) : p.head;
  for (const key of ['leftHand', 'rightHand', 'leftPalm', 'rightPalm', 'body']) out[key] = p[key];
  return out;
}

// How strongly a pose turns her away from the camera, so expression.js can relax eye contact.
export function lookFactorOf(p, wanted) {
  if (wanted.head === 'away') return 0.15;
  if (wanted.head === 'down') return 0.4;
  const head = nums(p.head, 3);
  if (head) {
    const away = Math.max(Math.abs(head[1]) / 45, Math.max(0, head[0] - 12) / 35);
    if (away > 0.45) return clamp(1 - away * 0.85, [0.15, 1]);
  }
  return 1;
}
