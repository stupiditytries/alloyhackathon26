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
  let replayFriction = null;
  window.addEventListener('ghost-friction', e => { replayFriction = e.detail; });
  window.addEventListener('ghost-dataset', e => { activeGhosts = e.detail; });

  function render() {
    const group = trials.filter(r => condition(r) === profile.value && r.friction === Number(friction.value));
    const routes = ['fast', 'safe'].map(route => new Map(group.filter(r => r.route === route).map(r => [String(r.seed), r])));
    const seeds = [...routes[0].keys()].filter(id => routes[1].has(id));
    const finishes = routes.map(route => seeds.map(id => route.get(id)).filter(r => ['finish', 'finished'].includes(r.outcome)));
    const counts = finishes.map(rows => rows.length);
    const medians = finishes.map(rows => {
      const times = rows.map(r => r.time_s).filter(t => Number.isFinite(t) && t >= 0).sort((a, b) => a - b);
      if (!times.length || times.length !== rows.length) return null;
      return (times[Math.floor((times.length - 1) / 2)] + times[Math.floor(times.length / 2)]) / 2;
    });
    const n = seeds.length;
    get('math-result').hidden = false;
    get('math-rows').replaceChildren(...counts.map((count, i) => {
      const row = document.createElement('tr');
      for (const value of [i ? labels.safe : labels.fast, count + ' / ' + n, n ? percent(count / n) + '%' : '—', medians[i] == null ? '—' : medians[i].toFixed(2) + ' s']) {
        const cell = document.createElement('td'); cell.textContent = value; row.append(cell);
      }
      return row;
    }));
    const difference = counts[1] - counts[0];
    get('math-winner').textContent = !n ? 'No matched trials' : !difference ? 'Both routes have the same finish rate'
      : (difference > 0 ? labels.safe : labels.fast) + ' is more reliable in these trials';
    const hi = Math.max(...counts), lo = Math.min(...counts);
    get('math-difference').textContent = n ? 'Observed advantage = (' + hi + ' − ' + lo + ') / ' + n + ' × 100 = '
      + percent((hi - lo) / n) + ' percentage points.' : 'Choose a condition with the same seeds on both routes.';
    let conclusion = '';
    if (n && counts[0] === 0) {
      conclusion = 'The fast lane never reached the junction in these trials. The data do not establish it as a viable shortcut at this friction.';
    } else if (n && medians.every(Number.isFinite) && medians[0] < medians[1]) {
      const saving = (medians[1] - medians[0]).toFixed(2);
      const speed = 'Among successful runs, the fast lane saved ' + saving + ' s on median finish time. ';
      conclusion = speed + (difference > 0
        ? 'Choose the safe arc when finishing matters most. The shortcut is viable when a fall has little consequence and that time saving is worth the observed failure rate of ' + (n - counts[0]) + '/' + n + '.'
        : 'The fast lane is viable here on both measured finish rate and successful-run time.');
    } else if (n && counts[0]) {
      conclusion = 'The fast lane reached the junction in ' + counts[0] + ' of ' + n + ' trials. '
        + (medians.every(Number.isFinite) ? 'It showed no median finish-time advantage.' : 'A finish-time comparison needs successful timed runs on both routes.');
    }
    get('math-conclusion').textContent = conclusion;
  }

  function updateFriction(preferred) {
    const previous = Number.isFinite(preferred) ? String(preferred) : friction.value;
    const values = [...new Set(trials.filter(r => condition(r) === profile.value).map(r => r.friction))].sort((a,b) => a-b);
    friction.replaceChildren(...values.map(v => new Option(v.toFixed(2), String(v))));
    friction.value = values.map(String).includes(previous) ? previous : String(values.includes(0.35) ? 0.35 : values[0]);
    render();
  }

  function show(data, name, preferred) {
    trials = readForkTrials(data);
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
  get('math-next').addEventListener('click', async () => {
    const id = ++revision;
    for (const button of workspace.querySelectorAll('.trajectory-play, #ghost-play, #play')) {
      if (button.textContent.trim() === 'Pause' && button.offsetWidth) button.click();
    }
    workspace.hidden = actions.hidden = true;
    page.hidden = back.hidden = false;
    back.focus();
    get('math-result').hidden = get('profile-label').hidden = true;
    friction.replaceChildren();
    friction.disabled = true;
    get('math-error').textContent = '';
    get('math-source').textContent = 'Upload fork trial data to compare routes.';
    try {
      if (activeGhosts) show(activeGhosts.data, activeGhosts.name, replayFriction);
      else if (viewingGauntlet()) {
        get('math-source').textContent = 'Loading Ninja Gauntlet trials…';
        bundled ??= await fetch(source).then(r => {
          if (!r.ok) throw new Error('Could not load the Ninja Gauntlet trials.');
          return r.json();
        });
        if (revision === id) show(bundled, 'Ninja Gauntlet');
      }
    } catch (e) { if (revision === id) get('math-error').textContent = e.message; }
  });
  back.addEventListener('click', () => {
    revision++;
    workspace.hidden = actions.hidden = false;
    page.hidden = back.hidden = true;
    get('math-next').focus();
  });
  const file = get('math-file');
  get('math-upload').addEventListener('click', () => file.click());
  file.addEventListener('change', async () => {
    const chosen = file.files[0]; file.value = '';
    if (!chosen) return;
    const id = ++revision;
    try {
      const data = JSON.parse(await chosen.text());
      if (revision === id) show(data, chosen.name);
    } catch (e) { if (revision === id) get('math-error').textContent = e.message; }
  });
}
