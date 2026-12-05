import { setupPitchMotion } from './pitch-motion.js';
const get = id => document.getElementById(id);
const labels = { fast: 'Fast lane', safe: 'Safe arc' };
const percent = n => (100 * n).toLocaleString(undefined, { maximumFractionDigits: 2 });
const condition = run => String(run.profile ?? run.conditions?.profile ?? 'Standard');

function readForkTrials(data) {
  const rows = Array.isArray(data) ? data : data?.runs;
  if (!Array.isArray(rows)) throw new Error('Upload a JSON batch containing a runs array.');
  const trials = rows.filter(r => r && (!r.section || r.section === 'fork') && Object.hasOwn(labels, r.route));
  if (!trials.length) throw new Error('This file has no fast-lane or safe-arc fork trials.');
  const seen = new Set();
  for (const r of trials) {
    if (!Number.isFinite(r.friction) || !['string', 'number'].includes(typeof r.seed)
      || !['finish', 'finished', 'fell', 'fall', 'failed', 'timeout', 'off_route'].includes(r.outcome)) {
      throw new Error('Each fork trial needs a friction, seed, route and recognized outcome.');
    }
    const key = JSON.stringify([condition(r), r.friction, String(r.seed), r.route]);
    if (seen.has(key)) throw new Error('Duplicate route and seed within the same friction and condition.');
    seen.add(key);
  }
  return trials;
}

export function setupPathMath(source, viewingGauntlet) {
  const page = get('path-math'), workspace = get('course-workspace');
  const actions = document.querySelector('.top-actions'), back = get('math-back');
  const friction = get('math-friction'), profile = get('math-profile');
  let activeGhosts, bundled, trials = [], revision = 0;
  let replayFriction = null, demo = false;
  window.addEventListener('ghost-friction', e => { replayFriction = e.detail; });
  window.addEventListener('ghost-dataset', e => { activeGhosts = e.detail; });

  const upload = get('data-page'), file = get('math-file'), status = get('upload-status');
  let returnToCourse, candidate, uploaded;
  async function loadDemo() {
    bundled ??= await fetch(source).then(response => {
      if (!response.ok) throw new Error('Could not load the Ninja Gauntlet trials.');
      return response.json();
    });
    return bundled;
  }

  function render() {
    const unknown = friction.value === 'unknown';
    const inProfile = trials.filter(r => condition(r) === profile.value);
    const pairKey = r => JSON.stringify([r.friction, String(r.seed)]);
    const allRoutes = ['fast', 'safe'].map(route => new Map(inProfile.filter(r => r.route === route).map(r => [pairKey(r), r])));
    const allPairs = [...allRoutes[0].keys()].filter(key => allRoutes[1].has(key));
    const finished = r => ['finish', 'finished'].includes(r.outcome);
    const overall = allRoutes.map(route => allPairs.filter(key => finished(route.get(key))).length);
    const total = allPairs.length;
    const lead = overall[1] - overall[0];
    const settings = new Set(allPairs.map(key => allRoutes[0].get(key).friction)).size;
    get('overall-answer').textContent = !total ? 'Friction unknown · insufficient matched data'
      : lead ? 'Friction unknown? Favor the ' + (lead > 0 ? 'safe arc.' : 'fast lane.')
      : overall[0] ? 'Friction unknown? Both routes finished equally often.' : 'Friction unknown? Neither route recorded a finish.';
    get('overall-evidence').textContent = total
      ? 'Across ' + settings + ' tested friction settings, the safe arc reached the junction ' + overall[1] + '/' + total
        + ' times and the fast lane ' + overall[0] + '/' + total + ' times. Each matched trial counts equally. Actual surface friction may be distributed differently.'
      : 'Upload runs that test both routes with the same seed at the same friction.';
    get('trial-heading').textContent = unknown ? 'Across tested surfaces' : 'Estimated surface friction · μ ' + Number(friction.value).toFixed(2);
    const routes = allRoutes;
    const seeds = allPairs.filter(key => unknown || routes[0].get(key).friction === Number(friction.value));
    const finishes = routes.map(route => seeds.map(id => route.get(id)).filter(r => ['finish', 'finished'].includes(r.outcome)));
    const counts = finishes.map(rows => rows.length);
    const medians = finishes.map(rows => {
      const times = rows.map(r => r.time_s).filter(t => Number.isFinite(t) && t >= 0).sort((a, b) => a - b);
      if (!times.length || times.length !== rows.length) return null;
      return (times[Math.floor((times.length - 1) / 2)] + times[Math.floor(times.length / 2)]) / 2;
    });
    const n = seeds.length;
    get('math-result').hidden = false;
    const both = seeds.filter(id => routes.every(route => finished(route.get(id)))).length;
    const failureDetails = routes.map(route => {
      const reasons = new Map();
      for (const id of seeds) {
        const r = route.get(id);
        if (finished(r)) continue;
        const reason = ({ fell: 'falls', fall: 'falls', timeout: 'timeouts', off_route: 'off route' })[r.outcome] ?? 'other failures';
        reasons.set(reason, (reasons.get(reason) ?? 0) + 1);
      }
      return [...reasons].map(([label, count]) => label + ' (' + count + ')').join(', ') || 'N/A';
    });
    const ratings = counts.map(count => !n ? 'NO MATCHED DATA' : !count ? 'NOT VIABLE' : count < n ? 'PARTLY VIABLE' : 'VIABLE');
    const measures = [
      ['Observed viability', ...ratings],
      ['Junction finishes / trials', ...counts.map(count => count + ' / ' + n)],
      ['Finish rate', ...counts.map(count => n ? percent(count / n) + '%' : 'N/A')],
      ['Unfinished trials', ...counts.map(count => n ? n - count : 'N/A')],
      ['Failure outcomes', ...failureDetails],
      ['Median successful time', ...medians.map(time => time == null ? 'N/A' : time.toFixed(2) + ' s')],
    ];
    if (demo) {
      const settings = [...new Set(inProfile.map(r => r.friction))].sort((a, b) => a - b);
      const demonstrated = routes.map(route => settings.filter(mu => {
        const tested = allPairs.filter(id => route.get(id).friction === mu);
        return tested.length >= 20 && tested.every(id => finished(route.get(id)));
      }));
      measures.push(['Demonstrated μ', ...demonstrated.map(values => values.map(v => v.toFixed(2)).join(', ') || 'None')]);
      const enabled = get('proof-mode').value === 'on';
      const eligible = demonstrated.map(values => !unknown && values.includes(Number(friction.value)));
      const candidates = [0, 1].filter(i => enabled ? eligible[i] : Number.isFinite(medians[i]));
      // In the absence of comparable timings, retain the route order for a deterministic tie.
      candidates.sort((a,b) => (medians[a] ?? Infinity) - (medians[b] ?? Infinity));
      const pick = candidates[0];
      get('math-map').dataset.pick = ['fast', 'safe'][pick] ?? 'hold';
      get('math-winner').textContent = pick == null ? 'Hold position' : 'Take the ' + [labels.fast, labels.safe][pick].toLowerCase();
      get('math-difference').textContent = enabled
        ? 'Pathproof On requires at least 20 matched trials and zero failures at the selected friction. ' +
          (unknown ? 'Estimate surface friction before choosing a route.' : eligible.map((ok,i) => [labels.fast,labels.safe][i] + ' ' + (ok ? 'passes' : 'falls outside its demonstrated settings') + ' (' + counts[i] + '/' + n + ').').join(' '))
        : 'Pathproof Off chooses the shortest measured median time among successful runs with complete timing data.';
      get('math-conclusion').textContent = pick == null ? '' : 'Selected route: ' + [labels.fast,labels.safe][pick] + ' · median successful time ' + (medians[pick]?.toFixed(2) ?? 'unavailable') + (medians[pick] == null ? '.' : ' s.');
    } else {
      delete get('math-map').dataset.pick;
    }
    get('math-rows').replaceChildren(...measures.map(([label, ...values]) => {
      const row = document.createElement('tr');
      const heading = document.createElement('th');
      heading.scope = 'row'; heading.textContent = label; row.append(heading);
      for (const [i, value] of values.entries()) {
        const cell = document.createElement('td'); cell.textContent = value;
        if (label === 'Finish rate' && n) {
          const bar = document.createElement('span');
          bar.className = 'rate-bar ' + (i ? 'safe' : 'fast');
          bar.style.setProperty('--rate', String(100 * counts[i] / n) + '%');
          cell.append(bar);
        }
        row.append(cell);
      }
      return row;
    }));
    get('math-pairs').textContent = n ? 'Across ' + n + ' matched trials, both routes finished on ' + both
      + ', only the safe arc on ' + (counts[1] - both) + ', only the fast lane on ' + (counts[0] - both)
      + ', and neither on ' + (n - counts[0] - counts[1] + both) + '.' : '';
    const delta = counts[1] - counts[0];
    const timeGap = medians.every(Number.isFinite) ? medians[1] - medians[0] : null;
    let decision, evidence, tradeoff;
    if (!n) {
      decision = 'Decision pending matched trials';
      evidence = 'A route comparison requires at least one seed tested on both routes at this friction.';
    } else if (!counts.some(Boolean)) {
      decision = 'Neither route is viable in these trials';
      evidence = 'Neither route reached the junction in ' + n + ' attempts per route. These trials give no basis for choosing either path.';
    } else {
      const faster = timeGap > 0 ? labels.fast : labels.safe;
      decision = delta ? 'Choose the ' + (delta > 0 ? 'safe arc' : 'fast lane') + ' for reliability'
        : timeGap ? 'Choose the ' + faster.toLowerCase() + ' for speed' : 'Both routes have the same observed finish rate';
      evidence = delta ? (unknown ? 'Across these surfaces' : 'At μ ' + friction.selectedOptions[0].text) + ', the ' + (delta > 0 ? 'safe arc' : 'fast lane')
        + ' finished on ' + Math.abs(delta) + ' more of the ' + n + ' matched trials. The finish-rate advantage was '
        + percent(Math.abs(delta) / n) + ' percentage points.' : 'Both routes finished ' + counts[0] + ' of ' + n + ' trials.';
      if (!counts[0] || !counts[1]) {
        tradeoff = 'The ' + (!counts[0] ? 'fast lane' : 'safe arc') + ' recorded zero finishes in this comparison. There is no successful time for that route to compare.';
      } else if (timeGap) {
        tradeoff = 'Among successful runs, the ' + faster.toLowerCase() + ' was ' + Math.abs(timeGap).toFixed(2) + ' s quicker on median finish time.';
        if ((timeGap > 0 && delta > 0) || (timeGap < 0 && delta < 0)) {
          const i = timeGap > 0 ? 0 : 1;
          tradeoff += ' That option makes sense when a failed attempt has little consequence. It failed ' + (n - counts[i]) + ' of ' + n + ' times.';
        }
      } else {
        tradeoff = timeGap === 0 ? 'Successful runs had the same median time.' : 'A time comparison requires durations for successful runs on both routes.';
      }
    }
    if (demo) return;
    get('math-winner').textContent = decision;
    get('math-difference').textContent = evidence;
    get('math-conclusion').textContent = tradeoff ?? '';
  }

  function updateFriction(preferred) {
    const previous = Number.isFinite(preferred) ? String(preferred) : friction.value;
    const values = [...new Set(trials.filter(r => condition(r) === profile.value).map(r => r.friction))].sort((a,b) => a-b);
    friction.replaceChildren(new Option('Unknown · all tested surfaces', 'unknown'), ...values.map(v => new Option(v.toFixed(2), String(v))));
    friction.value = values.map(String).includes(previous) ? previous : 'unknown';
    render();
  }

  function show(data, name, preferred) {
    trials = readForkTrials(data);
    get('math-map').hidden = data?.course_id !== 'three_ball_ninja_gauntlet';
    const profiles = [...new Set(trials.map(condition))];
    profile.replaceChildren(...profiles.map(v => new Option(v, v)));
    get('profile-label').hidden = profiles.length === 1;
    get('math-source').textContent = name + ' · ' + trials.length + ' fork trials';
    get('math-error').textContent = '';
    friction.disabled = false;
    updateFriction(preferred);
  }

  friction.addEventListener('change', render);
  profile.addEventListener('change', updateFriction);
  get('proof-mode').addEventListener('change', render);
  const gripExample = get('guide-grip');
  gripExample.addEventListener('change', () => {
    const hold = gripExample.value === '0.45';
    get('guide-verdict').textContent = hold ? 'Hold · safe arc finished 18/20' : 'Safe arc · 20/20 finished';
    get('guide-verdict').classList.toggle('hold', hold);
    get('guide-command').textContent = hold ? 'Hold position' : 'Send safe arc';
  });
  get('integrations-open').addEventListener('click', () => get('integrations').showModal());
  const showMotion = setupPitchMotion(loadDemo);
  for (const id of ['proof-guide', 'advantages']) {
    const dialog = get(id), buttons = [...dialog.querySelectorAll('[data-guide-step]')];
    const next = dialog.querySelector('.adv-next');
    let current = 0;
    function show(index) {
      current = index;
      buttons.forEach((button, i) => {
        button.setAttribute('aria-pressed', String(i === index));
        get(button.getAttribute('aria-controls')).hidden = i !== index;
      });
      if (id === 'advantages') showMotion(buttons[index].getAttribute('aria-controls'));
      next.textContent = index === buttons.length - 1 ? 'Done' : 'Next →';
    }
    buttons.forEach((button, index) => button.addEventListener('click', () => show(index)));
    next.addEventListener('click', () => current < buttons.length - 1 ? show(current + 1) : dialog.close());
    function openGuide() {
      show(0);
      dialog.showModal();
      buttons[0].focus();
    }
    get(id + '-open').addEventListener('click', openGuide);
    if (id === 'proof-guide') openGuide();
  }
  get('proof-demo').addEventListener('click', () => openDecision(true));
  get('math-next').addEventListener('click', () => openDecision(false));
  async function openDecision(isDemo) {
    demo = isDemo;
    get('proof-demo').hidden = demo;
    get('proof-control').hidden = !demo;
    get('proof-mode').value = 'on';
    const id = ++revision;
    for (const button of workspace.querySelectorAll('.trajectory-play, #ghost-play, #play')) {
      if (button.textContent.trim() === 'Pause' && button.offsetWidth) button.click();
    }
    workspace.hidden = actions.hidden = true;
    page.hidden = back.hidden = false;
    get('math-map').hidden = true;
    back.focus();
    get('math-result').hidden = get('profile-label').hidden = true;
    friction.replaceChildren();
    friction.disabled = true;
    get('math-error').textContent = '';
    get('math-source').textContent = 'Upload fork trial data to compare routes.';
    try {
      if (demo) {
        const data = await loadDemo();
        if (id === revision) show(data, 'Ninja Gauntlet', 0.60);
      } else if (uploaded) show(uploaded.data, uploaded.name);
      else if (activeGhosts) show(activeGhosts.data, activeGhosts.name, replayFriction);
      else if (viewingGauntlet()) {
        get('math-source').textContent = 'Loading Ninja Gauntlet trials…';
        await loadDemo();
        if (revision === id) show(bundled, 'Ninja Gauntlet');
      }
    } catch (e) { if (revision === id) get('math-error').textContent = e.message; }
  }
  back.addEventListener('click', () => {
    revision++;
    if (!upload.hidden) {
      upload.hidden = true;
      back.textContent = '← Back to course';
      if (!returnToCourse) {
        page.hidden = false;
        get('math-upload').focus();
        return;
      }
    }
    workspace.hidden = actions.hidden = false;
    page.hidden = back.hidden = true;
    get('math-next').focus();
  });
  function openUpload() {
    returnToCourse = !workspace.hidden;
    if (returnToCourse) {
      for (const button of workspace.querySelectorAll('.trajectory-play, #ghost-play, #play')) {
        if (button.textContent.trim() === 'Pause' && button.offsetWidth) button.click();
      }
    }
    workspace.hidden = actions.hidden = page.hidden = true;
    upload.hidden = back.hidden = false;
    back.textContent = returnToCourse ? '← Back to course' : '← Back to decision';
    file.focus();
  }
  get('course-upload').addEventListener('click', openUpload);
  get('math-upload').addEventListener('click', openUpload);
  file.addEventListener('change', async () => {
    const chosen = file.files[0], id = ++revision;
    candidate = null;
    get('analyze-file').disabled = true;
    status.textContent = chosen ? 'Reading trials…' : '';
    if (!chosen) return;
    try {
      const data = JSON.parse(await chosen.text());
      const rows = readForkTrials(data);
      if (revision !== id) return;
      candidate = { data, name: chosen.name };
      status.textContent = rows.length + ' fork trials · ' + new Set(rows.map(r => r.friction)).size + ' friction settings';
      get('analyze-file').disabled = false;
    } catch (e) { if (revision === id) status.textContent = e.message; }
  });
  function analyze(data, name) {
    show(data, name);
    upload.hidden = true;
    page.hidden = false;
    back.textContent = '← Back to course';
    back.focus();
  }
  get('analyze-file').addEventListener('click', () => {
    if (!candidate) return;
    uploaded = candidate;
    analyze(candidate.data, candidate.name);
  });
  get('use-demo').addEventListener('click', async () => {
    const id = ++revision;
    try {
      const data = await loadDemo();
      if (revision !== id) return;
      uploaded = null;
      analyze(data, 'Ninja Gauntlet');
    } catch (e) { if (revision === id) status.textContent = e.message; }
  });
}
