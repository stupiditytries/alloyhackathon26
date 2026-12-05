import { CELL_METRES, scenarios, simulate } from './mission.mjs';
import { createMap } from './map.mjs';

const get = (id) => document.getElementById(id);
const sector = get('sector');
const delay = get('dust-delay');
const timeline = get('timeline');
const play = get('play');
const clock = get('clock');
const alternative = get('alternative');
let mission;
let drawMap;
let time = 0;
let playing = false;
let animation;
let lastTick;
let renderedIndex = -1;
let renderedPhase;
const phaseNames = {
  ready: 'Ready for launch',
  search: 'Searching terrain',
  dispatch: 'Survivor located',
  transit: 'Rescue in flight',
  arrived: 'Survivor reached',
  exhausted: 'Search exhausted',
};

function coordinate(cell) {
  const row = String.fromCharCode(65 + Math.floor(cell / mission.width));
  return row + String((cell % mission.width) + 1).padStart(2, '0');
}
function timestamp(t) {
  return String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(Math.floor(t % 60)).padStart(2, '0');
}
function updatePanel(frame) {
  const { phase, known, target, detector, plan } = frame;
  const targetLabel = target === null ? '' : coordinate(target);
  const descriptions = {
    ready: 'The fleet is at base. The search area is unmapped.',
    search: 'Scouts are scanning separate frontiers and sharing terrain and dust readings.',
    dispatch:
      'Scout ' + (detector + 1) + ' spotted the survivor at ' + targetLabel + '. The rescue route is ready.',
    transit: 'The rescue drone is following the fastest route through observed terrain.',
    arrived: 'The rescue drone reached the survivor at ' + targetLabel + '.',
    exhausted: 'Scouts surveyed all reachable ground without a sighting. The rescue drone stayed at base.',
  };
  if (renderedPhase !== phase) {
    get('phase').textContent = phaseNames[phase];
    get('detail').textContent = descriptions[phase];
    renderedPhase = phase;
  }
  get('phase-light').classList.toggle('end', phase === 'exhausted');
  const coverage = Math.round((known.replaceAll('?', '').length / known.length) * 100);
  get('coverage').textContent = coverage + '%';
  get('coverage-bar').value = coverage;
  const lead = plan?.route[Math.floor(frame.progress)] ?? mission.base;
  const positions = [...frame.scouts, lead];
  for (const [i, cell] of positions.entries()) {
    get('fleet-list').children[i].lastElementChild.textContent =
      cell === mission.base ? 'Base' : coordinate(cell);
  }
  get('distance').textContent = plan ? (plan.route.length - 1) * CELL_METRES + ' m' : '—';
  get('eta').textContent = plan ? plan.time + ' s' : '—';
  let summary = 'Each clear cell takes 1 second to cross. Dust adds the selected delay.';
  if (plan) {
    const saved = plan.shortestTime - plan.time;
    summary =
      saved > 0
        ? saved +
          ' s faster than the shortest-distance route (' +
          (plan.shortest.length - 1) * CELL_METRES +
          ' m, ' +
          plan.shortestTime +
          ' s).'
        : 'The fastest route also covers the shortest distance on the shared map.';
  }
  get('comparison').textContent = summary;
  get('overlay-label').hidden = !plan || plan.shortestTime === plan.time;
  const canvas = get('map');
  canvas.setAttribute(
    'aria-label',
    sector.selectedOptions[0].text +
      '. ' +
      phaseNames[phase] +
      '. ' +
      coverage +
      '% mapped.' +
      (target === null ? '' : ' Survivor at ' + coordinate(target) + '.'),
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
  drawMap(time, alternative.checked);
}

function stop() {
  playing = false;
  cancelAnimationFrame(animation);
}

function tick(now) {
  const end = mission.frames.length - 1;
  time = Math.min(end, time + ((now - lastTick) / 1000) * Number(get('speed').value));
  lastTick = now;
  if (time === end) stop();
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
  mission = simulate(scenarios[Number(sector.value)].rows, Number(delay.value));
  const dispatch = mission.frames.findIndex((frame) => frame.phase === 'dispatch');
  time = keepSearch ? Math.min(oldTime, dispatch >= 0 ? dispatch : mission.frames.length - 1) : 0;
  timeline.max = mission.frames.length - 1;
  drawMap = createMap(get('map'), mission);
  renderedIndex = -1;
  renderedPhase = null;
  alternative.checked = false;
  get('map-size').textContent = mission.width * CELL_METRES + ' × ' + mission.height * CELL_METRES + ' m';
  if (wasPlaying) start();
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
