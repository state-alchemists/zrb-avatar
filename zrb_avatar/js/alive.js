// Continuous living motion: asymmetric breathing through the ribcage and shoulders, and a slow,
// non-repeating drift in the torso and head. Keeps a held pose or clamped cover clip alive instead
// of frozen, and breaks the periodicity of short looping clips without ever moving the feet.
import * as THREE from 'three';
import { vrmAxisSign } from './pose.js';

const deg = THREE.MathUtils.degToRad;
const BREATH_RATE = (2 * Math.PI) / 4.35; // ~13.8 breaths/min, relaxed resting pace

// Asymmetric breath in [-0.35, 0.65]: inhale rises briskly, exhale falls gently with a brief
// rest at the bottom — closer to real breathing than a symmetric sine wave.
export function breathWave(t) {
  const a = t * BREATH_RATE;
  const u = a - 0.35 * Math.sin(a);
  const depth = 0.85 + 0.15 * Math.sin(t * 0.27 + 1.1);
  return (Math.pow(0.5 - 0.5 * Math.cos(u), 1.25) - 0.35) * depth;
}

export function createAlive(vrm) {
  const h = vrm.humanoid, node = name => h.getNormalizedBoneNode(name);
  const v0 = vrmAxisSign(vrm);
  const hasUpperChest = !!node('upperChest');
  const saved = [], q = new THREE.Quaternion(), e = new THREE.Euler();
  // Random phase offset so a reload does not always start on the same beat.
  let t = Math.random() * 100;
  let intensity = 0.5;

  function nudge(name, x, y, z) {
    const n = node(name);
    if (!n) return;
    saved.push([n, n.quaternion.clone()]);
    q.setFromEuler(e.set(v0 * deg(x), deg(y), v0 * deg(z)));
    n.quaternion.multiply(q);
  }

  return {
    // Applied after mixer.update(dt) and before pose.apply(dt); undo() after rendering.
    apply(dt, targetIntensity = 0.5) {
      t += dt;
      intensity += (targetIntensity - intensity) * Math.min(1, dt * 3);
      if (intensity < 0.01) return;

      const b = breathWave(t) * intensity;
      // Irrational-ratio slow waves so subtle posture drift never repeats on a noticeable cycle.
      const driftYaw = (0.6 * Math.sin(t * 0.37) + 0.4 * Math.sin(t * 0.23 + 2.1)) * intensity;
      const driftRoll = (0.65 * Math.sin(t * 0.29 + 0.7) + 0.35 * Math.sin(t * 0.17 + 4.0)) * intensity;

      nudge('spine', -0.75 * b, 0.35 * driftYaw, 0.2 * driftRoll);
      if (hasUpperChest) {
        nudge('chest', -0.65 * b, 0.15 * driftYaw, 0.1 * driftRoll);
        nudge('upperChest', -0.5 * b, 0.15 * driftYaw, 0.08 * driftRoll);
      } else {
        nudge('chest', -1.1 * b, 0.25 * driftYaw, 0.15 * driftRoll);
      }
      // Subtle clavicle lift on inhale: one of the strongest visual cues that a body is breathing.
      nudge('leftShoulder', 0, 0, 0.9 * b);
      nudge('rightShoulder', 0, 0, -0.9 * b);
      // Slight counter-pitch keeps her eye-line steady as her chest rises.
      nudge('neck', 0.55 * b, 0.4 * driftYaw, 0.25 * driftRoll);
      nudge('head', 0.35 * b, 0.45 * driftYaw, 0.2 * driftRoll);
    },
    undo() {
      while (saved.length) {
        const [n, quat] = saved.pop();
        n.quaternion.copy(quat);
      }
    },
  };
}
