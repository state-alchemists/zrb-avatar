import test from 'node:test';
import assert from 'node:assert/strict';

import { POSES, HANDS, GESTURES, RANGE } from '../../zrb_avatar/js/pose_vocab.js';
import { clamp, clampedPose, lookFactorOf, nums, springStep, vrmAxisSign } from '../../zrb_avatar/js/pose_math.js';
import { RATE, samples } from '../../zrb_avatar/js/audio_worklets.js';
import { renderMarkdown, toolLine } from '../../zrb_avatar/js/history.js';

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
});
