// Which clip plays: the wanted pool (idle, thinking, tool, attention, permission, speaking, dance)
// loops in
// random order, falling back to idle; an action plays once over it, then the loop goes on.
import * as THREE from 'three';

// Clips come in groups by the first part of their name (stretch-side -> stretch), or by their
// subfolder (calm/sway -> calm): a random group, then a random clip in it, so four stretches
// don't crowd out the rest.
const group = name => name.includes('/') ? name.split('/')[0] : name.split('-')[0];
const random = list => list[Math.floor(Math.random() * list.length)];

export function createMotion(mixer, clips) {
  let current = null, playing = null; // the mixer action, and the pool it came from
  let wanted = 'idle';
  let held = false; // a clip held at its last frame: she stays as it ended until she is let go
  const loopPool = () => clips[wanted] ? wanted : 'idle';

  function play(clip, fade = 0.6, speed = 1) {
    const next = mixer.clipAction(clip);
    next.reset().setLoop(THREE.LoopOnce, 1).play();
    next.timeScale = speed;
    next.clampWhenFinished = true;
    // `warp = false`: crossfading a 12 s idle into a 4 s idle with time-warping makes the shorter
    // clip suddenly move in slow motion (or the longer one speed up) during the blend.
    if (current && current !== next) next.crossFadeFrom(current, fade, false);
    current = next;
  }
  function playLoop(fade = 0.6) {
    playing = loopPool();
    const pool = clips[playing] ?? {};
    // A pool's own clip (idle/Idle, and its mirror) is where she rests: she comes back to it
    // after any other, and leaves it now and then (30%), so a stretch or a yawn stays a moment.
    const rest = Object.keys(pool).filter(n => group(n).toLowerCase() === playing);
    const resting = rest.some(n => pool[n] === current?.getClip());
    const choices = rest.length && (!resting || Math.random() < 0.7) ? rest : Object.keys(pool);
    const others = choices.filter(n => pool[n] !== current?.getClip());
    const pick = others.length ? others : choices;
    if (!pick.length) return;
    const g = random([...new Set(pick.map(group))]);
    // A little faster or slower each time, so a loop never repeats exactly; dances keep the beat.
    play(pool[random(pick.filter(n => group(n) === g))], fade, playing === 'dance' ? 1 : 0.9 + Math.random() * 0.2);
  }

  // Overlap the end of a clip with the start of the next one: waiting for `finished` lets the
  // outgoing clip freeze on its last frame (`clampWhenFinished`) for the whole 0.6 s crossfade,
  // which reads as a brief pause every few seconds. Pre-triggering keeps both clips in motion.
  function tick() {
    // An action is played whole: starting the loop under its last frames would cut the gesture it
    // exists for. The `finished` event hands her back to the loop once it has really ended.
    if (!current || held || playing === 'actions') return;
    const duration = current.getClip().duration;
    if (duration <= 0.1) return;
    const pool = clips[loopPool()] ?? {};
    if (!Object.values(pool).some(c => c !== current.getClip())) return;
    const speed = Math.max(0.01, current.timeScale || 1);
    const remaining = (duration - current.time) / speed;
    const lead = Math.min(0.6, duration * 0.25);
    if (remaining <= lead && remaining >= 0 && current.isRunning()) {
      playLoop(Math.max(0.15, Math.min(lead, remaining)));
    }
  }

  // Fallback after a loop or an action (single-clip pools, or a frame jump past the overlap window)
  // — only when the clip that finished is still the one on screen. An action gets a shorter fade
  // back, so its held last frame is not on screen for most of a second.
  mixer.addEventListener('finished', ({ action }) => {
    if (action !== current || held) return;
    playLoop(playing === 'actions' ? 0.3 : 0.6);
  });

  return {
    get clip() { return current?.getClip() ?? null; },
    get acting() { return playing === 'actions'; },
    get held() { return held; },
    get playing() { return playing; },
    tick,
    // Switch to another loop pool, but let an action -- or a cover she is holding -- finish first.
    want(pool) {
      wanted = pool;
      if (!held && playing !== 'actions' && playing !== loopPool()) playLoop();
    },
    // `hold` plays it once and stays at its last frame (clampWhenFinished), so a cover is a posture
    // she keeps rather than a gesture that ends by itself.
    act(clip, hold = false) {
      play(clip, Math.min(0.35, Math.max(0.15, clip.duration * 0.25)));
      playing = hold ? 'cover' : 'actions';
      held = hold;
    },
    // Let go of one held that way: back to the loop her state asks for.
    release() {
      if (!held) return;
      held = false;
      playLoop();
    },
  };
}
