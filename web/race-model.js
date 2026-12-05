// Reduced-order model for a fictional gate race. Coordinates are metres in
// [forward, lateral, up]. All handling and camera constants are game parameters.
export const DEFAULTS = Object.freeze({
  rain: 15, wind: 3, damage: 0, thrustError: 8, turnError: 10, correctionError: 8,
});

const bound = (value, low, high) => Math.min(high, Math.max(low, value));
const distance = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);

// Each branch is an ordered sequence of gate centres. The first and last
// centre of each pair coincide. Apertures exclude the virtual craft's radius.
function line(id, name, points, exposure, clearanceM) {
  const lengthM = points.slice(1).reduce((sum, point, i) => sum + distance(points[i], point), 0);
  return { id, name, points, exposure, clearanceM, lengthM };
}

export const COURSE = {
  name: 'Breakwater Circuit',
  sections: [
    { id: 'quay', name: 'Quayside', options: [
      line('quay-sprint', 'Quay Straight', [[0,0,3],[6,2,4],[13,4,5],[25,6,5],[34,6,5],[42,4,4],[48,0,3]], 0.98, 1.48),
      line('quay-cover', 'Pillar Weave', [[0,0,3],[6,-4,3],[14,-7,2.2],[22,-3,2.8],[30,-8,2.5],[40,-5,3],[48,0,3]], 0.19, 1.08),
    ] },
    { id: 'gantry', name: 'Gantry Yard', options: [
      line('gantry-sprint', 'Crane Span', [[48,0,3],[55,3,5.5],[61,4,7.8],[72,5,8.3],[82,5,8.3],[89,3,6.5],[96,0,3]], 0.87, 1.76),
      line('gantry-cover', 'Underpass', [[48,0,3],[55,-3,2.5],[62,-8,2.2],[70,-5,2.4],[78,-6,2.2],[88,-4,2.8],[96,0,3]], 0.32, 1.30),
    ] },
    { id: 'locks', name: 'Lock Gates', options: [
      line('locks-sprint', 'Spillway Dash', [[96,0,3],[103,3,4],[110,6,5],[122,7,5.5],[130,7,5],[138,4,4],[144,0,3]], 0.95, 1.61),
      line('locks-cover', 'Service Chicane', [[96,0,3],[102,-4,2.8],[111,-6,3],[118,-2,2.5],[126,-7,3],[135,-4,2.5],[144,0,3]], 0.11, 1.04),
    ] },
  ],
};

// Cache geometry for the sweep. Approximate a rounded turn by the change of
// unit direction over a short arc inside the gate. All branches enter/leave
// parallel to the course axis, including the start and finish.
function compileLine(option) {
  const points = option.points;
  const axis = [1, 0, 0];
  const edges = points.slice(1).map((point, i) => {
    const length = distance(points[i], point);
    return { length, dir: point.map((v, n) => (v - points[i][n]) / length) };
  });
  function corner(a, b) {
    return Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
  }
  return edges.map(({ length, dir }, i) => {
    const prev = edges[i - 1]?.dir ?? axis;
    const next = edges[i + 1]?.dir ?? axis;
    const curvature = Math.max(corner(prev, dir), corner(dir, next)) / (1.5 + option.clearanceM * 2.1);
    return {
      length, dir, climb: dir[2], curvature,
      // The game wind blows diagonally back across the course (-0.6, +0.8).
      headwind: Math.max(0, 0.6 * dir[0] - 0.8 * dir[1]),
      crosswind: 0.8 * dir[0] + 0.6 * dir[1],
      horizontalTurn: dir[1] - prev[1], verticalTurn: dir[2] - prev[2],
    };
  });
}
const GEOMETRY = COURSE.sections.map(section => section.options.map(compileLine));

// Independent stream per scenario/section, shared across options. Random draws
// are aligned by gate and by error source, including at zero error amplitude.
function stream(seed, sectionIndex) {
  let state = (seed >>> 0) ^ Math.imul(sectionIndex + 1, 0x9e3779b9);
  state = Math.imul(state ^ (state >>> 16), 0x21f0aaad);
  state = Math.imul(state ^ (state >>> 15), 0x735a2d97);
  state = (state ^ (state >>> 15)) || 1;
  return () => {
    state ^= state << 13;
    state ^= state >>> 17;
    state ^= state << 5;
    return (state >>> 0) / 2147483648 - 1;
  };
}

function condition(conditions, name) {
  const value = conditions[name];
  return bound(Number.isFinite(value) ? value : DEFAULTS[name], 0, name === 'wind' ? 60 : 100);
}

/**
 * Advance one line gate by gate. The finite-acceleration speed envelope uses
 * local curvature, climbing demand, remaining thrust and visible range. The
 * tracking state is horizontal/vertical offset in each gate's local plane.
 * Wind and control uncertainty disturb the state before camera correction.
 * Crossing the effective elliptical aperture ends the run. This Monte Carlo
 * surrogate models game outcomes; its coefficients are synthetic. A live
 * start uses observed speed and assumes the racer is centred at startFraction
 * of the line's arc length. Optional trace knots drive visual replay.
 */
export function simulateSection(sectionIndex, optionIndex, conditions = DEFAULTS, seed = 1,
  entrySpeed = 0, startFraction = 0, recordTrace = false) {
  const option = COURSE.sections[sectionIndex].options[optionIndex];
  const gates = GEOMETRY[sectionIndex][optionIndex];
  const next = stream(seed, sectionIndex);
  const rain = condition(conditions, 'rain') / 100;
  const damage = condition(conditions, 'damage') / 100;
  const wind = condition(conditions, 'wind') * option.exposure;
  const thrustError = condition(conditions, 'thrustError') / 100;
  const turnError = condition(conditions, 'turnError') / 100;
  const correctionError = condition(conditions, 'correctionError') / 100;
  const motorBias = next();
  const gustBias = next();
  const pilotPace = 1 + 0.07 * next();
  const visionM = (27 - 21 * rain) * (1 + rain * 0.16 * next());
  const power = (1 - 0.56 * damage) * (1 - 0.24 * rain);
  const lateralAccel = 18 * power;
  const forwardAccel = 12 * power;
  const braking = 15 * power;
  const cruise = Math.min(24 * Math.sqrt(power), Math.sqrt(2 * braking * visionM)) * pilotPace;
  let speed = Math.max(0, Number.isFinite(entrySpeed) ? entrySpeed : 0);
  let horizontal = 0, vertical = 0, timeS = 0, maxErrorM = 0;
  let gatesCleared = 0;
  let progressM = 0;
  const start = bound(Number.isFinite(startFraction) ? startFraction : 0, 0, 1);
  const startM = start * option.lengthM;
  const trace = recordTrace ? [] : null;

  function result(finished, endFraction) {
    const value = { finished, timeS, exitSpeed: speed, reason: finished ? 'finish' : 'gate miss',
      gatesCleared, maxErrorM, endFraction };
    if (trace) value.trace = trace;
    return value;
  }
  if (start === 1) {
    if (trace) trace.push({ fraction: 1, timeS, speed, position: [...option.points.at(-1)] });
    return result(true, 1);
  }

  for (let i = 0; i < gates.length; i++) {
    const gate = gates[i];
    const gust = 0.65 * gustBias + 0.95 * next();
    const aimH = next(), aimV = next();
    const thrust = next(), steering = next(), correction = next();
    const prevM = progressM;
    progressM += gate.length;
    if (progressM <= startM) continue;
    const length = progressM - Math.max(startM, prevM);
    if (trace && trace.length === 0) {
      const position = option.points[i].map((value, n) => value + gate.dir[n] * (gate.length - length));
      trace.push({ fraction: start, timeS, speed, position });
    }
    const cap = Math.min(cruise, pilotPace * Math.sqrt(lateralAccel / Math.max(0.016, gate.curvature)));
    const acceleration = Math.max(1.8, forwardAccel * (1 + 0.5 * thrust * thrustError) - 5 * Math.max(0, gate.climb));
    // Reserve some airspeed to reject the wind. The headwind component also
    // subtracts directly from along-track ground speed on long exposed lines.
    const targetSpeed = Math.max(2, cap / (1 + 0.017 * Math.abs(wind * gust))
      - wind * gate.headwind * (0.70 + 0.18 * gust));
    const accelerating = speed <= targetSpeed;
    const rate = accelerating ? acceleration : -braking;
    // Integrate constant acceleration until the target is reached, then cruise.
    const transitionM = (targetSpeed ** 2 - speed ** 2) / (2 * rate);
    const changeM = Math.min(length, transitionM);
    const exit = changeM < transitionM ? Math.sqrt(Math.max(0, speed ** 2 + 2 * rate * changeM)) : targetSpeed;
    const dt = 2 * changeM / Math.max(0.01, speed + exit) + (length - changeM) / exit;
    const blind = Math.max(0, 1 - visionM / (gate.length + 0.72 * exit));
    const response = 0.29 + 0.49 * blind + 0.17 * damage;
    const lookTime = Math.min(dt, response);
    // Crosswind acts in the fixed lateral direction of the course. Motor
    // imbalance creates a persistent trim plus random lateral/vertical force.
    const drift = wind * (0.40 + gust) * gate.crosswind * lookTime;
    const vectorM = exit * lookTime * (0.30 * thrustError + 0.12 * damage);
    const turnM = exit * lookTime * (0.55 * turnError * steering + 0.15 * blind);
    const cameraM = 0.15 + 0.52 * rain + 0.45 * blind;
    const predictedH = horizontal + drift + vectorM * thrust + 0.32 * damage * motorBias
      + turnM * gate.horizontalTurn;
    const predictedV = vertical + vectorM * (0.7 * thrust + 0.3 * motorBias)
      + turnM * gate.verticalTurn - damage * (0.25 + gate.climb);
    const gain = (0.64 - 0.35 * blind - 0.12 * damage) * (1 + 0.82 * correctionError * correction);
    horizontal = predictedH - gain * (predictedH + cameraM * aimH);
    vertical = predictedV - gain * (predictedV + cameraM * aimV);
    // Time spent changing line is proportional to the correction distance.
    timeS += dt + 0.12 * gain * Math.hypot(predictedH, predictedV) / Math.max(2, exit);
    speed = exit;
    const radial = Math.hypot(horizontal, vertical);
    maxErrorM = Math.max(maxErrorM, radial);
    const fraction = Math.min(1, progressM / option.lengthM);
    if (trace) {
      const centre = option.points[i + 1];
      const [dx, dy, dz] = gate.dir;
      const flat = Math.hypot(dx, dy);
      const position = [
        centre[0] - horizontal * dy / flat - vertical * dz * dx / flat,
        centre[1] + horizontal * dx / flat - vertical * dz * dy / flat,
        centre[2] + vertical * flat,
      ];
      trace.push({ fraction, timeS, speed, position });
    }
    if (Math.hypot(horizontal, vertical / 0.80) > option.clearanceM) {
      return result(false, fraction);
    }
    gatesCleared++;
  }
  return result(true, 1);
}
