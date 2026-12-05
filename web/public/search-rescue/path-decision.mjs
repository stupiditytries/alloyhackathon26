import { lowerSuccessBound } from './route-confidence.mjs';

export const CELL_METRES = 5;
export const MINIMUM_SUCCESS = 0.9;
export const GRID_DIRECTIONS = [[1, 0], [0, -1], [0, 1], [-1, 0]];

export function neighbours(cell, width, height) {
  const x = cell % width;
  const y = Math.floor(cell / width);
  const result = [];
  for (const [dx, dy] of GRID_DIRECTIONS) {
    const nx = x + dx;
    const ny = y + dy;
    if (nx >= 0 && nx < width && ny >= 0 && ny < height) result.push(ny * width + nx);
  }
  return result;
}

export const traversable = (terrain) => terrain === '.' || terrain === '~';
export const travelTime = (terrain, dustDelay) => 1 + (terrain === '~' ? dustDelay : 0);

const sameWaypoints = (a, b) =>
  Array.isArray(b) && a.length === b.length && a.every((cell, i) => cell === b[i]);

// Positive edge costs, with a lexicographic objective. Grid order breaks exact ties.
function bestRoute(start, target, known, adjacent, dustDelay, byDistance) {
  const compare = byDistance
    ? (a, b) => a.steps - b.steps || a.seconds - b.seconds
    : (a, b) => a.seconds - b.seconds || a.steps - b.steps;
  const parent = Array(known.length).fill(-1);
  const costs = Array(known.length);
  const pending = new Set([start]);
  costs[start] = { steps: 0, seconds: 0 };
  while (pending.size) {
    let current;
    for (const cell of pending) {
      if (current === undefined || compare(costs[cell], costs[current]) < 0) current = cell;
    }
    if (current === target) {
      const waypoints = [current];
      while (current !== start) {
        current = parent[current];
        waypoints.push(current);
      }
      const { steps, seconds } = costs[target];
      return { waypoints: waypoints.reverse(), seconds, distanceMetres: steps * CELL_METRES };
    }
    pending.delete(current);
    for (const next of adjacent[current]) {
      if (!traversable(known[next])) continue;
      const cost = {
        steps: costs[current].steps + 1,
        seconds: costs[current].seconds + travelTime(known[next], dustDelay),
      };
      if (costs[next] && compare(cost, costs[next]) >= 0) continue;
      costs[next] = cost;
      parent[next] = current;
      pending.add(next);
    }
  }
  return null;
}

/**
 * Enumerate time- and distance-minimizing paths on the shared observations.
 * 'known' is a flat string or array (. clear, ~ dusty, # blocked, ? unseen).
 * Start, target and returned waypoints are row-major indices. A null target
 * means no sighting. Costs charge entry into each cell after the start.
 */
export function candidatePaths({ known, width, start, target, dustDelay = 3 }) {
  if (typeof known !== 'string' && !Array.isArray(known)) {
    throw new TypeError('Expected a grid of observations.');
  }
  const height = known.length / width;
  if (
    !Number.isSafeInteger(width) || width <= 0 || !Number.isSafeInteger(height) || height <= 0 ||
    Array.from(known).some((cell) => !['.', '~', '#', '?'].includes(cell))
  ) {
    throw new RangeError('Expected a rectangular observation grid containing only . ~ # ?.');
  }
  if (!Number.isFinite(dustDelay) || dustDelay < 0) {
    throw new RangeError('Dust delay must be finite and nonnegative.');
  }
  const inGrid = (cell) => Number.isSafeInteger(cell) && cell >= 0 && cell < known.length;
  if (!inGrid(start) || (target !== null && !inGrid(target))) {
    throw new RangeError('Start and target must lie in the grid.');
  }
  if (target === null || !traversable(known[start]) || !traversable(known[target])) return [];
  const adjacent = Array.from({ length: known.length }, (_, i) => neighbours(i, width, height));
  const fastest = bestRoute(start, target, known, adjacent, dustDelay, false);
  if (!fastest) return [];
  const shortest = bestRoute(start, target, known, adjacent, dustDelay, true);
  if (sameWaypoints(fastest.waypoints, shortest.waypoints)) {
    return [{ ...fastest, objectives: ['fastest', 'shortest'] }];
  }
  return [{ ...fastest, objectives: ['fastest'] }, { ...shortest, objectives: ['shortest'] }];
}

function matchingEvidence(problem, candidate, familySize) {
  const { evidence, controllerId, controllerRevision, conditionId, deadlineSeconds, width, dustDelay = 3 } = problem;
  if (!Number.isFinite(deadlineSeconds) || deadlineSeconds <= 0) return null;
  if (!Array.isArray(evidence)) return null;
  if ([controllerId, controllerRevision, conditionId].some((id) => typeof id !== 'string' || !id.length)) {
    return null;
  }
  const known = typeof problem.known === 'string' ? problem.known : problem.known.join('');
  const matches = evidence.filter((record) =>
    record && record.split === 'holdout' && record.controllerId === controllerId &&
    record.controllerRevision === controllerRevision && record.conditionId === conditionId &&
    record.width === width && record.known === known && record.dustDelay === dustDelay &&
    record.deadlineSeconds === deadlineSeconds && record.familySize === familySize &&
    sameWaypoints(candidate.waypoints, record.waypoints));
  // A confirmation record represents one complete batch. Ambiguous duplicate batches cannot be pooled.
  if (matches.length !== 1) return null;
  const { successes, trials, sceneId, routeId, transitDigest } = matches[0];
  if (
    !Number.isSafeInteger(trials) || trials <= 0 || !Number.isSafeInteger(successes) ||
    successes < 0 || successes > trials
  ) return null;
  const lower95 = lowerSuccessBound(successes, trials, familySize);
  return {
    successes, trials, lower95, familySize, deadlineSeconds,
    controllerId, controllerRevision, conditionId, sceneId, routeId, transitDigest,
  };
}

function decisionResult(problem, basis) {
  const qualifiedMode = basis === 'controller-evidence';
  const paths = candidatePaths(problem);
  const candidates = paths.map((candidate) => {
    const evidence = qualifiedMode ? matchingEvidence(problem, candidate, paths.length) : null;
    const eligible = qualifiedMode ? evidence !== null && evidence.lower95 >= MINIMUM_SUCCESS : null;
    return { ...candidate, evidence, eligible };
  });
  // candidatePaths already orders the minimum-time candidate first, breaking time ties by distance.
  const selected = candidates.find((candidate) => !qualifiedMode || candidate.eligible) ?? null;
  const shortest = candidates.find((candidate) => candidate.objectives.includes('shortest')) ?? null;
  const samePath = selected !== null && selected === shortest;
  let reason;
  if (problem.target === null) reason = 'Waiting for a scout to report the survivor.';
  else if (!candidates.length) reason = 'No observed path connects the start to the reported survivor.';
  else if (!selected && candidates.every((candidate) => !candidate.evidence)) {
    reason = 'No matching full-route holdout evidence is available for these candidates.';
  } else if (!selected) reason = 'No candidate meets the 90% mission-success requirement on matched holdout trials.';
  else if (qualifiedMode) {
    const eligibleCount = candidates.filter((candidate) => candidate.eligible).length;
    reason = eligibleCount > 1
      ? 'Both candidates qualify. This path has the lowest estimated travel time.'
      : 'This is the only candidate that qualifies on matched full-route holdout trials.';
  } else if (samePath) reason = 'This path minimizes both estimated travel time and distance.';
  else if (selected.seconds === shortest.seconds) reason = 'Both paths have the same estimated time and distance.';
  else reason = `The longer path saves ${shortest.seconds - selected.seconds} s under the current dust estimate.`;
  return {
    action: selected ? 'route' : 'hold',
    reason, basis, minimumSuccess: MINIMUM_SUCCESS, candidates, selected, shortest, samePath,
  };
}

/**
 * Supply candidatePaths inputs plus the requested controllerId, controllerRevision,
 * conditionId, deadlineSeconds and a flat evidence array. Each record describes
 * one holdout batch for that scope, known grid, width, dustDelay and waypoint
 * sequence, with a success count, trial count and distinct candidate-family size.
 * Returned candidates include their confirmation counts, lower bounds and eligibility.
 * A route decision supplies ordered waypoints in selected. A hold returns selected: null.
 */
export function decidePath(problem) {
  return decisionResult(problem, 'controller-evidence');
}

/** Reproduce the original grid replay's time/distance reference without controller evidence. */
export function modelReferencePath(problem) {
  return decisionResult(problem, 'modeled-reference');
}
