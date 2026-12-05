import { artifactLink, readJSON } from './measured-index.js';

const time = (value) => value.toFixed(2) + ' s';
const get = (id) => document.getElementById(id);
const workspace = get('course-workspace');
const selector = get('measured-run');
let activeCourse = null;
let standalone = false;
let runScope = {};
let options = new Map();
let requestId = 0;
let stopReplay = null;
let openGhosts;
export function setGhostViewer(open) { openGhosts = open; }
const ghostOption = 'ghost-batch';
const customOption = 'custom-replay';
const previewOption = 'proof-off', onOption = 'proof-on';
const modeButtons = document.querySelectorAll('[data-mode]');
function syncModes() {
  for (const button of modeButtons) {
    button.disabled = !hasGhosts();
    button.setAttribute('aria-pressed', String(button.dataset.mode === selector.value || (button.dataset.mode === ghostOption && selector.value === customOption)));
  }
}
for (const button of modeButtons) button.addEventListener('click', () => {
  selector.value = button.dataset.mode;
  selector.dispatchEvent(new Event('change'));
});
function hasGhosts() { return openGhosts && activeCourse === 'three_ball_ninja_gauntlet' && !standalone; }

export function courseLabel(run) {
  return run.course_title ?? run.course_id.replace(/[_-]/g, ' ')
    .replace(/\b(g1|[a-z])/g, (word) => word.toUpperCase());
}

function externalLink(value) {
  if (typeof value !== 'string') return null;
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

function readCheckpoints(bundle, run) {
  if (bundle?.version !== 1 || bundle.run_id !== run.run_id || !Array.isArray(bundle.events)) return [];
  const checkpoints = bundle.events.filter((event) => event?.type === 'checkpoint' && Number.isFinite(event.time_s));
  let previousTime = -Infinity;
  for (const event of checkpoints) {
    if (!Number.isInteger(event.checkpoint) || event.checkpoint < 1
      || event.time_s < 0 || event.time_s <= previousTime || event.time_s > run.time_s) return [];
    previousTime = event.time_s;
  }
  return checkpoints;
}

function showRecordedView(visible) {
  get('measured-view').hidden = !visible;
  get('course').hidden = visible || standalone;
  if (visible || standalone) workspace.dataset.recordedView = visible ? 'playback' : 'empty';
  else delete workspace.dataset.recordedView;
  get('recording-message').textContent = standalone && !visible ? 'Select a run to view its recording.' : '';
}

function clearRun() {
  requestId++;
  stopReplay?.();
  stopReplay = null;
  get('measured-run-panel').hidden = true;
  get('trajectory-controls').hidden = true;
  get('trajectory-provenance').textContent = '';
  get('measured-replay-error').textContent = '';
  get('measured-details').open = false;
  get('replay-junction').hidden = true;
  get('replay-segment').textContent = '';
  showRecordedView(false);
  return requestId;
}

function showDetails(run, manifestURL) {
  get('measured-run-panel').hidden = false;
  get('measured-duration').textContent = time(run.time_s);
  get('measured-engine').textContent = run.engine ?? '';
  get('measured-status').textContent = run.display_outcome ?? (run.finished ? 'Finished' : 'Did not finish');
  if (run.section === 'fork') {
    get('replay-segment').textContent = run.finished
      ? 'Approach recording ends at the junction. The Gauntlet starts there from a separate reset.'
      : 'Approach recording ends before the junction.';
    const continuation = [...options.values()].find(({ run: next }) => next.course_id === run.course_id
      && next.course_revision === run.course_revision && next.section === 'gauntlet');
    const junction = get('replay-junction');
    junction.value = continuation?.run.run_id ?? '';
    junction.hidden = !run.finished || !continuation;
  } else if (run.section === 'spliced') {
    get('replay-segment').textContent = 'Spliced at the junction (' + time(run.splice_time_s ?? 0)
      + '): the fork recording, then the Gauntlet tape from its own reset. Obstacles start their cycle at the join.';
  } else if (run.section === 'gauntlet') {
    get('replay-segment').textContent = 'Separate recording from the junction reset.';
  }
  const details = [];
  if (Number.isFinite(run.conditions?.friction_coefficient)) details.push('Surface friction ' + run.conditions.friction_coefficient.toFixed(2));
  if (run.last_contact_gate) details.push('Last confirmed gate ' + run.last_contact_gate.replaceAll('_', ' '));
  get('measured-seed').textContent = details.join(' · ');
  get('measured-checkpoints').replaceChildren();
  const links = [
    ['Alloy Mission', externalLink(run.mission_url)],
    ['Recorded video', externalLink(run.video_url)],
    ['Source data', externalLink(run.source_url)],
    ['MCAP recording', artifactLink(run.mcap, manifestURL)],
  ];
  get('measured-links').replaceChildren(...links.filter(([, href]) => href).map(([label, href]) => {
    const anchor = document.createElement('a');
    anchor.textContent = label;
    anchor.href = href;
    anchor.target = '_blank';
    anchor.rel = 'noopener';
    return anchor;
  }));
}

function showCheckpointDetails(checkpoints) {
  get('measured-checkpoints').replaceChildren(...checkpoints.map((event) => {
    const row = document.createElement('li');
    row.textContent = 'Checkpoint ' + event.checkpoint;
    const duration = document.createElement('span');
    duration.textContent = time(event.time_s);
    row.append(duration);
    return row;
  }));
}

async function showRun({ run, manifestURL }) {
  const request = clearRun();
  if (run.course_id !== activeCourse) return;
  showDetails(run, manifestURL);
  const trajectoryURL = artifactLink(run.trajectory, manifestURL);
  const packMapURL = artifactLink(run.scene_metadata, manifestURL);
  const jointURL = artifactLink(run.articulated_trajectory, manifestURL);
  const modelURL = artifactLink(run.robot_model, manifestURL);
  const eventsURL = artifactLink(run.events, manifestURL);
  const checkpoints = eventsURL
    ? readJSON(eventsURL).then((events) => readCheckpoints(events, run)).catch(() => [])
    : Promise.resolve([]);
  void checkpoints.then((events) => {
    if (request === requestId) showCheckpointDetails(events);
  });
  if (!trajectoryURL) {
    if (standalone) get('recording-message').textContent = 'This run has no recorded 3D poses.';
    return;
  }
  if (standalone) get('recording-message').textContent = 'Loading replay…';

  try {
    const [recording, viewer, packMap, events] = await Promise.all([
      readJSON(trajectoryURL), import('./trajectory.js'),
      packMapURL ? readJSON(packMapURL) : null, checkpoints,
    ]);
    if (request !== requestId) return;
    let articulation = null;
    if (modelURL && (jointURL || run.recorded_body_poses === true)) {
      try {
        const joints = jointURL ? await readJSON(jointURL) : recording;
        articulation = await viewer.prepareArticulation(recording, joints, modelURL);
      } catch {
        // Pelvis-only replay is available when the optional articulated asset cannot load.
      }
    }
    if (request !== requestId) {
      viewer.disposeArticulation(articulation);
      return;
    }
    showRecordedView(true);
    get('trajectory-controls').hidden = false;
    try {
      stopReplay = viewer.openTrajectory(recording, run, workspace, {
        packMap, checkpoints: events, articulation, focus: runScope.focus, startTime: runScope.startTime,
      });
    } catch (error) {
      viewer.disposeArticulation(articulation);
      throw error;
    }
    get('trajectory-provenance').textContent = articulation
      ? (articulation.recordedQpos ? 'Unitree G1 · recorded joints' : 'Unitree G1 · verified joint motion')
      : packMap ? 'Recorded pelvis track · no joint recording · static obstacles' : 'Recorded pelvis track · no joint recording';
  } catch (error) {
    if (request === requestId) {
      showRecordedView(false);
      get('trajectory-controls').hidden = true;
      if (standalone) get('recording-message').textContent = error.message;
      else get('measured-replay-error').textContent = error.message;
    }
  }
}

function updateRunPicker() {
  const selectedRun = selector.value;
  const entries = Array.from(options.values()).filter(({ run }) => run.course_id === activeCourse
    && (!runScope.courseRevision || run.course_revision === runScope.courseRevision)
    && (!runScope.runIds || runScope.runIds.includes(run.run_id)));
  if (runScope.runIds) entries.sort((a, b) => runScope.runIds.indexOf(a.run.run_id) - runScope.runIds.indexOf(b.run.run_id));
  const placeholder = entries.length ? (standalone ? 'Choose a measured run' : 'Measured runs') : 'No measured runs';
  const planned = runScope.focus?.plannedPaths;
  const forkIndex = planned?.[0]?.findIndex((lane, index) => planned.some((path) => path[index] !== lane)) ?? -1;
  selector.replaceChildren(new Option(placeholder, ''), ...entries.map(({ run }) => {
    const shortId = run.run_id.length > 22 ? run.run_id.slice(0, 9) + '…' : run.run_id;
    const friction = run.conditions?.friction_coefficient;
    const lane = forkIndex >= 0 ? run.planned_route_ids?.[forkIndex]?.replace(/^s\d+_(left|right)_/, '').replaceAll('_', ' ') : '';
    const labels = lane ? [lane[0].toUpperCase() + lane.slice(1)] : Number.isFinite(friction) ? ['μ ' + friction.toFixed(2)] : [];
    labels.push(run.finished ? 'Finished' : ({ fall: 'Fall', timeout: 'Timeout', off_route: 'Off route' }[run.outcome] ?? 'Incomplete'));
    if (!lane) labels.push(shortId);
    const option = new Option(run.replay_label ?? labels.join(' · '), run.run_id);
    option.title = run.run_id;
    return option;
  }));
  if (hasGhosts()) {
    selector.add(new Option('Ghost runs · friction sweep', ghostOption));
    selector.add(new Option('Pathproof On', onOption));
    selector.add(new Option('Pathproof Off', previewOption));
    selector.add(new Option('Custom replay', customOption));
  }
  selector.hidden = !activeCourse || (runScope.hideEmptyPicker && !entries.length && !hasGhosts());
  selector.disabled = !entries.length && !hasGhosts();
  if ((hasGhosts() && [ghostOption, customOption, previewOption, onOption].includes(selectedRun)) || entries.some(({ run }) => run.run_id === selectedRun)) {
    selector.value = selectedRun;
    return;
  }
  if (selectedRun) clearRun();
  if (standalone && entries.length === 1) {
    selector.value = entries[0].run.run_id;
    void showRun(entries[0]);
  }
}

export function setRunCourse(courseId, { standaloneCourse = false, runIds, focus, startTime, courseRevision, hideEmptyPicker = false } = {}) {
  activeCourse = courseId;
  standalone = standaloneCourse;
  runScope = { runIds, focus, startTime, courseRevision, hideEmptyPicker };
  selector.value = '';
  clearRun();
  updateRunPicker();
  if (hasGhosts()) {
    selector.value = ghostOption;
    selector.dispatchEvent(new Event('change'));
  }
  syncModes();
}

get('replay-junction').addEventListener('click', (event) => {
  const entry = options.get(event.currentTarget.value);
  if (entry) {
    selector.value = entry.run.run_id;
    void showRun(entry);
  }
});

selector.addEventListener('change', () => {
  syncModes();
  if ([ghostOption, customOption, previewOption, onOption].includes(selector.value) && hasGhosts()) {
    clearRun();
    stopReplay = openGhosts(selector.value === customOption, [onOption, previewOption].includes(selector.value), selector.value === onOption);
    return;
  }
  const entry = options.get(selector.value);
  if (entry) void showRun(entry);
  else clearRun();
});

export function setMeasuredRuns(runs) {
  options = runs;
  updateRunPicker();
  syncModes();
}
