// A cell is 5 m across. Scouts sample along four unobstructed rays after each move.
export const CELL_METRES = 5;
const SENSOR_RANGE = 3;
const DIRECTIONS = [
  [1, 0],
  [0, -1],
  [0, 1],
  [-1, 0],
];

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

function neighbours(cell, width, height) {
  const x = cell % width;
  const y = Math.floor(cell / width);
  const result = [];
  for (const [dx, dy] of DIRECTIONS) {
    const nx = x + dx;
    const ny = y + dy;
    if (nx >= 0 && nx < width && ny >= 0 && ny < height) result.push(ny * width + nx);
  }
  return result;
}

const traversable = (terrain) => terrain === '.' || terrain === '~';
const travelTime = (terrain, dustDelay) => 1 + (terrain === '~' ? dustDelay : 0);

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

// Dijkstra uses only the shared observations. Unknown and blocked cells have no edges.
function bestRoute(base, target, known, adjacent, dustDelay, byDistance) {
  const compare = byDistance
    ? (a, b) => a.steps - b.steps || a.seconds - b.seconds
    : (a, b) => a.seconds - b.seconds || a.steps - b.steps;
  const parent = Array(known.length).fill(-1);
  const costs = Array(known.length);
  const pending = new Set([base]);
  parent[base] = base;
  costs[base] = { steps: 0, seconds: 0 };
  while (pending.size) {
    let current;
    for (const cell of pending) {
      if (current === undefined || compare(costs[cell], costs[current]) < 0) current = cell;
    }
    if (current === target) break;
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
  return { cells: pathTo(parent, target), time: costs[target].seconds };
}

function rescuePlan(base, target, known, adjacent, dustDelay) {
  const fastest = bestRoute(base, target, known, adjacent, dustDelay, false);
  const shortest = bestRoute(base, target, known, adjacent, dustDelay, true);
  return { route: fastest.cells, time: fastest.time, shortest: shortest.cells, shortestTime: shortest.time };
}

function scan(rows, cell, known) {
  const width = rows[0].length;
  const x = cell % width;
  const y = Math.floor(cell / width);
  let sighting = null;
  known[cell] = rows[y][x] === '~' ? '~' : '.';
  for (const [dx, dy] of DIRECTIONS) {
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

export function simulate(rows, dustDelay = 3) {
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
  let progress = 0;
  function record() {
    frames.push({ phase, known: known.join(''), scouts: [...scouts], target, detector, plan, progress });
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
      plan = rescuePlan(base, target, known, adjacent, dustDelay);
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
