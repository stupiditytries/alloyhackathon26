#!/usr/bin/env node
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { COURSE, DEFAULTS } from '../web/race-model.js';
import { evaluateRace } from '../web/race-decision.js';

const scenarios = {
  baseline: {},
  wind: { wind: 15 },
  storm: { rain: 65, wind: 7, damage: 35 },
  'control-error': { thrustError: 30, turnError: 45, correctionError: 35 },
};

const usage = [
  'node fpv/race_sweep.mjs [--trials N] [--seed U32] [--label NAME] [--scenario NAME] [--conditions JSON]',
  'The default runs 2,000 paired trials per route for every scenario. Repeat --scenario to select a subset.',
  'Scenarios: ' + Object.keys(scenarios).join(', '),
  'Use --conditions to override named inputs in every selected scenario. Wind is m/s; other inputs are percentages.',
  'Use the same seed range to repeat a batch, or start a fresh one at the previous seed + trials.',
  'Writes one JSON report to stdout.',
].join('\n');

function readOptions(args) {
  const settings = { trials: 2000, seed: 1, label: 'unspecified', names: [], conditions: {} };
  for (let i = 0; i < args.length; i += 2) {
    const flag = args[i];
    const value = args[i + 1];
    if (value === undefined || value.startsWith('--')) throw new Error('Missing value for ' + flag);
    switch (flag) {
      case '--label': settings.label = value; break;
      case '--scenario':
        if (!Object.hasOwn(scenarios, value)) throw new Error('Unknown scenario: ' + value);
        if (!settings.names.includes(value)) settings.names.push(value);
        break;
      case '--trials':
      case '--seed':
        if (!/^\d+$/.test(value)) throw new Error(flag + ' needs an unsigned integer');
        settings[flag.slice(2)] = Number(value);
        break;
      case '--conditions': {
        const conditions = JSON.parse(value);
        if (!conditions || Array.isArray(conditions) || typeof conditions !== 'object') {
          throw new Error('--conditions needs a JSON object');
        }
        for (const [key, number] of Object.entries(conditions)) {
          if (!Object.hasOwn(DEFAULTS, key) || !Number.isFinite(number) || number < 0 ||
              number > (key === 'wind' ? 60 : 100)) throw new Error('Invalid condition: ' + key);
        }
        Object.assign(settings.conditions, conditions);
        break;
      }
      default: throw new Error('Unknown flag: ' + flag);
    }
  }
  if (!settings.names.length) settings.names = Object.keys(scenarios);
  return settings;
}

function sha256(content) {
  return createHash('sha256').update(content).digest('hex');
}

function run(options) {
  const { trials, seed, label } = options;
  const sources = {};
  for (const path of ['web/race-model.js', 'web/race-decision.js', 'fpv/race_sweep.mjs']) {
    sources[path] = sha256(readFileSync(new URL('../' + path, import.meta.url)));
  }
  const results = options.names.map(name => {
    const conditions = { ...DEFAULTS, ...scenarios[name], ...options.conditions };
    const { selected, routes } = evaluateRace(conditions, { trials, seed });
    return { name, conditions, selectedId: selected?.id ?? null, routes };
  });
  return {
    schema: 'fpv-race-sweep-v1',
    label,
    runtime: { node: process.version, platform: process.platform, arch: process.arch },
    sourcesSha256: sources,
    seeds: { first: seed, lastInclusive: seed + trials - 1, trialsPerRoute: trials },
    pairing: 'Every route and scenario shares trial IDs. Section seeds mix the trial ID and absolute section index.',
    ranking: 'Lowest median remaining time among successful finishes, then most finishes, then route ID. Zero finishes is unrankable.',
    interval: 'Pointwise two-sided Wilson 95% interval for the modeled finish probability. Input error percentages are simulator settings.',
    units: { time: 's', entrySpeed: 'm/s', wind: 'm/s', rain: '%', damage: '%', controlErrors: '%' },
    course: COURSE.sections.map(({ id, name, options }) => ({
      id, name, options: options.map(({ id, name }) => ({ id, name })),
    })),
    resultsSha256: sha256(JSON.stringify(results)),
    scenarios: results,
  };
}

if (process.argv.slice(2).includes('--help')) {
  console.log(usage);
} else {
  try {
    const options = readOptions(process.argv.slice(2));
    console.log(JSON.stringify(run(options)));
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
