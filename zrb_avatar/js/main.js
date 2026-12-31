// The page: loads the model and its clips, wires the server's events to her, and draws her.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';
import { VRMAnimationLoaderPlugin } from '@pixiv/three-vrm-animation';
import { loadAnimations, clipsFor, clipByName } from './clips.js';
import { createMotion } from './motion.js';
import { measureReach, createFraming } from './framing.js';
import { createExpression } from './expression.js';
import { createView } from './view.js';
import { createBlush } from './blush.js';
import { createPose } from './pose.js';
import { createAlive } from './alive.js';
import { createDesktop } from './desktop.js';
import { createAudio } from './audio.js';
import { createCamera } from './camera.js';
import { createTyped } from './typed.js';
import { createHistory } from './history.js';
import { createWakeLock } from './wake.js';
import { loadCovers, loadVRM } from './loader.js';
import { createChoice } from './choice.js';
import { createHud } from './hud.js';
import {
  HANDS_FREE, LISTEN_OFF, TALK_START_SECONDS, TALK_STOP_SECONDS, describeTalkButton,
  shouldListenOnItsOwn, talkAction,
} from './listen_mode.js';
import { createSpeechHold } from './speech_hold.js';

// state -> glow colour
const LOOK = { idle: '#33ccff88', thinking: '#a6f', tool: '#3f9', attention: '#f46', permission: '#f22', speaking: '#6ef' };
const params = new URLSearchParams(location.search);
// How the server says to draw her, written into this page's meta by face/http.py. A value in the
// URL still wins, so one window can be tried lighter than the rest of the machine.
const RENDER = (() => {
  try {
    return JSON.parse(document.querySelector('meta[name="face-render"]')?.content || '{}');
  } catch {
    return {};
  }
})();
const setting = (name, fallback) => {
  const asked = params.get(name) ?? RENDER[name];
  if (asked === undefined || asked === null || asked === '') return fallback;
  const value = Number(asked);
  return Number.isFinite(value) ? value : fallback;
};
const FIXED_FPS = Number(params.get('fps')) || 0; // a URL-only pin, for trying one window lighter
const IDLE_FPS = setting('idle_fps', 30);
const ACTIVE_FPS = setting('active_fps', 60);
const SHARPNESS = Math.max(1, Math.min(3, setting('sharpness', 2) || 2));
if (params.has('app')) document.documentElement.classList.add('app');
const statusEl = document.getElementById('status');
let frame = () => {};
let renderer;

// Failure recovery counters (retried twice before latching error).
const BOOT_FAILURES = 'zrb-avatar-boot-failures';
const CONTEXT_FAILURES = 'zrb-avatar-context-failures';
const LOAD_FAILURES = 'zrb-avatar-load-failures';
const STABLE_MS = 60000;
const RETRY_MS = 3000;
let failure = null;
let loading = null;
let loadError = null;
let events = null;

function setStatusLine(text, isError = false) {
  if (failure) return;
  if (loadError && !isError) return;
  if (isError) loadError = text;
  statusEl.textContent = text;
  statusEl.classList.toggle('error', !!isError);
}

function reasonOf(error) { return error?.message || String(error); }

function giveUp(said, failuresIn) {
  failure = said;
  frame = () => {};
  renderer?.setAnimationLoop(null);
  events?.close();
  const failures = Number(sessionStorage.getItem(failuresIn) || '0');
  const retry = failures < 2;
  statusEl.textContent = `${said}${retry ? ' — reloading' : ' — reload the page to try again'}`;
  statusEl.classList.add('error');
  if (!retry) return;
  sessionStorage.setItem(failuresIn, String(failures + 1));
  setTimeout(() => location.reload(), RETRY_MS);
}

try {
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
} catch (error) {
  giveUp(`can't draw the avatar: ${error?.message || 'no WebGL context'}`, BOOT_FAILURES);
  throw error;
}
document.body.prepend(renderer.domElement);
renderer.domElement.addEventListener('webglcontextlost', event => {
  event.preventDefault();
  giveUp("can't draw the avatar: the graphics context was lost", CONTEXT_FAILURES);
});

const desktop = createDesktop(renderer, window.faceApp);
const scene = new THREE.Scene();
const light = new THREE.DirectionalLight(0xffffff, Math.PI);
light.position.set(0, 1, 1);
scene.add(light);
const camera = new THREE.PerspectiveCamera(20, 1, 0.1, 20);

function freeHeight() {
  return Math.max(120, innerHeight);
}

function resize() {
  renderer.setPixelRatio(Math.min(devicePixelRatio, SHARPNESS));
  renderer.setSize(innerWidth, freeHeight());
  frame();
}
const viewport = () => [innerWidth, freeHeight()];
addEventListener('resize', resize);
resize();

const loader = new GLTFLoader();
loader.register(parser => new VRMLoaderPlugin(parser));
loader.register(parser => new VRMAnimationLoaderPlugin(parser));
const animations = loadAnimations(loader);

const wake = createWakeLock();

function withParams() { return `?${params}`.replace(/=(?=&|$)/g, ''); }

// Persistent session state across model swaps.
let state = 'idle', music = false, shy = false;
// What zrb last said she is doing. While she speaks, `state` is 'speaking' whatever zrb says, so the
// speaking clips play through the reply; when she stops, she goes back to this.
let reported = 'idle';
const speech = createSpeechHold();
let autonomy = { dance: false, blush: true, emotion: true, greeting: true };
let her = null;
const viewRun = Math.random().toString(36).slice(2);
let viewSeq = 0;
const pageId = viewRun;

function reportView(seen, extra = {}) {
  fetch('event', {
    method: 'POST',
    body: JSON.stringify({ type: 'view', ...seen, ...extra, run: viewRun, seq: ++viewSeq }),
  }).catch(() => {});
}

const followState = () => her?.motion.want(state === 'idle' && music && autonomy.dance ? 'dance' : state);

// Controls row & HUD elements.
const talkButton = document.getElementById('talk');
const talkLabel = document.getElementById('talk-label');
const voiceButton = document.getElementById('voice');
const voiceLabel = document.getElementById('voice-label');
const voiceIcon = document.querySelector('#voice .icon');
const lensButton = document.getElementById('lens');
const lensLabel = document.getElementById('lens-label');
const litButton = document.getElementById('lit');
const litLabel = document.getElementById('lit-label');
const litIcon = document.querySelector('#lit .icon');
const stateLabel = document.getElementById('state');
const controlsRow = document.getElementById('controls');

const choicePanel = document.getElementById('choice');

const hud = createHud({
  subtitleEl: document.getElementById('subtitle'),
  stateLabel,
  controlsRow,
  choicePanel,
  camera,
  freeHeight,
  getHer: () => her,
  getState: () => state,
  hasError: () => Boolean(failure || loadError),
});

const historySheet = createHistory({
  section: document.getElementById('history'),
  handle: document.getElementById('history-handle'),
  log: document.getElementById('history-log'),
  newer: document.getElementById('history-new'),
});

const choice = createChoice({
  panel: choicePanel,
  header: document.getElementById('choice-header'),
  context: document.getElementById('choice-context'),
  question: document.getElementById('choice-question'),
  options: document.getElementById('choice-options'),
  count: document.getElementById('choice-count'),
  onError: error => setStatusLine(`can't answer: ${reasonOf(error)}`),
  onToggle: open => {
    if (open) hud.placeChoice();
    desktop.sync();
  },
});

function setState(value) {
  if (value === 'idle' && (state === 'thinking' || state === 'tool')) her?.expression.smileSoon();
  state = LOOK[value] ? value : 'idle';
  wake.holdAwake('voice', state === 'speaking');
  document.documentElement.style.setProperty('--glow', LOOK[state]);
  if (!loading && !loadError) { setStatusLine(state); hud.sayState(); }
  followState();
}

let reach = { remote: false, listening: false, name: '', mode: '', talk: '' };
let ownAudio = {
  mic: false, starting: false, needsTap: false, ears: false, elsewhere: false, blocked: false, error: '',
};
// The tap whose recording this page asked zrb for: its id, sent with the recording command's `start`
// and `stop`, and whether zrb has started reading for it. `null` while the microphone feeds a
// recording the page only joined, or none. Its `stop` is safe at any moment: one that reaches zrb
// before the `start` makes that start do nothing, so the two may arrive in either order.
let ownTap = null;
let tapCount = 0;
// A tap whose recording zrb has not started reading yet. Until it does, "zrb is not reading" is the
// tap on its way, not a recording that ended, so it does not close the microphone. A start zrb
// refused never reports `listening`, and the timeout closes the microphone.
let talkPending = null;
let stopCheck = null;
const audio = createAudio({
  page: pageId,
  onState: now => {
    ownAudio = now;
    wake.holdAwake('mic', !!(now.mic || now.starting));
    setStatusLine(ownAudio.error || state, !!ownAudio.error);
    paintButtons();
    listenOnItsOwn();
  },
});

// Hands-free: the page opens its microphone whenever zrb reads it, with no tap.
function listenOnItsOwn() {
  if (shouldListenOnItsOwn(reach, ownAudio)) audio.startMic();
}

function endTalkPending() {
  clearTimeout(talkPending);
  talkPending = null;
}

// `keepalive` lets the command outlive the page, for the stop sent as it goes away.
function sendTalkCommand(action, tap, { keepalive = false } = {}) {
  return fetch('/text', {
    method: 'POST',
    body: `${reach.talk} ${action} ${tap}`,
    headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    keepalive,
  }).then(response => {
    if (!response.ok) throw new Error(`the server said ${response.status}`);
  });
}

// Send the stop of the tap this page asked a recording for, if there is one.
function endOwnTap({ keepalive = false } = {}) {
  clearTimeout(stopCheck);
  stopCheck = null;
  const tap = ownTap;
  ownTap = null;
  if (tap && reach.talk) sendTalkCommand('stop', tap.id, { keepalive }).catch(() => {});
}

// The page stopped sending a recording. The closing silence ends zrb's recording at its pause; if
// the tap's recording still stands `TALK_STOP_SECONDS` later — nothing was said, a longer
// `LLM_DICTATION_SILENCE`, or a start that has not landed yet — its stop ends it.
function stopOwnRecording() {
  endTalkPending();
  audio.stopMic();
  if (!ownTap) return;
  clearTimeout(stopCheck);
  stopCheck = setTimeout(() => {
    stopCheck = null;
    if (!ownAudio.mic && !ownAudio.starting) endOwnTap();
  }, TALK_STOP_SECONDS * 1000);
}

// On demand: zrb's recording command and the microphone, in one press. The audio sent before zrb
// starts reading waits on the server for it, so the first word is not lost to the hand-over.
async function talk() {
  clearTimeout(stopCheck);
  stopCheck = null;
  const tap = { id: `${pageId}-${++tapCount}`, isStarted: false };
  ownTap = tap;
  audio.startMic();
  endTalkPending();
  talkPending = setTimeout(() => {
    talkPending = null;
    stopOwnRecording();
    setStatusLine(`${reach.name || 'zrb'} didn't start listening`, true);
  }, TALK_START_SECONDS * 1000);
  try {
    await sendTalkCommand('start', tap.id);
  } catch (e) {
    if (ownTap !== tap) return;
    ownTap = null;
    endTalkPending();
    audio.stopMic();
    setStatusLine(`can't start talking: ${e.message || e}`, true);
  }
}

function onTalkPress() {
  const action = talkAction(reach, ownAudio);
  if (action === 'start') audio.startMic();
  else if (action === 'stop') {
    endTalkPending();
    stopOwnRecording();
  } else if (action === 'talk') talk();
}
window.audio = audio;

function paintButtons() {
  const voiceError = ownAudio.error?.startsWith('speaker') ? ownAudio.error : '';
  if (talkButton) {
    const talk = describeTalkButton(reach, ownAudio);
    talkButton.disabled = talk.disabled;
    talkButton.classList.toggle('on', !!(ownAudio.mic || ownAudio.starting));
    talkLabel.textContent = talk.label;
    talkButton.setAttribute('aria-label', talk.label);
  }
  if (voiceButton) {
    const sounding = !!ownAudio.ears && !ownAudio.blocked;
    voiceButton.disabled = !reach.remote;
    voiceButton.classList.toggle('on', sounding);
    voiceIcon.textContent = sounding ? '🔊' : '🔇';
    voiceLabel.textContent = voiceError ? 'refused'
      : ownAudio.blocked ? 'tap for speaker'
      : ownAudio.elsewhere ? 'speaker elsewhere'
      : sounding ? 'speaker on' : 'speaker off';
  }
  if (lensButton) {
    lensButton.disabled = !reach.remote;
  }
  if (litButton) {
    const wantsLit = wake.wantsLit;
    litButton.classList.toggle('on', wantsLit);
    litIcon.textContent = wantsLit ? '💡' : '🌙';
    litLabel.textContent = wantsLit ? 'stays lit' : 'screen dims';
    litButton.setAttribute('aria-label', wantsLit ? 'stays lit' : 'screen dims');
  }
}
paintButtons();

const CAMERA_KEY = 'zrb-avatar.camera';
function cameraWasReleased() {
  try { return localStorage.getItem(CAMERA_KEY) === '0'; } catch { return false; }
}
function rememberCamera(on) {
  try { localStorage.setItem(CAMERA_KEY, on ? '1' : '0'); } catch {}
}

const pageCamera = createCamera({
  page: pageId,
  onState: ({ names, error }) => {
    if (!error && loading) return;
    setStatusLine(error || (names.length ? `camera: ${names.join(', ')}` : state), !!error);
    if (lensButton) {
      lensLabel.textContent = error ? 'refused' : names.length ? 'camera on' : 'camera off';
      lensButton.classList.toggle('on', !error && names.length > 0);
    }
  },
});
if (cameraWasReleased()) {
  if (lensLabel) lensLabel.textContent = 'camera off';
} else {
  pageCamera.publish();
}
window.pageCamera = pageCamera;

const typedForm = document.getElementById('say');
const typedInput = document.getElementById('typed');
const typed = typedForm && typedInput ? createTyped(typedForm, typedInput, {
  onError: error => setStatusLine(error || state, !!error),
}) : null;
window.typed = typed;

// Model lifecycle & hot-swapping.
let showing = 0;

async function show(name) {
  const ticket = ++showing;
  loading = name;
  try {
    const shown = await showModel(name, ticket);
    if (ticket === showing) {
      loadError = null;
      setStatusLine(state);
    }
    return shown;
  } catch (error) {
    if (ticket === showing) {
      loadError = `can't load ${name}.vrm: ${reasonOf(error)}`;
      setStatusLine(loadError, true);
    }
    throw error;
  } finally {
    if (ticket === showing) loading = null;
  }
}

async function showModel(name, ticket) {
  const [vrm, covers] = await Promise.all([
    loadVRM(name, { loader, holdAwake: wake.holdAwake, setStatusLine }),
    loadCovers(name),
  ]);
  const stale = () => { VRMUtils.deepDispose(vrm.scene); return null; };
  if (ticket !== showing) return stale();
  VRMUtils.rotateVRM0(vrm);
  VRMUtils.removeUnnecessaryVertices(vrm.scene);
  VRMUtils.removeUnnecessaryJoints(vrm.scene);
  const blush = createBlush(vrm), pose = createPose(vrm), alive = createAlive(vrm);
  const view = createView(vrm, camera, seen => {
    if (seen.shy && !shy && autonomy.blush) her?.expression.show('surprised');
    shy = seen.shy;
    her?.blush.set(shy && autonomy.blush);
    reportView(seen);
  }, covers);
  const mixer = new THREE.AnimationMixer(vrm.scene);
  setStatusLine('loading the animations…');
  const { clips, clipName } = clipsFor(await animations, vrm);
  if (ticket !== showing) return stale();
  const unmirrored = Object.values(clips).flatMap(Object.values).filter(c => !clipName.get(c).endsWith('-mirror'));
  const framing = createFraming(camera, measureReach(vrm, mixer, unmirrored), window.faceApp?.resize, viewport);

  if (her) {
    her.view.dispose();
    scene.remove(her.vrm.scene);
    her.expression.dispose();
    her.mixer.stopAllAction();
    VRMUtils.deepDispose(her.vrm.scene);
  }
  scene.add(vrm.scene);
  her = {
    name, vrm, mixer, clips, clipName, blush, pose, alive, view, framing,
    motion: createMotion(mixer, clips), expression: createExpression(vrm, camera, scene),
  };
  blush.set(shy && autonomy.blush);
  window.face = { vrm, scene, renderer, camera, mixer, clips, THREE, her };
  frame = framing.frame;
  frame();
  const restored = view.restored();
  if (restored) reportView(restored, { replay: true });
  params.set('model', name);
  history.replaceState(null, '', withParams());
  setState(state);
  sessionStorage.removeItem(BOOT_FAILURES);
  sessionStorage.removeItem(LOAD_FAILURES);
  setTimeout(() => sessionStorage.removeItem(CONTEXT_FAILURES), STABLE_MS);
  connect(name);
  return her;
}

const asked = params.get('model');
const chosen = await fetch('model').then(r => r.json()).then(m => m.chosen).catch(() => null);
const model = asked || chosen || (await fetch('models').then(r => r.json()).catch(() => []))[0];
try {
  if (!model) throw new Error('no .vrm in the models folder');
  await show(model);
} catch (error) {
  giveUp(`can't load ${model ? `${model}.vrm` : 'the avatar'}: ${reasonOf(error)}`, LOAD_FAILURES);
  throw error;
}

// Keyboard, pointer, and control interactions.
addEventListener('keydown', e => {
  const target = e.target;
  if (!(target instanceof Element) || !target.closest('input, textarea')) return;
  if (e.key === 'Enter') return;
  e.stopImmediatePropagation();
}, true);
addEventListener('keydown', e => { her.framing.onKey(e); her.view.notice(); });
addEventListener('keydown', e => {
  if (e.key !== 'm' || e.repeat) return;
  if (audio.listening || audio.hearing) return audio.stop();
  if (!reach.remote || !reach.listening) return;
  audio.startEars();
  audio.startMic();
});
// A page going away cannot wait `TALK_STOP_SECONDS` to check on a recording it asked for, so it
// sends the tap's stop now, without the closing silence. zrb keeps what it heard.
addEventListener('pagehide', () => {
  endTalkPending();
  if (ownTap) {
    audio.stopMic({ closing: false });
    endOwnTap({ keepalive: true });
  }
  audio.stop();
});

if (talkButton) {
  talkButton.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    e.preventDefault();
    onTalkPress();
  });
  // A press is held only while the window is: leaving it closes a recording. Hands-free is not a
  // press, so clicking back into the terminal leaves her listening.
  addEventListener('blur', () => {
    const isMicOn = audio.listening || ownAudio.starting || !!talkPending;
    if (isMicOn && reach.mode !== HANDS_FREE) stopOwnRecording();
  });
}
desktop.watch(document.querySelectorAll('#choice, #controls button, #keys textarea'));
// The app tells the page where the cursor is when the window itself hears nothing of it: the moves it
// forwards to a window that ignores the mouse stop arriving on some builds, and then she cannot be
// clicked or dragged. A browser has no bridge, and needs none (zrb_avatar/js/desktop.js `track`).
window.faceApp?.onCursor?.(point => desktop.track(point));

addEventListener('keydown', e => {
  if (e.key !== 'c' || e.repeat) return;
  if (!reach.remote) return;
  rememberCamera(true);
  pageCamera.ask();
});
if (lensButton) {
  lensButton.addEventListener('click', () => {
    if (!pageCamera.names.length) {
      rememberCamera(true);
      return pageCamera.ask();
    }
    rememberCamera(false);
    return pageCamera.release();
  });
}
if (voiceButton) {
  voiceButton.addEventListener('click', () =>
    (audio.hearing && !audio.blocked ? audio.stopEars() : audio.startEars()));
}
if (litButton) {
  litButton.addEventListener('click', () => {
    wake.toggleLit();
    paintButtons();
  });
}

addEventListener('wheel', e => {
  if (e.target instanceof Element && e.target.closest('#choice, #history-log')) return;
  e.preventDefault(); her.framing.onWheel(e); her.view.notice();
}, { passive: false });
const canvasEl = renderer.domElement;
canvasEl.addEventListener('pointerdown', e => {
  if (desktop.takes(e)) return;
  her.framing.onPointerDown(e); her.view.notice();
});
addEventListener('pointermove', e => {
  if (her.framing.onPointerMove(e)) her.view.notice();
});
addEventListener('pointerup', e => her.framing.onPointerUp(e));
addEventListener('pointercancel', e => her.framing.onPointerUp(e));

function snapshot(id) {
  renderer.render(scene, camera);
  const src = renderer.domElement, fit = Math.min(1, 768 / Math.max(src.width, src.height));
  const shot = Object.assign(document.createElement('canvas'), {
    width: Math.round(src.width * fit),
    height: Math.round(src.height * fit),
  });
  const g = shot.getContext('2d');
  g.fillStyle = '#1b1d24';
  g.fillRect(0, 0, shot.width, shot.height);
  g.drawImage(src, 0, 0, shot.width, shot.height);
  const about = {
    model: her.name, state, music, playing: her.clipName.get(her.motion.clip) ?? null,
    emotion: her.expression.emotion, speaking: her.expression.speaking, view: her.view.read(),
  };
  fetch(`snapshot?id=${encodeURIComponent(id)}`, {
    method: 'POST',
    body: JSON.stringify({ image: shot.toDataURL('image/png'), about }),
  }).catch(() => {});
}

function coverWith(pool) {
  if (!her) return;
  if (!pool) return her.motion.release();
  const clip = clipByName(her.clips, pool) ?? (pool === 'cover/all' ? null : clipByName(her.clips, 'cover/all'));
  if (clip) her.motion.act(clip, true); else her.motion.release();
}

// SSE event handling.
function onEvent({ data }) {
  const msg = JSON.parse(data);
  if (msg.type === 'state') {
    if (msg.value === 'thinking' && state !== 'tool') {
      her.expression.hush();
      speech.end();
    }
    reported = LOOK[msg.value] ? msg.value : 'idle';
    if (state !== 'speaking') setState(reported);
    if (msg.value === 'idle') hud.setStatus('');
  } else if (msg.type === 'mouth') {
    her.expression.speak(msg.values, msg.step);
  } else if (msg.type === 'subtitle') {
    hud.showSubtitle(msg);
  } else if (msg.type === 'status') {
    hud.setStatus(msg.text);
  } else if (msg.type === 'history') {
    historySheet.showHistory(Array.isArray(msg.messages) ? msg.messages : []);
  } else if (msg.type === 'message') {
    historySheet.addTurn(msg);
  } else if (msg.type === 'choice') {
    choice.show(msg);
  } else if (msg.type === 'action') {
    const clip = clipByName(her.clips, msg.value);
    if (clip) her.motion.act(clip);
  } else if (msg.type === 'model' && typeof msg.value === 'string' && msg.value !== her.name) {
    fetch('models').then(r => r.json())
      .then(names => {
        if (!names.includes(msg.value)) return;
        show(msg.value).catch(() => {});
      })
      .catch(() => {});
  } else if (msg.type === 'pose') {
    msg.release ? her.pose.release() : her.pose.set(msg);
    if (msg.nonce && !msg.release) {
      fetch('event', {
        method: 'POST',
        body: JSON.stringify({
          type: 'posed', nonce: msg.nonce, model: her.name, took: her.pose.took ?? {},
        }),
      }).catch(() => {});
    }
  } else if (msg.type === 'cover') {
    coverWith(msg.pool);
  } else if (msg.type === 'blink') {
    her.expression.blinkNow(msg.eyes, msg.seconds);
  } else if (msg.type === 'music') {
    music = !!msg.value;
    followState();
  } else if (msg.type === 'snapshot') {
    snapshot(msg.id);
  } else if (msg.type === 'frame') {
    pageCamera.answer(msg.id, msg.device);
  } else if (msg.type === 'autonomy') {
    autonomy = { ...autonomy, ...msg.value };
    her?.blush.set(shy && autonomy.blush);
    followState();
  } else if (msg.type === 'speaker') {
    audio.speakerIs(typeof msg.page === 'string' ? msg.page : '');
  } else if (msg.type === 'voice') {
    const wasListening = reach.listening;
    reach = {
      remote: !!msg.remote,
      listening: !!msg.listening,
      name: typeof msg.name === 'string' ? msg.name : '',
      mode: typeof msg.mode === 'string' ? msg.mode : '',
      talk: typeof msg.talk === 'string' ? msg.talk : '',
    };
    if (reach.listening && !wasListening && ownTap) {
      endTalkPending(); // the tap's recording started
      ownTap.isStarted = true;
    }
    // Dictation switched off can be said before zrb's reader has closed: nothing may be sent then.
    const isOff = reach.mode === LISTEN_OFF;
    if ((!reach.listening && ownTap?.isStarted) || isOff) {
      ownTap = null; // zrb's recording ended; there is nothing of ours left to stop
      clearTimeout(stopCheck);
      stopCheck = null;
    }
    if (isOff) {
      endTalkPending();
      if (audio.listening || ownAudio.starting) audio.stopMic();
    }
    if (!reach.remote && audio.hearing) audio.stopEars();
    if (!reach.listening && !talkPending && (audio.listening || ownAudio.starting)) audio.stopMic();
    if (!reach.remote && pageCamera.names.length) pageCamera.release();
    paintButtons();
    listenOnItsOwn();
  } else if (msg.type === 'emotion' && msg.source !== 'user' && autonomy.emotion) {
    her.expression.show(msg.value, msg.strength);
    if (her.clips.actions?.[msg.value] && !her.motion.acting) her.motion.act(clipByName(her.clips, msg.value));
  }
}

function connect(name) {
  events?.close();
  let lost = false;
  events = new EventSource(`events?model=${encodeURIComponent(name)}&page=${encodeURIComponent(pageId)}`);
  events.onmessage = onEvent;
  events.onerror = () => { lost = true; setStatusLine('disconnected'); };
  events.onopen = () => { if (lost) location.reload(); };
}

// Adaptive-FPS render loop.
const LOOK_AWAY_ACTIONS = /(?:^|\/)(?:Death|Roll|HitHead|HitChest|PlantSeed|PickUpTable)(?:-mirror)?$/;
const CLOSE_EYES_ACTIONS = /(?:^|\/)Death(?:-mirror)?$/;
const MAX_STEP = 0.05;

const clock = new THREE.Clock();
let dt = 0;
renderer.setAnimationLoop(() => {
  dt += clock.getDelta();
  const { vrm, mixer, motion, expression, pose, alive, blush, clipName } = her;
  const active = expression.speaking || motion.acting || pose.moving
    || state === 'speaking' || motion.playing === 'dance';
  const fps = FIXED_FPS || (active ? ACTIVE_FPS : IDLE_FPS);
  if (dt < 0.9 / fps) return;
  const step = Math.min(dt, MAX_STEP);
  dt = 0;
  const isSpeaking = speech.isSpeaking(clock.elapsedTime, expression.speaking);
  if (isSpeaking && state !== 'speaking') setState('speaking');
  if (!isSpeaking && state === 'speaking') setState(reported);
  if (!expression.speaking) hud.speechEnded();
  motion.tick();
  const aliveIntensity = motion.held ? 1
    : (motion.acting || motion.playing === 'dance') ? 0.15
    : pose.active ? 0.75 : 0.5;
  const playingName = clipName.get(motion.clip) ?? '';
  const hint = pose.hint;
  if (motion.acting && LOOK_AWAY_ACTIONS.test(playingName)) {
    hint.look = Math.min(hint.look, 0.15);
    if (CLOSE_EYES_ACTIONS.test(playingName)) hint.closeEyes = true;
  } else if (motion.held) {
    hint.look = Math.min(hint.look, 0.6);
  }
  expression.pose(step, state, () => {
    mixer.update(step);
    alive.apply(step, aliveIntensity);
    pose.apply(step);
  }, hint);
  vrm.update(step);
  blush.update(step);
  renderer.render(scene, camera);
  desktop.drawn();
  hud.placeControls();
  expression.undo();
  pose.undo();
  alive.undo();
});
