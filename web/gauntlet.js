import * as THREE from 'three';
import { courseSilhouette, courseStroke, outlineEdges, outlineSegments } from './course-outline.js';
import { sourceRotation, world } from './course-map.js';

const rgb = {
  deck: 0xcbdde8,
  ramp: 0xe7d7c4,
  finish: 0xc5ded1,
  ball: 0xdfbab5,
  pole: 0xd7bc92,
  poleMount: 0x879daf,
  fastLane: 0xf1ddcf,
  safeLane: 0xdaebe5,
};

export function isGauntletScene(data) {
  return typeof data?.id === 'string' && Array.isArray(data.atlas?.balls)
    && Array.isArray(data.atlas?.poles) && data.atlas?.surfaces?.length > 0;
}

function makeMesh(scene, geometry, color) {
  const material = new THREE.MeshBasicMaterial({ color });
  const mesh = new THREE.Mesh(geometry, material);
  scene.add(mesh);
  return mesh;
}

function outlineDetour(group, rectangles, top, depth, outline) {
  const positions = [];
  for (const rectangle of rectangles) {
    const { mesh, length, width } = rectangle;
    for (const [ax, ay, bx, by] of [
      [-length, -width, length, -width], [length, -width, length, width],
      [length, width, -length, width], [-length, width, -length, -width],
    ]) {
      const a = mesh.localToWorld(new THREE.Vector3(ax, ay, depth));
      const b = mesh.localToWorld(new THREE.Vector3(bx, by, depth));
      let visible = [[0, 1]];
      for (const other of rectangles) {
        if (rectangle === other) continue;
        const p = other.mesh.worldToLocal(a.clone());
        const q = other.mesh.worldToLocal(b.clone()).sub(p);
        let enter = 0;
        let exit = 1;
        for (const [start, direction, halfWidth] of [[p.x, q.x, other.length], [p.y, q.y, other.width]]) {
          if (Math.abs(direction) < 1e-8) {
            if (Math.abs(start) >= halfWidth - 1e-8) exit = -1;
            continue;
          }
          const first = (-halfWidth - start) / direction;
          const second = (halfWidth - start) / direction;
          enter = Math.max(enter, Math.min(first, second));
          exit = Math.min(exit, Math.max(first, second));
        }
        if (enter >= exit) continue;
        visible = visible.flatMap(([start, end]) => {
          if (end <= enter || start >= exit) return [[start, end]];
          return [[start, enter], [exit, end]].filter(([lower, upper]) => upper - lower > 1e-5);
        });
      }
      const edgeLength = a.distanceTo(b);
      for (const [start, end] of visible) {
        // Millimetre-sized joins otherwise draw as isolated stroke caps.
        if ((end - start) * edgeLength < 0.007) continue;
        for (const y of [top, top - 2 * depth]) {
          for (const fraction of [start, end]) {
            const point = a.clone().lerp(b, fraction);
            positions.push(point.x, y, point.z);
          }
        }
      }
    }
  }
  if (positions.length) outlineSegments(group, positions, outline);
}

function makeLane(group, lane, color, depth) {
  const [[x0, y0], [x1, y1]] = [lane.from, lane.to];
  const yaw = Math.atan2(y1 - y0, x1 - x0);
  const length = Math.hypot(x1 - x0, y1 - y0);
  const mesh = makeMesh(group, new THREE.BoxGeometry(length, lane.width, depth), color);
  mesh.quaternion.copy(sourceRotation({ yaw_degrees: THREE.MathUtils.radToDeg(yaw), roll_degrees: lane.bank_deg }));
  const normalOffset = new THREE.Vector3(0, 0, depth / 2).applyQuaternion(mesh.quaternion);
  mesh.position.copy(world([(x0 + x1) / 2, (y0 + y1) / 2, lane.top])).sub(normalOffset);
  return { mesh, length };
}

function makeDeckShape(polygon, holes = []) {
  const toPoints = (ring) => ring.map(([x, y]) => new THREE.Vector2(x, y));
  const shape = new THREE.Shape(toPoints(polygon));
  shape.holes = holes.map((ring) => new THREE.Path(toPoints(ring)));
  return shape;
}

function buildMergedFork(group, fork, outline) {
  const { deck_outline, deck_holes, deck_top, deck_thickness, fast_lane } = fork.viewer;
  const deckShape = makeDeckShape(deck_outline, deck_holes);
  const deckGeometry = new THREE.ExtrudeGeometry(deckShape, {
    depth: deck_thickness, bevelEnabled: false, curveSegments: 1,
  });
  const deck = makeMesh(group, deckGeometry, rgb.deck);
  deck.quaternion.copy(sourceRotation());
  deck.position.y = deck_top - deck_thickness;
  outlineEdges(deck, outline);

  const safe = fork.safe_outline?.polygon;
  if (safe?.length >= 3) {
    // Paint the merged top face directly so a second coplanar mesh cannot cover its rim.
    const canvas = document.createElement('canvas');
    canvas.width = 2048;
    canvas.height = 512;
    const ctx = canvas.getContext('2d');
    deckGeometry.computeBoundingBox();
    const { min, max } = deckGeometry.boundingBox;
    const dx = max.x - min.x, dy = max.y - min.y;
    ctx.fillStyle = '#' + rgb.deck.toString(16);
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = '#' + rgb.safeLane.toString(16);
    ctx.beginPath();
    safe.forEach(([x, y], i) => {
      const u = (x - min.x) / dx * canvas.width;
      const v = (max.y - y) / dy * canvas.height;
      if (i === 0) ctx.moveTo(u, v);
      else ctx.lineTo(u, v);
    });
    ctx.fill();
    const paint = new THREE.CanvasTexture(canvas);
    paint.colorSpace = THREE.SRGBColorSpace;
    paint.repeat.set(1 / dx, 1 / dy);
    paint.offset.set(-min.x / dx, -min.y / dy);
    deck.material = [new THREE.MeshBasicMaterial({ map: paint }), deck.material];
  }

  // Pull the lane 1 mm back from each deck so its end faces never z-fight the deck sides,
  // and stroke only its long edges: the deck outline already draws each join once.
  const [x0, x1] = fast_lane.x;
  const gap = 0.001;
  const lane = { ...fast_lane, from: [x0 + gap, fast_lane.y], to: [x1 - gap, fast_lane.y] };
  const { mesh, length } = makeLane(group, lane, rgb.fastLane, deck_thickness);
  const [halfLength, halfWidth, halfDepth] = [length / 2, fast_lane.width / 2, deck_thickness / 2];
  const positions = [];
  for (const y of [-halfWidth, halfWidth]) {
    for (const z of [-halfDepth, halfDepth]) positions.push(-halfLength, y, z, halfLength, y, z);
  }
  outlineSegments(mesh, positions, outline);
  const along = x0 + 0.7 * (x1 - x0);
  return { ...fast_lane, mesh, x: [x0, x1], point: world([along, fast_lane.y, fast_lane.top]) };
}

function buildFork(group, fork, outline) {
  if (fork.viewer) return buildMergedFork(group, fork, outline);

  const detour = [];
  const halfDepth = 0.085;
  for (const lane of fork.lanes) {
    const safe = lane.id.startsWith('safe_');
    const paint = safe ? rgb.safeLane : lane.id === 'fast_lane' ? rgb.fastLane : rgb.deck;
    const { mesh, length } = makeLane(group, lane, paint, 2 * halfDepth);
    if (safe) detour.push({ mesh, length: length / 2, width: lane.width / 2, top: lane.top });
    else outlineEdges(mesh, outline);
    if (lane.id === 'fast_lane') lane.mesh = mesh;
  }
  if (detour.length) outlineDetour(group, detour, detour[0].top, halfDepth, outline);
  const fast = fork.lanes.find(({ id }) => id === 'fast_lane');
  if (!fast) return null;
  const [[ax, ay], [bx, by]] = [fast.from, fast.to];
  return {
    ...fast, mesh: fast.mesh, x: [Math.min(ax, bx), Math.max(ax, bx)], y: ay,
    point: world([ax + 0.7 * (bx - ax), ay + 0.7 * (by - ay), fast.top]),
  };
}

export function buildGauntlet({ id, title, atlas, runup }) {
  const startX = runup ? atlas.runup.surface_start_x : atlas.surfaces[0].x[0];
  const finishX = atlas.surfaces.at(-1).x[1];
  const firstX = atlas.fork ? Math.min(startX, ...atlas.fork.lanes.flatMap(({ from, to }) => [from[0], to[0]])) : startX;
  // Size the camera bounds from what is actually drawn, so a fork's arc gets an even margin.
  const ys = atlas.surfaces.flatMap(({ y, width }) => [y - width / 2, y + width / 2]);
  for (const lane of atlas.fork?.lanes ?? []) for (const [, y] of [lane.from, lane.to]) ys.push(y - lane.width / 2, y + lane.width / 2);
  for (const [, y] of atlas.fork?.safe_outline?.polygon ?? atlas.fork?.viewer?.deck_outline ?? []) ys.push(y);
  for (const { y, radius } of atlas.balls) ys.push(y - radius, y + radius);
  const [lowY, highY] = [Math.min(...ys), Math.max(...ys)];
  const target = new THREE.Vector3((firstX + finishX) / 2, 0.55, -(lowY + highY) / 2);
  const boundsWidth = Math.max(3.45, highY - lowY + 1.15);
  const group = new THREE.Group();
  const floorHeight = Math.min(atlas.pit_height ?? 0, ...atlas.balls.map(({ z, radius }) => z - radius)) - 0.035;
  const outline = courseStroke();
  const silhouette = courseSilhouette();
  const bankLane = atlas.fork ? buildFork(group, atlas.fork, outline) : null;
  const replacedPlatforms = new Set(atlas.fork?.viewer?.replaces);
  for (const pad of atlas.surfaces) {
    if (replacedPlatforms.has(pad.id)) continue;
    const low = runup && pad.id === 'runway' ? atlas.runup.surface_start_x : pad.x[0];
    const high = pad.x[1];
    const rise = pad.rise ?? 0;
    const angle = Math.atan2(rise, high - low);
    const halfDepth = 0.085;
    const mesh = makeMesh(group, new THREE.BoxGeometry(Math.hypot(high - low, rise), pad.width, 2 * halfDepth), pad.id === 'finish' ? rgb.finish : (rise ? rgb.ramp : rgb.deck));
    mesh.position.copy(world([
      (high + low) / 2 + halfDepth * Math.sin(angle),
      pad.y,
      pad.top + rise / 2 - halfDepth * Math.cos(angle),
    ]));
    mesh.quaternion.copy(sourceRotation({ pitch_degrees: -THREE.MathUtils.radToDeg(angle) }));
    outlineEdges(mesh, outline);
  }

  const balls = atlas.balls.map((ball) => {
    const mesh = makeMesh(group, new THREE.SphereGeometry(ball.radius, 40, 28), rgb.ball);
    mesh.position.copy(world([ball.x, ball.y, ball.z]));
    mesh.add(new THREE.Mesh(mesh.geometry, silhouette));
    return { id: ball.id, mesh };
  });
  const poles = atlas.poles.map((pole) => {
    const mount = makeMesh(group, new THREE.CapsuleGeometry(0.055, pole.pivot_z, 6, 24), rgb.poleMount);
    mount.add(new THREE.Mesh(mount.geometry, silhouette));
    mount.position.copy(world([pole.x, pole.pivot_y, pole.pivot_z / 2]));
    const pivot = new THREE.Group();
    pivot.position.copy(world([pole.x, pole.pivot_y, pole.pivot_z]));
    const arm = makeMesh(pivot, new THREE.CapsuleGeometry(0.095, pole.length, 8, 24), rgb.pole);
    arm.add(new THREE.Mesh(arm.geometry, silhouette));
    arm.position.y = -pole.length / 2;
    group.add(pivot);
    return { id: pole.id, pivot };
  });

  const bounds = new THREE.Box3(
    world([firstX, -target.z + boundsWidth / 2, atlas.pit_height ?? 0]),
    world([finishX, -target.z - boundsWidth / 2, atlas.surfaces.at(-1).top]),
  );
  const labels = atlas.fork ? [
    // Hang the fork labels just off the pit-side edge so they never cover a deck join.
    { text: 'Start', point: world([atlas.fork.start[0], lowY - 1.05, atlas.start_height ?? 0.55]) },
    { text: 'Junction', point: world([atlas.fork.junction[0], lowY - 1.05, atlas.start_height ?? 0.55]) },
    { text: 'Finish', point: world([finishX, 0, atlas.surfaces.at(-1).top + 0.35]) },
  ] : [];
  return {
    id, title: title ?? atlas.name, group, balls, poles, target, bounds, floorHeight, routes: new Map(), labels, bankLane,
    width: finishX - firstX,
    dispose() {
      const geometries = new Set();
      const materials = new Set();
      group.traverse((object) => {
        if (object.geometry) geometries.add(object.geometry);
        for (const material of [].concat(object.material ?? [])) materials.add(material);
      });
      for (const geometry of geometries) geometry.dispose();
      for (const material of materials) { material.map?.dispose(); material.dispose(); }
    },
  };
}
