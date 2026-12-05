import * as THREE from 'three';
import { Line2 } from 'three/addons/lines/Line2.js';
import { LineGeometry } from 'three/addons/lines/LineGeometry.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { world } from './course-map.js';
import { authoredPaths } from './path-data.js';

const symbols = { Wind: '≈', Traction: '◇', Slope: '∠', 'Approach speed': '↗' };

function completePaths(branches, nodes, courseId) {
  if (!nodes.length) return [];
  const outgoing = new Map(nodes.map(({ id }) => [id, branches.filter(({ from }) => from === id)]));
  const paths = [];
  const finish = nodes.at(-1).id;
  function visit(node, path, visited) {
    if (node === finish) {
      paths.push(path);
      return;
    }
    if (visited.has(node)) return;
    const nextVisited = new Set(visited).add(node);
    for (const branch of outgoing.get(node) ?? []) visit(branch.to, [...path, branch], nextVisited);
  }
  visit(nodes[0].id, [], new Set());
  if (courseId === 'first_footing') {
    const order = ['RLL', 'RRL'];
    function rank(path) {
      const code = path.map(({ choice }) => choice?.[0]?.toUpperCase()).join('');
      const index = order.indexOf(code);
      return index < 0 ? order.length : index;
    }
    paths.sort((first, second) => rank(first) - rank(second));
  }
  return paths;
}

export function createRouteOverlay(course, container, onRoute, onSelection, onRisk, focus) {
  const group = new THREE.Group();
  group.visible = false;
  const layer = document.createElement('div');
  layer.className = 'route-overlay';
  layer.hidden = true;
  container.append(layer);
  const pathMaterial = new LineMaterial({
    color: 0x8f9ba5, linewidth: 1.15, transparent: true, opacity: 0.42, depthWrite: false,
  });
  const selectedMaterial = new LineMaterial({ color: 0x4d5c69, linewidth: 2.4, alphaToCoverage: true });
  const paths = authoredPaths(course);
  const connectedPaths = completePaths(paths, course.route_graph.nodes, course.course_id);
  const configuredPaths = focus?.plannedPaths;
  const choices = Array.isArray(configuredPaths)
    ? connectedPaths.filter((path) => configuredPaths.some((ids) =>
      ids.length === path.length && path.every(({ id }, index) => id === ids[index])))
    : connectedPaths;
  let selected = 0;
  let inspected = null;
  const branches = [];
  const markers = [];
  const projected = new THREE.Vector3();

  function updateSelection() {
    const ids = new Set((choices[selected] ?? []).map(({ id }) => id));
    for (const { path, object } of branches) object.material = ids.has(path.id) ? selectedMaterial : pathMaterial;
    if (group.visible) onSelection(choices, selected);
  }

  function inspect(path) {
    inspected = path.id;
    if (group.visible) onRisk(path);
  }

  for (const path of paths) {
    const geometry = new LineGeometry().setPositions(path.points.flatMap((point) => world(point).toArray()));
    const object = new Line2(geometry, pathMaterial);
    object.userData.routeId = path.id;
    group.add(object);
    branches.push({ object, path });

    const first = path.risks[0];
    if (!first) continue;
    const button = document.createElement('button');
    button.className = 'risk-marker';
    button.type = 'button';
    button.textContent = symbols[first.type];
    button.title = 'Inspect ' + path.obstacle.replaceAll('_', ' ');
    button.setAttribute('aria-label', button.title);
    button.addEventListener('click', () => onRoute(path.id));
    layer.append(button);
    markers.push({ path, button, position: world(first.position) });
  }

  function bestMatch(branchId) {
    const current = new Set((choices[selected] ?? []).map(({ id }) => id));
    let best = selected;
    let score = -1;
    for (const [index, path] of choices.entries()) {
      if (!path.some(({ id }) => id === branchId)) continue;
      const overlap = path.filter(({ id }) => current.has(id)).length;
      if (overlap > score) {
        best = index;
        score = overlap;
      }
    }
    return best;
  }

  return {
    group,
    get routeObjects() {
      return branches.filter(({ object }) => object.visible).map(({ object }) => object);
    },
    focusFork(fork) {
      for (const { path, object } of branches) {
        object.visible = !fork || (path.from === fork.from && path.to === fork.to);
      }
    },
    setVisible(visible) {
      group.visible = visible;
      layer.hidden = !visible;
      inspected = null;
      onRisk(null);
      updateSelection();
    },
    select(id) {
      const path = paths.find((entry) => entry.id === id);
      if (!path) return;
      selected = bestMatch(id);
      updateSelection();
      inspect(path);
    },
    selectPath(index) {
      if (!choices[index]) return;
      selected = index;
      inspected = null;
      onRisk(null);
      updateSelection();
    },
    project(camera, width, height) {
      if (!group.visible) return;
      for (const marker of markers) {
        projected.copy(marker.position).project(camera);
        const visible = Math.abs(projected.x) <= 1 && Math.abs(projected.y) <= 1;
        marker.button.hidden = !visible || marker.path.id !== inspected;
        if (!marker.button.hidden) {
          const x = (projected.x / 2 + 0.5) * width;
          const y = (0.5 - projected.y / 2) * height;
          marker.button.style.translate = x + 'px ' + y + 'px';
        }
      }
    },
    dispose() {
      layer.remove();
      for (const { object } of branches) object.geometry.dispose();
      pathMaterial.dispose();
      selectedMaterial.dispose();
    },
  };
}
