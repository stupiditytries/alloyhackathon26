const get = id => document.getElementById(id);
const svgNode = tag => document.createElementNS('http://www.w3.org/2000/svg', tag);
const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

export function setupPitchMotion(loadDemo) {
  const dialog = get('advantages');
  let frame, generation = 0, mu = .60;
  function stop() {
    generation++;
    cancelAnimationFrame(frame);
  }
  function timeline(duration, draw) {
    let start;
    function tick(now) {
      start ??= now;
      const t = reduced() ? 1 : Math.max(0, Math.min(1, (now - start) / duration));
      draw(t);
      if (t < 1) frame = requestAnimationFrame(tick);
    }
    draw(reduced() ? 1 : 0);
    if (!reduced()) frame = requestAnimationFrame(tick);
  }
  function approach() {
    stop();
    timeline(2500, t => {
      const x = 48 + 396 * t;
      const u = Math.max(0, Math.min(1, (x - 246) / 70));
      get('early-dot').setAttribute('transform', 'translate(' + x + ' ' + (90 - 48*u*u*(3-2*u)) + ')');
      get('late-dot').setAttribute('transform', 'translate(' + Math.min(x,378) + ' 161)');
      get('early-command').style.opacity = x >= 114 ? 1 : 0;
      get('miss-impact').style.opacity = x >= 378 ? 1 : 0;
    });
  }
  async function evidence() {
    stop();
    const token = generation;
    const group = get('trace-paths');
    group.replaceChildren();
    try {
      const data = await loadDemo();
      if (generation !== token) return;
      const runs = data.runs.filter(r => r.section === 'fork' && r.friction === mu);
      const points = runs.flatMap(r => r.path);
      const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
      const xmin = Math.min(...xs), ymax = Math.max(...ys);
      const scale = Math.min(535 / (Math.max(...xs)-xmin), 144 / (ymax-Math.min(...ys)));
      get('trace-scale').setAttribute('d', 'M' + (530-scale) + ' 191v6h' + scale + 'v-6');
      const traces = runs.map(run => {
        const fell = run.outcome !== 'finish';
        const color = fell ? 'var(--fail)' : 'var(--pass)';
        const coords = run.path.map(([x,y]) => [(32+(x-xmin)*scale).toFixed(1),(41+(ymax-y)*scale).toFixed(1)]);
        const trail = svgNode('path');
        trail.setAttribute('d','M'+coords.map(p => p.join(' ')).join('L'));
        trail.setAttribute('class','recorded-trail');
        trail.setAttribute('stroke',color);
        const mark = svgNode('path');
        mark.setAttribute('d',fell ? 'M-4 -4l8 8m0 -8l-8 8' : 'M-2 0h4');
        mark.setAttribute('stroke',color);
        mark.setAttribute('stroke-width',fell ? 2 : 5);
        mark.setAttribute('stroke-linecap','round');
        group.append(trail,mark);
        return {trail,mark,coords};
      });
      const count = name => runs.filter(r=>r.route===name && r.outcome==='finish').length;
      get('trace-summary').textContent = 'Fast lane '+count('fast')+'/20 finishes · Safe arc '+count('safe')+'/20. '+(mu===.60?'Select safe arc.':'Hold at the fork.');
      const longest = Math.max(...traces.map(r=>r.coords.length));
      timeline(2900,t=>{
        for(const {trail,mark,coords} of traces){
          const index = Math.min(coords.length-1,Math.floor(t*(longest-1)));
          // Clip at the recorded sample, preserving the trial’s relative timing.
          trail.setAttribute('d','M'+coords.slice(0,index+1).map(p=>p.join(' ')).join('L'));
          mark.setAttribute('transform','translate('+coords[index].join(' ')+')');
          mark.style.visibility=index===coords.length-1?'visible':'hidden';
        }
      });
    } catch {
      if (generation===token) get('trace-summary').textContent='The recorded fork trials could not be loaded.';
    }
  }
  for (const button of dialog.querySelectorAll('[data-trace-mu]')) button.onclick=()=>{
    mu=Number(button.dataset.traceMu);
    for(const item of dialog.querySelectorAll('[data-trace-mu]')) item.setAttribute('aria-pressed',String(item===button));
    evidence();
  };
  get('deadline-replay').onclick=approach;
  get('trace-replay').onclick=evidence;
  dialog.addEventListener('close', () => {
    if (!dialog.open) stop();
  });
  return id=>{
    if (id==='advantages-step-3') approach();
    else if (id==='advantages-step-2') evidence();
    else stop();
  };
}
