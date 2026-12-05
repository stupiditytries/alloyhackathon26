const TILE = 30;
const LEFT = 40;
const TOP = 27;
const colours = ['#91ead1', '#81cfec', '#c7dc9c'];
const amber = '#ffb16c';

function line(ctx, a, b) {
  ctx.moveTo(a.x, a.y);
  ctx.lineTo(b.x, b.y);
}

function point(cell, columns) {
  return { x: LEFT + ((cell % columns) + 0.5) * TILE, y: TOP + (Math.floor(cell / columns) + 0.5) * TILE };
}

function mix(a, b, fraction) {
  return { x: a.x + (b.x - a.x) * fraction, y: a.y + (b.y - a.y) * fraction };
}

// A schematic contour basemap. It has no access to the hidden sector.
function makeBackground(columns, rows) {
  const background = document.createElement('canvas');
  background.width = LEFT + columns * TILE + 18;
  background.height = TOP + rows * TILE + 27;
  const ctx = background.getContext('2d');
  const w = columns * TILE;
  const h = rows * TILE;
  ctx.fillStyle = '#142f30';
  ctx.fillRect(0, 0, background.width, background.height);
  ctx.save();
  ctx.translate(LEFT, TOP);
  ctx.beginPath();
  ctx.rect(0, 0, w, h);
  ctx.clip();
  const elevation = (x, y) =>
    Math.sin(x / 132 + y / 108) +
    0.72 * Math.cos(x / 79 - y / 69) +
    0.35 * Math.sin(y / 43 + Math.cos(x / 66)) +
    0.14 * Math.cos(x / 29 + y / 45);
  const step = 10;
  for (let level = -2.2; level < 2.2; level += 0.17) {
    ctx.beginPath();
    for (let y = 0; y < h; y += step) {
      for (let x = 0; x < w; x += step) {
        const corners = [
          { x, y },
          { x: x + step, y },
          { x: x + step, y: y + step },
          { x, y: y + step },
        ];
        const heights = corners.map((p) => elevation(p.x, p.y));
        const cuts = [];
        for (let i = 0; i < 4; i++) {
          const j = (i + 1) % 4;
          if (heights[i] < level !== heights[j] < level) {
            cuts.push(mix(corners[i], corners[j], (level - heights[i]) / (heights[j] - heights[i])));
          }
        }
        if (cuts.length >= 2) line(ctx, cuts[0], cuts[1]);
        if (cuts.length === 4) line(ctx, cuts[2], cuts[3]);
      }
    }
    ctx.strokeStyle = '#294748';
    ctx.lineWidth = 1;
    ctx.stroke();
  }
  ctx.strokeStyle = '#48605b';
  ctx.lineWidth = 0.6;
  ctx.beginPath();
  for (let x = 0; x <= w; x += TILE) {
    for (let y = 0; y <= h; y += TILE) {
      ctx.moveTo(x - 2, y);
      ctx.lineTo(x + 2, y);
      ctx.moveTo(x, y - 2);
      ctx.lineTo(x, y + 2);
    }
  }
  ctx.stroke();
  ctx.restore();
  ctx.strokeStyle = '#41605b';
  ctx.strokeRect(LEFT, TOP, w, h);
  ctx.fillStyle = '#a3c1b6';
  ctx.font = '11px ui-monospace, monospace';
  ctx.textAlign = 'center';
  for (let x = 0; x < columns; x += 5) {
    ctx.fillText(String(x + 1).padStart(2, '0'), LEFT + (x + 0.5) * TILE, TOP - 8);
  }
  for (let y = 0; y < rows; y += 3) {
    ctx.fillText(String.fromCharCode(65 + y), LEFT - 14, TOP + (y + 0.5) * TILE + 4);
  }
  ctx.textAlign = 'left';
  ctx.fillText('↑ N', LEFT, TOP + h + 18);
  ctx.fillText('25 m', LEFT + w - 33, TOP + h + 18);
  ctx.fillRect(LEFT + w - 43 - TILE * 5, TOP + h + 13, TILE * 5, 1);
  return background;
}

function drawCell(ctx, tile, x, y) {
  if (tile === '?') return;
  ctx.fillStyle = { '.': '#486f63ba', '#': '#4d5e58', '~': '#8b7046' }[tile];
  ctx.fillRect(x + 1, y + 1, TILE - 2, TILE - 2);
  if (tile === '#') {
    ctx.strokeStyle = '#728077';
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    for (let d = 5; d < 2 * TILE - 4; d += 7) {
      ctx.moveTo(x + Math.max(2, d - TILE + 2), y + Math.min(TILE - 2, d - 2));
      ctx.lineTo(x + Math.min(TILE - 2, d - 2), y + Math.max(2, d - TILE + 2));
    }
    ctx.stroke();
  } else if (tile === '~') {
    ctx.fillStyle = '#dabb82';
    for (let i = 0; i < 9; i++) {
      const dx = (i * 13 + x + y) % 23;
      const dy = (i * 7 + x / TILE + y / TILE) % 23;
      ctx.fillRect(x + 3 + dx, y + 3 + dy, 2, 1.3);
    }
  }
}

function drawPath(ctx, points, colour, width, dash = []) {
  if (!points.length) return;
  ctx.beginPath();
  ctx.moveTo(points[0].x, points[0].y);
  for (const p of points.slice(1)) ctx.lineTo(p.x, p.y);
  ctx.strokeStyle = colour;
  ctx.lineWidth = width;
  ctx.lineJoin = 'round';
  ctx.lineCap = 'round';
  ctx.setLineDash(dash);
  ctx.stroke();
  ctx.setLineDash([]);
}

function drone(ctx, p, colour, label) {
  ctx.save();
  ctx.translate(p.x, p.y);
  ctx.strokeStyle = colour;
  ctx.fillStyle = '#142e30';
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  ctx.moveTo(-6, -6);
  ctx.lineTo(6, 6);
  ctx.moveTo(-6, 6);
  ctx.lineTo(6, -6);
  ctx.stroke();
  for (const x of [-6, 6])
    for (const y of [-6, 6]) {
      ctx.beginPath();
      ctx.arc(x, y, 3.2, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }
  ctx.fillStyle = colour;
  ctx.fillRect(-4, -4, 8, 8);
  if (label) {
    ctx.fillStyle = '#102c2a';
    ctx.fillRect(8, -13, 10, 11);
    ctx.font = 'bold 9px monospace';
    ctx.fillStyle = colour;
    ctx.fillText(label, 9, -4);
  }
  ctx.restore();
}

export function createMap(canvas, mission) {
  const { width, height, frames, base } = mission;
  const background = makeBackground(width, height);
  const ctx = canvas.getContext('2d');
  const pos = (cell) => point(cell, width);
  return (time, showAlternative) => {
    const scale = Math.max(1, (canvas.clientWidth * (window.devicePixelRatio || 1)) / background.width);
    const w = Math.round(background.width * scale);
    const h = Math.round(background.height * scale);
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    ctx.setTransform(w / background.width, 0, 0, h / background.height, 0, 0);
    ctx.drawImage(background, 0, 0);
    const index = Math.floor(time);
    const frame = frames[index];
    const next = frames[Math.min(index + 1, frames.length - 1)];
    const fraction = time - index;
    for (let i = 0; i < frame.known.length; i++) {
      const p = pos(i);
      drawCell(ctx, frame.known[i], p.x - TILE / 2, p.y - TILE / 2);
    }
    const scouts = frame.scouts.map((cell, i) => mix(pos(cell), pos(next.scouts[i]), fraction));
    for (const [i, p] of scouts.entries()) {
      const trail = frames.slice(0, index + 1).map((f) => pos(f.scouts[i]));
      drawPath(ctx, [...trail, p], colours[i] + '88', 1.5);
    }
    if (frame.plan) {
      if (showAlternative) drawPath(ctx, frame.plan.shortest.map(pos), '#fff0cf', 5, [1, 6]);
      drawPath(ctx, frame.plan.route.map(pos), amber, 2.5, [6, 4]);
    }
    const home = pos(base);
    ctx.strokeStyle = '#d2eadd';
    ctx.strokeRect(home.x - 12, home.y - 12, 24, 24);
    if (frame.target !== null) {
      const target = pos(frame.target);
      ctx.beginPath();
      ctx.arc(target.x, target.y, 12, 0, Math.PI * 2);
      ctx.fillStyle = '#482e31';
      ctx.fill();
      ctx.strokeStyle = '#ffaaa9';
      ctx.stroke();
      ctx.fillStyle = '#ffaaa9';
      ctx.fillRect(target.x - 2, target.y - 7, 4, 14);
      ctx.fillRect(target.x - 7, target.y - 2, 14, 4);
    }
    for (const [i, p] of scouts.entries()) {
      if (frame.scouts[i] !== base || (fraction && next.scouts[i] !== base))
        drone(ctx, p, colours[i], String(i + 1));
    }
    let lead = home;
    if (frame.plan) {
      const progress = frame.progress + fraction * (next.progress - frame.progress);
      lead = mix(
        pos(frame.plan.route[Math.floor(progress)]),
        pos(frame.plan.route[Math.ceil(progress)]),
        progress % 1,
      );
    }
    drone(ctx, lead, amber, '');
  };
}
