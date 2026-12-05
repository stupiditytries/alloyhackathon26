import { courseLabel, setMeasuredRuns, setRunCourse } from './measured.js';
import { loadFeaturedRuns, loadMeasuredRuns } from './measured-index.js';
import { measuredPilot } from './route-results.js';
import { isCourseMap } from './course-map.js';
import { isGauntletScene } from './gauntlet.js';
import { courseRoutes as routes, createCourse } from './scene.js';

const get = (id) => document.getElementById(id);
const debugMode = get('debug-mode');
const featuredCourseURL = './demo-course.run.json';
let featuredCourse;
let featuredRuns = new Map();
let debugSources;
const state = { dataset: null, surface: 'wet', wind: 'gusty', route: 'beam', run: 0, elapsed: 0, animation: null };
let activeMap = null;
let activeGeometry = null;
let selectedPath = [];
let indexedRuns = new Map();
let openRequest = 0;
const bundledCourses = new Map();
const measuredCourses = new Map();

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
  }, renderWholeRoutes, renderRiskInspector);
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
get('conditions').querySelectorAll('fieldset input').forEach((input) => input.addEventListener('change', () => {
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
    if (isCourseMap(data) || isGauntletScene(data)) showMap(data);
    else setDataset(validate(data));
  } catch (error) {
    if (request === openRequest) get('notice').textContent = 'Could not import JSON. ' + error.message;
  }
});

const shortNumber = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 });
let renderedRouteChoices = null;

function renderWholeRoutes(paths, selected) {
  const picker = get('whole-route-select');
  if (renderedRouteChoices !== paths) {
    picker.replaceChildren(...paths.map((path, index) => {
      const choices = path.map(({ choice }) => choice?.[0]?.toUpperCase()).filter(Boolean);
      const names = path.map(({ obstacle }) => obstacle.replaceAll('_', ' ')).join(' → ');
      return new Option(choices.length === path.length ? choices.join('-') + ' · ' + names : names, String(index));
    }));
    renderedRouteChoices = paths;
  }
  picker.value = String(selected);
  selectedPath = (paths[selected] ?? []).map(({ id }) => id);
  renderPilotEvidence();
}

function renderPilotEvidence() {
  const cells = measuredPilot(indexedRuns, activeGeometry, selectedPath);
  const status = get('route-evidence');
  if (!cells.length) {
    status.textContent = 'No sweep data yet';
    return;
  }
  const counts = cells.map(({ coefficient, finishes, trials, invalid }) => {
    const excluded = invalid ? ' (' + invalid + ' invalid)' : '';
    return 'μ ' + coefficient.toFixed(2) + ' ' + finishes + '/' + trials + excluded;
  });
  status.textContent = 'Measured pilot · ' + counts.join(' · ') + ' · Reliability limit unavailable';
}

function registerMeasuredRuns(runs) {
  indexedRuns = runs;
  if (debugMode.checked) setMeasuredRuns(new Map([...runs, ...featuredRuns]));
  renderPilotEvidence();
  const picker = get('course-picker');
  const authoredIds = new Set(Array.from(picker.options).map(({ value }) => value));
  for (const { run } of runs.values()) {
    if (authoredIds.has(run.course_id)) continue;
    if (measuredCourses.has(run.course_id)) continue;
    measuredCourses.set(run.course_id, courseLabel(run));
    picker.add(new Option(courseLabel(run), run.course_id));
  }
  picker.hidden = bundledCourses.size === 0 && measuredCourses.size === 0;
}

function renderRiskInspector(path) {
  const inspector = get('risk-inspector');
  inspector.hidden = !path?.risks.length;
  if (inspector.hidden) return;
  const title = document.createElement('strong');
  title.textContent = path.obstacle.replaceAll('_', ' ');
  const details = document.createElement('dl');
  for (const risk of path.risks) {
    if (!risk.observed) continue;
    const label = document.createElement('dt');
    label.textContent = risk.observed.label;
    const value = document.createElement('dd');
    value.textContent = [shortNumber.format(risk.observed.value), risk.observed.units].filter(Boolean).join(' ');
    details.append(label, value);
  }
  const note = document.createElement('span');
  note.textContent = 'No matched trial for this branch.';
  inspector.replaceChildren(title, details, note);
}

get('whole-route-select').addEventListener('change', (event) => course?.selectWholePath(Number(event.target.value)));

function selectMapRoute(id) {
  const buttons = get('map-route-list').querySelectorAll('button');
  for (const button of buttons) button.setAttribute('aria-pressed', String(button.dataset.route === id));
  course.highlightMapRoute(id);
}

const svgNS = 'http://www.w3.org/2000/svg';
function svgElement(name, attributes, text) {
  const element = document.createElementNS(svgNS, name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  if (text) element.textContent = text;
  return element;
}

// End-on cross-section of the banked lane, looking downrange (+x): the +y (arc) edge is on the
// left and high, the -y (pit) edge on the right and low. Drawn at one uniform scale.
function drawBankSection(lane) {
  const degrees = Math.abs(lane.bank_deg);
  const angle = degrees * Math.PI / 180;
  const scale = Math.min(180, 128 / lane.width); // px per metre, same on both axes
  const depth = 0.17 * scale;
  const half = lane.width * scale / 2;
  const [cos, sin] = [Math.cos(angle), Math.sin(angle)];
  const high = [-half * cos, -half * sin];
  const low = [half * cos, half * sin];
  const under = ([x, y]) => [x - depth * sin, y + depth * cos];
  const points = [high, low, under(low), under(high)].map((point) => point.join(',')).join(' ');
  const dropMetres = lane.width * Math.sin(angle);
  const arc = 1.45 * half; // long radius so a 5° wedge is readable
  const arcEnd = [high[0] + arc * cos, high[1] + arc * sin];
  const group = svgElement('g', { transform: 'translate(0,-4)' });
  group.append(
    svgElement('line', { class: 'level', x1: high[0] - 14, y1: high[1], x2: low[0] + 16, y2: high[1] }),
    svgElement('polygon', { class: 'surface', points }),
    svgElement('path', { class: 'angle', d: `M${high[0] + arc},${high[1]} A${arc},${arc} 0 0 1 ${arcEnd[0]},${arcEnd[1]}` }),
    svgElement('text', { class: 'angle-label', x: high[0] + arc - 22, y: high[1] - 6 }, shortNumber.format(degrees) + '°'),
    svgElement('line', { class: 'drop', x1: low[0] + 9, y1: high[1], x2: low[0] + 9, y2: low[1] }),
    svgElement('line', { class: 'drop', x1: low[0] + 5, y1: low[1], x2: low[0] + 13, y2: low[1] }),
    svgElement('text', { class: 'pit', x: low[0] + 2, y: low[1] + depth + 15, 'text-anchor': 'end' },
      'pit side ↓'),
    svgElement('text', { class: 'pit', x: low[0] + 13, y: high[1] - 7, 'text-anchor': 'end' },
      '−' + shortNumber.format(Math.round(dropMetres * 1000) / 10) + ' cm'),
    svgElement('text', { class: 'muted', x: high[0], y: under(high)[1] + 14 }, 'arc side'),
  );
  const bar = 0.1 * scale;
  group.append(
    svgElement('line', { class: 'level', x1: -bar / 2, y1: 58, x2: bar / 2, y2: 58, 'stroke-dasharray': 'none' }),
    svgElement('text', { class: 'muted', x: 0, y: 70, 'text-anchor': 'middle' }, '10 cm'),
  );
  return group;
}

function updateBankSection(lane) {
  const section = get('bank-section');
  section.hidden = !lane;
  if (!lane) return;
  const degrees = lane.bank_deg;
  const width = shortNumber.format(lane.width) + ' m';
  get('bank-section-label').textContent = 'Fast lane · ' + shortNumber.format(Math.abs(degrees)) + '° bank';
  get('bank-section-width').textContent = width + ' wide · looking downrange';
  const diagram = get('bank-section-diagram');
  diagram.replaceChildren(drawBankSection(lane));
  diagram.setAttribute('aria-label', 'Fast lane cross-section, magnified. ' + width + ' wide and banked '
    + Math.abs(degrees) + ' degrees from level; the pit-side edge sits '
    + shortNumber.format(Math.round(lane.width * Math.sin(Math.abs(degrees) * Math.PI / 180) * 1000) / 10)
    + ' cm lower.');
  course?.setCalloutListener(updateBankLeader); // re-render so the leader finds the now-visible lens
}

// The magnifier is hidden until the pointer is over the fast lane (map view) or a replayed
// robot walks across it; after a replay leaves the lane it lingers briefly, then fades out.
let replayCallout = null;
let replayLinger = 0;
function setBankActive(active) {
  const section = get('bank-section');
  if (active) section.dataset.active = '';
  else delete section.dataset.active;
}
function updateBankLeader(anchor) {
  if (replayCallout) return; // a replay owns the lens while it is open
  setBankActive(Boolean(anchor?.active));
  drawBankLeader(anchor);
}
window.addEventListener('bank-callout', ({ detail }) => {
  clearTimeout(replayLinger);
  if (!detail.active) {
    if (!replayCallout) return;
    const hide = () => {
      replayCallout = null;
      setBankActive(false);
    };
    if (detail.x === undefined) return hide();
    replayCallout = detail;
    drawBankLeader(detail);
    replayLinger = setTimeout(hide, 1500);
    return;
  }
  replayCallout = detail;
  setBankActive(true);
  drawBankLeader(detail);
});

function drawBankLeader(anchor) {
  const leader = document.querySelector('.bank-leader');
  const lens = get('bank-section-diagram');
  if (!leader || get('bank-section').hidden || !anchor?.inFrame || !anchor.active && !replayCallout) {
    leader?.setAttribute('data-off', '');
    return;
  }
  const frame = leader.getBoundingClientRect();
  const box = lens.getBoundingClientRect();
  const radius = box.width / 2;
  const centre = [box.left - frame.left + radius, box.top - frame.top + radius];
  const [dx, dy] = [anchor.x - centre[0], anchor.y - centre[1]];
  const distance = Math.hypot(dx, dy);
  if (distance <= radius + 4) {
    leader.setAttribute('data-off', '');
    return;
  }
  leader.removeAttribute('data-off');
  const line = get('bank-leader-line');
  line.setAttribute('x1', centre[0] + dx / distance * radius);
  line.setAttribute('y1', centre[1] + dy / distance * radius);
  line.setAttribute('x2', anchor.x);
  line.setAttribute('y2', anchor.y);
  get('bank-leader-dot').setAttribute('cx', anchor.x);
  get('bank-leader-dot').setAttribute('cy', anchor.y);
}

function showMap(data, bundledId = '', demo = {}) {
  if (!course && data) throw new Error('The 3D viewer needs WebGL to open a course map.');
  const preview = course?.showMap(data, demo.focus);
  activeMap = preview ?? null;
  updateBankSection(data?.atlas?.fork?.lanes?.find(({ id, width, bank_deg }) =>
    id === 'fast_lane' && Number.isFinite(bank_deg) && width > 0));
  activeGeometry = isCourseMap(data) ? data : null;
  selectedPath = [];
  const atlasOptions = get('atlas-options');
  atlasOptions.hidden = true;
  for (const checkbox of atlasOptions.querySelectorAll('input')) checkbox.checked = false;
  get('notice').textContent = '';
  resetReplay();
  for (const id of ['conditions', 'replay', 'results']) get(id).hidden = Boolean(preview);
  get('map-routes').hidden = !preview?.routes.size;
  get('toggle-paths').hidden = !preview?.routes.size;
  get('toggle-paths').setAttribute('aria-pressed', 'false');
  get('path-evaluation').hidden = true;
  get('route-choices').open = true;
  get('route-choices').hidden = false;
  get('course-picker').value = bundledId;
  setRunCourse(data?.course_id ?? data?.id ?? null, { ...demo, hideEmptyPicker: !debugMode.checked });
  if (!preview) return;
  get('source').hidden = debugMode.checked && Boolean(bundledId);
  get('source').textContent = demo.title ?? preview.title;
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
  if (demo.focus?.plannedPaths) get('toggle-paths').click();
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
    const data = entry.data ?? await fetchJSON('./courses/' + entry.metadata);
    if (request !== openRequest) return;
    showMap(data, id, entry);
    if (entry.data) return;
    const atlasResponse = await fetch('./courses/' + entry.metadata.replace(/\.run\.json$/, '.atlas.json'));
    if (atlasResponse.ok && atlasResponse.headers.get('content-type')?.includes('application/json') && request === openRequest) {
      const atlas = await atlasResponse.json();
      if (request !== openRequest) return;
      course.showAtlas(atlas, data);
      get('atlas-options').hidden = false;
    }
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
    if (typeof entry?.id !== 'string' || bundledCourses.has(entry.id) || typeof entry.title !== 'string'
      || typeof entry.metadata !== 'string' || !/^[a-z0-9_-]+\.run\.json$/i.test(entry.metadata)) continue;
    bundledCourses.set(entry.id, entry);
    const measuredOnly = Array.from(picker.options).find(({ value }) => value === entry.id);
    if (measuredOnly) {
      measuredOnly.textContent = entry.title;
      measuredCourses.delete(entry.id);
    } else {
      picker.add(new Option(entry.title, entry.id));
    }
  }
  picker.hidden = bundledCourses.size === 0 && measuredCourses.size === 0;
}

get('toggle-paths').addEventListener('click', (event) => {
  const control = event.currentTarget;
  const visible = control.getAttribute('aria-pressed') !== 'true';
  control.setAttribute('aria-pressed', String(visible));
  get('path-evaluation').hidden = !visible;
  get('route-choices').hidden = visible;
  course?.togglePaths(visible);
});
get('atlas-options').addEventListener('change', (event) => {
  course?.toggleAtlasLayer(event.target.value, event.target.checked);
});
get('course-picker').addEventListener('change', (event) => {
  const id = event.target.value;
  if (bundledCourses.has(id)) {
    setRunCourse(null);
    void openBundledCourse(id);
  } else if (measuredCourses.has(id)) {
    openRequest++;
    showMap(null);
    for (const panel of ['conditions', 'replay', 'results', 'map-routes']) get(panel).hidden = true;
    get('source').hidden = true;
    get('course-picker').value = id;
    setRunCourse(id, { standaloneCourse: true });
  } else if (!id) {
    openRequest++;
    showMap(null);
    render();
  }
});

let customDataset = false;
function setDataset(dataset) {
  customDataset = true;
  if (activeMap) showMap(null);
  state.dataset = dataset;
  get('notice').textContent = '';
  resetReplay();
  render();
}
async function loadDebugSources() {
  await Promise.all([
    loadBundledCourses(),
    loadMeasuredRuns().then(registerMeasuredRuns),
    fetchJSON('./runs.json').then((data) => {
      if (!customDataset) {
        state.dataset = validate(data);
        if (debugMode.checked && !activeMap && !get('replay').hidden) render();
      }
    }).catch((error) => {
      if (debugMode.checked && !customDataset && !activeMap) get('notice').textContent = error.message;
    }),
  ]);
}

debugMode.addEventListener('change', () => {
  document.body.toggleAttribute('data-debug', debugMode.checked);
  if (debugMode.checked) {
    if (!featuredCourse) {
      debugSources ??= loadDebugSources();
      return;
    }
    get('source').hidden = true;
    setMeasuredRuns(new Map([...indexedRuns, ...featuredRuns]));
    setRunCourse(featuredCourse.id, featuredCourse);
    debugSources ??= loadDebugSources();
  } else if (featuredCourse) {
    openRequest++;
    setMeasuredRuns(featuredRuns);
    showMap(featuredCourse.data, featuredCourse.id, featuredCourse);
  }
});

try {
  const bundle = await fetchJSON(featuredCourseURL);
  const data = bundle.course ?? bundle;
  if (!isCourseMap(data) && !isGauntletScene(data)) throw new Error('The demo course export is invalid.');
  const nodes = data.route_graph?.nodes;
  const focus = nodes ? { from: nodes[0]?.id, to: nodes.at(-1)?.id } : undefined;
  featuredCourse = {
    id: data.course_id ?? data.id, title: data.title ?? data.atlas.name, data, focus,
    courseRevision: bundle.courseRevision,
  };
  bundledCourses.set(featuredCourse.id, featuredCourse);
  get('course-picker').add(new Option(featuredCourse.title, featuredCourse.id));
  get('course-picker').hidden = false;
  showMap(data, featuredCourse.id, featuredCourse);
  if (debugMode.checked) debugSources ??= loadDebugSources();
  if (bundle.runManifest && featuredCourse.courseRevision) {
    void loadFeaturedRuns(bundle.runManifest).then((runs) => {
      featuredRuns = runs;
      setMeasuredRuns(debugMode.checked ? new Map([...indexedRuns, ...featuredRuns]) : featuredRuns);
    });
  }
} catch (error) {
  get('notice').textContent = error.message;
  if (debugMode.checked) debugSources ??= loadDebugSources();
}
