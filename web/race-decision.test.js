import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { COURSE, DEFAULTS, simulateSection } from './race-model.js';
import { evaluateRace, sectionSeed } from './race-decision.js';

const storm = { ...DEFAULTS, wind: 7, rain: 65, damage: 35 };
const cli = fileURLToPath(new URL('../fpv/race_sweep.mjs', import.meta.url));

// Independent straight-line rollout for each route, with no shared-prefix cache.
function checkRollouts(conditions, settings) {
  const result = evaluateRace(conditions, settings);
  const start = settings.prefix?.length ?? 0;
  for (const route of result.routes) {
    const sections = route.choices.slice(start).map((optionIndex, i) => ({
      sectionIndex: start + i, optionIndex, reached: 0, failed: 0, reasons: {},
    }));
    const times = [];
    for (let t = settings.seed; t < settings.seed + settings.trials; t++) {
      let time = 0;
      let speed = settings.entrySpeed ?? 0;
      let finished = true;
      for (const section of sections) {
        const { sectionIndex, optionIndex } = section;
        section.reached++;
        const flight = simulateSection(sectionIndex, optionIndex, conditions,
          sectionSeed(t, sectionIndex), speed, sectionIndex === start ? settings.startFraction ?? 0 : 0);
        if (!flight.finished) {
          section.failed++;
          section.reasons[flight.reason] = (section.reasons[flight.reason] ?? 0) + 1;
          finished = false;
          break;
        }
        time += flight.timeS;
        speed = flight.exitSpeed;
      }
      if (finished) times.push(time);
    }
    times.sort((a, b) => a - b);
    const left = Math.floor((times.length - 1) / 2);
    const right = Math.floor(times.length / 2);
    const median = times.length ? (times[left] + times[right]) / 2 : null;
    assert.deepEqual(route.sections, sections);
    assert.equal(route.finished, times.length);
    assert.equal(route.medianTimeS, median);
    assert.equal(route.finishProbability, times.length / settings.trials);
    assert.ok(route.interval95[0] <= route.finishProbability);
    assert.ok(route.interval95[1] >= route.finishProbability);
    for (let i = 1; i < sections.length; i++) {
      assert.equal(sections[i].reached, sections[i - 1].reached - sections[i - 1].failed);
    }
  }
  return result;
}

test('all routes share seeded draws, preserve speed and count only sections reached', () => {
  const result = checkRollouts(storm, { seed: 119, trials: 70 });
  assert.equal(new Set(result.routes.map(route => route.id)).size, 8);
  assert.deepEqual(result.routes.map(route => route.medianTimeS),
    result.routes.map(route => route.medianTimeS).sort((a, b) => a - b));
  assert.ok(result.selected.finishProbability < 0.9);
  assert.ok(result.routes.some(route => route.finished > result.selected.finished));
  assert.equal(result.selected, result.routes[0]);
});

test('the live branch is locked and elapsed distance is excluded from remaining time', () => {
  for (const startFraction of [0, 0.62]) {
    const settings = { seed: 11, trials: 23, prefix: [1], committedOption: 0, startFraction, entrySpeed: 7.4 };
    const result = checkRollouts(storm, settings);
    assert.deepEqual(result.routes.map(route => route.id).sort(), ['100', '101']);
    assert.deepEqual(result.prefix, [1]);
  }
  const fork = evaluateRace(storm, { seed: 11, trials: 23, prefix: [1, 0], entrySpeed: 6 });
  assert.equal(fork.routes.length, 2);
  assert.ok(fork.routes.every(route => route.sections[0].sectionIndex === 2));
});

test('zero finishers have unknown finish time and Wilson uncertainty; a completed race takes zero more time', () => {
  const adverse = { rain: 100, wind: 35, damage: 100, thrustError: 100, turnError: 100, correctionError: 100 };
  const result = evaluateRace(adverse, { trials: 4 });
  assert.equal(result.selected, null);
  for (const route of result.routes) {
    assert.equal(route.medianTimeS, null);
    assert.equal(route.interval95[0], 0);
    assert.ok(Math.abs(route.interval95[1] - 0.4898908364545973) < 1e-12);
  }
  const complete = evaluateRace(DEFAULTS, { prefix: [1, 0, 1], trials: 4 }).selected;
  assert.equal(complete.medianTimeS, 0);
  assert.deepEqual(complete.sections, []);
  assert.equal(complete.interval95[1], 1);
});

test('two disjoint seed slices account for the same finishes and failures as the combined batch', () => {
  const batches = [[13, 31], [44, 53], [13, 84]].map(([seed, trials]) =>
    new Map(evaluateRace(storm, { trials, seed }).routes.map(route => [route.id, route])));
  for (const [id, combined] of batches[2]) {
    const [left, right] = batches.slice(0, 2).map(batch => batch.get(id));
    assert.equal(combined.finished, left.finished + right.finished);
    for (let i = 0; i < COURSE.sections.length; i++) {
      for (const field of ['reached', 'failed']) {
        assert.equal(combined.sections[i][field], left.sections[i][field] + right.sections[i][field]);
      }
    }
  }
});

test('wind reverses median-time ranking across two independent seed ranges with finishes on every route', () => {
  for (const seed of [2000, 97101]) {
    const settings = { seed, trials: 256 };
    assert.equal(evaluateRace(DEFAULTS, settings).selected.id, '000');
    const windy = evaluateRace({ wind: 15 }, settings);
    assert.equal(windy.selected.id, '111');
    assert.ok(windy.routes.every(route => route.finished > 0));
  }
});

test('invalid progress and overlapping wraparound seed requests fail explicitly', () => {
  for (const settings of [{ trials: 0 }, { seed: -1 }, { seed: 0xffffffff, trials: 2 },
    { prefix: [1, 4] }, { startFraction: 0.5 }, { committedOption: 1, startFraction: 1 },
    { prefix: [1, 0, 1], committedOption: 0 }, { entrySpeed: -1 }]) {
    assert.throws(() => evaluateRace({}, settings), RangeError);
  }
});

test('CLI records comparable scenario digests and seed/source provenance', () => {
  const args = [cli, '--trials', '12', '--seed', '18', '--scenario', 'wind', '--conditions', '{"rain":22}'];
  const run = label => JSON.parse(execFileSync(process.execPath, [...args, '--label', label], { encoding: 'utf8' }));
  const local = run('local'), repeat = run('second-host');
  assert.equal(local.resultsSha256, repeat.resultsSha256);
  assert.deepEqual(local.scenarios, repeat.scenarios);
  assert.deepEqual(local.seeds, { first: 18, lastInclusive: 29, trialsPerRoute: 12 });
  assert.equal(local.scenarios[0].conditions.rain, 22);
  assert.equal(local.scenarios[0].routes.length, 8);
  assert.equal(Object.keys(local.sourcesSha256).length, 3);
  assert.equal(spawnSync(process.execPath, [cli, '--conditions', '{"wind":61}']).status, 1);
});
