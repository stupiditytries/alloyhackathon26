const panel = document.querySelector('#race-evidence');

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function counts(row) {
  return row ? `${(100 * row.finished / row.trials).toFixed(1)}% · ${row.finished.toLocaleString()}/${row.trials.toLocaleString()}` : 'Pending';
}

function render(evidence) {
  panel.classList.add('comparison');
  const header = element('header', undefined, 'ranking-heading');
  const heading = element('div');
  heading.append(element('h2', 'Recorded simulation batches'),
    element('p', 'Choose a treatment to load its conditions into the live planner. Times are medians among local finishes.'));
  header.append(heading);
  const wrapper = element('div', undefined, 'table-wrap');
  const table = element('table');
  const columns = table.createTHead().insertRow();
  for (const label of ['Treatment', 'Fastest line', 'Time', 'Local finishes', 'Antioch finishes']) {
    const cell = element('th', label);
    cell.scope = 'col';
    columns.append(cell);
  }
  const body = table.createTBody();
  for (const scenario of evidence.scenarios) {
    const row = body.insertRow();
    const button = element('button', scenario.label, 'text-button');
    button.type = 'button';
    button.addEventListener('click', () => window.dispatchEvent(new CustomEvent('race-preset', { detail: scenario.conditions })));
    row.insertCell().append(button);
    for (const value of [scenario.line, `${scenario.medianTimeS.toFixed(2)} s`, counts(scenario.local), counts(scenario.antioch)]) {
      row.insertCell().textContent = value;
    }
  }
  wrapper.append(table);
  const details = element('details', undefined, 'method');
  details.append(element('summary', 'Model, sampling and physics checks'));
  details.append(element('p', evidence.method));
  for (const note of evidence.checks || []) details.append(element('p', note));
  const download = element('a', 'Download all recorded race results (.zip)');
  download.href = evidence.archiveDataUrl || './race-simulation-results.zip';
  download.download = 'race-simulation-results.zip';
  const downloadLine = element('p');
  downloadLine.append(download);
  details.append(downloadLine);
  if (evidence.runUrl) {
    const a = element('a', 'View the Antioch race batch');
    a.href = evidence.runUrl;
    details.append(a);
  }
  panel.replaceChildren(header, wrapper, details);
}

if (panel) {
  const bundled = document.getElementById('race-batch-data');
  const source = bundled ? Promise.resolve(JSON.parse(bundled.textContent))
    : fetch(new URL('./race-evidence.json', document.baseURI)).then(response => {
        if (!response.ok) throw new Error('Batch results unavailable');
        return response.json();
      });
  source.then(render).catch(() => { panel.hidden = true; });
}
