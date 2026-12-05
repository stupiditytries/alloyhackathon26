// Reproduce the static browser evidence: node tools/rescue_route_evidence.mjs
// Refresh it with --write; add --trials file.csv to export every full-route transit.
// Use --validation LABEL --summary file.json for a disjoint-seed replication.
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { parseArgs } from 'node:util';
import { simulate, scenarios } from '../web/public/search-rescue/mission.mjs';
import { candidatePaths } from '../web/public/search-rescue/path-decision.mjs';

const scope = {
  controllerId: 'grid-waypoint-follower',
  controllerRevision: 'cardinal-5m-1s-v1',
  conditionId: 'grid-rescue-dust-field-45s-v1',
  deadlineSeconds: 45,
};
const protocol = {
  ...scope,
  controllerName: 'Grid waypoint follower v1',
  evidenceSource: 'synthetic grid timing simulation',
  trialsPerRoute: 2048,
  seedNamespace: 'pathproof/rescue/confirmation/v1',
  batterySecondsAtDispatch: 60,
  reserveSeconds: 15,
  successRule: 'Reach the observed survivor from base in at most 45 s after dispatch.',
  transitModel: 'Each cardinal 5 m move takes 1 s. Entering dust adds the setting times (250 + 75 * sectorDraw + 25 * cellDraw) ms. Both draws are independent uniform integers 0–15; the sector draw is shared by every cell.',
  nominalReplay: 'Deterministic transit uses the mean dust multiplier of 1; confirmation samples the dust field.',
  pairing: 'Within each sector, each draw supplies the same field to every route and dust setting. Distinct trial indices receive independent pseudorandom fields.',
  candidates: 'At each dust setting, lock the minimum nominal time and minimum distance paths on the first sighting. Count identical waypoint sequences once.',
  confidence: 'Exact one-sided Clopper–Pearson. Divide 0.05 by the number of distinct candidates within one sector and dust setting. Require the resulting lower limit to reach 0.90.',
  timingsDigest: 'SHA-256 of full transit times in milliseconds as unsigned 32-bit little-endian integers, in trial-index order.',
};
const output = new URL('../web/public/search-rescue/route-evidence.mjs', import.meta.url);
const { values } = parseArgs({ options: {
  write: { type: 'boolean' }, trials: { type: 'string' },
  validation: { type: 'string' }, summary: { type: 'string' },
} });
if (values.validation !== undefined && (!values.validation.trim() || values.write)) {
  throw new Error('A named validation run uses separate draws and cannot refresh the confirmation records.');
}
const seedNamespace = values.validation ? 'pathproof/rescue/validation/v1/' + values.validation : protocol.seedNamespace;
const csv = values.trials ? ['scene_id,route_id,dust_delay_s,trial_index,elapsed_ms,arrived_by_deadline'] : null;

const sha256 = value => createHash('sha256').update(value).digest('hex');

// Draws are independent of route nomination and contain no route IDs. A single
// counter-based stream per scene/trial assigns one severity to each grid cell.
function dustField(sceneId, trial, cellCount) {
  return createHash('shake256', { outputLength: cellCount + 1 })
    .update(JSON.stringify([seedNamespace, sceneId, trial])).digest();
}

function validateRoute({ width, known, start, target }, waypoints) {
  if (waypoints[0] !== start || waypoints.at(-1) !== target) {
    throw new Error('Candidate must go from base to the observed survivor.');
  }
  for (const [i, cell] of waypoints.entries()) {
    if (!Number.isSafeInteger(cell) || !['.', '~'].includes(known[cell])) {
      throw new Error('A waypoint leaves observed, traversable terrain.');
    }
    if (i === 0) continue;
    const prev = waypoints[i - 1];
    const step = Math.abs(cell % width - prev % width) +
      Math.abs(Math.floor(cell / width) - Math.floor(prev / width));
    if (step !== 1) throw new Error('A waypoint skips a cell.');
  }
}

function transitMilliseconds(known, waypoints, dustDelay, field) {
  let elapsed = 0;
  const sectorDraw = field[0] & 15;
  for (let i = 1; i < waypoints.length; i++) {
    const cell = waypoints[i];
    elapsed += 1000;
    if (known[cell] === '~') {
      const cellDraw = field[1 + cell] & 15;
      elapsed += dustDelay * (250 + 75 * sectorDraw + 25 * cellDraw);
    }
  }
  return elapsed;
}

function measureSector(scenario) {
  // Scouts do not use rescue transit costs. Lock their first sighting and all
  // route nominations before obtaining any timing outcomes.
  const { width, base, frames } = simulate(scenario.rows, 0);
  const sighting = frames.find(frame => frame.target !== null);
  if (!sighting) return [];
  const { known, target } = sighting;
  const snapshot = { width, known, start: base, target };
  const sceneId = sha256(JSON.stringify(snapshot));
  const records = [];
  for (let dustDelay = 0; dustDelay <= 8; dustDelay++) {
    const candidates = candidatePaths({ ...snapshot, dustDelay });
    for (const { waypoints } of candidates) {
      validateRoute(snapshot, waypoints);
      records.push({
        record: { sector: scenario.name, sceneId, width, known, dustDelay, waypoints,
          routeId: sha256(JSON.stringify([sceneId, waypoints])), familySize: candidates.length,
          successes: 0, trials: protocol.trialsPerRoute },
        times: [],
      });
    }
  }
  for (let trial = 0; trial < protocol.trialsPerRoute; trial++) {
    const field = dustField(sceneId, trial, known.length);
    for (const { record, times } of records) {
      const elapsed = transitMilliseconds(known, record.waypoints, record.dustDelay, field);
      const onTime = elapsed <= scope.deadlineSeconds * 1000;
      times.push(elapsed);
      if (onTime) record.successes++;
      if (csv) csv.push([sceneId, record.routeId, record.dustDelay, trial, elapsed, Number(onTime)].join(','));
    }
  }
  return records.map(({ record, times }) => {
    const bytes = Buffer.alloc(times.length * 4);
    times.forEach((ms, index) => bytes.writeUInt32LE(ms, index * 4));
    times.sort((a, b) => a - b);
    return { ...record, transitDigest: sha256(bytes),
      p90TransitSeconds: times[Math.ceil(0.9 * times.length) - 1] / 1000 };
  });
}

const records = scenarios.flatMap(measureSector);
const source = [
  '// Generated by node tools/rescue_route_evidence.mjs --write.',
  '// Full-route synthetic grid observations. See the generator for seed-level CSV export.',
  'export const evidenceScope = Object.freeze(' + JSON.stringify(scope, null, 2) + ');',
  'export const evidenceProtocol = Object.freeze(' + JSON.stringify(protocol, null, 2) + ');',
  'export const routeEvidence = Object.freeze([',
  ...records.map(row => '  ' + JSON.stringify(row) + ','),
  "].map(row => Object.freeze({ ...row, ...evidenceScope, split: 'holdout', waypoints: Object.freeze(row.waypoints) })));",
  '',
].join('\n');
if (values.write) writeFileSync(output, source);
else if (!values.validation && readFileSync(output, 'utf8') !== source) {
  throw new Error('Saved route evidence differs from the replay.');
}
if (csv) writeFileSync(values.trials, csv.join('\n') + '\n');
if (values.summary) {
  const split = values.validation ? 'replication' : 'holdout';
  const report = {
    protocol: { ...protocol, seedNamespace },
    split,
    records: records.map(record => ({ ...record, ...scope, split })),
  };
  writeFileSync(values.summary, JSON.stringify(report, null, 2) + '\n');
}
console.log(records.length + ' candidate/settings, ' +
  records.reduce((sum, record) => sum + record.trials, 0) + ' full-route synthetic transit runs ' +
  (values.write ? 'saved.' : values.validation ? 'evaluated on disjoint validation draws.' : 'reproduced.'));
