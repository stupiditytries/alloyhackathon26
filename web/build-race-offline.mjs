#!/usr/bin/env node
// From the repository root: node web/build-race-offline.mjs [output.html]
import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { build } from 'vite';

const root = fileURLToPath(new URL('./', import.meta.url));
const output = process.argv[2] ? resolve(process.argv[2])
  : fileURLToPath(new URL('../robotics_course/viewer/race-planner.html', import.meta.url));
const workerCall = /new Worker\(new URL\(["']\.\/race-worker\.js["'],\s*import\.meta\.url\),\s*\{\s*type:\s*["']module["']\s*\}\)/;

// Vite's inline worker constructor builds a self-contained Blob worker, also
// supported when the containing page has an opaque file:// origin.
const inlineRaceWorker = {
  name: 'inline-race-worker',
  enforce: 'pre',
  transform(code, id) {
    if (!id.endsWith('/race-view.js')) return;
    if (!workerCall.test(code)) this.error('The race worker entry could not be identified.');
    return 'import OfflineRaceWorker from "./race-worker.js?worker&inline";\n' +
      code.replace(workerCall, 'new OfflineRaceWorker()');
  },
};

const evidence = JSON.parse(await readFile(resolve(root, 'public/race-evidence.json'), 'utf8'));
const archive = await readFile(resolve(root, 'public/race-simulation-results.zip'));
evidence.archiveDataUrl = 'data:application/zip;base64,' + archive.toString('base64');
const bundle = await build({
  root, configFile: false, base: './', publicDir: false, logLevel: 'warn',
  plugins: [inlineRaceWorker],
  build: {
    write: false, assetsInlineLimit: () => true, modulePreload: false,
    rolldownOptions: { input: resolve(root, 'race.html') },
  },
});
const files = bundle.output;
const page = files.find(file => file.fileName === 'race.html');
const scripts = files.filter(file => file.type === 'chunk');
const styles = files.filter(file => file.fileName.endsWith('.css'));
if (!page || scripts.length !== 1 || styles.length !== 1 || files.length !== 3) {
  throw new Error('Expected one race HTML entry, one bundled script and one self-contained stylesheet.');
}

const evidenceTag = '<script type="application/json" id="race-batch-data">' +
  JSON.stringify(evidence).replace(/</g, '\\u003c') + '</script>';
const safeScript = scripts[0].code.replace(/<\/script/gi, '<\\/script');
const html = String(page.source)
  .replace(/<script\b[^>]*\bsrc="[^"]+"[^>]*><\/script>/, () => evidenceTag + '\n<script type="module">' + safeScript + '</script>')
  .replace(/<link\b[^>]*\brel="stylesheet"[^>]+>/, () => '<style>' + styles[0].source + '</style>')
  .replace(/href="\.\/index\.html" aria-label="Pathproof home"/, 'href="#course-name" aria-label="Race course"')
  .replace(/<nav aria-label="Viewer">[^<]*(?:<a\b[^>]*>[^<]*<\/a>\s*)+<\/nav>/, '<nav aria-label="Planner"><a href="#conditions-title">Conditions</a><a href="#ranking-title">Route comparison</a></nav>');
if (!html.includes(evidenceTag) || /<(script|link)\b[^>]*(src|href)="(?:\.\/)?assets\//.test(html)) {
  throw new Error('The standalone page still contains an external bundle reference.');
}
await writeFile(output, html);
console.log(output);
