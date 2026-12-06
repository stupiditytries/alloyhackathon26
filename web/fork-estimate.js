import cohort from './fork-estimate-counts.json' with { type: 'json' };

const names = { fast: 'Banked shortcut', safe: 'Flat detour' };
const format = new Intl.NumberFormat('en', { maximumFractionDigits: 1 });

// Pointwise 95% Wilson score interval for failure at the fork, one observation per seed.
function interval(failed, total) {
  const z = 1.959963984540054;
  const rate = failed / total;
  const denominator = 1 + z * z / total;
  const middle = (rate + z * z / (2 * total)) / denominator;
  const half = z * Math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / denominator;
  return [failed === 0 ? 0 : Math.max(0, middle - half), failed === total ? 1 : Math.min(1, middle + half)];
}

// Call the returned function with the selected recording, or null when playback closes.
export function mountForkEstimate(viewport) {
  const stylesheet = document.createElement('link');
  stylesheet.rel = 'stylesheet';
  stylesheet.href = new URL('./fork-estimate.css', import.meta.url).href;
  document.head.append(stylesheet);

  const layout = document.createElement('div');
  layout.className = 'fork-estimate-layout';
  const card = document.createElement('aside');
  card.id = 'fork-estimate';
  card.className = 'fork-estimate';
  card.hidden = true;
  card.setAttribute('aria-labelledby', 'fork-estimate-title');
  card.innerHTML = `
      <h2 id="fork-estimate-title"></h2>
      <label>Estimate for
        <select>
          <option value="replay">Randomized replay gust</option>
          <option value="control">No gust · Earth gravity</option>
          <option value="gust_left">Uphill gust</option>
          <option value="gust_right">Downhill gust</option>
          <option value="gust_forward">Forward gust</option>
          <option value="gust_backward">Backward gust</option>
          <option value="gravity_low">Gravity −5%</option>
          <option value="gravity_high">Gravity +5%</option>
        </select>
      </label>
      <output aria-live="polite" aria-atomic="true"></output>
  `;
  viewport.before(layout);
  layout.append(viewport, card);

  const setting = card.querySelector('select');
  const output = card.querySelector('output');
  let availableCounts;

  function render() {
    const cell = availableCounts?.[setting.value];
    if (!cell?.total) {
      output.textContent = 'No matching trials for this setting.';
      return;
    }
    const { failed, total } = cell;
    const rate = 100 * failed / total;
    const [low, high] = interval(failed, total).map(value => 100 * value);
    const headline = document.createElement('strong');
    headline.textContent = format.format(rate) + '%';
    const count = document.createElement('span');
    count.append(headline, ' fork failure rate');
    const observations = document.createElement('span');
    observations.textContent = failed + ' of ' + total + ' failed to reach the junction';
    const margin = document.createElement('span');
    margin.textContent = '95% margin of error  −' + format.format(rate - low) + ' / +' + format.format(high - rate) + ' pp';
    margin.title = 'Percentage points from the observed rate, using a Wilson score interval.';
    const bounds = document.createElement('span');
    bounds.textContent = '95% interval  ' + format.format(low) + '%–' + format.format(high) + '%';
    output.replaceChildren(count, observations, margin, bounds);
  }

  setting.addEventListener('change', render);

  // A replay identifies its fork and lane friction. A selected ghost can also supply its profile.
  return function showForkEstimate(recording) {
    const sameScene = recording?.course_id === cohort.courseId
      && (recording.course_revision === cohort.courseRevision || recording.scene_revision === cohort.sceneRevision);
    if (!sameScene || !['fork', 'spliced'].includes(recording.section) || !Object.hasOwn(names, recording.route)) {
      card.hidden = true;
      availableCounts = undefined;
      return;
    }
    const friction = recording.lane_friction ?? recording.friction;
    const level = Object.keys(cohort.counts[recording.route]).find(key => Number(key) === friction);
    availableCounts = cohort.counts[recording.route][level];
    const grip = level ?? (Number.isFinite(friction) ? String(friction) : '');
    card.querySelector('h2').textContent = names[recording.route] + (grip ? ' · μ ' + grip : '');
    if (recording.profile != null) setting.value = recording.profile;
    else if (setting.selectedIndex < 0) setting.value = 'replay';
    render();
    card.hidden = false;
  };
}
