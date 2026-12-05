import { CELL_METRES, scenarios, simulate } from './mission.mjs';
import { createMap } from './map.mjs';
import { routeEvidence, evidenceScope, evidenceProtocol } from './route-evidence.mjs';

const get = (id) => document.getElementById(id);
const sector = get('sector');
const delay = get('dust-delay');
const timeline = get('timeline');
const play = get('play');
const clock = get('clock');
const alternative = get('alternative');
let mission;
let resultFrame;
let drawMap;
let time = 0;
let playing = false;
let animation;
let lastTick;
let renderedIndex = -1;
let renderedDecision;
const phaseNames = {
  ready: 'Ready for launch',
  search: 'Searching terrain',
  dispatch: 'Survivor located',
  transit: 'Following waypoints',
  arrived: 'Survivor reached',
  exhausted: 'Search exhausted',
  hold: 'Rescue on hold',
};

function coordinate(cell) {
  const row = String.fromCharCode(65 + Math.floor(cell / mission.width));
  return row + String((cell % mission.width) + 1).padStart(2, '0');
}
function timestamp(t) {
  return String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(Math.floor(t % 60)).padStart(2, '0');
}

function updateDecision(frame) {
  const { decision, target, phase } = frame;
  const endedWithoutSighting = phase === 'exhausted';
  const chosen = decision.selected;
  const state = get('decision-state');
  state.textContent = chosen ? 'Selected' : (target !== null || endedWithoutSighting) ? 'Hold' : 'Pending';
  state.classList.toggle('selected', Boolean(chosen));
  const title = chosen
    ? 'Take the ' + chosen.distanceMetres + ' m path'
    : endedWithoutSighting || target !== null ? 'Stay at base' : 'Awaiting a sighting';
  if (get('decision-title').textContent !== title) get('decision-title').textContent = title;
  const sighting = mission.frames[resultFrame];
  get('decision-observation').textContent = target !== null
    ? timestamp(resultFrame) + ' · Scout ' + (sighting.detector + 1) + ' at ' +
      coordinate(sighting.scouts[sighting.detector]) + ' sighted the survivor at ' + coordinate(target) + '.'
    : endedWithoutSighting
      ? 'The scouts finished their search of reachable terrain without seeing the survivor.'
      : 'The simulated scouts share terrain and sightings from up to three cells away. Obstacles block their view.';
  const jump = get('jump-result');
  jump.hidden = Math.floor(time) === resultFrame;
  jump.textContent = time < resultFrame ? 'Jump to search result' : 'Review sighting';
  get('decision-rule').textContent = 'A finish means ' + evidenceProtocol.controllerName + ' reached the survivor within ' +
    evidenceProtocol.deadlineSeconds + ' s on a held-out trial with variable dust timing. Choose the lowest nominal ETA ' +
    'among paths with a 95% lower success bound of at least ' + decision.minimumSuccess * 100 + '%.';
  get('decision-comparison').hidden = target === null;
  if (target === null) {
    if (renderedDecision) {
      get('candidates').replaceChildren();
      get('comparison').textContent = '';
      get('waypoint-list').textContent = '';
      renderedDecision = null;
    }
    return;
  }
  if (decision === renderedDecision) return;
  renderedDecision = decision;
  let rationale = decision.reason;
  if (chosen && decision.shortest && chosen.seconds < decision.shortest.seconds) {
    const countDust = (path) => path.waypoints.slice(1).filter((cell) => frame.known[cell] === '~').length;
    const avoided = countDust(decision.shortest) - countDust(chosen);
    const saved = decision.shortest.seconds - chosen.seconds;
    rationale += ' The detour avoids ' + avoided + ' dusty ' + (avoided === 1 ? 'cell' : 'cells') +
      ' and saves an estimated ' + saved + ' s.';
  }
  get('comparison').textContent = rationale;
  const body = get('candidates');
  body.replaceChildren();
  for (const option of decision.candidates) {
    const isChosen = option === chosen;
    const pathName = option.objectives.length === 2 ? 'Fastest & shortest'
      : option.objectives.includes('fastest') ? 'Fastest' : 'Shortest';
    const row = body.insertRow();
    row.classList.toggle('chosen', isChosen);
    const name = document.createElement('th');
    name.scope = 'row';
    name.textContent = pathName;
    const label = document.createElement('small');
    const verdict = isChosen ? 'selected' : option.eligible ? 'eligible' : option.evidence ? 'below threshold' : 'unverified';
    label.textContent = option.distanceMetres + ' m · ' + verdict;
    name.append(label);
    row.append(name);
    row.insertCell().textContent = option.seconds + ' s';
    row.insertCell().textContent = option.evidence ? option.evidence.successes + '/' + option.evidence.trials : '—';
    row.insertCell().textContent = option.evidence ? (option.evidence.lower95 * 100).toFixed(2) + '%' : '—';
  }
  get('waypoints').hidden = !chosen;
  get('waypoint-list').textContent = chosen ? chosen.waypoints.map(coordinate).join(' → ') : '';
  get('overlay-label').hidden = !frame.plan || decision.samePath;
}

function updatePanel(frame) {
  const { phase, known, target, plan } = frame;
  const targetLabel = target === null ? '' : coordinate(target);
  const descriptions = {
    ready: 'The fleet is at base. The search area is unmapped.',
    search: 'Each scout chooses a frontier on the shared map and reports the cells it can see.',
    dispatch: 'The orange line marks the chosen path from base to ' + targetLabel + '. Resume to replay it.',
    transit: 'The grid follower is replaying the chosen waypoints at the nominal dust delay.',
    arrived: 'The grid follower completed the chosen path to ' + targetLabel + ' in ' + (plan?.time ?? 0) + ' simulated seconds.',
    hold: 'A scout reported the survivor. The rescue drone stays at base.',
    exhausted: 'The rescue drone stayed at base.',
  };
  if (get('phase').textContent !== phaseNames[phase]) get('phase').textContent = phaseNames[phase];
  get('detail').textContent = descriptions[phase];
  get('phase-light').classList.toggle('end', phase === 'exhausted' || phase === 'hold');
  const coverage = Math.round((known.replaceAll('?', '').length / known.length) * 100);
  get('coverage').textContent = coverage + '%';
  get('coverage-bar').value = coverage;
  const lead = plan?.route[Math.floor(frame.progress)] ?? mission.base;
  const positions = [...frame.scouts, lead];
  for (const [i, cell] of positions.entries()) {
    get('fleet-list').children[i].lastElementChild.textContent =
      cell === mission.base ? 'Base' : coordinate(cell);
  }
  updateDecision(frame);
  get('map').setAttribute(
    'aria-label',
    sector.selectedOptions[0].text + '. ' + phaseNames[phase] + '. ' + coverage +
      '% mapped.' + (target === null ? '' : ' Survivor at ' + targetLabel + '.'),
  );
}

function render() {
  const index = Math.floor(time);
  if (index !== renderedIndex) {
    updatePanel(mission.frames[index]);
    timeline.value = index;
    timeline.setAttribute('aria-valuetext', index + ' seconds');
    clock.textContent = timestamp(index);
    renderedIndex = index;
  }
  play.textContent = playing
    ? 'Pause'
    : time === 0
      ? 'Launch scouts'
      : time >= mission.frames.length - 1
        ? 'Replay'
        : 'Resume';
  drawMap(time, alternative.checked && !get('overlay-label').hidden);
}

function stop() {
  playing = false;
  cancelAnimationFrame(animation);
}

function tick(now) {
  const end = mission.frames.length - 1;
  const nextTime = Math.min(end, time + ((now - lastTick) / 1000) * Number(get('speed').value));
  lastTick = now;
  if (time < resultFrame && nextTime >= resultFrame) {
    time = resultFrame;
    stop();
  } else {
    time = nextTime;
    if (time === end) stop();
  }
  render();
  if (playing) animation = requestAnimationFrame(tick);
}

function start() {
  if (time >= mission.frames.length - 1) time = 0;
  playing = true;
  lastTick = performance.now();
  render();
  animation = requestAnimationFrame(tick);
}

function loadScenario(keepSearch = false) {
  const oldTime = time;
  const wasPlaying = playing;
  stop();
  mission = simulate(scenarios[Number(sector.value)].rows, Number(delay.value), {
    ...evidenceScope,
    deadlineSeconds: evidenceProtocol.deadlineSeconds,
    evidence: routeEvidence,
    requireQualification: true,
  });
  const detection = mission.frames.findIndex((frame) => frame.target !== null);
  resultFrame = detection >= 0 ? detection : mission.frames.length - 1;
  time = keepSearch ? Math.min(oldTime, resultFrame) : 0;
  timeline.max = mission.frames.length - 1;
  drawMap = createMap(get('map'), mission);
  renderedIndex = -1;
  alternative.checked = true;
  get('waypoints').open = false;
  get('map-size').textContent = mission.width * CELL_METRES + ' × ' + mission.height * CELL_METRES + ' m';
  if (wasPlaying && time < resultFrame) start();
  else render();
}

for (const [i, scenario] of scenarios.entries()) sector.add(new Option(scenario.name, i));
for (const [i, label] of ['Scout 1', 'Scout 2', 'Scout 3', 'Rescue drone'].entries()) {
  const item = document.createElement('li');
  const marker = document.createElement('span');
  marker.className = i === 3 ? 'marker rescue-marker' : 'marker';
  marker.setAttribute('aria-hidden', 'true');
  marker.textContent = i === 3 ? 'R' : String(i + 1);
  const location = document.createElement('span');
  location.className = 'coord';
  item.append(marker, label, location);
  get('fleet-list').append(item);
}
sector.addEventListener('change', () => loadScenario());
delay.addEventListener('change', () => loadScenario(true));
play.addEventListener('click', () => {
  if (playing) {
    stop();
    render();
  } else start();
});
get('restart').addEventListener('click', () => {
  stop();
  time = 0;
  render();
});
get('jump-result').addEventListener('click', () => {
  stop();
  time = resultFrame;
  render();
});
timeline.addEventListener('input', () => {
  stop();
  time = Number(timeline.value);
  render();
});
alternative.addEventListener('change', render);
window.addEventListener('resize', render);
document.addEventListener('visibilitychange', () => {
  if (document.hidden && playing) {
    stop();
    render();
  }
});
loadScenario();
if (!matchMedia('(prefers-reduced-motion: reduce)').matches) start();
