import {
  GRID_DIRECTIONS, decidePath, modelReferencePath, neighbours, travelTime, traversable,
} from './path-decision.mjs';

export { CELL_METRES } from './path-decision.mjs';

// Scouts observe the four cardinal rays, stopping at the first obstruction.
const SENSOR_RANGE = 3;

export const scenarios = [
  {
    name: 'Pine Ridge',
    rows: [
      '..........................',
      '....###.....~~~...###.....',
      '....###....###....###.....',
      '.....##....###.....##.....',
      '...........###........##..',
      '.......##~~.....###...##..',
      '....~~~##~~...~~###.......',
      '.B..~~~##..###~~###.....S.',
      '...##......###~~.~~~..##..',
      '...##......###...##...##..',
      '...##..##........##.......',
      '.......##..###...##.......',
      '...........###.......##...',
      '..###................##...',
      '..........................',
    ],
  },
  {
    name: 'Quarry Pass',
    rows: [
      '..........................',
      '..####....##########......',
      '..####....#........#......',
      '..........#........#..##..',
      '......##.~#..####..#..##..',
      '......##.~#..#..#..#......',
      '..##.....~#..#.S#..#......',
      '.B##..##.~#..#..#..#..##..',
      '..##~~##.~#..#~~#..#..##..',
      '......##..#..#~~#..#......',
      '..........#..#~~#..#~~....',
      '..####....#..#..#..#~~##..',
      '..####.......#..#.....##..',
      '.........~####..####......',
      '.........~~...............',
    ],
  },
  {
    name: 'Cutoff Valley',
    rows: [
      '.............##...........',
      '....##.......##.....###...',
      '....##.......##.....###...',
      '....~~~..##..##...........',
      '..###~~..##..##..##.......',
      '..###~~......##..##....S..',
      '.......##....##...........',
      '.B.....##....##....##.....',
      '.............##~~~.##.....',
      '....##.~~~...##...........',
      '....##.~##...##..###......',
      '........##...##..###......',
      '..###........##...........',
      '..###........##.......##..',
      '.............##.......##..',
    ],
  },
];

// All moves have equal cost, so the first visit records a shortest path on the observed map.
function searchTree(start, known, adjacent) {
  const parent = Array(known.length).fill(-1);
  const queue = [start];
  parent[start] = start;
  for (let i = 0; i < queue.length; i++) {
    for (const next of adjacent[queue[i]]) {
      if (!traversable(known[next]) || parent[next] !== -1) continue;
      parent[next] = queue[i];
      queue.push(next);
    }
  }
  return { parent, queue };
}

function pathTo(parent, end) {
  if (parent[end] === -1) return [];
  const path = [end];
  while (parent[path.at(-1)] !== path.at(-1)) path.push(parent[path.at(-1)]);
  return path.reverse();
}

function scan(rows, cell, known) {
  const width = rows[0].length;
  const x = cell % width;
  const y = Math.floor(cell / width);
  let sighting = null;
  known[cell] = rows[y][x] === '~' ? '~' : '.';
  for (const [dx, dy] of GRID_DIRECTIONS) {
    for (let step = 1; step <= SENSOR_RANGE; step++) {
      const nx = x + step * dx;
      const ny = y + step * dy;
      const terrain = rows[ny]?.[nx];
      if (terrain === undefined) break;
      const index = ny * width + nx;
      known[index] = terrain === '#' || terrain === '~' ? terrain : '.';
      if (terrain === '#') break;
      if (terrain === 'S') sighting = index;
    }
  }
  return sighting;
}

function planScouts(scouts, paths, known, adjacent) {
  const frontier = (cell) => adjacent[cell].some((next) => known[next] === '?');
  for (const [i, path] of paths.entries()) {
    if (path.length && !frontier(path.at(-1))) paths[i] = [];
  }
  const reserved = new Set(paths.filter((path) => path.length).map((path) => path.at(-1)));
  for (const [i, start] of scouts.entries()) {
    if (paths[i].length) continue;
    const { parent, queue } = searchTree(start, known, adjacent);
    const goal = queue.find((cell) => frontier(cell) && !reserved.has(cell));
    if (goal === undefined) continue;
    reserved.add(goal);
    paths[i] = pathTo(parent, goal).slice(1);
  }
}

// The original two-argument replay remains the deterministic modeled reference.
// Supplying controller options always requires matching confirmation data.
export function simulate(rows, dustDelay = 3, options = null) {
  const height = rows.length;
  const width = rows[0]?.length;
  const terrain = rows.join('');
  if (
    !width ||
    rows.some((row) => row.length !== width || /[^.BS#~]/.test(row)) ||
    terrain.split('B').length !== 2 ||
    terrain.split('S').length !== 2
  ) {
    throw new Error('A sector needs a rectangular grid, one base and one survivor.');
  }
  if (!Number.isSafeInteger(dustDelay) || dustDelay < 0 || dustDelay > 8) {
    throw new Error('Dust delay must be a whole number from 0 to 8 seconds.');
  }
  const base = terrain.indexOf('B');
  const adjacent = Array.from({ length: terrain.length }, (_, i) => neighbours(i, width, height));
  const known = Array(terrain.length).fill('?');
  known[base] = '.';
  const scouts = [base, base, base];
  const paths = [[], [], []];
  const frames = [];
  let phase = 'ready';
  let target = null;
  let detector = null;
  let plan = null;
  const choosePath = options === null ? modelReferencePath : decidePath;
  const choose = () => choosePath({ ...options, known, width, start: base, target, dustDelay });
  let decision = choose();
  let progress = 0;
  function record() {
    frames.push({ phase, known: known.join(''), scouts: [...scouts], target, detector, decision, plan, progress });
  }
  function observe() {
    for (const [i, cell] of scouts.entries()) {
      const seen = scan(rows, cell, known);
      if (seen !== null && target === null) {
        target = seen;
        detector = i;
      }
    }
    if (target !== null) {
      decision = choose();
      if (decision.action === 'hold') {
        phase = 'hold';
        return;
      }
      const { selected, shortest } = decision;
      plan = {
        route: selected.waypoints, time: selected.seconds,
        shortest: shortest.waypoints, shortestTime: shortest.seconds,
      };
      phase = 'dispatch';
    }
  }
  record();
  phase = 'search';
  observe();
  record();
  while (phase === 'search') {
    planScouts(scouts, paths, known, adjacent);
    if (paths.every((path) => path.length === 0)) {
      phase = 'exhausted';
    } else {
      for (const [i, path] of paths.entries()) {
        if (path.length) scouts[i] = path.shift();
      }
      observe();
    }
    record();
  }
  if (plan) {
    for (let i = 1; i < plan.route.length; i++) {
      const duration = travelTime(known[plan.route[i]], dustDelay);
      for (let second = 1; second <= duration; second++) {
        progress = i - 1 + second / duration;
        phase = progress === plan.route.length - 1 ? 'arrived' : 'transit';
        record();
      }
    }
  }
  return { width, height, base, frames };
}
