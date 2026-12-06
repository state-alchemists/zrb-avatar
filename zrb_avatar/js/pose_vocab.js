// Static pose vocabulary, gesture presets, bone chains, and joint angle limits.
// Pure data with zero Three.js dependency so it can be shared and tested directly in Node.

// Where her LEFT hand's wrist goes: [bone, offset in that bone's axes, elbow pole from shoulder,
// desired palm direction in chest axes, default wrist bend (deg), default finger preset], in
// metres for a body 1.35 m from head to feet; the right hand mirrors x.
export const HANDS = {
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

export const HEAD = {
  down: { neck: [8, 0, 0], head: [12, 0, 0] },
  up: { neck: [-6, 0, 0], head: [-9, 0, 0] },
  left: { chest: [0, 4, 0], neck: [0, 10, 0], head: [0, 16, 0] },
  right: { chest: [0, -4, 0], neck: [0, -10, 0], head: [0, -16, 0] },
  'tilt-left': { neck: [0, 0, 6], head: [0, 0, 9] },
  'tilt-right': { neck: [0, 0, -6], head: [0, 0, -9] },
  away: { chest: [2, -6, 0], neck: [6, -12, 3], head: [10, -17, 5] },
};

export const BODY = {
  'lean-forward': { spine: [7, 0, 0], chest: [6, 0, 0], upperChest: [3, 0, 0] },
  'lean-back': { spine: [-5, 0, 0], chest: [-4, 0, 0], upperChest: [-3, 0, 0] },
  'stand-tall': { spine: [-3, 0, 0], chest: [-3, 0, 0], neck: [-3, 0, 0] },
  hunch: {
    spine: [5, 0, 0], chest: [5, 0, 0], upperChest: [2, 0, 0],
    leftShoulder: [0, -12, 0], rightShoulder: [0, 12, 0],
    leftUpperLeg: [-4, 0, -4], rightUpperLeg: [-12, 0, 6], rightLowerLeg: [22, 0, 0], rightFoot: [-8, 0, 0],
  },
};

export const FINGERS = {
  open: [0.05, 0.05, 0.08, 0.11, 0.15],
  relaxed: [0.25, 0.25, 0.3, 0.35, 0.4],
  fist: [1, 1, 1, 1, 1],
  point: [1, 0, 1, 1, 1],
  peace: [1, 0, 0, 1, 1],
  'thumbs-up': [0, 1, 1, 1, 1],
  ok: [0.6, 0.7, 0, 0, 0],
};

export const FINGER_BONES = ['Thumb', 'Index', 'Middle', 'Ring', 'Little'];
export const FINGER_FAN = [0, 8, 2, -3, -9];

export const PALMS = {
  front: [0, 0, 1],
  back: [0, 0, -1],
  in: [-1, 0, 0],
  out: [1, 0, 0],
  up: [0, 1, 0],
  down: [0, -1, 0],
};

export const GESTURES = {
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

export const FALLBACK = { upperChest: 'chest', chest: 'spine', neck: 'head' };
export const HEAD_CHAIN = [['neck', 0.4], ['head', 0.6]];
export const SPINE_CHAIN = [['spine', 0.45], ['chest', 0.35], ['upperChest', 0.2]];

export const RANGE = {
  knee: [0, 150], ankle: [-40, 60], toe: [0, 60], legForward: [-40, 120], legOut: [-20, 80],
  elbow: [0, 150], armRaise: [0, 180], armForward: [-60, 120], wristBend: [-70, 80], wristTwist: [-90, 90],
  shrug: [-15, 30], nod: [-40, 50], turn: [-70, 70], tilt: [-40, 40], spineBend: [-30, 60], spineTurn: [-45, 45], spineSide: [-30, 30],
};

export const POSES = {
  hands: Object.keys(HANDS),
  head: Object.keys(HEAD),
  body: Object.keys(BODY),
  fingers: Object.keys(FINGERS),
  palms: Object.keys(PALMS),
  gestures: Object.keys(GESTURES),
};
