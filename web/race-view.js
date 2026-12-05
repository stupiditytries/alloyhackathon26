import "./race-evidence.js";
import { COURSE, DEFAULTS, simulateSection } from "./race-model.js";
import { sectionSeed } from "./race-decision.js";

const $ = id => document.getElementById(id);
const sections = COURSE.sections;
const number = value => value.toFixed(1);
const percent = value => (100 * value).toFixed(1).replace(/\.0$/, "") + "%";
const fieldGroups = [
  ["Weather", [["rain", "Rain", "%", 100], ["wind", "Wind", "m/s", 24]]],
  ["Vehicle & control", [
    ["damage", "Motor damage", "%", 100], ["thrustError", "Thrust-vector error", "%", 100],
    ["turnError", "Turning error", "%", 100], ["correctionError", "Correction error", "%", 100],
  ]],
];
const conditions = { ...DEFAULTS };
const trials = 128;
const seed = 47;
const playbackSeed = 410872;
const evidence = new Map();
const fields = new Map();
const worker = new Worker(new URL("./race-worker.js", import.meta.url), { type: "module" });
let job = 0;
let jobContext;
let plan = null;
let planContext = null;
let timer;
let busy = true;
let problem = "";
let camera = "oblique";
let project;
let inspection;
let lap;
let lastFrame;
let lastForecast = 0;
let animationId;

function element(tag, text = "", className = "") {
  const item = document.createElement(tag);
  item.textContent = text;
  if (className) item.className = className;
  return item;
}

function svg(tag, attrs = {}, text = "") {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
  if (text) node.textContent = text;
  return node;
}

function setMessage(target, message) {
  target.textContent = message;
  target.hidden = !message;
}

function blankLap() {
  return { prefix: [], choice: null, fraction: 0, speed: 0, elapsed: 0, running: false,
    outcome: null, run: null, position: [...sections[0].options[0].points[0]], path: [] };
}

function currentContext() {
  return {
    prefix: [...lap.prefix], committedOption: lap.choice, entrySpeed: lap.speed,
    startFraction: lap.fraction, trials, seed,
  };
}

function requestPlan(delay = 0) {
  clearTimeout(timer);
  job++;
  if (problem || lap.outcome) return;
  busy = true;
  showStatus();
  const id = job;
  jobContext = { options: currentContext(), conditions: { ...conditions }, elapsed: lap.elapsed };
  timer = setTimeout(() => worker.postMessage({ id, ...jobContext }), delay);
}

function key(i, j) { return i + "/" + j; }
function code(i, j) { return (i + 1) + String.fromCharCode(65 + j); }

worker.onmessage = ({ data }) => {
  if (data.id !== job || lap.outcome || problem) return;
  busy = false;
  if (data.error) {
    failPlanner(data.error);
    return;
  }
  plan = data.result;
  planContext = jobContext;
  // Routes with finishes arrive first, ordered by median time. When none
  // finish through an option, use the route with the most section arrivals.
  for (const route of plan.routes) {
    for (const stats of route.sections) {
      const id = key(stats.sectionIndex, stats.optionIndex);
      const previous = evidence.get(id);
      if (previous?.context === planContext &&
          (previous.route.finished > 0 || previous.stats.reached >= stats.reached)) continue;
      evidence.set(id, { stats, route, context: planContext });
    }
  }
  drawMap();
  renderRanking();
  if (inspection && $("inspector").open) renderInspector();
  if (lap.running && !lap.run) beginSection();
  renderTransport();
  showStatus();
};

function failPlanner(message) {
  busy = false;
  problem = "Simulation error. " + message;
  lap.running = false;
  plan = null;
  setMessage($("input-error"), problem);
  renderRanking();
  renderTransport();
  showStatus();
}
worker.onerror = event => failPlanner(event.message || "The trial worker could not load.");

function showStatus() {
  const status = $("plan-status");
  const label = problem ? "Check planner" : lap.outcome === "finish" ? "Lap finished"
    : lap.outcome === "gate miss" ? "Lap stopped" : lap.running ? "Live forecast" : busy ? "Running trials"
      : plan?.selected ? "Forecast ready" : "No sampled finishes";
  if (status.lastElementChild.textContent !== label) status.lastElementChild.textContent = label;
  status.dataset.state = problem ? "error" : busy && !lap.running ? "busy" : "ready";
}

function buildFields() {
  for (const [title, group] of fieldGroups) {
    const fieldset = element("fieldset");
    fieldset.append(element("legend", title));
    for (const [name, label, unit, max] of group) {
      const field = element("div", "", "field");
      const caption = element("label", label);
      const range = element("input", "", "range");
      Object.assign(range, { id: name, type: "range", min: 0, max, step: 1 });
      caption.htmlFor = range.id;
      const box = element("div", "", "value-box");
      const numeric = element("input");
      Object.assign(numeric, { id: name + "-value", type: "number", min: 0, max, step: 1 });
      numeric.setAttribute("aria-label", label + " in " + (unit === "%" ? "percent" : "metres per second"));
      box.append(numeric, element("span", unit));
      field.append(caption, box, range);
      fieldset.append(field);
      fields.set(name, { range, numeric, label, max });
      range.addEventListener("input", () => { numeric.value = range.value; updateConditions(); });
      numeric.addEventListener("input", updateConditions);
    }
    $("conditions").append(fieldset);
  }
  writeFields(DEFAULTS);
}

function writeFields(values) {
  for (const [name, { range, numeric, max }] of fields) {
    numeric.value = range.value = values[name];
    range.style.setProperty("--range", (values[name] / max) * 100 + "%");
  }
}

function updateConditions() {
  const values = {};
  const errors = [];
  for (const [name, { range, numeric, label, max }] of fields) {
    const value = numeric.valueAsNumber;
    const valid = Number.isInteger(value) && value >= 0 && value <= max;
    numeric.setAttribute("aria-invalid", String(!valid));
    if (valid) {
      range.value = value;
      range.style.setProperty("--range", (100 * value / max) + "%");
      values[name] = value;
    } else errors.push(label + " must be a whole number from 0 to " + max + ".");
  }
  problem = errors.join(" ");
  setMessage($("input-error"), problem);
  if (problem) {
    lap.running = false;
    busy = false;
    clearTimeout(timer);
    job++;
    renderTransport();
    showStatus();
    renderRanking();
    drawMap();
    return;
  }
  const changed = Object.keys(values).some(name => values[name] !== conditions[name]);
  Object.assign(conditions, values);
  if (changed && lap.choice !== null && !lap.outcome) createRun();
  if (lap.outcome) {
    setMessage($("play-message"), "Reset the lap to use these conditions in a new forecast.");
  } else {
    requestPlan(55);
  }
  renderTransport();
  showStatus();
}

function currentWinner() { return problem ? null : plan?.selected; }

function drawMap() {
  const root = $("course-diagram");
  const w = Math.max(260, root.clientWidth), h = Math.max(195, root.clientHeight);
  const compact = w < 580;
  const margin = compact ? 25 : 44;
  const focusId = root.contains(document.activeElement) ? document.activeElement.id : "";
  root.replaceChildren();
  root.setAttribute("viewBox", "0 0 " + w + " " + h);
  project = ([x, y, z]) => {
    const top = camera === "top";
    return [margin + x * (w - 2 * margin) / 144 + (top ? 0 : y * w * 0.0006),
      top ? h * (0.52 - 0.030 * y) : h * (0.68 - 0.21 * x / 144 - 0.022 * y - 0.017 * z)];
  };
  const pts = array => array.map(p => project(p).map(n => n.toFixed(2)).join(",")).join(" ");
  const line = (points, attrs) => svg("polyline", { points: pts(points), fill: "none", ...attrs });
  const grid = svg("g", { stroke: "#96bea3", "stroke-width": .7, opacity: .20, "aria-hidden": true });
  for (let x = -36; x <= 180; x += 6) grid.append(line([[x,-28,0],[x,28,0]], {}));
  for (let y = -28; y <= 28; y += 4) grid.append(line([[-36,y,0],[180,y,0]], {}));
  root.append(grid);
  const winner = currentWinner();
  $("line-key").textContent = winner ? "Fastest line" : lap.choice !== null || lap.prefix.length ? "Committed line" : "Fastest line";
  const selectedChoice = i => i < lap.prefix.length ? lap.prefix[i]
    : i === lap.prefix.length && lap.choice !== null ? lap.choice : winner?.choices[i];
  const pins = [];
  // Draw gate supports and shadows below every racing line.
  for (const section of sections) {
    for (const option of section.options) {
      if (camera === "oblique") {
        root.append(line(option.points.map(([x,y]) => [x,y,0]), {
          stroke: "#0d2428", "stroke-width": 4, opacity: .65, "stroke-linejoin": "round",
        }));
        for (const [x,y,z] of option.points.slice(1,-1)) {
          root.append(line([[x,y,0],[x,y,z]], { stroke: "#86a896", opacity: .45, "stroke-dasharray": "2 3" }));
        }
      }
    }
  }
  $("no-arrivals-key").hidden = ![...evidence.values()].some(record => record.stats.reached === 0);
  const branches = sections.flatMap((section, i) => section.options.map((option, j) => ({ i, j, option })));
  branches.sort((a, b) => Number(selectedChoice(a.i) === a.j) - Number(selectedChoice(b.i) === b.j));
  for (const { i, j, option } of branches) {
    const selected = selectedChoice(i) === j;
    const record = problem ? null : evidence.get(key(i,j));
    const risk = record?.stats.reached ? record.stats.failed / record.stats.reached : null;
    const colour = risk === null ? "var(--neutral)" : risk < .1 ? "var(--low)" : risk < .3 ? "var(--med)" : "var(--high)";
    root.append(line(option.points, { stroke: "#123032", "stroke-width": selected ? 9 : 6,
      "stroke-linejoin": "round", "stroke-linecap": "round" }));
    root.append(line(option.points, { stroke: colour, "stroke-width": selected ? 4.5 : 2.3,
      "stroke-dasharray": selected ? "none" : "5 4", "stroke-linejoin": "round", "stroke-linecap": "round" }));
    const click = line(option.points, { class: "line-hit", stroke: "transparent", "stroke-width": 14 });
    click.addEventListener("click", () => openInspector(i,j));
    root.append(click);
    for (const [x,y,z] of option.points.slice(1,-1)) {
      // Uprights indicate the actual authored gate centres; the apertures are enlarged for legibility.
      const [cx,cy] = project([x,y,z]);
      const dw = compact ? 2.3 : 3.3, dh = camera === "top" ? 2.6 : 5.5;
      root.append(svg("path", { d: 'M' + (cx-dw) + ' ' + (cy+dh) + 'v' + (-2*dh) + 'l' + (2*dw) + ' -2v' + (2*dh),
        fill: "none", stroke: colour, "stroke-width": selected ? 1.6 : 1.1, opacity: .88, "pointer-events": "none" }));
    }
    pins.push({ i,j,option,colour,selected });
  }

  for (let i = 0; i <= sections.length; i++) {
    const pos = i === sections.length ? sections.at(-1).options[0].points.at(-1) : sections[i].options[0].points[0];
    const [x,y] = project(pos);
    root.append(svg("circle", { cx: x, cy: y, r: 5, stroke: "#c4dece", "stroke-width": 2, fill: "#173b3a" }));
    const isStart = i === 0, isFinish = i === sections.length;
    if (isStart || isFinish) {
      root.append(svg("text", { x: x + (isStart ? -8 : 8), y: y + 20,
        fill: "#d5e9d9", "font-size": compact ? 8 : 10, "font-family": "var(--mono)",
        "text-anchor": isStart ? "start" : "end", "letter-spacing": ".08em" }, isStart ? "START" : "FINISH"));
    }
  }
  const historyLine = svg("polyline", { id: "flown-line", fill: "none", stroke: "#eff9ec",
    "stroke-width": 2, "stroke-linejoin": "round", "pointer-events": "none" });
  root.append(historyLine);
  for (const { i,j,option,colour,selected } of pins) {
    const point = option.points[Math.floor(option.points.length / 2)];
    const [x, y] = project(point);
    const above = j === 0;
    const label = compact ? code(i,j) : option.name;
    const width = compact ? 29 : label.length * 6.4 + 18;
    const cy = Math.min(h - 13, Math.max(13, y + (above ? -21 : 22)));
    const cx = Math.max(width/2+2, Math.min(w-width/2-2, x));
    const group = svg("g", { class: "pin", id: "pin-" + i + "-" + j, tabindex: 0, role: "button",
      "aria-label": "Inspect section " + (i + 1) + ", " + option.name });
    group.append(svg("line", { x1: x, y1: y, x2: cx, y2: cy, stroke: colour, "stroke-width": 1 }),
      svg("rect", { x: cx-width/2, y: cy-10, width, height: 20, rx: 4,
        fill: selected ? "#2c5145" : "#173a38", stroke: selected ? colour : "#527567", "stroke-width": .9 }),
      svg("text", { x: cx, y: cy+3.3, fill: selected ? "#edffec" : "#d5e6d8", "text-anchor":"middle",
        "font-family": "var(--mono)", "font-size": compact ? 9 : 10 }, label),
      svg("rect", { x: cx-width/2, y: cy-12, width, height: 24, fill: "transparent", style: "stroke:none" }));
    group.addEventListener("click", () => openInspector(i,j));
    group.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openInspector(i,j); }
    });
    root.append(group);
  }
  const marker = svg("g", { id: "racer", "pointer-events": "none", "aria-hidden": true });
  marker.append(svg("circle", { r: 8, fill: "#f5fff1", "fill-opacity": .15, stroke: "#f7fff2", "stroke-width": 1 }),
    svg("circle", { r: 3.3, fill: "#f7fff2", stroke: "#19433b", "stroke-width": 1 }));
  root.append(marker);
  updateMarker();
  if (focusId) $(focusId)?.focus({ preventScroll: true });
}

function updateMarker() {
  if (!project) return;
  const [x,y] = project(lap.position);
  $("racer")?.setAttribute("transform", "translate(" + x + " " + y + ")");
  if (lap.path.length) {
    const points = [...lap.path, lap.position].map(point => project(point).join(",")).join(" ");
    $("flown-line")?.setAttribute("points", points);
  }
}

function renderRanking() {
  const body = $("routes");
  const oldFocus = body.contains(document.activeElement) ? document.activeElement.id : "";
  body.replaceChildren();
  const result = problem ? null : plan;
  const time = result?.selected?.medianTimeS;
  const underway = planContext && (planContext.options.prefix.length > 0 || planContext.options.committedOption !== null);
  $("time-label").textContent = underway ? "Median remaining" : "Median finish";
  $("fast-time").textContent = time == null ? "—" : number(time) + " s";
  $("fast-odds").textContent = result?.selected ? percent(result.selected.finishProbability) : "—";
  if (!result) {
    const row = body.insertRow(), cell = row.insertCell();
    cell.colSpan = 5;
    cell.textContent = problem ? "Forecast unavailable. Check the planner inputs or simulation status." : "Sampling racing lines…";
    $("scope").textContent = "";
    return;
  }
  $("ranking-note").textContent = result.selected
    ? "Ranked by median " + (underway ? "remaining time" : "lap time") + " among simulated finishes."
    : "No sampled route finished. Median finish times are unavailable.";
  $("scope").textContent = result.routes.length + (result.routes.length === 1 ? " line" : " lines") + " · " + result.trials
    + " trials each" + (underway ? " · forecast at " + number(planContext.elapsed) + " s" : "");
  for (const [rank, route] of result.routes.entries()) {
    const row = body.insertRow();
    if (route.id === result.selected?.id) row.className = "best";
    row.insertCell().textContent = route.finished ? String(rank + 1).padStart(2,"0") : "—";
    const choices = element("div", "", "route-choices");
    route.choices.forEach((choice, i) => {
      if (i) choices.append(element("span", "›", "chevron"));
      const button = element("button", sections[i].options[choice].name);
      button.type = "button";
      button.id = "route-" + route.id + "-section-" + i;
      button.title = "Inspect " + sections[i].name + " on this line";
      button.addEventListener("click", () => openInspector(i, choice, route.id));
      choices.append(button);
    });
    row.insertCell().append(choices);
    row.insertCell().textContent = route.medianTimeS === null ? "—" : number(route.medianTimeS) + " s";
    const odds = element("div", "", "odds"), bar = element("span", "", "bar"), fill = element("i");
    fill.style.width = percent(route.finishProbability);
    bar.append(fill);
    odds.append(bar, element("strong", percent(route.finishProbability)), element("small", route.finished + "/" + route.trials));
    row.insertCell().append(odds);
    const interval = row.insertCell();
    interval.className = "interval";
    interval.textContent = route.interval95.map(percent).join("–");
  }
  if (oldFocus) $(oldFocus)?.focus({ preventScroll: true });
}

function openInspector(i, j, routeId = null) {
  const triggerId = routeId ? "route-" + routeId + "-section-" + i : "pin-" + i + "-" + j;
  inspection = { i, j, routeId, triggerId };
  renderInspector();
  if (!$("inspector").open) $("inspector").showModal();
}

function renderInspector() {
  const { i, j, routeId } = inspection;
  const section = sections[i], option = section.options[j];
  $("inspect-kicker").textContent = "Section " + (i + 1) + " · " + section.name;
  $("inspect-title").textContent = option.name;
  const body = $("inspect-body");
  body.replaceChildren();
  const route = routeId && plan?.routes.find(candidate => candidate.id === routeId);
  const sectionStats = route?.sections?.find(stats => stats.sectionIndex === i);
  const record = sectionStats ? { route, stats: sectionStats, context: planContext } : evidence.get(key(i,j));
  if (problem || !record) {
    body.append(element("p", problem ? "Section estimates are unavailable until the planner has valid inputs." : "Waiting for the section trials."));
    return;
  }
  const { stats, context } = record;
  const c = context.conditions;
  const risk = stats.reached ? percent(stats.failed / stats.reached) : "—";
  const stat = element("div", "", "inspector-stat");
  const { prefix, committedOption, startFraction } = context.options;
  const partial = i === prefix.length && j === committedOption && startFraction > 0;
  const denominator = partial ? "failed on the remaining gates from " + percent(startFraction) + " of this section"
    : "failed among trials reaching this section";
  stat.append(element("strong", risk), element("span", denominator));
  body.append(stat);
  const where = record.context !== planContext ? "Earlier forecast at " : "Forecast at ";
  const sample = partial ? "trials starting at that point" : "arrivals";
  const counted = stats.reached === 0 ? "No trial on this route reached the section."
    : stats.failed === 0 ? "All " + stats.reached + " " + sample + " cleared the " + (partial ? "remaining " : "") + "gates."
    : stats.failed + " of " + stats.reached + " " + sample + " failed. " +
      Object.entries(stats.reasons).map(([reason,count]) => count + " " + (reason === "gate miss" ? (count === 1 ? "gate miss" : "gate misses") : reason)).join(", ") + ".";
  body.append(element("h3", "Trial evidence"), element("p", counted),
    element("p", where + number(context.elapsed) + " s, on " + record.route.choices.map((o,n) => sections[n].options[o].name).join(" → ") + "."));
  if (!sectionStats && record.route.finished === 0) {
    body.append(element("p", "No route through this option had a sampled finish. " +
      (stats.reached ? "The displayed route had the most arrivals at this section."
        : "No trial on any candidate route reached this section.")));
  }
  body.append(element("h3", "Why the gate can be missed"),
    element("p", "This " + number(option.lengthM) + " m line sees " + percent(option.exposure) + " of the wind setting (" +
      number(c.wind * option.exposure) + " m/s before gusts). A run fails when its remaining lateral and vertical tracking error falls outside a gate after correction."),
    element("p", "Gate half-clearance is " + option.clearanceM.toFixed(2) + " m horizontally and " + (option.clearanceM * .8).toFixed(2) +
      " m vertically. Rain shortens modeled sight distance. Motor damage limits acceleration and introduces trim error."));
  body.append(element("h3", "Inputs for this forecast"),
    element("p", "Rain " + c.rain + "% · wind " + c.wind + " m/s · motor damage " + c.damage + "%."),
    element("p", "Sampled control-error amplitudes: thrust vector " + c.thrustError + "%, turning " + c.turnError +
      "% and correction " + c.correctionError + "%. The 95% finish interval in the table reflects the finite trial count."));
}

function remember(position) {
  const last = lap.path.at(-1);
  if (!last || position.some((value, i) => Math.abs(value - last[i]) > 1e-6)) lap.path.push([...position]);
}

function createRun() {
  remember(lap.position);
  const i = lap.prefix.length;
  const result = simulateSection(i, lap.choice, conditions, sectionSeed(playbackSeed, i), lap.speed, lap.fraction, true);
  // Live starts assume centred tracking. Join the interpolated display to the observed position.
  result.trace[0].position = [...lap.position];
  lap.run = { result, lengthM: sections[i].options[lap.choice].lengthM, startTime: lap.elapsed, knot: 0 };
}

function beginSection() {
  if (lap.choice === null) {
    if (!plan?.selected) {
      lap.running = false;
      setMessage($("play-message"), "No sampled line finishes from here. Adjust the conditions to plan the next section.");
      return;
    }
    lap.choice = plan.selected.choices[lap.prefix.length];
    setMessage($("play-message"), "");
  }
  createRun();
  lastForecast = lap.elapsed;
  requestPlan();
  scheduleFrame();
}

function play() {
  if (lap.outcome) resetLap(true);
  else if (lap.running) {
    lap.running = false;
    if (!busy) requestPlan();
  } else {
    lap.running = true;
    lastFrame = null;
    if (!lap.run) beginSection();
    else scheduleFrame();
  }
  renderTransport();
}

function resetLap(start = false) {
  cancelAnimationFrame(animationId);
  animationId = null;
  lap = blankLap();
  lap.running = start && !problem;
  lastFrame = null;
  lastForecast = 0;
  plan = planContext = null;
  evidence.clear();
  inspection = null;
  setMessage($("play-message"), "");
  requestPlan();
  renderRanking();
  renderTransport();
  drawMap();
}

function scheduleFrame() {
  if (animationId == null && lap.running && lap.run) animationId = requestAnimationFrame(advance);
}

// Fit the acceleration/braking phase and exit-speed cruise to the measured
// gate interval. Correction time is included in the crossing time, so scale
// the integrated distance to land exactly at the next modeled gate.
function gateMotion(a, b, elapsed, lineLength) {
  const duration = b.timeS - a.timeS;
  if (duration <= 0) return { along: 0, speed: a.speed };
  const time = Math.max(0, Math.min(duration, elapsed));
  const delta = b.speed - a.speed;
  if (Math.abs(delta) < 1e-8) return { along: time / duration, speed: a.speed };
  const distance = (b.fraction - a.fraction) * lineLength;
  const accelerating = Math.max(0, Math.min(duration, 2 * (b.speed * duration - distance) / delta));
  if (accelerating < 1e-8) return { along: time / duration, speed: time === 0 ? a.speed : b.speed };
  const change = Math.min(time, accelerating);
  const speed = a.speed + delta * change / accelerating;
  const covered = (a.speed + speed) * change / 2 + b.speed * (time - change);
  const full = (a.speed + b.speed) * accelerating / 2 + b.speed * (duration - accelerating);
  return { along: Math.max(0, Math.min(1, covered / full)), speed };
}

function advance(timestamp) {
  animationId = null;
  if (!lap.running || !lap.run) return;
  const dt = lastFrame == null ? 0 : Math.max(0, Math.min(.10, (timestamp - lastFrame) / 1000));
  lastFrame = timestamp;
  const run = lap.run;
  const { result } = run;
  lap.elapsed = Math.min(lap.elapsed + dt, run.startTime + result.timeS);
  const t = lap.elapsed - run.startTime;
  const trace = result.trace;
  while (run.knot + 1 < trace.length && trace[run.knot + 1].timeS <= t + 1e-8) {
    remember(trace[++run.knot].position);
  }
  const a = trace[run.knot], b = trace[run.knot + 1] || a;
  const { along, speed } = gateMotion(a, b, t - a.timeS, run.lengthM);
  const at = (v,w) => v + (w-v) * along;
  lap.fraction = at(a.fraction,b.fraction);
  lap.speed = speed;
  lap.position = a.position.map((v,n) => at(v, b.position[n]));
  if (t >= result.timeS - 1e-8) endSection(result);
  else if (lap.elapsed - lastForecast >= .85 && !busy && lap.fraction < 1) {
    lastForecast = lap.elapsed;
    requestPlan();
  }
  updateMarker();
  renderTransport();
  scheduleFrame();
}

function endSection(result) {
  remember(lap.position);
  lap.run = null;
  lastFrame = null;
  if (!result.finished) {
    lap.outcome = result.reason;
    lap.running = busy = false;
    job++;
    setMessage($("play-message"), "The simulated racer missed a gate on " +
      sections[lap.prefix.length].options[lap.choice].name + ". Inspect the line for its sampled failure rate.");
  } else {
    lap.prefix.push(lap.choice);
    lap.fraction = 0;
    lap.choice = null;
    if (lap.prefix.length === sections.length) {
      lap.outcome = "finish";
      lap.running = busy = false;
      job++;
      setMessage($("play-message"), "Lap complete in " + number(lap.elapsed) + " s. The table shows the last forecast before the finish.");
    } else requestPlan();
  }
  showStatus();
}

function renderTransport() {
  const active = lap.choice !== null;
  const finished = lap.outcome === "finish";
  $("play").textContent = lap.outcome ? "Replay lap" : lap.running ? "Pause" : lap.elapsed || active ? "Resume lap" : "Start lap";
  $("play").disabled = !!problem || (!lap.running && !lap.outcome && !active && (busy || !plan?.selected));
  $("reset").disabled = !(lap.elapsed || active || lap.running || lap.outcome);
  const current = sections[lap.prefix.length];
  $("lap-status").textContent = finished ? "Lap finished" : lap.outcome ? "Gate missed"
    : active ? (lap.prefix.length + 1) + "/" + sections.length + " · " + current.options[lap.choice].name
      : lap.prefix.length ? "At " + current.name : "At the start";
  $("clock").textContent = number(lap.elapsed) + " s";
  [...$("segments").children].forEach((node,i) => {
    node.style.setProperty("--progress", (i < lap.prefix.length ? 100 : i === lap.prefix.length ? 100 * lap.fraction : 0) + "%");
  });
}

$("oblique").onclick = () => setCamera("oblique");
$("top").onclick = () => setCamera("top");
function setCamera(value) {
  camera = value;
  $("oblique").setAttribute("aria-pressed", String(value === "oblique"));
  $("top").setAttribute("aria-pressed", String(value === "top"));
  drawMap();
}
$("play").onclick = play;
$("reset").onclick = () => resetLap();
window.addEventListener("race-preset", ({ detail }) => {
  writeFields(detail);
  updateConditions();
});
$("defaults").onclick = () => { writeFields(DEFAULTS); updateConditions(); };
$("close-inspector").onclick = () => $("inspector").close();
$("inspector").addEventListener("close", () => {
  if (inspection) {
    const target = $(inspection.triggerId) || $("pin-" + inspection.i + "-" + inspection.j);
    target?.focus({ preventScroll: true });
  }
  inspection = null;
});
$("inspector").addEventListener("click", event => {
  if (event.target !== $("inspector")) return;
  const rect = $("inspector").getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) $("inspector").close();
});
$("course-name").textContent = COURSE.name;
$("method-summary").textContent = "Each line gets the same " + trials + " seeded weather and control-error draws. The fastest line has the lowest median time among finishes. Map colours show section risk on the fastest sampled route through each option, using only trials that reached it. If no route through an option finishes, its colour uses the route with the most section arrivals. Control-error settings vary the simulated inputs, while the 95% Wilson interval estimates finish-rate uncertainty from a finite sample. Each lap uses a separate seed. Between recorded gate crossings, playback fits acceleration and cruising to the sampled entry and exit speeds. Live forecasts use the current speed and position along the committed line, assuming centred tracking. Gate heights and lateral spacing are exaggerated in the schematic. These fictional circuit results describe the simulator.";
sections.forEach(() => $("segments").append(element("span")));
buildFields();
resetLap();
new ResizeObserver(drawMap).observe($("course-diagram"));
