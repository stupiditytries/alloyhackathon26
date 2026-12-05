import * as THREE from 'three';
import { buildGhostRig, loadGhostRecordings, lastFrame, trackKey, packJointFrames } from './ghost-rig.js';

const get = id => document.getElementById(id);
const courseId = 'three_ball_ninja_gauntlet';
export const ghostSource = './measured/claude-gauntlet-3/three_ball_ghosts.json';
const failed = run => ['fell', 'fall', 'timeout', 'failed'].includes(run.outcome);

function prepareBatch(data) {
  if (data?.course_id !== courseId || !Array.isArray(data.runs) || !data.runs.length
    || !Number.isInteger(data.path_every_frames) || data.path_every_frames < 1
    || !Number.isFinite(data.control_hz) || data.control_hz <= 0) {
    throw new Error('Choose a three-ball ghost batch with paths and a sample rate.');
  }
  const interval = data.path_every_frames / data.control_hz;
  const runs = data.runs.map((run, index) => {
    if (!Number.isFinite(run?.friction) || !Array.isArray(run.path) || !run.path.length
      || !run.path.every(p => Array.isArray(p) && p.length === 3 && p.every(Number.isFinite))) {
      throw new Error('Invalid friction or pelvis path in run ' + (index + 1) + '.');
    }
    const end = run.fall_frame != null ? run.fall_frame / data.control_hz
      : run.time_s ?? run.gates?.at(-1)?.[0] / data.control_hz;
    const duration = Number.isFinite(end) ? end : run.path.length * interval;
    if (duration < 0) throw new Error('Invalid end time in run ' + (index + 1) + '.');
    return { ...run, index, duration };
  });
  return { runs, interval, hz: data.control_hz };
}

export function openGhostBatch(course, startCustom = false, startPreview = false, proofOn = false) {
  const panel = get('ghost-panel'), filter = get('ghost-filter'), play = get('ghost-play');
  const scrub = get('ghost-time'), file = get('ghost-file'), message = get('ghost-message');
  const listeners = new AbortController();
  const listen = (el, type, fn) => el.addEventListener(type, fn, { signal: listeners.signal });
  const custom = get('ghost-custom'), route = get('custom-route'), seed = get('custom-seed');
  const friction = get('custom-friction'), checkpoint = get('custom-checkpoint');
  let choices = [], coefficient = 0.35;
  const sweep = get('sweep-friction'), choice = get('ghost-route-choice');
  let hold = false, sweepValues = [];
  get('ghost-heading').textContent = startPreview ? (proofOn ? 'Pathproof On' : 'Pathproof Off') : 'Ghost Data';
  get('ghost-import').hidden = startPreview;
  get('sweep-label').hidden = true;
  function paintRange(input, states) {
    const last = Math.max(1, states.length - 1);
    const stops = states.map((color, i) => color + ' ' + Math.max(0, (i - .5) / last * 100) + '% ' + Math.min(100, (i + .5) / last * 100) + '%');
    input.style.background = states.length === 1 ? states[0] : 'linear-gradient(to right,' + stops.join(',') + ')';
  }
  const riskColor = runs => !runs.length ? '#a7b1b7' : runs.some(failed) ? '#ca5249' : '#318367';
  choice.textContent = '';
  const speed = get('ghost-speed');
  function showSpeed() {
    const text = speed.value + '×';
    speed.setAttribute('aria-valuetext', text);
    speed.nextElementSibling.textContent = text;
  }
  listen(speed, 'input', showSpeed);
  showSpeed();
  const ragdoll = get('ghost-ragdoll');
  const geometry = new THREE.SphereGeometry(0.09, 10, 8);
  const material = new THREE.MeshBasicMaterial();
  const pose = new THREE.Object3D();
  const anchor = new THREE.Vector3();
  let mesh, rig, layer, batch, colors, visible = [], animation, request = 0;
  let elapsed = 0, duration = 0;
  function pause() {
    cancelAnimationFrame(animation);
    animation = null;
    play.textContent = 'Play';
  }
  function removeLayer() {
    if (layer) layer.remove();
    mesh?.dispose();
    rig?.dispose();
    rig = null;
    layer = mesh = null;
  }
  function draw(time) {
    elapsed = time;
    let bodyIndex = 0, pointIndex = 0, onLane = false;
    const lane = layer.bankLane;
    function consider(run, position) {
      if (onLane || !lane || run.section !== 'fork' || (failed(run) && time >= run.duration)) return;
      onLane = position.x >= lane.x[0] && position.x <= lane.x[1]
        && Math.abs(-position.z - lane.y) <= lane.width / 2 && position.y > lane.top;
      if (onLane) anchor.copy(position);
    }
    visible.forEach(run => {
      if (run.track) {
        rig.draw(run, bodyIndex, time, ragdoll.checked);
        if (!onLane) consider(run, rig.pelvisPosition(bodyIndex, pose.position));
        bodyIndex++;
        return;
      }
      const t = Math.min(time, run.duration);
      const path = run.path, last = path.length - 1;
      const left = Math.min(Math.max(0, Math.floor(t / batch.interval) - 1), Math.max(0, last - 1));
      const a = path[left], b = path[Math.min(left + 1, last)];
      const start = (left + 1) * batch.interval;
      const end = left + 1 === last && run.fall_frame != null ? run.duration : start + batch.interval;
      const f = t >= run.duration ? 1 : THREE.MathUtils.clamp((t - start) / Math.max(1e-8, end - start), 0, 1);
      const terminal = t >= run.duration ? path[last] : null;
      pose.position.set(terminal?.[0] ?? THREE.MathUtils.lerp(a[0], b[0], f),
        terminal?.[2] ?? THREE.MathUtils.lerp(a[2], b[2], f),
        -(terminal?.[1] ?? THREE.MathUtils.lerp(a[1], b[1], f)));
      pose.rotation.y = Math.atan2(b[1] - a[1], b[0] - a[0]);
      pose.updateMatrix();
      mesh.setMatrixAt(pointIndex++, pose.matrix);
      consider(run, pose.position);
    });
    if (mesh) mesh.instanceMatrix.needsUpdate = true;
    rig?.flush();
    scrub.value = time;
    get('ghost-clock').textContent = time.toFixed(2) + ' / ' + duration.toFixed(2) + ' s';
    layer.render(onLane ? anchor : null);
  }
  function setChoices() {
    const candidates = batch.runs.filter(r => r.route === route.value);
    const oldSeed = seed.value;
    const seeds = [...new Set(candidates.map(r => String(r.seed)))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    seed.replaceChildren(...seeds.map(value => new Option(value, value)));
    if (seeds.includes(oldSeed)) seed.value = oldSeed;
    choices = candidates.filter(r => String(r.seed) === seed.value).sort((a, b) => a.friction - b.friction);
    friction.max = choices.length - 1;
    friction.disabled = choices.length === 1;
    friction.value = choices.reduce((best, r, i) =>
      Math.abs(r.friction - coefficient) < Math.abs(choices[best].friction - coefficient) ? i : best, 0);
  }
  function setCheckpoints(run) {
    const marks = [[0, 'Start']];
    if (run.section === 'fork' && layer.bankLane) {
      for (const [i, label] of ['Pass start deck', 'Reach merge deck'].entries()) {
        const point = run.path.findIndex(p => p[0] >= layer.bankLane.x[i]);
        if (point >= 0) marks.push([Math.min((point + 1) * batch.interval, run.duration), label]);
      }
    }
    for (const [frame, name] of run.gates ?? []) {
      marks.push([frame / batch.hz, String(name).replaceAll('_', ' ')]);
    }
    marks.push([run.duration, failed(run) ? 'Failure' : 'Finish']);
    checkpoint.replaceChildren(new Option('Checkpoint…', ''), ...marks.map(([time, label]) =>
      new Option(label + ' · ' + time.toFixed(2) + ' s', String(time))));
  }
  function select(keepTime = false) {
    const time = keepTime === true ? elapsed : 0;
    const resume = keepTime === true && animation != null;
    pause();
    removeLayer();
    const value = filter.value;
    custom.hidden = value !== 'custom';
    speed.parentElement.hidden = startCustom || value === 'custom';
    visible = value === 'custom' ? [choices[Number(friction.value)]] : batch.runs.filter(r => value === 'all' || (value === 'failed' && failed(r))
      || value === 'section-' + r.section || value === String(r.index));
    const showSweep = startPreview || value === 'all' || value === 'failed' || value.startsWith('section-');
    get('sweep-label').hidden = !showSweep;
    choice.textContent = '';
    hold = false;
    let selectedMu = null;
    if (showSweep) {
      const source = startPreview ? batch.runs.filter(r => r.section === 'fork') : visible;
      const levels = [...new Set(source.map(r => r.friction))].sort((a,b) => a-b);
      const values = startPreview ? levels : [null, ...levels];
      const previousMu = sweepValues[Number(sweep.value)];
      const fallback = startPreview ? .60 : null;
      sweepValues = values;
      sweep.max = values.length - 1;
      sweep.value = Math.max(0, values.indexOf(values.includes(previousMu) ? previousMu : fallback));
      selectedMu = values[Number(sweep.value)];
      const cohort = mu => source.filter(r => r.friction === mu && (!startPreview || r.route === (proofOn ? 'safe' : 'fast')));
      paintRange(sweep, values.map(mu => mu === null ? '#a7b1b7' : riskColor(cohort(mu))));
      const label = selectedMu === null ? 'All' : selectedMu.toFixed(2);
      get('sweep-mu').textContent = label;
      sweep.setAttribute('aria-valuetext', label);
      if (startPreview) {
        const runs = cohort(selectedMu);
        const finishes = runs.filter(r => r.outcome === 'finish').length;
        hold = proofOn && (runs.length < 20 || finishes !== runs.length);
        visible = [runs.find(r => r.seed === 102) ?? runs[0]].filter(Boolean);
        choice.textContent = (hold ? 'Hold · Safe arc' : proofOn ? 'Safe arc' : 'Fast lane') + ' · ' + finishes + '/' + runs.length + ' finished · seed ' + visible[0].seed;
      } else if (selectedMu !== null) {
        visible = cohort(selectedMu);
        choice.textContent = visible.filter(failed).length + '/' + visible.length + ' failed';
      }
    }
    if (value === 'custom') paintRange(friction, choices.map(run => riskColor([run])));
    const palette = startPreview ? new Map(visible.map(r => [r.friction, '#747b82'])) : colors;
    play.disabled = scrub.disabled = hold;
    updateDuration();
    const bodies = visible.filter(run => run.track);
    const points = visible.filter(run => !run.track);
    const group = new THREE.Group();
    if (bodies.length) {
      rig = buildGhostRig(batch.rig, bodies, palette);
      group.add(rig.group);
    }
    if (points.length) {
      mesh = new THREE.InstancedMesh(geometry, material, points.length);
      mesh.frustumCulled = false;
      points.forEach((run, i) => mesh.setColorAt(i, new THREE.Color(colors.get(run.friction))));
      group.add(mesh);
    }
    ragdoll.disabled = !bodies.some(run => run.fall_frame != null && lastFrame(run.track) > run.fall_frame);
    layer = course.attachGhosts(group);
    const key = get('ghost-key');
    key.hidden = startPreview;
    key.replaceChildren('Friction μ');
    for (const friction of [...new Set(visible.map(r => r.friction))].sort((a, b) => a - b)) {
      const entry = document.createElement('span'), swatch = document.createElement('i');
      swatch.style.setProperty('--swatch', colors.get(friction));
      entry.append(swatch, friction.toFixed(2));
      key.append(entry);
    }
    if (custom.hidden) window.dispatchEvent(new CustomEvent('ghost-friction', { detail: selectedMu }));
    if (!custom.hidden) {
      coefficient = visible[0].friction;
      window.dispatchEvent(new CustomEvent('ghost-friction', { detail: coefficient }));
      get('custom-mu').textContent = coefficient.toFixed(2);
      friction.setAttribute('aria-valuetext', 'μ ' + coefficient.toFixed(2));
      friction.style.accentColor = colors.get(coefficient);
      setCheckpoints(visible[0]);
    }
    draw(Math.min(time, duration));
    if (resume && time < duration) play.click();
  }
  listen(sweep, 'input', () => select(true));
  listen(route, 'change', () => { setChoices(); select(true); });
  listen(seed, 'change', () => { setChoices(); select(true); });
  listen(friction, 'input', () => select(true));
  listen(checkpoint, 'change', () => {
    if (!checkpoint.value) return;
    pause(); draw(Number(checkpoint.value)); checkpoint.value = '';
  });
  function updateDuration() {
    duration = visible.reduce((max, run) => Math.max(max, run.track && ragdoll.checked
      ? lastFrame(run.track) / 50 : run.duration), 0);
    if (hold) duration = 0;
    scrub.max = duration;
  }
  listen(ragdoll, 'change', () => {
    updateDuration();
    draw(Math.min(elapsed, duration));
  });
  async function load(read, bundled) {
    const id = ++request;
    message.textContent = 'Loading ghost runs…';
    try {
      const [data, archive] = await Promise.all([read(), loadGhostRecordings()]);
      const next = prepareBatch(data);
      next.rig = archive.rig;
      const originals = bundled ? null : await fetch(ghostSource).then(response => response.json());
      const matching = new Map(originals?.runs.map(run => [trackKey(run), run]));
      for (const run of next.runs) {
        const key = trackKey(run), original = matching.get(key);
        if (run.frames) {
          run.track = packJointFrames(run, data, archive.rig.joints);
        } else if (bundled || (original && data.control_hz === originals.control_hz
          && data.path_every_frames === originals.path_every_frames && run.outcome === original.outcome
          && run.fall_frame === original.fall_frame && run.time_s === original.time_s
          && JSON.stringify(run.path) === JSON.stringify(original.path))) {
          run.track = archive.tracks.get(key);
        }
        if (bundled && !run.track) throw new Error('Missing joint recording for ' + key);
        if (run.track) run.duration = (run.fall_frame ?? lastFrame(run.track)) / 50;
      }
      if (id !== request) return;
      batch = next;
      window.dispatchEvent(new CustomEvent('ghost-dataset', { detail: { data, name: bundled ? 'Ninja Gauntlet' : data.course_id } }));
      const values = [...new Set(batch.runs.map(r => r.friction))].sort((a, b) => a - b);
      colors = new Map(values.map((v, i) => [v, 'hsl(' + Math.round(255 - 285 * i / Math.max(1, values.length - 1) + 360) % 360 + ',68%,40%)']));
      const routes = [...new Set(batch.runs.map(r => r.route))];
      route.replaceChildren(...routes.map(value => new Option(({ fast: 'Fast lane', safe: 'Safe arc', gauntlet: 'Ball section' })[value] ?? value, value)));
      setChoices();
      const failures = batch.runs.filter(failed);
      filter.replaceChildren(new Option('All runs (' + batch.runs.length + ')', 'all'));
      filter.add(new Option('Custom replay', 'custom'));
      if (startCustom) filter.value = 'custom';
      if (failures.length) filter.add(new Option('Failed runs (' + failures.length + ')', 'failed'));
      for (const section of new Set(batch.runs.map(run => run.section).filter(Boolean))) {
        filter.add(new Option(section === 'balls' ? 'Ball section' : section === 'fork' ? 'Route fork' : section, 'section-' + section));
      }
      const singles = document.createElement('optgroup');
      singles.label = 'Individual runs';
      batch.runs.forEach(r => singles.append(new Option([r.route, 'μ ' + r.friction.toFixed(2), 'seed ' + r.seed, r.outcome].join(' · '), String(r.index))));
      filter.append(singles);
      get('ghost-caption').textContent = (bundled ? "Rory's recorded run, replayed with the ball friction changed and a matched sideways push per seed. Fork trials vary lane friction. " : '')
        + (batch.runs.some(r => r.track) ? 'G1 motion uses recorded joint angles. Ragdoll releases the motors at failure, then lets the body drop through the course.' : '')
        + (batch.runs.some(r => !r.track) ? ' Dots show runs with pelvis data only.' : '');
      if (startPreview) get('ghost-caption').textContent = 'Red bands mark grip levels with a recorded failure on this route. Green marks all trials finished. Pathproof holds when fewer than 20 trials finished without a failure.';
      else get('ghost-caption').textContent += ' Red slider bands mark tested friction levels with a recorded failure in the selected runs.';
      get('ghost-controls').hidden = false;
      filter.hidden = startPreview;
      message.textContent = '';
      select();
    } catch (error) {
      if (id === request) message.textContent = error.message;
    }
  }
  listen(play, 'click', () => {
    if (animation != null) return pause();
    if (elapsed >= duration) draw(0);
    let previous = performance.now();
    play.textContent = 'Pause';
    function tick(now) {
      const rate = speed.parentElement.hidden ? 1 : Number(speed.value);
      draw(Math.min(duration, elapsed + Math.max(0, now - previous) * rate / 1000));
      previous = Math.max(previous, now);
      if (elapsed >= duration) pause();
      else animation = requestAnimationFrame(tick);
    }
    animation = requestAnimationFrame(tick);
  });
  listen(scrub, 'input', () => { pause(); draw(Number(scrub.value)); });
  listen(filter, 'change', select);
  listen(get('ghost-import'), 'click', () => file.click());
  listen(file, 'change', () => {
    const selected = file.files[0];
    file.value = '';
    if (selected) void load(async () => JSON.parse(await selected.text()), false);
  });
  ragdoll.checked = false;
  custom.hidden = true;
  panel.hidden = false;
  filter.hidden = get('ghost-controls').hidden = true;
  get('ghost-key').replaceChildren();
  get('ghost-caption').textContent = '';
  void load(async () => {
    const response = await fetch(ghostSource, { signal: listeners.signal });
    if (!response.ok) throw new Error('Could not load the bundled ghost runs.');
    return response.json();
  }, true);
  return () => {
    request++;
    listeners.abort();
    pause();
    removeLayer();
    geometry.dispose();
    material.dispose();
    panel.hidden = true;
    window.dispatchEvent(new CustomEvent('ghost-friction', { detail: null }));
    window.dispatchEvent(new CustomEvent('ghost-dataset', { detail: null }));
  };
}
