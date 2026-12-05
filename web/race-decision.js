import { COURSE, DEFAULTS, simulateSection } from './race-model.js';

const MAX_SEED = 0xffffffff;
const Z95 = 1.959963984540054;

// An invertible 32-bit mix maps each trial to a distinct seed for a given section.
// Alternatives in the same section see the same random draw.
export function sectionSeed(trialSeed, sectionIndex) {
  let value = (trialSeed + Math.imul(sectionIndex + 1, 0x9e3779b9)) >>> 0;
  value = Math.imul(value ^ (value >>> 16), 0x21f0aaad);
  value = Math.imul(value ^ (value >>> 15), 0x735a2d97);
  return (value ^ (value >>> 15)) >>> 0;
}

function wilson95(successes, total) {
  const p = successes / total;
  const z2 = Z95 * Z95;
  const denominator = 1 + z2 / total;
  const center = (p + z2 / (2 * total)) / denominator;
  const radius = Z95 * Math.sqrt((p * (1 - p) + z2 / (4 * total)) / total) / denominator;
  return [successes === 0 ? 0 : center - radius, successes === total ? 1 : center + radius];
}

function median(times) {
  if (!times.length) return null;
  times.sort((a, b) => a - b);
  const middle = Math.floor(times.length / 2);
  return times.length % 2 ? times[middle] : (times[middle - 1] + times[middle]) / 2;
}

function validateSettings({ trials, seed, prefix, committedOption, startFraction, entrySpeed }) {
  if (!Number.isSafeInteger(trials) || trials < 1) throw new RangeError('trials must be a positive integer');
  if (!Number.isInteger(seed) || seed < 0 || seed + trials - 1 > MAX_SEED) {
    throw new RangeError('trial seeds must fit in the unsigned 32-bit range');
  }
  const validOption = (value, index) =>
    Number.isInteger(value) && value >= 0 && value < (COURSE.sections[index]?.options.length ?? 0);
  if (!Array.isArray(prefix) || prefix.length > COURSE.sections.length ||
      !Array.from(prefix).every(validOption)) {
    throw new RangeError('prefix must contain one valid choice per completed section');
  }
  if (committedOption !== null && !validOption(committedOption, prefix.length)) {
    throw new RangeError('committedOption must be a choice in the current section');
  }
  if (!Number.isFinite(startFraction) || startFraction < 0 || startFraction >= 1 ||
      (startFraction > 0 && committedOption === null)) {
    throw new RangeError('startFraction must be in [0, 1) on the committed section; advance prefix at 1');
  }
  if (!Number.isFinite(entrySpeed) || entrySpeed < 0) throw new RangeError('entrySpeed must be finite and nonnegative');
}

// Build the remaining choices once. A shared prefix produces identical flight states,
// so each trial flies it once and branches from its actual exit speed.
function decisionTree(choices, sections, routes, lockedOption) {
  const index = choices.length;
  if (index === COURSE.sections.length) {
    const leaf = { choices, sections, times: [] };
    routes.push(leaf);
    return leaf;
  }
  const branches = [];
  for (let option = 0; option < COURSE.sections[index].options.length; option++) {
    if (lockedOption !== null && option !== lockedOption) continue;
    const stats = { sectionIndex: index, optionIndex: option, reached: 0, failed: 0, reasons: {} };
    const child = decisionTree([...choices, option], [...sections, stats], routes, null);
    branches.push({ stats, child });
  }
  return { index, branches };
}

function fly(node, conditions, seeds, speed, fraction, elapsed) {
  if (node.times) {
    node.times.push(elapsed);
    return;
  }
  for (const { stats, child } of node.branches) {
    stats.reached++;
    const result = simulateSection(node.index, stats.optionIndex, conditions, seeds[node.index], speed, fraction);
    if (result.finished) {
      fly(child, conditions, seeds, result.exitSpeed, 0, elapsed + result.timeS);
    } else {
      stats.failed++;
      const reason = result.reason;
      stats.reasons[reason] = (stats.reasons[reason] ?? 0) + 1;
    }
  }
}

function compareRoutes(a, b) {
  if (a.medianTimeS !== b.medianTimeS) {
    if (a.medianTimeS === null) return 1;
    if (b.medianTimeS === null) return -1;
    return a.medianTimeS - b.medianTimeS;
  }
  return b.finished - a.finished || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

/**
 * Compare the remaining routes on matched simulator draws. prefix lists the option
 * indices already completed. At a live position, lock committedOption and supply
 * startFraction (arc length) and entrySpeed (m/s at that point).
 * Times are remaining seconds, conditional on successful completion. Probabilities
 * and two-sided Wilson intervals are fractions in [0,1]. Section counts apply only
 * to trials reaching that section. Routes with zero finishes have null time.
 */
export function evaluateRace(conditions = {}, {
  trials = 128, seed = 1, prefix = [], entrySpeed = 0, committedOption = null, startFraction = 0,
} = {}) {
  validateSettings({ trials, seed, prefix, entrySpeed, committedOption, startFraction });
  const effectiveConditions = { ...DEFAULTS, ...conditions };
  const leaves = [];
  const tree = decisionTree([...prefix], [], leaves, committedOption);
  const seeds = new Uint32Array(COURSE.sections.length);
  for (let i = 0; i < trials; i++) {
    for (let section = prefix.length; section < seeds.length; section++) {
      seeds[section] = sectionSeed(seed + i, section);
    }
    fly(tree, effectiveConditions, seeds, entrySpeed, startFraction, 0);
  }
  const routes = leaves.map(({ choices, sections, times }) => ({
    id: choices.join(''),
    choices,
    finished: times.length,
    trials,
    finishProbability: times.length / trials,
    interval95: wilson95(times.length, trials),
    medianTimeS: median(times),
    sections,
  })).sort(compareRoutes);
  const selected = routes[0].finished ? routes[0] : null;
  return { routes, selected, seed, trials, prefix: [...prefix], committedOption, entrySpeed, startFraction };
}
