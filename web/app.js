import { isCourseMap } from './course-map.js';
import { courseRoutes as routes, createCourse } from './scene.js';

const get = (id) => document.getElementById(id);
const state = { dataset: null, surface: 'wet', wind: 'gusty', route: 'beam', run: 0, elapsed: 0, animation: null };
let activeMap = null;
let openRequest = 0;
const bundledCourses = new Map();

const seconds = (value) => value.toFixed(1) + ' s';

function validate(data) {
  if (data?.version !== 1 || typeof data.source !== 'string' || !data.source.trim() || !Array.isArray(data.runs)) {
    throw new Error('Choose a v1 results file with a source and runs array.');
  }
  const ids = new Set();
  for (const run of data.runs) {
    if (!run || typeof run.id !== 'string' || !run.id.trim() || ids.has(run.id)
      || !routes.some((route) => route.id === run.route) || !['dry', 'wet'].includes(run.surface)
      || !['calm', 'gusty'].includes(run.wind) || typeof run.finished !== 'boolean'
      || !Number.isFinite(run.time_s) || run.time_s < 0
      || (run.fail_point !== null && (run.finished || !Number.isFinite(run.fail_point) || run.fail_point < 0 || run.fail_point > 1))) {
      throw new Error('Invalid trial or duplicate trial ID: ' + (run?.id ?? '(missing)'));
    }
    ids.add(run.id);
  }
  return data;
}

function conditionRuns() {
  return state.dataset?.runs.filter((run) => run.surface === state.surface && run.wind === state.wind) ?? [];
}

function routeRuns() {
  return conditionRuns().filter((run) => run.route === state.route);
}

function currentRun() {
  return routeRuns()[state.run];
}

function statsFor(runs) {
  const times = runs.filter((run) => run.finished).map((run) => run.time_s).sort((first, second) => first - second);
  const middle = Math.floor(times.length / 2);
  return {
    total: runs.length,
    finishes: times.length,
    median: times.length ? (times[Math.floor((times.length - 1) / 2)] + times[middle]) / 2 : null,
  };
}

function renderResults() {
  const runs = conditionRuns();
  get('run-count').textContent = runs.length + (runs.length === 1 ? ' trial' : ' trials');
  const results = routes.map((route) => ({ ...route, ...statsFor(runs.filter((run) => run.route === route.id)) }));
  const list = get('route-list');
  const focused = list.contains(document.activeElement);
  list.replaceChildren(...results.map((route) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'route';
    button.dataset.route = route.id;
    button.setAttribute('aria-pressed', String(state.route === route.id));
    // Route labels come from local definitions, and the rest of the markup uses computed numbers.
    button.innerHTML = '<span class="route-head"><span class="route-name">' + route.name + '</span><span class="route-width">' + route.width
      + '</span></span><span class="metrics"><span>' + (route.total
        ? '<strong>' + route.finishes + '/' + route.total + '</strong> finish'
        : 'No trials')
      + '</span><span>' + (route.median === null ? 'No median' : '<strong>' + seconds(route.median) + '</strong> median')
      + '</span></span>';
    button.addEventListener('click', () => selectRoute(route.id));
    return button;
  }));
  if (focused) list.querySelector('[aria-pressed="true"]')?.focus();
}

function renderReplay() {
  const run = currentRun();
  const list = get('trials');
  const focused = list.contains(document.activeElement);
  list.replaceChildren(...routeRuns().map((trial, index) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'trial';
    button.dataset.failed = String(!trial.finished);
    button.textContent = String(index + 1);
    button.setAttribute('aria-label', 'Trial ' + (index + 1) + (trial.finished ? ', finished' : ', failed'));
    button.setAttribute('aria-pressed', String(state.run === index));
    button.addEventListener('click', () => {
      pause();
      state.run = index;
      state.elapsed = 0;
      renderReplay();
    });
    return button;
  }));
  if (focused) list.querySelector('[aria-pressed="true"]')?.focus();
  get('run-outcome').textContent = run ? (run.finished ? 'Finished' : 'Did not finish') : 'No trials for this route';
  get('replay-note').textContent = run
    ? (run.finished || run.fail_point !== null ? 'Replay estimates position from the trial summary.' : 'This failed run has no recorded stopping point.')
    : '';
  get('play').disabled = !run || run.time_s === 0;
  get('scrub').disabled = !run || run.time_s === 0;
  renderTime(run);
}

function resetReplay() {
  pause();
  state.run = 0;
  state.elapsed = 0;
}

function selectRoute(id) {
  state.route = id;
  resetReplay();
  renderResults();
  renderReplay();
}

function render() {
  get('source').hidden = false;
  get('source').textContent = state.dataset?.source ?? 'No runs loaded';
  const wind = state.wind === 'calm' ? 'no gust' : '3% steady / 8% gust';
  get('condition-details').textContent = 'Demo μ ' + (state.surface === 'dry' ? '0.80' : '0.45') + '  ·  ' + wind;
  renderResults();
  renderReplay();
}

let course;
try {
  course = createCourse(get('course'), (id) => {
    if (activeMap) selectMapRoute(id);
    else selectRoute(id);
  });
} catch (error) {
  console.warn('3D course initialization failed:', error);
  get('scene-message').textContent = '3D view unavailable. Results and trial timings are still available.';
  get('orbit').disabled = true;
  get('top-view').disabled = true;
}

for (const [id, top] of [['orbit', false], ['top-view', true]]) {
  get(id).addEventListener('click', () => {
    course?.view(top);
    get('orbit').setAttribute('aria-pressed', String(!top));
    get('top-view').setAttribute('aria-pressed', String(top));
    get('map-controls').textContent = top ? 'Scroll to zoom' : 'Drag to orbit · Scroll to zoom';
  });
}

function renderTime(run) {
  const duration = run?.time_s ?? 0;
  const percent = duration ? state.elapsed / duration : 0;
  get('scrub').value = percent;
  get('scrub').style.setProperty('--played', percent * 100 + '%');
  get('scrub').setAttribute('aria-valuetext', run ? seconds(state.elapsed) + ' of ' + seconds(duration) : 'No trial');
  get('time').textContent = run ? seconds(state.elapsed) + ' / ' + seconds(duration) : '—';
  course?.update({ ...state, run });
}

function pause() {
  if (state.animation !== null) cancelAnimationFrame(state.animation);
  state.animation = null;
  get('play').textContent = 'Play';
}

get('play').addEventListener('click', () => {
  if (state.animation !== null) {
    pause();
    return;
  }
  const run = currentRun();
  if (!run || run.time_s === 0) return;
  if (state.elapsed >= run.time_s) state.elapsed = 0;
  const started = performance.now() - state.elapsed * 1000;
  get('play').textContent = 'Pause';
  function tick(now) {
    state.elapsed = Math.min(run.time_s, (now - started) / 1000);
    renderTime(run);
    if (state.elapsed >= run.time_s) pause();
    else state.animation = requestAnimationFrame(tick);
  }
  state.animation = requestAnimationFrame(tick);
});
get('scrub').addEventListener('input', (event) => {
  const run = currentRun();
  if (!run) return;
  pause();
  state.elapsed = Number(event.target.value) * run.time_s;
  renderTime(run);
});
document.querySelectorAll('fieldset input').forEach((input) => input.addEventListener('change', () => {
  state[input.name] = input.value;
  resetReplay();
  render();
}));
get('import-button').addEventListener('click', () => get('import-file').click());
get('import-file').addEventListener('change', async (event) => {
  const file = event.target.files[0];
  event.target.value = '';
  if (!file) return;
  const request = ++openRequest;
  try {
    const data = JSON.parse(await file.text());
    if (request !== openRequest) return;
    if (isCourseMap(data)) showMap(data);
    else setDataset(validate(data));
  } catch (error) {
    if (request === openRequest) get('notice').textContent = 'Could not import JSON. ' + error.message;
  }
});

get('demo-button').addEventListener('click', () => {
  openRequest++;
  showMap(null);
  render();
});

function selectMapRoute(id) {
  const buttons = get('map-route-list').querySelectorAll('button');
  for (const button of buttons) button.setAttribute('aria-pressed', String(button.dataset.route === id));
  course.highlightMapRoute(id);
}

function showMap(data, bundledId = '') {
  if (!course && data) throw new Error('The 3D viewer needs WebGL to open a course map.');
  const preview = course?.showMap(data);
  activeMap = preview ?? null;
  get('notice').textContent = '';
  resetReplay();
  for (const id of ['conditions', 'replay', 'results']) get(id).hidden = Boolean(preview);
  get('map-routes').hidden = !preview;
  get('demo-button').hidden = !preview;
  get('course-picker').value = bundledId;
  if (!preview) return;
  get('source').hidden = Boolean(bundledId);
  get('source').textContent = preview.title;
  get('map-title').textContent = 'Course routes';
  get('map-route-count').textContent = preview.routes.size + (preview.routes.size === 1 ? ' route' : ' routes');
  const buttons = Array.from(preview.routes, ([id, route]) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'map-route';
    button.dataset.route = id;
    button.setAttribute('aria-pressed', 'false');
    const stageLabel = route.stage ? 'Stage ' + route.stage + ' · ' : '';
    button.textContent = stageLabel + route.name;
    button.addEventListener('click', () => selectMapRoute(id));
    return button;
  });
  get('map-route-list').replaceChildren(...buttons);
}

function fetchJSON(path) {
  return fetch(path).then((response) => {
    if (!response.ok) throw new Error('Could not load ' + path + '.');
    return response.json();
  });
}

async function openBundledCourse(id) {
  const entry = bundledCourses.get(id);
  if (!entry) return;
  const request = ++openRequest;
  try {
    const data = await fetchJSON('./courses/' + entry.metadata);
    if (request === openRequest) showMap(data, id);
  } catch (error) {
    if (request === openRequest) get('notice').textContent = error.message;
  }
}

async function loadBundledCourses() {
  let entries;
  try {
    entries = await fetchJSON('./courses/index.json');
  } catch {
    return;
  }
  if (!Array.isArray(entries) || !course) return;
  const picker = get('course-picker');
  for (const entry of entries) {
    if (typeof entry?.id !== 'string' || typeof entry.title !== 'string'
      || typeof entry.metadata !== 'string' || !/^[a-z0-9_-]+\.run\.json$/i.test(entry.metadata)) continue;
    bundledCourses.set(entry.id, entry);
    picker.add(new Option(entry.title, entry.id));
  }
  picker.hidden = bundledCourses.size === 0;
  if (openRequest === 0 && !picker.hidden) {
    const firstCourse = bundledCourses.has('first_footing') ? 'first_footing' : bundledCourses.keys().next().value;
    await openBundledCourse(firstCourse);
  }
}

get('course-picker').addEventListener('change', (event) => openBundledCourse(event.target.value));

let customDataset = false;
function setDataset(dataset) {
  customDataset = true;
  if (activeMap) showMap(null);
  state.dataset = dataset;
  get('notice').textContent = '';
  resetReplay();
  render();
}
render();
const loadCourses = loadBundledCourses();
try {
  const samples = validate(await fetchJSON('./runs.json'));
  if (!customDataset) {
    state.dataset = samples;
    if (!activeMap) render();
  }
} catch (error) {
  if (!customDataset && !activeMap) get('notice').textContent = error.message;
}
await loadCourses;
