import test from 'node:test';
import assert from 'node:assert/strict';
import { candidatePaths, decidePath } from './path-decision.mjs';
import { simulate } from './mission.mjs';

const scope = {
  controllerId: 'test-follower',
  controllerRevision: '1',
  conditionId: 'test-grid',
  deadlineSeconds: 45,
};
// Top row is the short route with one dusty cell. The second row allows a clear detour.
const fork = { known: '.~........', width: 5, start: 0, target: 4, dustDelay: 3 };

function holdout(problem, candidate, familySize, successes = 100, trials = 100) {
  const { known, width, dustDelay } = problem;
  return { ...scope, known, width, dustDelay, split: 'holdout', familySize,
    waypoints: candidate.waypoints, successes, trials };
}

test('a sighting and an observed connected path are both necessary', () => {
  for (const input of [
    { known: '...', start: 0, target: null },
    { known: '.?.', start: 0, target: 2 },
    { known: '.#.', start: 0, target: 2 },
    { known: '??.', start: 0, target: 2 },
    { known: '..?', start: 0, target: 2 },
    { known: '##..##', start: 2, target: 3 }, // Opposite row edges are not neighbours.
  ]) {
    const problem = { ...input, width: 3 };
    assert.deepEqual(candidatePaths(problem), []);
    const decision = decidePath(problem);
    assert.equal(decision.action, 'hold');
    assert.equal(decision.selected, null);
    assert.equal(decision.shortest, null);
  }
});

test('modeled candidates cross over with dust and collapse identical waypoint sequences', () => {
  for (const dustDelay of [0, 1, 2]) {
    const [candidate, ...others] = candidatePaths({ ...fork, dustDelay });
    assert.deepEqual(others, []);
    assert.deepEqual(candidate, { waypoints: [0, 1, 2, 3, 4], seconds: 4 + dustDelay,
      distanceMetres: 20, objectives: ['fastest', 'shortest'] });
  }
  const [detour, direct] = candidatePaths(fork);
  assert.deepEqual([detour.seconds, detour.distanceMetres, detour.objectives], [6, 30, ['fastest']]);
  assert.deepEqual([direct.seconds, direct.distanceMetres, direct.objectives], [7, 20, ['shortest']]);
  assert.equal(detour.waypoints[0], 0);
  assert.equal(detour.waypoints.at(-1), 4);
  assert.ok(!detour.waypoints.includes(1));
  assert.deepEqual(candidatePaths({ ...fork, known: [...fork.known] }), [detour, direct]);
  assert.deepEqual(candidatePaths({ known: '.', width: 1, start: 0, target: 0 }), [
    { waypoints: [0], seconds: 0, distanceMetres: 0, objectives: ['fastest', 'shortest'] },
  ]);
});

test('only qualified paths compete on estimated time', () => {
  const [fastest, shortest] = candidatePaths(fork);
  const slowPass = holdout(fork, shortest, 2);
  const fastFail = holdout(fork, fastest, 2, 80);
  const slower = decidePath({ ...fork, ...scope, evidence: [slowPass, fastFail] });
  assert.equal(slower.action, 'route');
  assert.deepEqual(slower.selected.waypoints, shortest.waypoints);
  assert.ok(slower.samePath);
  assert.deepEqual(slower.candidates.map((c) => c.eligible), [false, true]);
  // When every trial succeeds, the exact one-sided lower limit has a closed form.
  assert.ok(Math.abs(slower.selected.evidence.lower95 - 0.025 ** (1 / 100)) < 1e-10);

  const faster = decidePath({ ...fork, ...scope, evidence: [slowPass, holdout(fork, fastest, 2)] });
  assert.deepEqual(faster.selected.waypoints, fastest.waypoints);
  assert.equal(faster.samePath, false);
  for (const evidence of [[], [fastFail], [holdout(fork, fastest, 2, 5, 5)]]) {
    const hold = decidePath({ ...fork, ...scope, evidence });
    assert.equal(hold.action, 'hold');
    assert.equal(hold.selected, null);
    assert.equal(hold.candidates.length, 2);
  }
});

test('record identity, full-route geometry, counts and family size must match', () => {
  const [fastest] = candidatePaths(fork);
  const confirmation = holdout(fork, fastest, 2);
  for (const change of [
    { controllerId: 'different' }, { controllerRevision: '2' }, { conditionId: 'different' },
    { split: 'tuning' }, { known: '.~...?...?' }, { width: 2 }, { dustDelay: 2 },
    { deadlineSeconds: 46 }, { familySize: 1 }, { waypoints: fastest.waypoints.toReversed() },
    { successes: 5, trials: 4 }, { successes: 99.9 }, { trials: 0 },
    { successes: 0, eligible: true, lower95: 1 },
  ]) {
    const decision = decidePath({ ...fork, ...scope, evidence: [{ ...confirmation, ...change }] });
    assert.equal(decision.action, 'hold', JSON.stringify(change));
  }
  assert.equal(decidePath({ ...fork, ...scope, evidence: [confirmation, confirmation] }).action, 'hold');
  assert.equal(decidePath({ ...fork, evidence: [confirmation] }).action, 'hold');
});

test('the confidence adjustment counts distinct candidate geometries', () => {
  const directOnly = { ...fork, dustDelay: 0 };
  const [one] = candidatePaths(directOnly);
  const single = decidePath({ ...directOnly, ...scope, evidence: [holdout(directOnly, one, 1, 33, 33)] });
  assert.deepEqual(single.selected.objectives, ['fastest', 'shortest']);
  assert.ok(single.samePath);
  const [fastest] = candidatePaths(fork);
  const multiple = decidePath({ ...fork, ...scope, evidence: [holdout(fork, fastest, 2, 33, 33)] });
  assert.equal(multiple.action, 'hold');
  assert.ok(multiple.candidates[0].evidence.lower95 < 0.9);
});

test('the evidence replay dispatches exactly the accepted waypoints and stays at base on hold', () => {
  const rows = ['B~S'];
  const reference = simulate(rows, 3);
  const report = reference.frames.find((frame) => frame.target !== null);
  const problem = { known: report.known, width: reference.width, start: reference.base,
    target: report.target, dustDelay: 3 };
  const [path] = candidatePaths(problem);
  const options = { ...scope, evidence: [holdout(problem, path, 1)] };
  const frames = simulate(rows, 3, options).frames;
  const dispatch = frames.find((frame) => frame.phase === 'dispatch');
  assert.deepEqual(dispatch.decision, decidePath({ ...problem, ...options }));
  assert.deepEqual(dispatch.plan.route, dispatch.decision.selected.waypoints);
  assert.equal(dispatch.plan.time, dispatch.decision.selected.seconds);
  assert.equal(frames.at(-1).phase, 'arrived');
  assert.equal(frames[0].decision.action, 'hold');

  const noEvidence = simulate(rows, 3, {}).frames;
  assert.equal(noEvidence.at(-1).phase, 'hold');
  assert.equal(noEvidence.at(-1).target, 2);
  assert.ok(noEvidence.every((frame) => frame.plan === null && frame.progress === 0));
  assert.equal(report.decision.basis, 'modeled-reference');
});
