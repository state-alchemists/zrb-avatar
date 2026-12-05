// Her body, moved by zrb itself (AvatarPose): each hand to a place on her body or in the air, or each
// joint to an angle (fingers, wrists, elbows, arms, shoulders, spine, head, legs, knees, ankles);
// on top of whatever clip plays, easing in, held for a few seconds, easing out. The arms reach by
// two-bone IK, so the places fit any model.
import * as THREE from 'three';

// Where her LEFT hand's wrist goes: [bone, offset in that bone's axes, elbow pole from shoulder,
// desired palm direction in chest axes, default wrist bend (deg), default finger preset], in
// metres for a body 1.35 m from head to feet; the right hand mirrors x. chest and hips cross to
// cover her: the forearm across her chest, the hand in front of her hips.
const HANDS = {
  chest: ['upperChest', [-0.04, 0.02, 0.16], [0.28, -0.45, 0.02], [0, -0.1, -1], -10, 'relaxed'],
  belly: ['spine', [-0.02, 0.03, 0.16], [0.32, -0.4, 0.02], [0, -0.1, -1], -10, 'relaxed'],
  hips: ['hips', [-0.05, -0.06, 0.16], [0.35, -0.18, -0.04], [0, -0.2, -1], -12, 'relaxed'],
  chin: ['head', [0.02, -0.11, 0.10], [0.18, -0.5, 0.15], [-0.35, 0.35, -0.85], 12, 'relaxed'],
  cheek: ['head', [0.07, -0.08, 0.09], [0.26, -0.48, 0.12], [-0.65, 0.2, -0.7], -6, 'relaxed'],
  mouth: ['head', [0.01, -0.03, 0.13], [0.18, -0.5, 0.15], [-0.2, 0.15, -0.95], 6, 'relaxed'],
  head: ['head', [0.07, 0.14, 0.03], [0.42, 0.08, 0.05], [-0.45, -0.85, -0.15], -12, 'relaxed'],
  hip: ['hips', [0.16, 0.06, -0.01], [0.42, -0.08, -0.25], [-0.85, -0.5, 0.1], -20, 'relaxed'],
  forward: ['upperChest', [0.14, 0.12, 0.36], [0.28, -0.42, -0.05], [-0.65, 0.75, 0.15], 0, 'open'],
  up: ['upperChest', [0.20, 0.50, 0.08], [0.35, -0.15, 0.05], [-0.25, 0, 0.95], 0, 'open'],
  wave: ['upperChest', [0.30, 0.24, 0.15], [0.40, -0.45, -0.05], [-0.1, 0, 1], 0, 'open'],
  wide: ['upperChest', [0.38, 0.06, 0.02], [0.25, -0.50, -0.05], [-0.1, 0.15, 0.95], -4, 'open'],
  temple: ['head', [0.09, 0.05, 0.06], [0.30, -0.40, 0.05], [-0.85, 0.1, -0.35], 0, 'open'],
  forehead: ['head', [0.02, 0.08, 0.09], [0.26, -0.44, 0.08], [0, -0.2, -1], -8, 'relaxed'],
  ear: ['head', [0.10, 0.0, -0.01], [0.30, -0.35, 0.08], [-0.8, 0.1, -0.45], 0, 'relaxed'],
  shoulder: ['upperChest', [0.17, 0.10, -0.01], [0.42, -0.34, -0.08], [-0.8, 0.15, 0.35], -8, 'relaxed'],
  waist: ['spine', [0.15, -0.02, 0.09], [0.42, -0.30, -0.08], [-0.9, -0.25, 0.1], -8, 'relaxed'],
  thigh: ['hips', [0.10, -0.22, 0.10], [0.40, -0.20, -0.12], [-0.85, -0.35, 0.1], -8, 'relaxed'],
  back: ['spine', [0.12, -0.04, -0.12], [0.45, -0.25, 0.05], [-0.9, 0.0, -0.2], -8, 'relaxed'],
};
// Turns (degrees, x down, y to her left, z tilt to her left) distributed across the neck, head
// and chest so a look or a lean bends along the spine instead of hinging on one vertebra.
const HEAD = {
  down: { neck: [8, 0, 0], head: [12, 0, 0] },
  up: { neck: [-6, 0, 0], head: [-9, 0, 0] },
  left: { chest: [0, 4, 0], neck: [0, 10, 0], head: [0, 16, 0] },
  right: { chest: [0, -4, 0], neck: [0, -10, 0], head: [0, -16, 0] },
  'tilt-left': { neck: [0, 0, 6], head: [0, 0, 9] },
  'tilt-right': { neck: [0, 0, -6], head: [0, 0, -9] },
  away: { chest: [2, -6, 0], neck: [6, -12, 3], head: [10, -17, 5] },
};
const BODY = {
  'lean-forward': { spine: [7, 0, 0], chest: [6, 0, 0], upperChest: [3, 0, 0] },
  'lean-back': { spine: [-5, 0, 0], chest: [-4, 0, 0], upperChest: [-3, 0, 0] },
  'stand-tall': { spine: [-3, 0, 0], chest: [-3, 0, 0], neck: [-3, 0, 0] },
  // shy: shoulders in, a little bent, knees together, one heel up
  hunch: { spine: [5, 0, 0], chest: [5, 0, 0], upperChest: [2, 0, 0], leftShoulder: [0, -12, 0], rightShoulder: [0, 12, 0],
    leftUpperLeg: [-4, 0, -4], rightUpperLeg: [-12, 0, 6], rightLowerLeg: [22, 0, 0], rightFoot: [-8, 0, 0] },
};
// How curled each finger is (thumb, index, middle, ring, little; 0 straight, 1 a fist).
const FINGERS = {
  open: [0.05, 0.05, 0.08, 0.11, 0.15], relaxed: [0.25, 0.25, 0.3, 0.35, 0.4], fist: [1, 1, 1, 1, 1],
  point: [1, 0, 1, 1, 1], peace: [1, 0, 0, 1, 1], 'thumbs-up': [0, 1, 1, 1, 1], ok: [0.6, 0.7, 0, 0, 0],
};
const FINGER_BONES = ['Thumb', 'Index', 'Middle', 'Ring', 'Little'];
// Slight natural spread (degrees) when fingers are open so an open hand does not read like a paddle.
const FINGER_FAN = [0, 8, 2, -3, -9];
// Named palm directions in chest axes (left hand; right mirrors x) for overriding a hand's default.
const PALMS = {
  front: [0, 0, 1],
  back: [0, 0, -1],
  in: [-1, 0, 0],
  out: [1, 0, 0],
  up: [0, 1, 0],
  down: [0, -1, 0],
};
// Whole-body ergonomic gesture presets (multi-beat or proportion-safe postures) so the LLM can ask
// for a natural human gesture by name instead of piecing joints together by hand. Any explicit field
// on the pose call overrides the gesture's defaults.
const GESTURES = {
  wave: {
    rightHand: 'wave', head: 'tilt-left', spine: [0, 0, -3],
  },
  bow: {
    spine: [24, 0, 0], head: [18, 0, 0], closeEyes: true, look: 0.15,
    leftFingers: 'relaxed', rightFingers: 'relaxed',
    targets: {
      left: ['hips', [0.13, -0.06, 0.12], [0.28, -0.25, -0.05], [-0.3, -0.3, -0.9], -6],
      right: ['hips', [0.13, -0.06, 0.12], [0.28, -0.25, -0.05], [-0.3, -0.3, -0.9], -6],
    },
  },
  shrug: {
    leftShoulder: 16, rightShoulder: 16, head: 'tilt-right',
    leftFingers: 'open', rightFingers: 'open',
    targets: {
      left: ['upperChest', [0.30, -0.08, 0.18], [0.22, -0.45, -0.10], [0.15, 0.95, 0.2], -12],
      right: ['upperChest', [0.30, -0.08, 0.18], [0.22, -0.45, -0.10], [0.15, 0.95, 0.2], -12],
    },
  },
  explain: {
    body: 'lean-forward', leftFingers: 'open', rightFingers: 'open', motion: 'explain',
    leftPalm: 'up', rightPalm: 'up',
    targets: {
      left: ['upperChest', [0.34, 0.12, 0.26], [0.28, -0.45, -0.08], [-0.55, 0.78, 0.25], -8],
      right: ['upperChest', [0.22, -0.02, 0.30], [0.28, -0.45, -0.08], [-0.55, 0.78, 0.25], -8],
    },
  },
  think: {
    rightHand: 'chin', head: 'tilt-right', rightFingers: 'relaxed', look: 0.55,
  },
  shy: {
    rightHand: 'chest', leftHand: 'hips', head: 'away', body: 'hunch', look: 0.15,
  },
  offer: {
    rightHand: 'forward', rightPalm: 'up', rightFingers: 'open', body: 'lean-forward',
  },
  self: {
    rightHand: 'chest', rightFingers: 'relaxed', head: [6, 0, 5],
  },
  peace: {
    head: 'tilt-left', rightFingers: 'peace',
    targets: {
      right: ['upperChest', [0.25, 0.20, 0.20], [0.32, -0.45, -0.05], [-0.1, 0, 1], 0],
    },
  },
  'thumbs-up': {
    body: 'stand-tall', head: [4, 0, -4], rightFingers: 'thumbs-up',
    targets: {
      right: ['upperChest', [0.22, 0.04, 0.28], [0.30, -0.45, -0.05], [-0.95, 0.1, 0.25], 0],
    },
  },
  cheer: {
    body: 'stand-tall', motion: 'cheer',
    leftFingers: [0.65, 0.85, 0.85, 0.85, 0.85], rightFingers: [0.65, 0.85, 0.85, 0.85, 0.85],
    targets: {
      left: ['upperChest', [0.26, 0.40, 0.10], [0.42, -0.35, -0.05], [-0.15, 0, 1], 0],
      right: ['upperChest', [0.26, 0.40, 0.10], [0.42, -0.35, -0.05], [-0.15, 0, 1], 0],
    },
  },
  stretch: {
    body: 'lean-back', head: 'up', closeEyes: true, look: 0.3,
    leftFingers: 'open', rightFingers: 'open',
    targets: {
      left: ['upperChest', [0.20, 0.54, 0.04], [0.44, 0.08, -0.05], [-0.6, 0, 0.8], 0],
      right: ['upperChest', [0.20, 0.54, 0.04], [0.44, 0.08, -0.05], [-0.6, 0, 0.8], 0],
    },
  },
  clap: {
    body: 'stand-tall', motion: 'clap', leftFingers: 'open', rightFingers: 'open',
    leftPalm: 'in', rightPalm: 'in',
    targets: {
      left: ['upperChest', [0.04, -0.04, 0.28], [0.18, -0.42, -0.02], [0, 0, 1], 0],
      right: ['upperChest', [0.04, -0.04, 0.28], [0.18, -0.42, -0.02], [0, 0, 1], 0],
    },
  },
  point: {
    body: 'lean-forward', head: [2, -4, 0], rightFingers: 'point', rightPalm: 'front',
    targets: {
      right: ['upperChest', [0.14, 0.20, 0.36], [0.28, -0.38, -0.05], [0.05, -0.2, 1], 0],
    },
  },
  salute: {
    body: 'stand-tall', head: 'up', rightHand: 'temple', rightFingers: 'open', rightPalm: 'in',
  },
  facepalm: {
    body: 'lean-forward', head: 'down', closeEyes: true, look: 0.15,
    rightHand: 'forehead', rightFingers: 'relaxed', rightPalm: 'in',
  },
  heart: {
    head: 'tilt-left', leftFingers: 'open', rightFingers: 'open', leftPalm: 'in', rightPalm: 'in',
    targets: {
      left: ['upperChest', [0.07, -0.10, 0.15], [0.22, -0.44, -0.08], [0, 0, 1], 0],
      right: ['upperChest', [0.07, -0.10, 0.15], [0.22, -0.44, -0.08], [0, 0, 1], 0],
    },
  },
  listen: {
    head: 'tilt-right', look: 0.6, rightHand: 'ear', rightFingers: 'relaxed', rightPalm: 'in',
  },
  'mouth-cover': {
    head: 'down', look: 0.35, rightHand: 'mouth', rightPalm: 'back', rightFingers: 'relaxed',
  },
  nod: { motion: 'nod' },
  shake: { motion: 'shake' },
};
// Optional bones in VRM 1.0 fall back down the chain so a turn is never dropped on a sparse rig.
const FALLBACK = { upperChest: 'chest', chest: 'spine', neck: 'head' };
const HEAD_CHAIN = [['neck', 0.4], ['head', 0.6]];
const SPINE_CHAIN = [['spine', 0.45], ['chest', 0.35], ['upperChest', 0.2]];
// Each joint's range, in degrees, as AvatarPose takes it (README, zrb_init.py).
const RANGE = {
  knee: [0, 150], ankle: [-40, 60], toe: [0, 60], legForward: [-40, 120], legOut: [-20, 80],
  elbow: [0, 150], armRaise: [0, 180], armForward: [-60, 120], wristBend: [-70, 80], wristTwist: [-90, 90],
  shrug: [-15, 30], nod: [-40, 50], turn: [-70, 70], tilt: [-40, 40], spineBend: [-30, 60], spineTurn: [-45, 45], spineSide: [-30, 30],
};
export const POSES = {
  hands: Object.keys(HANDS), head: Object.keys(HEAD), body: Object.keys(BODY),
  fingers: Object.keys(FINGERS), palms: Object.keys(PALMS), gestures: Object.keys(GESTURES),
};

const deg = THREE.MathUtils.degToRad;
const clamp = (value, [lo, hi]) => THREE.MathUtils.clamp(Number(value) || 0, lo, hi);
const nums = (value, n) => Array.isArray(value) && value.length === n && value.every(Number.isFinite) ? value : null;

// Critically damped spring: starts at zero velocity (no initial snap), accelerates smoothly into
// the motion, and settles with no overshoot or ringing. Unconditionally stable for any dt.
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
// every normalized bone's local +X and +Z point opposite to VRM 1.0 (+X = right, +Z = back).
// Returns -1 for VRM 0.x and +1 for VRM 1.0 so poses behave identically on both specs.
export function vrmAxisSign(vrm) {
  if (vrm.meta?.metaVersion === '0') return -1;
  if (vrm.meta?.metaVersion === '1') return 1;
  const x = vrm.humanoid?.getNormalizedBoneNode('leftLowerArm')?.position.x;
  return Number.isFinite(x) && x < 0 ? -1 : 1;
}

// The joints a pose holds at an angle: bone -> local rotation, in her normalized rig (rest pose
// unrotated: x across to her left, y up, z forward in VRM 1.0; local x/z negated in VRM 0.x).
function jointAngles(p, hasBone = () => true, v0 = 1) {
  const out = {}, e = new THREE.Euler();
  const set = (bone, x, y, z) => { out[bone] = new THREE.Quaternion().setFromEuler(e.set(v0 * deg(x), deg(y), v0 * deg(z))); };
  // Adds a turn on top of whatever the same bone already holds (a spread head or spine turn).
  const add = (bone, x, y, z) => {
    const turn = new THREE.Quaternion().setFromEuler(e.set(v0 * deg(x), deg(y), v0 * deg(z)));
    out[bone] = out[bone] ? out[bone].multiply(turn) : turn;
  };
  // Distribute a multi-vertebra angle (head or spine) across whichever bones the model carries.
  const spread = (chain, x, y, z) => {
    const present = chain.filter(([b]) => hasBone(b));
    const total = present.reduce((sum, [, share]) => sum + share, 0);
    if (!total) return;
    for (const [b, share] of present) {
      const k = share / total;
      set(b, x * k, y * k, z * k);
    }
  };
  for (const [side, s] of [['left', 1], ['right', -1]]) {
    const leg = nums(p[`${side}Leg`], 2);
    if (leg) set(`${side}UpperLeg`, -clamp(leg[0], RANGE.legForward), 0, s * clamp(leg[1], RANGE.legOut));
    if (p[`${side}Knee`] != null) set(`${side}LowerLeg`, clamp(p[`${side}Knee`], RANGE.knee), 0, 0);
    if (p[`${side}Ankle`] != null) set(`${side}Foot`, clamp(p[`${side}Ankle`], RANGE.ankle), 0, 0);
    if (p[`${side}Toe`] != null) set(`${side}Toes`, clamp(p[`${side}Toe`], RANGE.toe), 0, 0);
    if (p[`${side}Shoulder`] != null) set(`${side}Shoulder`, 0, 0, s * clamp(p[`${side}Shoulder`], RANGE.shrug));
    if (p[`${side}Elbow`] != null) set(`${side}LowerArm`, 0, -s * clamp(p[`${side}Elbow`], RANGE.elbow), 0);
    const wrist = nums(p[`${side}Wrist`], 2);
    if (wrist) set(`${side}Hand`, s * clamp(wrist[1], RANGE.wristTwist), 0, -s * clamp(wrist[0], RANGE.wristBend));
    const defaultFingers = HANDS[p[`${side}Hand`]]?.[5];
    const curls = FINGERS[p[`${side}Fingers`]] ?? nums(p[`${side}Fingers`], 5) ?? FINGERS[defaultFingers];
    curls?.forEach((c, i) => {
      c = THREE.MathUtils.clamp(c, 0, 1);
      const open = Math.max(0, 1 - c / 0.35);
      if (i === 0) { // thumb: rests naturally beside index when open (+Y tucks inward toward palm)
        set(`${side}ThumbMetacarpal`, 0, s * 22 * c, -s * 24 * c);
        set(`${side}ThumbProximal`, 0, s * 28 * c, -s * 12 * c);
        set(`${side}ThumbDistal`, 0, s * 32 * c, 0);
      } else {
        set(`${side}${FINGER_BONES[i]}Proximal`, 0, -s * FINGER_FAN[i] * open, -s * 75 * c);
        set(`${side}${FINGER_BONES[i]}Intermediate`, 0, 0, -s * 95 * c);
        set(`${side}${FINGER_BONES[i]}Distal`, 0, 0, -s * 60 * c);
      }
    });
  }
  const head = nums(p.head, 3);
  if (head) spread(HEAD_CHAIN, clamp(head[0], RANGE.nod), clamp(head[1], RANGE.turn), clamp(head[2], RANGE.tilt));
  const spine = nums(p.spine, 3);
  if (spine) spread(SPINE_CHAIN, clamp(spine[0], RANGE.spineBend), clamp(spine[1], RANGE.spineTurn), clamp(spine[2], RANGE.spineSide));
  // A single joint on top of the distributed turn: a peek, a shoulder-check, a chest lift.
  const chest = nums(p.chest, 3);
  if (chest) add('chest', clamp(chest[0], RANGE.spineBend), clamp(chest[1], RANGE.spineTurn), clamp(chest[2], RANGE.spineSide));
  const neck = nums(p.neck, 3);
  if (neck) add('neck', clamp(neck[0], RANGE.nod), clamp(neck[1], RANGE.turn), clamp(neck[2], RANGE.tilt));
  return out;
}

// The pose as the page will actually apply it: every number held within its range, by the same
// clamps `jointAngles` uses below, so what the report says and what moves her cannot disagree. A
// report of the values that were asked for would be the one thing worth reporting least -- the
// number the page quietly did not use.
function clampedPose(p) {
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
      ? fingers.map(c => clamp(c, [0, 1])) // a curl, 0 open to 1 closed
      : fingers;
  }
  out.spine = list(p.spine, [RANGE.spineBend, RANGE.spineTurn, RANGE.spineSide]);
  out.chest = list(p.chest, [RANGE.spineBend, RANGE.spineTurn, RANGE.spineSide]);
  out.neck = list(p.neck, [RANGE.nod, RANGE.turn, RANGE.tilt]);
  out.head = Array.isArray(p.head) ? list(p.head, [RANGE.nod, RANGE.turn, RANGE.tilt]) : p.head;
  for (const key of ['leftHand', 'rightHand', 'leftPalm', 'rightPalm', 'body']) out[key] = p[key];
  return out;
}

// How strongly a pose turns her away from the camera, so expression.js can relax eye contact
// instead of making her eyes strain sideways while bowing or looking away.
function lookFactorOf(p, wanted) {
  if (wanted.head === 'away') return 0.15;
  if (wanted.head === 'down') return 0.4;
  const head = nums(p.head, 3);
  if (head) {
    const away = Math.max(Math.abs(head[1]) / 45, Math.max(0, head[0] - 12) / 35);
    if (away > 0.45) return THREE.MathUtils.clamp(1 - away * 0.85, 0.15, 1);
  }
  return 1;
}

// Call it at load, while she stands in her rest pose: her height and arm lengths.
export function createPose(vrm) {
  const h = vrm.humanoid, node = name => h.getNormalizedBoneNode(name);
  const v0 = vrmAxisSign(vrm);
  const resolve = name => {
    let cur = name;
    while (cur && !node(cur)) cur = FALLBACK[cur];
    return cur ? node(cur) : null;
  };
  const at = name => node(name).getWorldPosition(new THREE.Vector3());
  vrm.scene.updateMatrixWorld(true);
  const k = (at('head').y - Math.min(at('leftFoot').y, at('rightFoot').y)) / 1.35;
  const arm = Object.fromEntries(['left', 'right'].map(s =>
    [s, [at(`${s}UpperArm`).distanceTo(at(`${s}LowerArm`)), at(`${s}LowerArm`).distanceTo(at(`${s}Hand`))]]));
  const frame = name => node(name) ?? (name === 'upperChest' ? node('chest') ?? node('spine') : null);
  const ankle = Math.min(at('leftFoot').y, at('rightFoot').y); // above the floor (y 0) at rest

  // The head as a collision volume, measured from this model rather than guessed: every vertex the
  // head bone actually moves becomes a point in head-local space, and a robust centre plus 95th
  // percentile half-extents (so long hair tips do not inflate it) is the shape the hands must stay
  // out of. It follows the head through every look and bow because the centre and radii are local.
  const headNode = node('head');
  const rawHead = h.humanBones?.head?.node;
  const headScale = new THREE.Vector3(1, 1, 1);
  if (headNode) headNode.getWorldScale(headScale);
  const headCenter = new THREE.Vector3(0, 0.08 * k, 0);
  const headRadii = new THREE.Vector3(0.09 * k, 0.10 * k, 0.09 * k);
  const HEAD_MARGIN = 0.006 * k;
  if (headNode && rawHead) {
    headNode.updateWorldMatrix(true, false);
    const inv = headNode.matrixWorld.clone().invert();
    const xs = [], ys = [], zs = [], point = new THREE.Vector3();
    vrm.scene.traverse(o => {
      if (!o.isSkinnedMesh || typeof o.applyBoneTransform !== 'function') return;
      const geo = o.geometry, pos = geo.attributes.position;
      const si = geo.attributes.skinIndex, sw = geo.attributes.skinWeight;
      if (!pos || !si || !sw) return;
      const headIndex = o.skeleton.bones.indexOf(rawHead);
      if (headIndex < 0) return;
      for (let i = 0; i < pos.count; i++) {
        let best = -1, bestWeight = 0;
        for (let j = 0; j < 4; j++) {
          const weight = sw.getComponent(i, j);
          if (weight > bestWeight) { bestWeight = weight; best = si.getComponent(i, j); }
        }
        if (best !== headIndex || bestWeight < 0.35) continue;
        point.fromBufferAttribute(pos, i);
        o.applyBoneTransform(i, point);
        point.applyMatrix4(o.matrixWorld).applyMatrix4(inv);
        xs.push(point.x); ys.push(point.y); zs.push(point.z);
      }
    });
    if (xs.length) {
      const median = list => { const sorted = list.slice().sort((a, b) => a - b); return sorted[Math.floor(sorted.length / 2)]; };
      const spread = (list, centre) => {
        const away = list.map(value => Math.abs(value - centre)).sort((a, b) => a - b);
        return away[Math.min(away.length - 1, Math.floor(away.length * 0.95))];
      };
      const cx = median(xs), cy = median(ys), cz = median(zs);
      headCenter.set(cx, cy, cz);
      headRadii.set(
        Math.max(0.06 * k, spread(xs, cx) + HEAD_MARGIN),
        Math.max(0.06 * k, spread(ys, cy) + HEAD_MARGIN),
        Math.max(0.06 * k, spread(zs, cz) + HEAD_MARGIN),
      );
    }
  }
  // The hand and each finger segment are small spheres; the head is the ellipsoid above. A point is
  // outside when its ellipsoid-space length is over one, so the check is cheap and cannot be fooled
  // by the model's scale.
  const handSpheres = Object.fromEntries(['left', 'right'].map(side => {
    const names = [
      `${side}Hand`,
      `${side}ThumbMetacarpal`, `${side}ThumbProximal`, `${side}ThumbDistal`,
      ...['Index', 'Middle', 'Ring', 'Little'].flatMap(finger => [
        `${side}${finger}Proximal`, `${side}${finger}Intermediate`, `${side}${finger}Distal`,
      ]),
    ];
    return [side, names.map(name => node(name)).filter(Boolean).map((bone, i) => ({ bone, r: (i === 0 ? 0.04 : 0.016) * k }))];
  }));
  // The longest wrist-to-fingertip reach in the rest pose, so a target can be checked before the
  // IK runs rather than only after a hand is already inside the face.
  const handReach = Object.fromEntries(['left', 'right'].map(side => {
    const hand = node(`${side}Hand`);
    let reach = 0.08 * k;
    if (hand) {
      const wrist = hand.getWorldPosition(new THREE.Vector3());
      for (const { bone, r } of handSpheres[side]) {
        reach = Math.max(reach, wrist.distanceTo(bone.getWorldPosition(new THREE.Vector3())) + r);
      }
    }
    return [side, reach];
  }));

  // Layers: oldest to newest. Switching from pose A to pose B lets A spring down while B springs
  // up at the same frequency, so the transition blends directly from A into B with no 1-frame snap.
  let layers = [], t = 0;
  // What the last `set` actually took: the fields as the page read them, after a gesture was
  // expanded and every value was held within its range. `main.js` sends it back under the nonce the
  // caller used, so a pose that came out as a different one is something the model can read, not
  // only something the eye has to catch.
  let took = null;
  const TOOK_KEYS = [
    'leftHand', 'rightHand', 'leftPalm', 'rightPalm', 'head', 'body',
    'leftArm', 'rightArm', 'leftElbow', 'rightElbow', 'leftShoulder', 'rightShoulder',
    'leftWrist', 'rightWrist', 'spine', 'chest', 'neck',
    'leftLeg', 'rightLeg', 'leftKnee', 'rightKnee', 'leftAnkle', 'rightAnkle',
    'leftToe', 'rightToe', 'leftFingers', 'rightFingers',
  ];
  const saved = [], seen = new Set(), q = new THREE.Quaternion(), r = new THREE.Quaternion(), e = new THREE.Euler();
  const S = new THREE.Vector3(), T = new THREE.Vector3(), P = new THREE.Vector3(), E = new THREE.Vector3(), v = new THREE.Vector3();
  const X1 = new THREE.Vector3(), Y1 = new THREE.Vector3(), Z1 = new THREE.Vector3();
  const X2 = new THREE.Vector3(), Y2 = new THREE.Vector3(), Z2 = new THREE.Vector3(), Z2n = new THREE.Vector3();
  const palmW = new THREE.Vector3(), u1 = new THREE.Vector3(), u2 = new THREE.Vector3(), rel = new THREE.Vector3();
  const basisMat = new THREE.Matrix4(), worldQ = new THREE.Quaternion(), bodyQ = new THREE.Quaternion(), bodyInv = new THREE.Quaternion();
  const bX = new THREE.Vector3(), bZ = new THREE.Vector3();
  const keep = n => {
    if (seen.has(n)) return;
    seen.add(n);
    saved.push([n, n.quaternion.clone(), n.position.clone()]);
  };

  // Turns a bone by `degrees` on top of the clip, as much as this layer has eased in.
  function turn(name, degrees, w) {
    const n = resolve(name);
    if (!n || w < 0.001) return;
    keep(n);
    q.setFromEuler(e.set(v0 * deg(degrees[0]), deg(degrees[1]), v0 * deg(degrees[2]))).slerp(r.identity(), 1 - w);
    n.quaternion.multiply(q);
  }
  // Holds a bone at a local rotation, eased in from the clip's (or an outgoing layer's).
  function hold(name, target, w) {
    const n = node(name);
    if (!n || w < 0.001) return;
    keep(n);
    n.quaternion.slerp(target, w);
  }
  // With her legs moved, her hips go down (or up) until her lowest point is on the floor: her
  // soles, toes, or her bottom when she sits; so a bent knee is a crouch, not a lifted foot.
  function ground(w) {
    const hips = node('hips');
    keep(hips);
    h.normalizedHumanBonesRoot.updateWorldMatrix(true, true);
    const y = name => node(name)?.getWorldPosition(v).y ?? Infinity;
    const low = Math.min(y('leftFoot') - ankle, y('rightFoot') - ankle, y('leftToes') - ankle / 2, y('rightToes') - ankle / 2,
      Math.min(y('leftUpperLeg'), y('rightUpperLeg')) - 0.09 * k);
    // in world metres: the rig above the hips may be scaled
    hips.position.copy(hips.parent.worldToLocal(hips.getWorldPosition(v).add(T.set(0, -low * w, 0))));
    h.normalizedHumanBonesRoot.updateWorldMatrix(true, true);
  }
  // Sets a bone's orientation from an orthonormal human-centric world basis (+X left, +Y up, +Z forward),
  // converting to the bone's native VRM 0.x / 1.0 axes without mutating X or Z.
  function setBasis(n, X, Y, Z, w) {
    keep(n);
    bX.copy(X).multiplyScalar(v0);
    bZ.copy(Z).multiplyScalar(v0);
    worldQ.setFromRotationMatrix(basisMat.makeBasis(bX, Y, bZ));
    n.quaternion.slerp(n.parent.getWorldQuaternion(r).invert().multiply(worldQ), w);
    n.updateMatrixWorld(true);
  }
  // Automatic clavicle lift and protraction (scapulohumeral rhythm) when an arm raises or reaches
  // across the body, unless the caller explicitly posed the shoulder.
  function coupleShoulder(side, relDir, angles, w) {
    const sh = node(`${side}Shoulder`);
    if (!sh || angles[`${side}Shoulder`]) return;
    const x = side === 'left' ? 1 : -1;
    const shrug = THREE.MathUtils.clamp(relDir.y * 20, 0, 18);
    const protract = THREE.MathUtils.clamp((0.25 - relDir.x * x) * 16 + Math.max(0, relDir.z - 0.25) * 10, 0, 15);
    if (shrug < 0.5 && protract < 0.5) return;
    keep(sh);
    q.setFromEuler(e.set(0, -x * deg(protract), v0 * x * deg(shrug)));
    sh.quaternion.slerp(q, w);
    sh.updateMatrixWorld(true);
  }
  // A hand target inside the head is moved forward (or back, if it came from behind) along the
  // head's own z axis before the arm starts moving. This keeps the intended height and side, so a
  // hand at the mouth stays at the mouth instead of being pushed down to the chest, and it applies
  // while the pose is still easing in, not only once it has arrived.
  function keepHeadClear(target, side) {
    if (!headNode) return target;
    headNode.updateWorldMatrix(true, false);
    headNode.worldToLocal(safeLocal.copy(target));
    safeLocal.sub(headCenter);
    const rx = headRadii.x + (handReach[side] + 0.015 * k) / headScale.x;
    const ry = headRadii.y + (handReach[side] + 0.015 * k) / headScale.y;
    const rz = headRadii.z + (handReach[side] + 0.015 * k) / headScale.z;
    if ((safeLocal.x / rx) ** 2 + (safeLocal.y / ry) ** 2 + (safeLocal.z / rz) ** 2 >= 1) return target;
    safeLocal.z = (safeLocal.z < 0 ? -1 : 1) * (headRadii.z + (handReach[side] + 0.015 * k) / headScale.z);
    safeLocal.add(headCenter);
    return target.copy(headNode.localToWorld(safeLocal.clone()));
  }
  function reach(side, spec, angles, w, handW = w, palmOverride = null, motion = null, age = 0, aimAt = null, keepHand = false) {
    const isWave = !aimAt && (spec === 'wave' || motion === 'wave');
    const [boneName, offset, pole = [0.35, -0.45, -0.1], defaultPalm, wristBend = 0] =
      spec ? (typeof spec === 'string' ? HANDS[spec] : spec) : [];
    const palm = PALMS[palmOverride] ?? defaultPalm ?? [0, 0, -1];
    const x = side === 'left' ? 1 : -1, [L1, L2] = arm[side];
    const up = node(`${side}UpperArm`), low = node(`${side}LowerArm`), hand = node(`${side}Hand`);
    const wavePhase = age * 6.5;
    if (aimAt) {
      // A collision-safe world point, used as-is: no procedural sway may move it back into the head.
      T.copy(aimAt);
    } else {
      let swayX = 0, swayY = 0, swayZ = 0;
      if (isWave) {
        // Natural elbow-pivoted greeting arc (slightly higher through the middle, lower at the sides).
        swayX = Math.sin(wavePhase) * 0.085;
        swayY = Math.cos(wavePhase * 2) * 0.014;
      } else if (motion === 'clap') {
        // Hands meet on the beat and part on the off-beat; the y lift keeps the palms from scraping.
        const beat = Math.sin(age * 9);
        swayX = beat * 0.04;
        swayY = Math.abs(beat) * 0.018;
      } else if (motion === 'explain') {
        // Asymmetric conversational hand beats: subtle offset between left and right avoids robotic mirror symmetry.
        const phase = age * 4.2 + (side === 'left' ? 0.55 : 0);
        swayX = Math.sin(phase * 0.7) * 0.025;
        swayY = Math.sin(phase) * 0.028;
        swayZ = Math.cos(phase * 0.85) * 0.015;
      } else if (motion === 'cheer') {
        swayY = Math.abs(Math.sin(age * 5.8)) * 0.035;
      }
      frame(boneName).localToWorld(T.set(
        v0 * (offset[0] + swayX) * x * k,
        (offset[1] + swayY) * k,
        v0 * (offset[2] + swayZ) * k,
      ));
    }
    keepHeadClear(T, side);

    frame('upperChest').getWorldQuaternion(bodyQ);
    bodyInv.copy(bodyQ).invert();
    up.getWorldPosition(S);
    rel.copy(T).sub(S).normalize().applyQuaternion(bodyInv);
    rel.x *= v0;
    rel.z *= v0;
    coupleShoulder(side, rel, angles, w);
    up.getWorldPosition(S); // re-read after clavicle moved

    P.set(v0 * pole[0] * x, pole[1], v0 * pole[2]).applyQuaternion(bodyQ).add(S);
    const dir = T.clone().sub(S), dist = Math.min(dir.length(), (L1 + L2) * 0.999);
    dir.normalize();
    const bend = P.sub(S).addScaledVector(dir, -P.dot(dir));
    if (bend.lengthSq() < 1e-6) bend.set(v0 * x, -1, 0).applyQuaternion(bodyQ).addScaledVector(dir, -dir.dot(bend));
    bend.normalize();
    const a = Math.acos(THREE.MathUtils.clamp((L1 * L1 + dist * dist - L2 * L2) / (2 * L1 * dist), -1, 1));
    E.copy(S).addScaledVector(dir, L1 * Math.cos(a)).addScaledVector(bend, L1 * Math.sin(a));

    // Upper arm: align +X along the bone (mirrored for right) and +Z toward the elbow crease (-bend),
    // so the elbow's anatomical hinge (+Y) is always perpendicular to the (S, E, T) IK plane.
    u1.copy(E).sub(S).normalize();
    u2.copy(T).sub(E).normalize();
    X1.copy(u1).multiplyScalar(x);
    Z1.copy(u2).addScaledVector(u1, -u2.dot(u1));
    if (Z1.lengthSq() < 1e-6) Z1.copy(bend).negate().addScaledVector(u1, bend.dot(u1));
    Z1.normalize();
    Y1.crossVectors(Z1, X1).normalize();
    Z1.crossVectors(X1, Y1).normalize();
    setBasis(up, X1, Y1, Z1, w);

    // Forearm: align +X along the forearm from the actual solved elbow, then pronate/supinate around
    // the forearm axis so the palm (-Y) faces `palm` within natural human forearm twist limits (±110°).
    low.getWorldPosition(E);
    u2.copy(T).sub(E).normalize();
    X2.copy(u2).multiplyScalar(x);
    // Neutral (zero-twist) back-of-hand direction is Y1 (the elbow hinge axis, perpendicular to u2).
    Y1.addScaledVector(X2, -Y1.dot(X2)).normalize();
    Z2n.crossVectors(X2, Y1).normalize();
    palmW.set(v0 * palm[0] * x, palm[1], v0 * palm[2]).normalize().applyQuaternion(bodyQ);
    Y2.copy(palmW).negate().addScaledVector(X2, palmW.dot(X2));
    if (Y2.lengthSq() < 1e-4) {
      Y2.copy(Y1);
    } else {
      Y2.normalize();
      let twist = THREE.MathUtils.clamp(Math.atan2(Y2.dot(Z2n), Y2.dot(Y1)), -deg(110), deg(110));
      // Subtle forearm roll during wave peaks avoids a flat windshield-wiper look.
      if (isWave) twist += x * Math.sin(wavePhase - 0.3) * 0.16;
      Y2.copy(Y1).multiplyScalar(Math.cos(twist)).addScaledVector(Z2n, Math.sin(twist)).normalize();
    }
    Z2.crossVectors(X2, Y2).normalize();
    setBasis(low, X2, Y2, Z2, w);

    if (spec && !keepHand && !angles[`${side}Hand`] && handW >= 0.001) {
      keep(hand);
      // Wave: phase-lagged side-to-side wag in the palm plane (around local Y).
      // Other places: natural soft wrist bend (around local Z) so the hand rests against the body.
      if (isWave) q.setFromEuler(e.set(0, x * Math.sin(wavePhase - 0.55) * 0.24, 0));
      else if (wristBend) q.setFromEuler(e.set(0, 0, -v0 * x * deg(wristBend)));
      else q.identity();
      hand.quaternion.slerp(q, handW);
    }
  }
  // The upper arm pointing `raise` degrees up from hanging (90: out to her side, 180: overhead),
  // swung `forward` degrees toward the front.
  // Twisted so the elbow bends the way an elbow does: the hand toward the front of her face.
  function point(side, [raise, forward], angles, w) {
    const x = side === 'left' ? 1 : -1, a = deg(clamp(raise, RANGE.armRaise)), b = deg(clamp(forward, RANGE.armForward));
    const root = h.normalizedHumanBonesRoot.getWorldQuaternion(new THREE.Quaternion());
    const dir = new THREE.Vector3(v0 * x * Math.sin(a) * Math.cos(b), -Math.cos(a), v0 * Math.sin(a) * Math.sin(b)).applyQuaternion(root);
    frame('upperChest').getWorldQuaternion(bodyQ);
    rel.copy(dir).applyQuaternion(bodyInv.copy(bodyQ).invert());
    rel.x *= v0;
    rel.z *= v0;
    coupleShoulder(side, rel, angles, w);
    const face = new THREE.Vector3(-v0 * x * 0.1, 0.25, v0 * 0.3).applyQuaternion(root);
    const bend = face.addScaledVector(dir, -face.dot(dir));
    if (bend.lengthSq() < 1e-6) bend.set(0, 0, v0).applyQuaternion(root).addScaledVector(dir, -dir.z);
    // the upper arm's own axes: x along the arm (her left arm's +x points out of it), z the bend
    const X = dir.clone().multiplyScalar(x), Z = bend.normalize(), Y = Z.clone().cross(X);
    setBasis(node(`${side}UpperArm`), X, Y, Z, w);
  }

  // Exact sequential slerp weight for layer `i` when later layers also control the same bone:
  // keeps total pose weight conserved so pose A blends directly into pose B without dipping to rest.
  const blendWeight = (i, controls) => {
    const w = layers[i].w;
    let later = 0;
    for (let j = i + 1; j < layers.length; j++) if (controls(layers[j])) later += layers[j].w;
    if (later <= 0) return w;
    if (later >= 0.999) return 0;
    return Math.min(1, w / (1 - later));
  };
  const touchesArm = (layer, side) => !!(layer.wanted[`${side}Hand`] || layer.wanted.targets?.[side] || layer.wanted[`${side}Arm`]);
  const touchesLowerArm = (layer, side) => !!(layer.wanted[`${side}Hand`] || layer.wanted.targets?.[side] || layer.angles[`${side}LowerArm`]);
  const touchesHand = (layer, side) => !!(layer.wanted[`${side}Hand`] || layer.wanted.targets?.[side] || layer.angles[`${side}Hand`]);

  // Tests the hand and every finger segment against the head ellipsoid. The caller then moves the
  // wrist forward along the face normal, never down: a radial push slid a hand at the mouth away
  // from the face and down to the chest.
  const hitWorld = new THREE.Vector3(), hitLocal = new THREE.Vector3();
  function headHitFor(side) {
    if (!headNode) return null;
    let worst = 0;
    for (const { bone, r } of handSpheres[side]) {
      bone.getWorldPosition(hitWorld);
      hitLocal.copy(hitWorld);
      headNode.worldToLocal(hitLocal);
      hitLocal.sub(headCenter);
      const rx = headRadii.x + r / headScale.x, ry = headRadii.y + r / headScale.y, rz = headRadii.z + r / headScale.z;
      const q = (hitLocal.x / rx) ** 2 + (hitLocal.y / ry) ** 2 + (hitLocal.z / rz) ** 2;
      if (q < 1) worst = Math.max(worst, (1 - Math.sqrt(q)) * Math.max(rx, ry, rz) + 0.004 * k);
    }
    return worst > 0 ? { push: worst } : null;
  }
  const handOrigin = new THREE.Vector3(), safeLocal = new THREE.Vector3(), safeTarget = new THREE.Vector3();
  function clearHead() {
    if (!headNode || !layers.length) return;
    h.normalizedHumanBonesRoot.updateWorldMatrix(true, true);
    for (const side of ['left', 'right']) {
      // Only a pose that has arrived is allowed to move the hand: while a new pose is still fading
      // in, the hand is mostly the outgoing pose's and moving it would leave this one's floor.
      const ctrl = [...layers].reverse().find(layer => layer.w > 0.001
        && layer.w >= Math.min(0.999, layer.gain * 0.85)
        && (touchesArm(layer, side) || touchesLowerArm(layer, side) || touchesHand(layer, side)));
      if (!ctrl) continue;
      const hand = node(`${side}Hand`);
      if (!hand) continue;
      for (let pass = 0; pass < 3; pass++) {
        if (!headHitFor(side)) break;
        // How far the hand reaches from its wrist in the shape it is wearing right now.
        hand.getWorldPosition(handOrigin);
        let handSize = 0;
        for (const { bone, r } of handSpheres[side]) {
          bone.getWorldPosition(hitWorld);
          handSize = Math.max(handSize, handOrigin.distanceTo(hitWorld) + r);
        }
        // Push along the face normal, not along a line from the head's centre to the wrist: a hand
        // at the mouth is below that centre, and a radial push slid it down to the chest. Keeping the
        // incoming x/y and moving only local z keeps the gesture where it was meant to be.
        headNode.worldToLocal(safeLocal.copy(handOrigin));
        safeLocal.sub(headCenter);
        const out = safeLocal.z < 0 ? -1 : 1;
        safeLocal.z = out * (headRadii.z + (handSize + (0.02 + pass * 0.03) * k) / headScale.z);
        safeLocal.add(headCenter);
        safeTarget.copy(headNode.localToWorld(safeLocal.clone()));
        (ctrl.safe ??= {})[side] = safeTarget.clone();
        reach(side, null, ctrl.angles, 1, 0, null, null, 0, safeTarget, true);
        h.normalizedHumanBonesRoot.updateWorldMatrix(true, true);
      }
    }
  }

  return {
    get active() { return layers.some(l => l.w > 0.001); },
    get moving() { return layers.some(l => Math.abs(l.v) > 0.01); },
    get hint() {
      let look = 1, closeEyes = false;
      for (const l of layers) {
        look = Math.min(look, 1 - (1 - l.look) * l.w);
        if (l.closeEyes && l.w > 0.35) closeEyes = true;
      }
      return { look, closeEyes };
    },
    // What `set` last took, for the report a caller waits for (`main.js` sends it back under its
    // nonce). Null until the first pose: a page that has not been posed has nothing to report.
    get took() { return took; },
    // Places, gestures and presets by name (gesture, leftHand, rightHand, leftPalm, rightPalm,
    // head, body), joint angles (see jointAngles), seconds; whatever is not named stays the clip's.
    set(raw) {
      const preset = GESTURES[raw.gesture];
      // Merge preset defaults under explicit caller fields so e.g. gesture="wave" + head="tilt-right" works.
      const overrides = Object.fromEntries(Object.entries(raw).filter(([, val]) => val !== '' && val != null));
      const p = preset ? { ...preset, ...overrides } : overrides;
      const targets = preset?.targets ? { ...preset.targets } : null;
      if (targets) {
        // Explicit hand/arm override replaces the preset's custom IK target on that side.
        for (const side of ['left', 'right']) {
          if (raw[`${side}Hand`] || raw[`${side}Arm`]) delete targets[side];
        }
      }
      const wanted = { leftHand: HANDS[p.leftHand] && p.leftHand, rightHand: HANDS[p.rightHand] && p.rightHand,
        leftPalm: PALMS[p.leftPalm] && p.leftPalm, rightPalm: PALMS[p.rightPalm] && p.rightPalm,
        head: HEAD[p.head] && p.head, body: BODY[p.body] && p.body,
        leftArm: nums(p.leftArm, 2), rightArm: nums(p.rightArm, 2),
        targets, motion: preset?.motion ?? null };
      const angles = jointAngles(p, name => !!node(name), v0);
      // Existing layers ease out as the new one eases in; keep only the latest outgoing layer so
      // rapid pose changes stay bounded and smooth.
      for (const l of layers) l.until = 0;
      const outgoing = layers.filter(l => l.w > 0.001).slice(-1);
      // `hold` keeps it until another pose or release(): her body is hers to keep, not only to
      // borrow. A timed pose lets go on its own, which is what every pose did before this.
      const defaultSecs = preset?.motion === 'nod' || preset?.motion === 'shake' ? 1.8 : 5;
      // `seconds: 0` is the same hold as `hold: true`, so a raw /event can spell it either way.
      const hold = p.hold || Number(p.seconds) === 0;
      const until = hold ? Infinity : t + THREE.MathUtils.clamp(Number(p.seconds) || defaultSecs, 1, 30);
      // `amount` is how much of the pose to take: half is a suggestion the clip can still breathe
      // through, one is the whole gesture. It is the layer's ceiling, not a speed.
      const asked = Number(p.amount);
      const gain = Number.isFinite(asked) ? THREE.MathUtils.clamp(asked, 0.1, 1) : 1;
      const look = Math.min(lookFactorOf(p, wanted), preset?.look ?? 1);
      layers = [...outgoing, {
        wanted, angles, start: t, until, w: 0, v: 0, gain, look, closeEyes: !!preset?.closeEyes, safe: {},
      }];
      // What this pose took, in the caller's own vocabulary -- and a gesture's expansion with it,
      // which is the part a caller cannot otherwise see. Only the fields it named: an empty string
      // means "the clip keeps that", and saying so would read as an instruction to move it. The
      // numbers are the page's, not the caller's: held within their ranges here, so a joint asked
      // for at 100 is reported at the 60 that moved her.
      const tookFrom = clampedPose(p);
      took = {
        gesture: p.gesture ?? null,
        ...Object.fromEntries(TOOK_KEYS
          .filter(key => p[key] !== '' && p[key] != null)
          .map(key => [key, tookFrom[key]])),
        placed: targets ? Object.keys(targets) : [],
        seconds: hold ? 0 : Math.round((until - t) * 10) / 10,
        amount: gain,
      };
    },
    // Let go: eases out from wherever it was, and the clip has her body again.
    release() { for (const l of layers) l.until = 0; },
    // After the clip has posed her, before vrm.update; undo() after rendering.
    apply(dt) {
      t += dt;
      const entering = layers.some(l => t < l.until);
      for (const l of layers) {
        const target = t < l.until ? l.gain : 0;
        // Match frequencies during a pose-to-pose handoff so w0 + w1 stays 1; relax gently when
        // returning all the way to the clip.
        const omega = target > 0.001 || entering ? 7.5 : 5.5;
        [l.w, l.v] = springStep(l.w, l.v, target, dt, omega);
        l.w = THREE.MathUtils.clamp(l.w, 0, 1);
      }
      layers = layers.filter(l => t < l.until || l.w > 0.001 || Math.abs(l.v) > 0.001);
      if (!layers.length) return;

      const arms = /^(left|right)(UpperArm|LowerArm)$/; // after the arms are placed, below
      let groundW = 0;
      for (let i = 0; i < layers.length; i++) {
        const l = layers[i];
        if (l.w < 0.001) continue;
        // Apply body and head turns separately so a head preset never overwrites a chest/neck lean.
        for (const preset of [BODY[l.wanted.body], HEAD[l.wanted.head]]) {
          if (!preset) continue;
          for (const [bone, degrees] of Object.entries(preset)) turn(bone, degrees, l.w);
        }
        // Multi-beat procedural head gestures (nod / shake) keep her current stance intact.
        const age = t - l.start;
        if (l.wanted.motion === 'nod') {
          const env = Math.exp(-age * 1.1) * Math.max(0, Math.sin(age * 6.5));
          turn('chest', [env * 3, 0, 0], l.w);
          turn('neck', [env * 10, 0, 0], l.w);
          turn('head', [env * 14, 0, 0], l.w);
        } else if (l.wanted.motion === 'shake') {
          const env = Math.exp(-age * 1.1) * Math.sin(age * 7.2);
          turn('neck', [0, env * 11, 0], l.w);
          turn('head', [0, env * 17, 0], l.w);
        }
        for (const [bone, target] of Object.entries(l.angles)) {
          if (arms.test(bone) || /Hand$|Thumb|Index|Middle|Ring|Little/.test(bone)) continue;
          hold(bone, target, blendWeight(i, o => bone in o.angles));
        }
        if (l.wanted.body === 'hunch' || Object.keys(l.angles).some(b => /Leg|Foot/.test(b))) groundW += l.w;
      }
      if (groundW > 0.001) ground(Math.min(1, groundW));
      h.normalizedHumanBonesRoot.updateWorldMatrix(true, true);

      for (let i = 0; i < layers.length; i++) {
        const l = layers[i];
        if (l.w < 0.001) continue;
        const age = t - l.start;
        for (const side of ['left', 'right']) {
          const spec = l.wanted[`${side}Hand`] ?? l.wanted.targets?.[side];
          if (spec) {
            const w = blendWeight(i, o => touchesArm(o, side));
            const hw = blendWeight(i, o => touchesHand(o, side));
            if (w >= 0.001) reach(side, spec, l.angles, w, hw, l.wanted[`${side}Palm`], l.wanted.motion, age, l.safe?.[side] ?? null);
          } else {
            if (l.wanted[`${side}Arm`]) {
              const w = blendWeight(i, o => touchesArm(o, side));
              if (w >= 0.001) point(side, l.wanted[`${side}Arm`], l.angles, w);
            }
            if (l.angles[`${side}LowerArm`]) {
              const w = blendWeight(i, o => touchesLowerArm(o, side));
              if (w >= 0.001) hold(`${side}LowerArm`, l.angles[`${side}LowerArm`], w);
            }
          }
        }
        for (const [bone, target] of Object.entries(l.angles)) {
          if (!/Hand$|Thumb|Index|Middle|Ring|Little/.test(bone)) continue;
          hold(bone, target, blendWeight(i, o => bone in o.angles || (bone.endsWith('Hand') && touchesHand(o, bone.startsWith('left') ? 'left' : 'right'))));
        }
      }
      clearHead();
    },
    undo() {
      seen.clear();
      while (saved.length) { const [n, quat, pos] = saved.pop(); n.quaternion.copy(quat); n.position.copy(pos); }
    },
  };
}
