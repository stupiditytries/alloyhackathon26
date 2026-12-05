import test from 'node:test';
import assert from 'node:assert/strict';
import { scenarios, simulate } from '../web/public/search-rescue/mission.mjs';

const stepLength = (a, b, width) =>
  Math.abs((a % width) - (b % width)) + Math.abs(Math.floor(a / width) - Math.floor(b / width));

// Repeated relaxation on the observed cells gives an independent minimum-time oracle.
function minimumTime(known, width, base, target, delay) {
  const times = Array(known.length).fill(Infinity);
  times[base] = 0;
  let changed;
  do {
    changed = false;
    for (let i = 0; i < known.length; i++) {
      if (!Number.isFinite(times[i])) continue;
      for (const j of [i - width, i + width, i - 1, i + 1]) {
        if (!['.', '~'].includes(known[j]) || stepLength(i, j, width) !== 1) continue;
        const time = times[i] + 1 + (known[j] === '~' ? delay : 0);
        if (time < times[j]) {
          times[j] = time;
          changed = true;
        }
      }
    }
  } while (changed);
  return times[target];
}

for (const scenario of scenarios.slice(0, 2)) {
  test(scenario.name + ' dispatches a minimum-time route on the scouts’ observations', () => {
    for (const delay of [0, 1, 3, 6]) {
      const { base, frames, width } = simulate(scenario.rows, delay);
      const found = frames.findIndex((frame) => frame.target !== null);
      const handoff = frames[found];
      const { plan } = handoff;
      assert.equal(handoff.phase, 'dispatch');
      assert.equal(plan.route[0], base);
      assert.equal(plan.route.at(-1), handoff.target);
      assert.equal(scenario.rows.join('')[handoff.target], 'S');
      for (const frame of frames.slice(0, found)) {
        assert.equal(frame.plan, null);
        assert.equal(frame.progress, 0);
      }
      for (const [i, cell] of plan.route.entries()) {
        assert.ok(['.', '~'].includes(handoff.known[cell]));
        if (i) assert.equal(stepLength(cell, plan.route[i - 1], width), 1);
      }
      assert.equal(plan.time, minimumTime(handoff.known, width, base, handoff.target, delay));
      assert.equal(plan.shortest.length - 1, minimumTime(handoff.known, width, base, handoff.target, 0));
      assert.equal(frames.length - 1 - found, plan.time);
      assert.equal(frames.at(-1).phase, 'arrived');
      assert.equal(frames.at(-1).progress, plan.route.length - 1);
    }
  });
}

test('dust changes the default flight path and replay duration, leaving scout observations identical', () => {
  const clear = simulate(scenarios[0].rows, 0).frames;
  const dusty = simulate(scenarios[0].rows, 3).frames;
  const found = clear.findIndex((frame) => frame.phase === 'dispatch');
  assert.deepEqual(clear.slice(0, found), dusty.slice(0, found));
  assert.equal(clear[found].known, dusty[found].known);
  const plan = dusty[found].plan;
  assert.ok(plan.route.length > clear[found].plan.route.length);
  assert.ok(plan.time < plan.shortestTime);
  assert.deepEqual([plan.time, plan.shortestTime], [34, 59]);
  assert.ok(dusty.some((frame) => !Number.isInteger(frame.progress)));
});

test('scouts travel through known terrain and share a monotonically growing map', () => {
  const { frames, width } = simulate(scenarios[0].rows);
  for (let t = 1; t < frames.length; t++) {
    const prev = frames[t - 1];
    const frame = frames[t];
    for (const [i, cell] of frame.scouts.entries()) {
      assert.ok(stepLength(prev.scouts[i], cell, width) <= 1);
      assert.ok(['.', '~'].includes(prev.known[cell]));
    }
    for (const [cell, tile] of [...prev.known].entries()) {
      if (tile !== '?') assert.equal(tile, frame.known[cell]);
    }
  }
  assert.ok(frames.some((frame) => new Set(frame.scouts).size === 3));
});

test('a survivor behind a sealed wall remains unseen and the lead stays at base', () => {
  const { frames } = simulate(scenarios[2].rows);
  assert.equal(frames.at(-1).phase, 'exhausted');
  assert.ok(frames.every((f) => f.target === null && f.plan === null && f.progress === 0));
  assert.deepEqual(simulate(['B#S~.']).frames, simulate(['B#.~S']).frames);
});

test('the first observation can dispatch a rescue immediately', () => {
  const { frames } = simulate(['B~S'], 3);
  assert.equal(frames[0].target, null);
  assert.equal(frames[1].phase, 'dispatch');
  assert.equal(frames[1].plan.time, 5);
  assert.equal(frames.at(-1).phase, 'arrived');
});
