import { demoTrials, forkVariant } from './demo-variables.js';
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
let activeMode = null;
const modeButtons = document.querySelectorAll('[data-mode]');
function syncModes() {
  for (const button of modeButtons) {
    button.disabled = !hasGhosts();
    button.setAttribute('aria-pressed', String(button.dataset.mode === activeMode));
  }
}
function openMode(mode) {
  clearRun();
  selector.value = '';
  activeMode = mode;
  syncModes();
  stopReplay = openGhosts(false, mode !== ghostOption, mode === 'proof-on');
}
for (const button of modeButtons) button.addEventListener('click', () => openMode(button.dataset.mode));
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
  get('demo-variables').hidden = true;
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
      const configurable = Number.isFinite(recording.buzzer_time_s) && recording.section === 'spliced' && articulation;
      const follow = workspace.querySelector('.trajectory-follow');
      const settings = { packMap, articulation, focus:runScope.focus, startTime:runScope.startTime };
      let closeView = viewer.openTrajectory(recording, run, workspace, {
        ...settings, checkpoints:events, keepModel:Boolean(configurable),
        followInitially:Boolean(configurable) && follow.getAttribute('aria-pressed') === 'true',
      });
      if (!configurable) stopReplay = closeView;
      else {
        const listeners = new AbortController();
        stopReplay = () => {
          listeners.abort();
          closeView();
          viewer.disposeArticulation(articulation);
        };
        let trials;
        try {
          trials = await demoTrials(recording.route);
        } catch (error) {
          if (request === requestId) get('measured-replay-error').textContent = 'The original replay is ready. Extra fork trials could not be loaded.';
          return;
        }
        const { runs, archive } = trials;
        if (request !== requestId) return;
        const grip = get('demo-grip'), seed = get('demo-seed');
        const levels = [...new Set(runs.map(r => r.friction))].sort((a,b) => a-b);
        grip.max = levels.length-1;
        grip.value = levels.indexOf(recording.lane_friction);
        function updateSeeds(preferred) {
          const mu = levels[Number(grip.value)];
          const seeds = runs.filter(r => r.friction === mu).map(r => r.seed);
          if (mu === recording.lane_friction) seeds.unshift(recording.seed);
          seed.replaceChildren(...seeds.map(n => new Option(String(n),String(n))));
          seed.value = String(seeds.includes(preferred) ? preferred : seeds[0]);
          get('demo-grip-value').textContent = mu.toFixed(2);
          grip.setAttribute('aria-valuetext',mu.toFixed(2));
        }
        function replay() {
          const mu = levels[Number(grip.value)];
          const trial = runs.find(r => r.friction === mu && r.seed === Number(seed.value));
          const variant = trial ? forkVariant(recording, trial, archive, events) : { data:recording, events };
          const data = variant.data;
          const status = { ...run, time_s:data.elapsed_s, splice_time_s:data.splice?.elapsed_s,
            finished:Boolean(data.splice), conditions:{friction_coefficient:mu},
            display_outcome:data.splice ? run.display_outcome : 'Fork trial · ' + trial.outcome };
          const tracking = follow.getAttribute('aria-pressed') === 'true';
          closeView();
          articulation.frames = data.frames;
          closeView = viewer.openTrajectory(data, status, workspace, {
            ...settings, checkpoints:variant.events, keepModel:true, followInitially:tracking,
          });
          showDetails(status, manifestURL);
          showCheckpointDetails(variant.events);
          if (!data.splice) get('replay-segment').textContent = 'The recorded trial ended before the junction.';
        }
        updateSeeds(recording.seed);
        grip.addEventListener('input', () => {
          get('demo-grip-value').textContent = levels[Number(grip.value)].toFixed(2);
        }, { signal:listeners.signal });
        grip.addEventListener('change', () => {
          updateSeeds(Number(seed.value));
          replay();
        }, { signal:listeners.signal });
        seed.addEventListener('change', replay, { signal:listeners.signal });
        get('demo-variables').hidden = false;
      }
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
    && (!hasGhosts() || document.body.hasAttribute('data-debug') || run.section !== 'gauntlet')
    && (!runScope.courseRevision || run.course_revision === runScope.courseRevision)
    && (!runScope.runIds || runScope.runIds.includes(run.run_id)));
  if (runScope.runIds) entries.sort((a, b) => runScope.runIds.indexOf(a.run.run_id) - runScope.runIds.indexOf(b.run.run_id));
  const placeholder = entries.length ? (standalone ? 'Choose a measured run' : 'Watch a recorded demo…') : 'No measured runs';
  const planned = runScope.focus?.plannedPaths;
  const forkIndex = planned?.[0]?.findIndex((lane, index) => planned.some((path) => path[index] !== lane)) ?? -1;
  selector.replaceChildren(new Option(placeholder, ''), ...entries.map(({ run }) => {
    const shortId = run.run_id.length > 22 ? run.run_id.slice(0, 9) + '…' : run.run_id;
    const friction = run.conditions?.friction_coefficient;
    const lane = forkIndex >= 0 ? run.planned_route_ids?.[forkIndex]?.replace(/^s\d+_(left|right)_/, '').replaceAll('_', ' ') : '';
    const labels = lane ? [lane[0].toUpperCase() + lane.slice(1)] : Number.isFinite(friction) ? ['μ ' + friction.toFixed(2)] : [];
    labels.push(run.finished ? 'Finished' : ({ fall: 'Fall', timeout: 'Timeout', off_route: 'Off route' }[run.outcome] ?? 'Incomplete'));
    if (!lane) labels.push(shortId);
    const replayLabel = hasGhosts() && run.section === 'spliced' && run.trajectory?.includes('spliced_fast_')
      ? 'Fast lane demo' : run.replay_label;
    const option = new Option(replayLabel ?? labels.join(' · '), run.run_id);
    option.title = run.run_id;
    return option;
  }));
  selector.options[0].disabled = true;
  selector.hidden = !activeCourse || (runScope.hideEmptyPicker && !entries.length && !hasGhosts());
  selector.disabled = !entries.length && !hasGhosts();
  if (entries.some(({ run }) => run.run_id === selectedRun)) {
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
  activeMode = null;
  if (hasGhosts()) openMode(ghostOption);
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
  activeMode = null;
  syncModes();
  const entry = options.get(selector.value);
  if (entry) void showRun(entry);
  else clearRun();
});

export function setMeasuredRuns(runs) {
  options = runs;
  updateRunPicker();
  syncModes();
}
