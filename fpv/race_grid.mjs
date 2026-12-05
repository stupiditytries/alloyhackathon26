#!/usr/bin/env node
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { parseArgs } from 'node:util';
import { COURSE, DEFAULTS } from '../web/race-model.js';
import { evaluateRace } from '../web/race-decision.js';

const rainLevels = [0, 40, 80];
const windLevels = [0, 5, 10, 15];
const damageLevels = [0, 25, 55];
const highError = 60;
const errorRegimes = {
  baseline: {},
  'high-thrust': { thrustError: highError },
  'high-turning': { turnError: highError },
  'high-correction': { correctionError: highError },
  'all-high': { thrustError: highError, turnError: highError, correctionError: highError },
};

const usage = 'node fpv/race_grid.mjs [--trials 1024] [--seed 300000] [--label platform]';
const sha256 = input => createHash('sha256').update(input).digest('hex');

function readSettings() {
  const { values } = parseArgs({ options: {
    trials: { type: 'string', default: '1024' },
    seed: { type: 'string', default: '300000' },
    label: { type: 'string', default: 'unspecified' },
    help: { type: 'boolean', default: false },
  } });
  if (values.help) return { help: true };
  if (!/^\d+$/.test(values.trials) || !/^\d+$/.test(values.seed)) {
    throw new Error('trials and seed must be unsigned integers');
  }
  return { trials: Number(values.trials), seed: Number(values.seed), label: values.label };
}

function* treatments() {
  for (const rain of rainLevels) {
    for (const wind of windLevels) {
      for (const damage of damageLevels) {
        for (const [regime, inputs] of Object.entries(errorRegimes)) {
          yield { id: [rain, wind, damage, regime].join('/'), regime,
            conditions: { ...DEFAULTS, rain, wind, damage, ...inputs } };
        }
      }
    }
  }
}

function run({ seed, trials, label }) {
  const sourcesSha256 = {};
  for (const file of ['web/race-model.js', 'web/race-decision.js', 'fpv/race_grid.mjs']) {
    sourcesSha256[file] = sha256(readFileSync(new URL('../' + file, import.meta.url)));
  }

  const results = [];
  for (const treatment of treatments()) {
    const { routes, selected } = evaluateRace(treatment.conditions, { seed, trials });
    results.push({
      ...treatment,
      selectedId: selected?.id ?? null,
      routes: routes.map(({ id, finished, trials, medianTimeS, interval95 }) =>
        ({ id, finished, trials, medianTimeS, interval95 })),
    });
  }
  return {
    schema: 'fpv-race-grid-v1',
    label,
    runtime: { node: process.version, platform: process.platform, arch: process.arch },
    sourcesSha256,
    seeds: { first: seed, lastInclusive: seed + trials - 1, trialsPerRoute: trials },
    design: {
      rainPercent: rainLevels, windMetersPerSecond: windLevels, damagePercent: damageLevels,
      defaultErrorPercent: {
        thrustError: DEFAULTS.thrustError, turnError: DEFAULTS.turnError, correctionError: DEFAULTS.correctionError,
      },
      highErrorPercent: highError,
      regimes: Object.keys(errorRegimes),
      treatmentCount: results.length,
      routeOutcomes: results.reduce((n, treatment) => n + treatment.routes.length * trials, 0),
      pairing: 'All routes and treatments share the same trial IDs. Use a disjoint seed range for independent confirmation.',
      ranking: 'Minimum median seconds among successful finishes, then most finishes, then route ID. No finish yields null median.',
      interval95: 'Pointwise two-sided Wilson interval for each simulated finish probability, expressed as fractions.',
    },
    routeKey: COURSE.sections.map(({ name, options }) => ({
      section: name, choices: options.map(option => option.name),
    })),
    resultsSha256: sha256(JSON.stringify(results)),
    treatments: results,
  };
}

try {
  const settings = readSettings();
  if (settings.help) console.log(usage);
  else console.log(JSON.stringify(run(settings)));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
