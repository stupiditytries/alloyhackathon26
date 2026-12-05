const panel = document.querySelector('#route-success-margin');
const picker = document.querySelector('#measured-run');
const measuredDirectory = new URL('./measured/route-margins.json', document.baseURI);

async function bindMargins() {
  const response = await fetch(measuredDirectory);
  if (!response.ok) throw new Error('Route margins unavailable');
  const evidence = await response.json();
  function update() {
    const record = evidence[picker.value];
    panel.hidden = !record;
    if (!record) return;
    const { lane, mu, k, n, lo, hi } = record;
    const pct = 100 * k / n;
    panel.querySelector('strong').textContent = lane + ' · friction ' + mu.toFixed(2);
    panel.querySelector('output').textContent = k + '/' + n + ' reached the junction in simulation (' + pct.toFixed(0) + '%). '
      + '95% margin of error −' + (pct - lo).toFixed(1) + '/+' + (hi - pct).toFixed(1)
      + ' percentage points (' + lo.toFixed(1) + '–' + hi.toFixed(1) + '%).';
  }
  picker.addEventListener('change', update);
  // Rebuilding the course picker can also select its only route programmatically.
  new MutationObserver(update).observe(picker, { childList: true });
  update();
}

bindMargins().catch(() => { panel.hidden = true; });
