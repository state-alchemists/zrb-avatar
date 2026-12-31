import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

import { POSES, HANDS, GESTURES, RANGE } from '../../zrb_avatar/js/pose_vocab.js';
import { clamp, clampedPose, lookFactorOf, nums, springStep, vrmAxisSign } from '../../zrb_avatar/js/pose_math.js';
import { RATE, samples } from '../../zrb_avatar/js/audio_worklets.js';
import { renderInlineMarkdown, renderMarkdown, toolLine } from '../../zrb_avatar/js/history.js';
import { createChoice } from '../../zrb_avatar/js/choice.js';
import { createDesktop } from '../../zrb_avatar/js/desktop.js';
import {
  HANDS_FREE, LISTEN_OFF, ON_DEMAND, describeTalkButton, shouldListenOnItsOwn, talkAction,
} from '../../zrb_avatar/js/listen_mode.js';
import { createSpeechHold } from '../../zrb_avatar/js/speech_hold.js';

const require = createRequire(import.meta.url);
const marked = require('../../zrb_avatar/js/marked.js');

test('pose_vocab exports consistent vocabulary keys', () => {
  assert.ok(POSES.hands.includes('chest'));
  assert.ok(POSES.gestures.includes('wave'));
  assert.equal(POSES.hands.length, Object.keys(HANDS).length);
  assert.equal(POSES.gestures.length, Object.keys(GESTURES).length);
});

test('pose_math springStep converges smoothly to target without NaN', () => {
  let x = 0, v = 0;
  for (let i = 0; i < 60; i++) {
    [x, v] = springStep(x, v, 1.0, 1 / 60, 12);
  }
  assert.ok(Math.abs(x - 1.0) < 0.01, `expected convergence near 1.0, got ${x}`);
  assert.ok(Math.abs(v) < 0.05);
});

test('pose_math clampedPose enforces RANGE limits and preserves strings', () => {
  const clamped = clampedPose({
    rightElbow: 999,
    leftShoulder: -999,
    spine: [200, -200, 100],
    leftFingers: [-0.5, 0.5, 2.0, 0, 1],
    rightHand: 'wave',
  });
  assert.equal(clamped.rightElbow, RANGE.elbow[1]);
  assert.equal(clamped.leftShoulder, RANGE.shrug[0]);
  assert.deepEqual(clamped.spine, [RANGE.spineBend[1], RANGE.spineTurn[0], RANGE.spineSide[1]]);
  assert.deepEqual(clamped.leftFingers, [0, 0.5, 1, 0, 1]);
  assert.equal(clamped.rightHand, 'wave');
});

test('pose_math vrmAxisSign and lookFactorOf', () => {
  assert.equal(vrmAxisSign({ meta: { metaVersion: '0' } }), -1);
  assert.equal(vrmAxisSign({ meta: { metaVersion: '1' } }), 1);
  assert.equal(lookFactorOf({}, { head: 'away' }), 0.15);
  assert.equal(lookFactorOf({}, { head: 'down' }), 0.4);
  assert.equal(lookFactorOf({ head: [0, 0, 0] }, {}), 1);
  assert.deepEqual(nums([1, 2], 2), [1, 2]);
  assert.equal(nums([1, NaN], 2), null);
  assert.equal(clamp(50, [0, 10]), 10);
});

test('audio_worklets samples decodes LE Int16 and preserves trailing odd byte', () => {
  assert.equal(RATE, 16000);
  // Two samples: 1 (0x01, 0x00) and -1 (0xff, 0xff), plus 1 trailing byte (0x02)
  const chunk1 = new Uint8Array([0x01, 0x00, 0xff, 0xff, 0x02]);
  const [pcm1, rest1] = samples(chunk1, new Uint8Array(0));
  assert.deepEqual(Array.from(pcm1), [1, -1]);
  assert.deepEqual(Array.from(rest1), [0x02]);

  // Next byte completes sample 0x0002 = 2
  const [pcm2, rest2] = samples(new Uint8Array([0x00]), rest1);
  assert.deepEqual(Array.from(pcm2), [2]);
  assert.equal(rest2.length, 0);
});

test('history toolLine splits a call into the tool and the words it gave', () => {
  assert.deepEqual(toolLine('Bash · Check status of PRs 1198 and 1199'), {
    name: 'Bash',
    said: 'Check status of PRs 1198 and 1199',
  });
  // A call that said nothing about itself is its name, and only its name.
  assert.deepEqual(toolLine('Read'), { name: 'Read', said: '' });
  // Only the first middot is the separator: a tool's own words may carry one.
  assert.deepEqual(toolLine('Grep · a · b'), { name: 'Grep', said: 'a · b' });
});

test('history renderMarkdown escapes HTML safely when marked/DOMPurify are absent', () => {
  assert.equal(renderMarkdown('<script>alert(1)</script>'), '<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>');
  assert.equal(renderInlineMarkdown('<b>hi</b>'), '&lt;b&gt;hi&lt;/b&gt;');
});

function makeFakeNode(tag = 'div') {
  const listeners = new Map();
  let text = '';
  const node = {
    tagName: tag.toUpperCase(),
    hidden: false,
    isConnected: true,
    className: '',
    type: '',
    innerHTML: '',
    children: [],
    rect: { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 },
    get textContent() {
      return text;
    },
    set textContent(value) {
      text = String(value ?? '');
      this.children = [];
    },
    getBoundingClientRect() {
      return this.hidden ? { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 } : this.rect;
    },
    append(...items) {
      for (const item of items) {
        if (typeof item === 'string') {
          text += item;
        } else {
          item.parentNode = this;
          this.children.push(item);
        }
      }
    },
    contains(other) {
      for (let cur = other; cur; cur = cur.parentNode) {
        if (cur === this) return true;
      }
      return false;
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    dispatch(type, event = {}) {
      for (const fn of listeners.get(type) ?? []) fn(event);
    },
    querySelectorAll() {
      return [];
    },
  };
  return node;
}

test('choice renders GFM markdown tables in context/question, inline markdown in description, and posts raw label on click', async () => {
  const savedMarked = globalThis.marked;
  const savedPurify = globalThis.DOMPurify;
  const savedDocument = globalThis.document;
  const savedFetch = globalThis.fetch;

  const sanitizeCalls = [];
  globalThis.marked = marked;
  globalThis.DOMPurify = {
    sanitize(html, opts) {
      sanitizeCalls.push(opts ?? null);
      return html;
    },
  };
  globalThis.document = {
    createElement(tag) {
      const node = makeFakeNode(tag);
      if (tag === 'template') {
        node.content = { querySelectorAll: () => [] };
      }
      return node;
    },
  };

  const posted = [];
  globalThis.fetch = async (url, init) => {
    posted.push({ url, body: JSON.parse(init.body) });
    return { ok: true, status: 204 };
  };

  try {
    const panel = makeFakeNode('section');
    panel.hidden = true;
    const header = makeFakeNode('p');
    const context = makeFakeNode('div');
    const question = makeFakeNode('div');
    const options = makeFakeNode('span');
    const count = makeFakeNode('p');
    const toggled = [];

    const choice = createChoice({
      panel,
      header,
      context,
      question,
      options,
      count,
      onToggle: open => toggled.push(open),
    });

    choice.show({
      id: 'q1',
      header: 'layout',
      context: 'Measured:\n\n| arrangement | size |\n|---|---|\n| column | 2,200 x 4,728 |',
      question: 'Which **shape** do you want?',
      options: [
        { label: 'Two rows of four', description: 'Use `7,557 x 1,428` **compact** layout' },
      ],
      index: 1,
      total: 1,
    });

    assert.equal(panel.hidden, false);
    assert.deepEqual(toggled, [true]);
    assert.match(context.innerHTML, /<table>[\s\S]*<th>arrangement<\/th>[\s\S]*<td>column<\/td>/);
    assert.match(question.innerHTML, /<strong>shape<\/strong>/);
    assert.equal(options.children.length, 1);

    const button = options.children[0];
    assert.equal(button.textContent, 'Two rows of four');
    assert.equal(button.children.length, 1);
    assert.match(button.children[0].innerHTML, /<code>7,557 x 1,428<\/code>/);
    assert.match(button.children[0].innerHTML, /<strong>compact<\/strong>/);
    // Inline description sanitizer forbids interactive tags inside <button>.
    assert.ok(sanitizeCalls.some(opts => Array.isArray(opts?.FORBID_TAGS) && opts.FORBID_TAGS.includes('a')));

    // Empty context stays empty so CSS :empty hides it.
    choice.show({
      id: 'q2',
      header: 'approval',
      context: '   ',
      question: 'Allow?',
      options: [{ label: 'Approve' }],
    });
    assert.equal(context.innerHTML, '');

    // Clicking the button hides the panel, notifies onToggle(false), and posts the raw label.
    options.children[0].dispatch('click');
    await Promise.resolve();
    assert.equal(panel.hidden, true);
    assert.equal(toggled.at(-1), false);
    assert.deepEqual(posted, [{ url: 'event', body: { type: 'answer', id: 'q2', choice: 'Approve' } }]);
  } finally {
    globalThis.marked = savedMarked;
    globalThis.DOMPurify = savedPurify;
    globalThis.document = savedDocument;
    globalThis.fetch = savedFetch;
  }
});

test('desktop watch tracks overlapping controls and syncs hover when a panel opens or hides under the pointer', () => {
  const savedAddEventListener = globalThis.addEventListener;
  const savedDocument = globalThis.document;

  const windowListeners = new Map();
  globalThis.addEventListener = (type, fn) => {
    if (!windowListeners.has(type)) windowListeners.set(type, []);
    windowListeners.get(type).push(fn);
  };
  const dispatchWindow = (type, event = {}) => {
    for (const fn of windowListeners.get(type) ?? []) fn(event);
  };
  const docNode = makeFakeNode('document');
  globalThis.document = docNode;

  try {
    const canvas = makeFakeNode('canvas');
    canvas.height = 400;
    canvas.setPointerCapture = () => {};
    let pixelAlpha = 0;
    const renderer = {
      domElement: canvas,
      getPixelRatio: () => 1,
      getContext: () => ({
        readPixels(_x, _y, _w, _h, _fmt, _type, out) {
          out[3] = pixelAlpha;
        },
      }),
    };
    const hoverCalls = [];
    const app = {
      hover: value => hoverCalls.push(value),
      drag: () => {},
    };

    const desktop = createDesktop(renderer, app);
    const choicePanel = makeFakeNode('section');
    choicePanel.hidden = true;
    choicePanel.rect = { left: 10, top: 200, right: 310, bottom: 390, width: 300, height: 190 };
    const button = makeFakeNode('button');
    button.rect = { left: 50, top: 250, right: 150, bottom: 280, width: 100, height: 30 };

    desktop.watch([choicePanel, button]);

    // Move cursor over where #choice will appear while it is still hidden.
    dispatchWindow('pointermove', { clientX: 100, clientY: 260, target: canvas });
    assert.deepEqual(hoverCalls, []);

    // Panel opens directly under the stationary cursor: sync() enables clicks immediately.
    choicePanel.hidden = false;
    desktop.sync();
    assert.deepEqual(hoverCalls, [true]);

    // Entering and leaving an overlapping watched button keeps hover active while still in #choice.
    button.dispatch('pointerenter');
    button.dispatch('pointerleave');
    assert.deepEqual(hoverCalls, [true]);

    // Even if her body pixel is behind #choice, takes() will not start a window drag over a control.
    pixelAlpha = 255;
    desktop.drawn();
    assert.equal(desktop.takes({ button: 0 }), false);

    // Panel hides after clicking an option over an overlapping control: revealed control keeps hover.
    pixelAlpha = 0;
    dispatchWindow('pointermove', { clientX: 100, clientY: 260, target: choicePanel });
    desktop.drawn();
    choicePanel.hidden = true;
    desktop.sync();
    assert.equal(hoverCalls.at(-1), true);

    // Panel opens and hides where only transparent canvas is behind it: click-through is restored.
    choicePanel.hidden = false;
    dispatchWindow('pointermove', { clientX: 250, clientY: 320, target: choicePanel });
    desktop.drawn();
    choicePanel.hidden = true;
    desktop.sync();
    assert.equal(hoverCalls.at(-1), false);
  } finally {
    globalThis.addEventListener = savedAddEventListener;
    globalThis.document = savedDocument;
  }
});

test('desktop track takes the cursor the app reports when the window hears no moves', () => {
  const savedAddEventListener = globalThis.addEventListener;
  const savedDocument = globalThis.document;

  globalThis.addEventListener = () => {};
  globalThis.document = makeFakeNode('document');

  try {
    const canvas = makeFakeNode('canvas');
    canvas.height = 400;
    let pixelAlpha = 0;
    const renderer = {
      domElement: canvas,
      getPixelRatio: () => 1,
      getContext: () => ({
        readPixels(_x, _y, _w, _h, _fmt, _type, out) {
          out[3] = pixelAlpha;
        },
      }),
    };
    const hoverCalls = [];
    const app = { hover: value => hoverCalls.push(value), drag: () => {} };
    const desktop = createDesktop(renderer, app);
    const button = makeFakeNode('button');
    button.rect = { left: 50, top: 250, right: 150, bottom: 280, width: 100, height: 30 };
    desktop.watch([button]);

    // Not one pointermove reaches this page: what it knows is what the app reported.
    desktop.track({ x: 200, y: 100 });
    desktop.drawn();
    assert.deepEqual(hoverCalls, []);

    // The same cursor, now on her: the window takes the mouse, and a press there is a drag of her.
    pixelAlpha = 255;
    desktop.track({ x: 201, y: 101 });
    desktop.drawn();
    assert.deepEqual(hoverCalls, [true]);
    assert.equal(desktop.takes({ button: 0 }), true);

    // A control at her feet takes the mouse too, and a press on it is not a drag of the window.
    pixelAlpha = 0;
    desktop.track({ x: 60, y: 260 });
    desktop.drawn();
    assert.equal(hoverCalls.at(-1), true);
    assert.equal(desktop.takes({ button: 0 }), false);

    // Leaving the window gives the mouse back to whatever is behind it.
    desktop.track(null);
    assert.equal(hoverCalls.at(-1), false);
  } finally {
    globalThis.addEventListener = savedAddEventListener;
    globalThis.document = savedDocument;
  }
});

const zrbReads = { remote: true, listening: true, name: 'Tara' };
const quietMic = { mic: false, starting: false, needsTap: false, error: '' };

test('listen_mode: hands-free listens on its own and keeps the button out of the way', () => {
  const reach = { ...zrbReads, mode: HANDS_FREE, talk: '/voice' };
  assert.equal(shouldListenOnItsOwn(reach, quietMic), true);
  assert.deepEqual(describeTalkButton(reach, { ...quietMic, mic: true }), { disabled: true, label: 'listening…' });
  assert.equal(talkAction(reach, { ...quietMic, mic: true }), 'none');
  // A speaker refusal is not a reason to stop listening.
  assert.equal(shouldListenOnItsOwn(reach, { ...quietMic, error: 'speaker refused: 409' }), true);
});

test('listen_mode: hands-free asks for the one tap a browser wants', () => {
  const reach = { ...zrbReads, mode: HANDS_FREE, talk: '/voice' };
  const own = { ...quietMic, needsTap: true };
  assert.equal(shouldListenOnItsOwn(reach, own), false);
  assert.deepEqual(describeTalkButton(reach, own), { disabled: false, label: 'tap to start listening' });
  assert.equal(talkAction(reach, own), 'start');
});

test('listen_mode: on-demand offers a tap even before zrb reads, and a tap sends the command', () => {
  const reach = { ...zrbReads, listening: false, mode: ON_DEMAND, talk: '/voice' };
  assert.equal(shouldListenOnItsOwn(reach, quietMic), false);
  assert.deepEqual(describeTalkButton(reach, quietMic), { disabled: false, label: 'tap to talk' });
  assert.equal(talkAction(reach, quietMic), 'talk');
  assert.equal(talkAction(reach, { ...quietMic, mic: true }), 'stop');
});

test('listen_mode: on-demand joins a recording already running instead of commanding it', () => {
  const reach = { ...zrbReads, listening: true, mode: ON_DEMAND, talk: '/voice' };
  assert.equal(talkAction(reach, quietMic), 'start');
});

test('listen_mode: a refused microphone in hands-free says the tap retries it', () => {
  const reach = { ...zrbReads, mode: HANDS_FREE, talk: '/voice' };
  const own = { ...quietMic, error: 'microphone: Permission denied' };
  assert.equal(shouldListenOnItsOwn(reach, own), false);
  assert.deepEqual(describeTalkButton(reach, own), { disabled: false, label: 'refused · tap to retry' });
  assert.equal(talkAction(reach, own), 'start');
});

test('listen_mode: no dictation is voice off; an older zrb keeps the plain switch', () => {
  assert.deepEqual(describeTalkButton({ ...zrbReads, mode: LISTEN_OFF }, quietMic), { disabled: true, label: 'voice off' });
  const older = { ...zrbReads, listening: false, mode: '' };
  assert.deepEqual(describeTalkButton(older, quietMic), { disabled: true, label: "Tara isn't listening" });
  assert.equal(talkAction({ ...zrbReads, mode: '' }, quietMic), 'start');
  // On-demand with no command to send falls back to the plain switch too.
  assert.equal(talkAction({ ...zrbReads, mode: ON_DEMAND, talk: '' }, quietMic), 'start');
});

test('speech_hold keeps her speaking through a gap between mouth chunks', () => {
  const speech = createSpeechHold(0.6);
  assert.equal(speech.isSpeaking(0, false), false);
  assert.equal(speech.isSpeaking(1.0, true), true);
  // The queue ran dry for a moment; the next chunk is on its way.
  assert.equal(speech.isSpeaking(1.3, false), true);
  assert.equal(speech.isSpeaking(1.4, true), true);
  // Dry for longer than the gap: she has finished.
  assert.equal(speech.isSpeaking(2.1, false), false);
});

test('speech_hold ends at once when the mouth is stopped on purpose', () => {
  const speech = createSpeechHold(0.6);
  speech.isSpeaking(1.0, true);
  speech.end();
  assert.equal(speech.isSpeaking(1.1, false), false);
});
