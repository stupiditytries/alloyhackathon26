const indexURL = new URL('./measured/index.json', document.baseURI);
const storageDirectory = new URL('.', indexURL);

export function artifactLink(value, manifestURL) {
  if (typeof value !== 'string' || !value.trim()) return null;
  try {
    const url = new URL(value, manifestURL);
    return url.origin === storageDirectory.origin && url.pathname.startsWith(storageDirectory.pathname)
      && !url.username && !url.password && !url.search && !url.hash ? url.href : null;
  } catch {
    return null;
  }
}

export async function readJSON(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error('Could not load the measured data.');
  return response.json();
}

async function indexManifests(urls) {
  const loaded = await Promise.allSettled(urls.map(async (url) => {
    const bundle = await readJSON(url);
    if (bundle?.version !== 2 || !Array.isArray(bundle.runs)) throw new Error('Expected a version 2 run manifest.');
    return bundle.runs.map((run) => ({ run, manifestURL: url }));
  }));
  const runs = new Map();
  for (const manifest of loaded) {
    if (manifest.status !== 'fulfilled') continue;
    for (const entry of manifest.value) {
      const { run } = entry;
      if (typeof run?.run_id !== 'string' || !run.run_id.trim() || runs.has(run.run_id)
        || typeof run.course_id !== 'string' || typeof run.finished !== 'boolean'
        || !Number.isFinite(run.time_s) || run.time_s < 0) continue;
      runs.set(run.run_id, entry);
    }
  }
  return runs;
}

export function loadFeaturedRuns(path) {
  const url = artifactLink(path, indexURL);
  return url ? indexManifests([url]) : Promise.resolve(new Map());
}

async function loadRuns() {
  const index = await readJSON(indexURL);
  if (index?.version !== 1 || !Array.isArray(index.manifests)) throw new Error('Expected a version 1 manifest index.');
  const urls = [...new Set(index.manifests.map((entry) => artifactLink(entry, indexURL)).filter(Boolean))];
  return indexManifests(urls);
}

let measuredRuns;

export function loadMeasuredRuns() {
  return measuredRuns ??= loadRuns().catch(() => new Map());
}
