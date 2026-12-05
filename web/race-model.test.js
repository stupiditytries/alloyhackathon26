import assert from 'node:assert/strict';
import test from 'node:test';
import { COURSE, DEFAULTS, simulateSection } from './race-model.js';

const dry = { ...DEFAULTS, wind: 0, rain: 0, damage: 0, thrustError: 0, turnError: 0, correctionError: 0 };

test('branches diverge and share both junctions, and all sections connect', () => {
  assert.equal(COURSE.sections.length, 3);
  for (const [i, section] of COURSE.sections.entries()) {
    const [sprint, shelter] = section.options;
    assert.deepEqual(sprint.points[0], shelter.points[0]);
    assert.deepEqual(sprint.points.at(-1), shelter.points.at(-1));
    assert.notDeepEqual(sprint.points[2], shelter.points[2]);
    assert.ok(sprint.exposure > shelter.exposure);
    assert.ok(sprint.points.some(point => point[2] !== sprint.points[0][2]));
    if (i > 0) assert.deepEqual(sprint.points[0], COURSE.sections[i - 1].options[0].points.at(-1));
  }
});

test('seeded replay is repeatable and its trace has the same numerical outcome as the sweep', () => {
  const args = [1, 1, DEFAULTS, 932, 5];
  const { trace, ...r } = simulateSection(...args, 0, true);
  assert.deepEqual(r, simulateSection(...args));
  assert.deepEqual(trace, simulateSection(...args, 0, true).trace);
  assert.notDeepEqual(trace, simulateSection(1, 1, DEFAULTS, 933, 5, 0, true).trace);
  assert.equal(trace.at(-1).timeS, r.timeS);
  assert.equal(trace.at(-1).speed, r.exitSpeed);
  for (let i = 1; i < trace.length; i++) {
    assert.ok(trace[i].timeS > trace[i - 1].timeS);
    assert.ok(trace[i].fraction > trace[i - 1].fraction);
    assert.ok(trace[i].position.every(Number.isFinite));
  }
});

test('a live simulation starts centred at the observed distance and carries its observed speed', () => {
  const full = simulateSection(0, 0, dry, 100, 0, 0, true);
  const live = simulateSection(0, 0, dry, 100, 9, 0.64, true);
  assert.equal(live.trace[0].fraction, 0.64);
  assert.equal(live.trace[0].speed, 9);
  assert.equal(live.trace[0].timeS, 0);
  assert.ok(live.trace[0].position[0] > 29);
  assert.ok(live.timeS < full.timeS);
  assert.ok(live.gatesCleared < full.gatesCleared);
  assert.equal(live.endFraction, 1);
  const atEnd = simulateSection(0, 0, dry, 100, 11, 1, true);
  assert.equal(atEnd.timeS, 0);
  assert.equal(atEnd.exitSpeed, 11);
  assert.equal(atEnd.gatesCleared, 0);
  assert.equal(atEnd.trace.length, 1);
  assert.deepEqual(atEnd.trace[0].position, COURSE.sections[0].options[0].points.at(-1));
});

test('rain, damage and each source of control error perturb gate traversal', () => {
  const baseline = simulateSection(0, 1, dry, 68, 4, 0, true);
  for (const field of ['rain', 'wind', 'damage', 'thrustError', 'turnError', 'correctionError']) {
    const conditions = { ...dry, [field]: field === 'wind' ? 9 : 85 };
    const changed = simulateSection(0, 1, conditions, 68, 4, 0, true);
    assert.notEqual(changed.timeS, baseline.timeS, field);
    assert.notDeepEqual(changed.trace[1].position, baseline.trace[1].position, field);
    if (field === 'rain' || field === 'damage') assert.ok(changed.timeS > baseline.timeS, field);
  }
});

function routeTimes(conditions, choice) {
  const times = [];
  for (let seed = 0; seed < 256; seed++) {
    let speed = 0, timeS = 0;
    for (let i = 0; i < COURSE.sections.length; i++) {
      const run = simulateSection(i, choice, conditions, seed, speed);
      if (!run.finished) break;
      speed = run.exitSpeed;
      timeS += run.timeS;
      if (i === COURSE.sections.length - 1) times.push(timeS);
    }
  }
  times.sort((a, b) => a - b);
  return { finished: times.length, median: times[Math.floor(times.length / 2)] };
}

test('the fastest finish-only median changes from exposed to sheltered under headwind', () => {
  const calmSprint = routeTimes(DEFAULTS, 0);
  const calmShelter = routeTimes(DEFAULTS, 1);
  const squall = { ...DEFAULTS, rain: 35, wind: 15, damage: 20 };
  const wetSprint = routeTimes(squall, 0);
  const wetShelter = routeTimes(squall, 1);
  assert.ok(calmSprint.median < calmShelter.median);
  assert.ok(wetSprint.finished > 0);
  assert.ok(wetSprint.median > wetShelter.median);
  assert.ok(wetSprint.finished < wetShelter.finished);
});
