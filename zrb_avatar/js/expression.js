// Her face, frame by frame: multi-vowel lip sync, blinks (her own rhythm with eye-squint
// awareness, and the ones she chose), saccadic eye contact with lazy head follow-through, smiles,
// the emotions and blends she can wear, thinking tilt, and prosodic nods with her voice; on top
// of whatever the clip does.
import * as THREE from 'three';
import { springStep, vrmAxisSign } from './pose.js';

const EMOTIONS = ['happy', 'sad', 'angry', 'surprised', 'relaxed']; // VRM preset expressions
// A face is not always one preset: `pout` is angry and sad at once, half and half, and the rest are
// the same idea — two presets at weights that happen to land. Named here rather than weighted at the
// call site, so the only thing a caller chooses is which face, never how much of it: a weight is
// where a dial starts. Auditioned on cream-dress at 560x640 before they were named; `delighted` is
// the smile that also opens the eyes, `sleepy` is the lids, `worried` the mouth corners.
const BLENDS = {
  pout: { angry: 0.5, sad: 0.5 },
  smirk: { happy: 0.4, angry: 0.3 },
  worried: { sad: 0.4, surprised: 0.4 },
  delighted: { happy: 0.7, surprised: 0.3 },
  sleepy: { relaxed: 0.7, sad: 0.3 },
};
const FACES = [...EMOTIONS, ...Object.keys(BLENDS)];
// How hard a face is worn: one word from the tool, a factor here. Soft is half, strong is one and a
// half; every shape is still clamped at 1, because a morph at 1.5 is a face turning inside out.
const STRENGTHS = { soft: 0.5, normal: 1, strong: 1.5 };
const EXTRA_VOWELS = ['oh', 'ou', 'ih', 'ee'];

export function createExpression(vrm, camera, scene) {
  const em = vrm.expressionManager;
  // VRM 1.0 makes every preset optional, so a name a model does not carry is asked for and left
  // alone rather than set on nothing.
  const has = name => !!em?.getExpression(name);
  const vowels = EXTRA_VOWELS.filter(has);
  const head = vrm.humanoid.getNormalizedBoneNode('head');
  const neck = vrm.humanoid.getNormalizedBoneNode('neck'); // optional in VRM
  const bodyRef = vrm.humanoid.getNormalizedBoneNode('chest') ?? vrm.humanoid.getNormalizedBoneNode('hips');
  const v0 = vrmAxisSign(vrm);
  const saved = [];
  const q = new THREE.Quaternion(), e = new THREE.Euler(), bodyQ = new THREE.Quaternion();
  const side = new THREE.Vector3(), lift = new THREE.Vector3(), headPos = new THREE.Vector3();
  const headFwd = new THREE.Vector3(), toCam = new THREE.Vector3(), gazeOff = new THREE.Vector3();
  const bodyLeft = new THREE.Vector3(), bodyUp = new THREE.Vector3(), bodyFwd = new THREE.Vector3();
  let t = 0;
  let mouthQueue = [], mouthStep = 0.04, mouthClock = 0, mouth = 0;
  let speechEnv = 0, vowelIdx = 0, nextVowel = 0;
  const vowelWeights = Object.fromEntries(vowels.map(v => [v, 0]));
  // Automatic blinks vs. deliberate AvatarBlink: kept separate so smiling/squinting softens
  // automatic blinks (avoiding double-folded lids) without overriding a blink she chose.
  let nextBlink = 2, autoBlinkStart = 0, autoBlinkUntil = 0;
  let blinkStart = 0, blinkUntil = 0;
  let blinkLeftStart = 0, blinkLeftUntil = 0, blinkRightStart = 0, blinkRightUntil = 0, gazeHold = 0;
  let gestureClose = 0;
  let nextSmile = 12, smileUntil = 0, smile = 0;
  const feel = Object.fromEntries(EMOTIONS.map(emName => [emName, 0]));
  let emotion = null, emotionUntil = 0, emotionScale = 1;
  // Thinking tilt and prosodic speech nods: spring-damped and applied via quaternions across neck + head.
  let wasState = 'idle', thinkSign = 1;
  let tilt = 0, tiltV = 0;
  let nod = 0, nodV = 0, nodTarget = 0, nodUntil = 0, nextNod = 0;
  let nodRoll = 0, nodYaw = 0, nodRollNow = 0, nodYawNow = 0;
  // Her eyes: on you (the camera), but alive. Eyes saccade briskly (~80 ms), then the head lazily
  // follows part of the way so lookAt counter-rotates the eyeballs naturally.
  const gaze = new THREE.Object3D();
  const gazeTarget = new THREE.Vector2(), gazeNow = new THREE.Vector2();
  let headGazeX = 0, headGazeXV = 0, headGazeY = 0, headGazeYV = 0;
  let lookScale = 1, nextGaze = 1;
  // How shut a lid is at this instant: 1 while it is held, with a short ramp at each end so a
  // deliberate half-second blink does not arrive like a switch. The ramp scales with the length,
  // which keeps the 0.12 s automatic one as snappy as it was.
  const lid = (start, until) => {
    if (until <= start) return 0;
    const ramp = Math.min(0.06, Math.max(0.02, (until - start) / 4));
    return Math.max(0, Math.min((t - start) / ramp, (until - t) / ramp, 1));
  };
  const turnHead = (pitch, yaw, roll) => {
    if (Math.abs(pitch) + Math.abs(yaw) + Math.abs(roll) < 1e-4) return;
    if (neck && head) {
      saved.push([neck, neck.quaternion.clone()], [head, head.quaternion.clone()]);
      neck.quaternion.multiply(q.setFromEuler(e.set(v0 * pitch * 0.4, yaw * 0.4, v0 * roll * 0.4)));
      head.quaternion.multiply(q.setFromEuler(e.set(v0 * pitch * 0.6, yaw * 0.6, v0 * roll * 0.6)));
    } else if (head || neck) {
      const n = head ?? neck;
      saved.push([n, n.quaternion.clone()]);
      n.quaternion.multiply(q.setFromEuler(e.set(v0 * pitch, yaw, v0 * roll)));
    }
  };
  scene.add(gaze);
  if (vrm.lookAt) vrm.lookAt.target = gaze;

  return {
    get speaking() { return mouthQueue.length > 0; },
    get emotion() { return emotion && t < emotionUntil ? emotion : null; },
    get faces() { return FACES; }, // what show() takes: the presets, and the blends above
    get strengths() { return Object.keys(STRENGTHS); },
    speak(values, step) { mouthQueue.push(...values); mouthStep = step; },
    hush() { mouthQueue = []; },
    smileSoon() { smileUntil = t + 2; }, // done with a task
    show(value, scale = 1) {
      emotion = value;
      emotionUntil = t + 6;
      // A page may be told a strength it does not know (an older tool, a typo in a curl); one is
      // never wrong, and a NaN would make the whole face a NaN.
      emotionScale = Number.isFinite(scale) && scale > 0 ? Math.min(2, scale) : 1;
    },

    // A blink she chose, as against the rhythm below: the shape it names is held for its length,
    // her eyes stop wandering while they are shut, and the automatic blink is pushed back so it
    // cannot land on top of this one half a second later. blinkLeft and blinkRight are optional in
    // VRM 1.0, so a model without them winks with both eyes -- a half-closed eye that never moved
    // is not a wink -- and says so in its own file rather than here.
    blinkNow(eyes, seconds) {
      const until = t + Math.min(2, Math.max(0.08, Number(seconds) || 0.2));
      const sideName = eyes === 'left' ? 'Left' : eyes === 'right' ? 'Right' : '';
      const shape = sideName && has(`blink${sideName}`) ? `blink${sideName}` : 'blink';
      if (shape === 'blinkLeft') { blinkLeftStart = t; blinkLeftUntil = until; }
      else if (shape === 'blinkRight') { blinkRightStart = t; blinkRightUntil = until; }
      else { blinkStart = t; blinkUntil = until; }
      gazeHold = until;
      nextBlink = until + 1.5 + Math.random() * 3; // the rhythm resumes after, not during
    },

    // This frame's face and head, with animate() moving the body; undo() after rendering.
    // `hint` carries optional coordination from pose/motion: `{ look: 0..1, closeEyes: boolean }`.
    pose(dt, state, animate, hint = {}) {
      t += dt;
      // Mouth: play queued loudness at real speed, smoothed.
      mouthClock += dt;
      while (mouthClock >= mouthStep && mouthQueue.length) { mouthClock -= mouthStep; mouthQueue.shift(); }
      if (!mouthQueue.length) mouthClock = 0;
      const targetMouth = mouthQueue[0] ?? 0;
      // Slightly faster opening than closing reads more like a real jaw.
      mouth += (targetMouth - mouth) * Math.min(1, dt * (targetMouth > mouth ? 28 : 18));
      speechEnv += (mouth - speechEnv) * Math.min(1, dt * 4);

      // Vary subtle secondary vowel shapes across syllables when the model carries them.
      if (vowels.length) {
        if (mouth > 0.08 && t >= nextVowel) {
          vowelIdx = (vowelIdx + 1 + Math.floor(Math.random() * Math.max(1, vowels.length - 1))) % vowels.length;
          nextVowel = t + 0.14 + Math.random() * 0.14;
        }
        const activeVowel = mouth > 0.04 ? vowels[vowelIdx] : null;
        for (const v of vowels) {
          const wantV = v === activeVowel ? mouth * 0.42 : 0;
          vowelWeights[v] += (wantV - vowelWeights[v]) * Math.min(1, dt * 16);
        }
      }

      // Automatic blinking with an occasional natural double-blink.
      if (t > nextBlink) {
        autoBlinkStart = t;
        autoBlinkUntil = t + 0.12;
        const doubleBlink = Math.random() < 0.12;
        nextBlink = t + (doubleBlink ? 0.2 + Math.random() * 0.08 : 2.2 + Math.random() * 4.2);
      }

      // Gaze: a point beside the camera, in the camera's own right/up directions (metres). Held
      // still while a blink she chose is closing her eyes: eyes that wander behind the lids read
      // as a twitch rather than as a look.
      if (t > nextGaze && t >= gazeHold) {
        const prevX = gazeTarget.x, prevY = gazeTarget.y;
        const away = Math.random() < ({ thinking: 0.55, speaking: 0.08 }[state] ?? 0.18);
        if (away) {
          gazeTarget.set((Math.random() < 0.5 ? -1 : 1) * (0.4 + Math.random() * 0.6),
            state === 'thinking' ? 0.3 + Math.random() * 0.4 : (Math.random() - 0.6) * 0.6);
        } else {
          gazeTarget.set((Math.random() - 0.5) * 0.1, (Math.random() - 0.5) * 0.06);
        }
        // Large gaze shifts often trigger a reflex blink.
        const jump = Math.hypot(gazeTarget.x - prevX, gazeTarget.y - prevY);
        if (jump > 0.35 && Math.random() < 0.45 && t > autoBlinkUntil + 0.5) {
          autoBlinkStart = t;
          autoBlinkUntil = t + 0.12;
        }
        nextGaze = t + (away ? 0.7 + Math.random() * 1.5 : 0.6 + Math.random() * 2.4);
      }
      // Crisp saccade for the eyeballs, slower spring follow-through for the head.
      gazeNow.lerp(gazeTarget, Math.min(1, dt * 24));
      [headGazeX, headGazeXV] = springStep(headGazeX, headGazeXV, gazeTarget.x, dt, 4.2);
      [headGazeY, headGazeYV] = springStep(headGazeY, headGazeYV, gazeTarget.y, dt, 4.2);
      const wantLook = Number.isFinite(hint.look) ? THREE.MathUtils.clamp(hint.look, 0, 1) : 1;
      lookScale += (wantLook - lookScale) * Math.min(1, dt * 5);

      // A soft smile now and then (every 25-50 s), and after finishing a task. 'relaxed' is the
      // gentle closed-mouth smile; 'happy' is usually a wide grin, which looks forced when idle.
      if (t > nextSmile) { smileUntil = t + 3; nextSmile = t + 25 + Math.random() * 25; }
      smile += ((t < smileUntil ? 0.5 : 0) - smile) * Math.min(1, dt * 2);
      // The feeling, as a share of each preset it is made of: a preset is itself, a blend is its
      // parts at the weights above, and how hard it is worn comes from the one word the tool sent.
      // Neither is ever a number a caller chose.
      const activeEmotion = emotion && t < emotionUntil ? emotion : null;
      const want = activeEmotion ? (BLENDS[activeEmotion] ?? { [activeEmotion]: 0.6 }) : {};
      for (const emName of EMOTIONS) {
        const share = Math.min(1, (want[emName] ?? 0) * emotionScale);
        feel[emName] += (share - feel[emName]) * Math.min(1, dt * 3);
      }

      // Conflict resolution: smiling/relaxed presets already close or curve the eyes on many VRMs,
      // so soften automatic blinks while they are strong; deliberate blinks always come through.
      // A gesture's closeEyes hint applies only when no active emotion owns the face.
      const eyeSquint = Math.max(feel.happy, feel.relaxed * 0.65);
      const autoBlink = lid(autoBlinkStart, autoBlinkUntil) * Math.max(0, 1 - eyeSquint * 0.85);
      const wantGestureClose = hint.closeEyes && !activeEmotion ? 1 : 0;
      gestureClose += (wantGestureClose - gestureClose) * Math.min(1, dt * 6);
      const blinkWeight = Math.max(autoBlink, lid(blinkStart, blinkUntil), gestureClose);

      // The face is the larger of ours (blinking, lip sync, the smile, zrb's emotion) and the clip's
      // own (a laugh, a frown): zero what a clip may animate, let it, then take the larger of the two.
      const aaScale = vowels.length ? 0.68 : 1;
      const own = { blink: blinkWeight, aa: mouth * aaScale };
      for (const v of vowels) own[v] = vowelWeights[v];
      // A wink gets the same treatment as a blink: eased, zeroed and taken back, so a clip that
      // moves the same lid keeps the larger of the two. A model without the shape is left out of
      // `own` entirely, which leaves whatever the clip does with it alone.
      for (const [name, start, until] of [
        ['blinkLeft', blinkLeftStart, blinkLeftUntil],
        ['blinkRight', blinkRightStart, blinkRightUntil],
      ]) {
        if (has(name)) own[name] = lid(start, until);
      }
      for (const emName of EMOTIONS) own[emName] = emName === 'relaxed' ? Math.max(smile, feel.relaxed) : feel[emName];
      for (const k in own) em?.setValue(k, 0);
      animate();
      for (const k in own) em?.setValue(k, Math.max(em?.getValue(k) ?? 0, own[k]));

      // Thinking tilt: spring-damped, gently alternating sides across separate turns.
      if (state === 'thinking' && wasState !== 'thinking') thinkSign = Math.random() < 0.7 ? 1 : -1;
      wasState = state;
      [tilt, tiltV] = springStep(tilt, tiltV, state === 'thinking' ? 0.11 * thinkSign : 0, dt, 5);

      // Prosodic speech nods: triggered on phrase energy peaks instead of raw syllable loudness,
      // with a tiny organic yaw/roll accent so talking feels expressive rather than bobble-headed.
      if (mouth > speechEnv + 0.14 && mouth > 0.2 && t > nextNod) {
        nodTarget = 0.045 + Math.random() * 0.035;
        nodRoll = (Math.random() - 0.5) * 0.045;
        nodYaw = (Math.random() - 0.5) * 0.05;
        nodUntil = t + 0.22 + Math.random() * 0.12;
        nextNod = t + 0.55 + Math.random() * 0.55;
      }
      const wantNod = t < nodUntil ? nodTarget : 0;
      [nod, nodV] = springStep(nod, nodV, wantNod, dt, 9.5);
      nodRollNow += ((t < nodUntil ? nodRoll : 0) - nodRollNow) * Math.min(1, dt * 6);
      nodYawNow += ((t < nodUntil ? nodYaw : 0) - nodYawNow) * Math.min(1, dt * 6);

      // Eye-head coordination: convert the lagged gaze offset into a gentle neck+head turn when
      // she is facing the camera; vrm.lookAt then counter-rotates the eyeballs onto target.
      let gazeYaw = 0, gazePitch = 0;
      side.setFromMatrixColumn(camera.matrixWorld, 0);
      lift.setFromMatrixColumn(camera.matrixWorld, 1);
      if (head && bodyRef && lookScale > 0.05) {
        vrm.humanoid.normalizedHumanBonesRoot.updateWorldMatrix(true, true);
        head.getWorldPosition(headPos);
        bodyRef.getWorldQuaternion(bodyQ);
        bodyLeft.set(v0, 0, 0).applyQuaternion(bodyQ);
        bodyUp.set(0, 1, 0).applyQuaternion(bodyQ);
        bodyFwd.set(0, 0, v0).applyQuaternion(bodyQ);
        const dist = Math.max(0.5, camera.position.distanceTo(headPos));
        toCam.copy(camera.position).sub(headPos).normalize();
        const facing = Math.max(0, toCam.dot(bodyFwd));
        if (facing > 0.15) {
          gazeOff.set(0, 0, 0).addScaledVector(side, headGazeX).addScaledVector(lift, headGazeY);
          const scale = facing * lookScale;
          gazeYaw = THREE.MathUtils.clamp((gazeOff.dot(bodyLeft) / dist) * 0.42 * scale, -0.22, 0.22);
          gazePitch = THREE.MathUtils.clamp(-(gazeOff.dot(bodyUp) / dist) * 0.35 * scale, -0.15, 0.15);
        }
      }

      // Apply all head/neck offsets as quaternions distributed across neck + head.
      const speakSway = speechEnv * Math.sin(t * 2.6) * 0.018;
      turnHead(nod + gazePitch, nodYawNow + gazeYaw + speakSway, tilt + nodRollNow);

      // Place the lookAt target after the final head orientation is set: at lookScale < 1 (when
      // turning away or bowing), blend toward straight ahead of her head so her eyes relax.
      gaze.position.copy(camera.position)
        .addScaledVector(side, gazeNow.x)
        .addScaledVector(lift, gazeNow.y);
      if (head && lookScale < 0.999) {
        vrm.humanoid.normalizedHumanBonesRoot.updateWorldMatrix(true, true);
        head.getWorldPosition(headPos);
        head.getWorldQuaternion(bodyQ);
        headFwd.set(0, 0, v0).applyQuaternion(bodyQ).multiplyScalar(2).add(headPos);
        gaze.position.lerp(headFwd, 1 - lookScale);
      }
    },
    undo() {
      while (saved.length) {
        const [n, quat] = saved.pop();
        n.quaternion.copy(quat);
      }
    },
    dispose() { scene.remove(gaze); }, // another model took her place
  };
}
