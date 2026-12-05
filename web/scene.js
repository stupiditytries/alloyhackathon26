import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { frameFork } from './course-focus.js';
import { createRouteOverlay } from './route-overlay.js';
import { buildAtlasLayers } from './atlas.js';
import { buildCourseMap, isCourseMap } from './course-map.js';
import { buildGauntlet } from './gauntlet.js';

const START_X = -5;
const FINISH_X = 5;
const DECK_TOP = 0.85;
const UP = new THREE.Vector3(0, 1, 0);
const CAMERA_TARGET = new THREE.Vector3(0, 0.52, 0);
const ORBIT_POSITION = new THREE.Vector3(-7.7, 10, 14.2);
const TOP_POSITION = new THREE.Vector3(0, 18, 0.001);

const material = (color) => new THREE.MeshBasicMaterial({ color });
const deck = material(0xaab4bd);
const paleMetal = material(0xbec8d2);
const frame = material(0x626f7c);
const concrete = material(0x8f9aa5);
const accent = material(0x6b93b4);
const dark = material(0x384551);
const robotBody = material(0x315a78);

export const courseRoutes = [
  { id: 'beam', name: 'Narrow beam', width: '55 cm', widthMetres: 0.55, lane: 2.5, points: [[0, 0], [1, 0]] },
  { id: 'walkway', name: 'Wide walkway', width: '1.5 m', widthMetres: 1.5, lane: 0, points: [[0, 0], [1, 0]] },
  { id: 'offset', name: 'Offset crossing', width: '', widthMetres: 0.84, lane: -2.5, points: [
    [0, 0], [0.24, 0], [0.39, -0.92], [0.65, -0.92], [0.8, 0], [1, 0],
  ] },
];

function box(parent, size, position, surface) {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(...size), surface);
  mesh.position.set(...position);
  parent.add(mesh);
  return mesh;
}

function cylinderBetween(parent, start, end, diameter, surface) {
  const axis = end.clone().sub(start);
  const mesh = new THREE.Mesh(new THREE.CylinderGeometry(diameter / 2, diameter / 2, axis.length(), 8), surface);
  mesh.quaternion.setFromUnitVectors(UP, axis.normalize());
  mesh.position.copy(start).lerp(end, 0.5);
  parent.add(mesh);
  return mesh;
}

function buildCrossing(scene, route) {
  const path = new THREE.CurvePath();
  const points = route.points.map(([fraction, offset]) => new THREE.Vector3(
    THREE.MathUtils.lerp(START_X, FINISH_X, fraction), DECK_TOP, route.lane + offset,
  ));
  const group = new THREE.Group();
  const sections = [];
  for (let index = 1; index < points.length; index++) {
    const from = points[index - 1];
    const to = points[index];
    path.add(new THREE.LineCurve3(from, to));
    const length = from.distanceTo(to);
    const middle = from.clone().lerp(to, 0.5);
    const angle = -Math.atan2(to.z - from.z, to.x - from.x);
    const section = new THREE.Group();
    section.position.copy(middle);
    section.rotation.y = angle;
    group.add(section);
    sections.push(box(section, [length + 0.1, 0.16, route.widthMetres], [0, -0.08, 0], deck));
    for (const side of [-1, 1]) {
      box(section, [length - 0.025, 0.015, 0.035], [0, 0.003, side * (route.widthMetres / 2 - 0.04)], paleMetal);
    }
    const seams = Math.floor(length / 0.5);
    for (let seam = 1; seam <= seams; seam++) {
      box(section, [0.013, 0.005, route.widthMetres * 0.85], [(seam / (seams + 1) - 0.5) * length, 0.003, 0], frame);
    }
  }
  for (const progress of [0.16, 0.5, 0.84]) {
    const point = path.getPoint(progress);
    box(group, [0.36, 0.12, route.widthMetres + 0.22], [point.x, 0.06, point.z], concrete);
    box(group, [0.19, 0.71, 0.22], [point.x, 0.39, point.z], frame);
    box(group, [0.29, 0.11, route.widthMetres + 0.07], [point.x, 0.67, point.z], paleMetal);
  }
  scene.add(group);
  return { path, sections };
}

function buildPlatform(scene, x, side) {
  box(scene, [2.02, 0.64, 7.12], [x, 0.32, 0], concrete);
  box(scene, [2.04, 0.21, 7.14], [x, 0.745, 0], deck);
  for (let index = -6; index <= 6; index++) {
    box(scene, [1.96, 0.006, 0.012], [x, DECK_TOP + 0.003, index * 0.53], frame);
  }
  for (const route of courseRoutes) {
    box(scene, [0.055, 0.014, route.widthMetres], [x + 0.94 * side, DECK_TOP, route.lane], paleMetal);
  }
  for (const z of [-3.5, 3.5]) {
    box(scene, [1.96, 0.047, 0.056], [x, DECK_TOP + 0.06, z], paleMetal);
  }
  const outerX = x - 0.89 * side;
  box(scene, [0.068, 0.07, 7.04], [outerX, DECK_TOP + 0.46, 0], frame);
  for (const z of [-3.45, -1.73, 0, 1.73, 3.45]) {
    box(scene, [0.07, 0.46, 0.07], [outerX, DECK_TOP + 0.22, z], paleMetal);
  }
}

function buildRobot(scene) {
  const robot = new THREE.Group();
  box(robot, [0.73, 0.23, 0.35], [0, 0.48, 0], robotBody);
  box(robot, [0.46, 0.055, 0.28], [-0.04, 0.62, 0], frame);
  box(robot, [0.15, 0.17, 0.3], [0.38, 0.49, 0], dark);
  box(robot, [0.018, 0.027, 0.16], [0.46, 0.51, 0], material(0xecf3f8));
  const legs = [];
  for (const x of [-0.27, 0.27]) {
    for (const z of [-0.21, 0.21]) {
      const leg = new THREE.Group();
      leg.position.set(x, 0.46, z);
      box(leg, [0.15, 0.13, 0.11], [0, 0, 0], dark);
      const knee = new THREE.Vector3(x > 0 ? -0.09 : 0.11, -0.21, z > 0 ? 0.045 : -0.045);
      const ankle = new THREE.Vector3(x > 0 ? -0.035 : 0.04, -0.42, knee.z * 1.34);
      cylinderBetween(leg, new THREE.Vector3(), knee, 0.077, paleMetal);
      cylinderBetween(leg, knee, ankle, 0.058, frame);
      box(leg, [0.1, 0.05, 0.083], [ankle.x, ankle.y, ankle.z], dark);
      robot.add(leg);
      legs.push({ leg, order: Math.sign(x * z) });
    }
  }
  scene.add(robot);
  return { robot, legs };
}

export function createCourse(container, onRoute, onPathSelection, onRisk) {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xffffff);
  const camera = new THREE.OrthographicCamera(-8, 8, 5, -5, 0.03, 90);
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.domElement.setAttribute('aria-hidden', 'true');
  container.append(renderer.domElement);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.minPolarAngle = 0;
  controls.maxPolarAngle = Math.PI * 0.47;
  controls.minZoom = 0.64;
  controls.maxZoom = 3.4;
  controls.enablePan = false;
  controls.target.copy(CAMERA_TARGET);

  const grid = new THREE.GridHelper(100, 100, 0xd7dee5, 0xe8edf1);
  scene.add(grid);

  const demoGroup = new THREE.Group();
  scene.add(demoGroup);
  buildPlatform(demoGroup, -6, 1);
  buildPlatform(demoGroup, 6, -1);
  const crossings = new Map(courseRoutes.map((route) => [route.id, buildCrossing(demoGroup, route)]));
  const arrows = new THREE.Group();
  for (const x of [-3, 0, 3]) {
    arrows.add(new THREE.ArrowHelper(new THREE.Vector3(0, 0, 1), new THREE.Vector3(x, 0.035, -5.05), 1.1, 0x849cb0, 0.26, 0.18));
  }
  demoGroup.add(arrows);
  const { robot, legs } = buildRobot(demoGroup);

  const labelLayer = document.createElement('div');
  labelLayer.className = 'course-labels';
  labelLayer.setAttribute('aria-hidden', 'true');
  container.append(labelLayer);
  const demoLabels = [
    ...courseRoutes.map((route) => ({
      text: route.name,
      id: route.id,
      point: crossings.get(route.id).path.getPoint(0.82).add(new THREE.Vector3(0.14, 0.43, -0.08)),
    })),
    { text: 'Start', point: new THREE.Vector3(-6, 1.45, 2.78) },
    { text: 'Finish', point: new THREE.Vector3(6, 1.45, -2.78) },
  ];
  let labels = [];
  let importedMap = null;
  let importedAtlas = null;
  let pathOverlay = null;
  let sceneWidth = 0;
  let focusedFork = null;
  let target = CAMERA_TARGET.clone();
  let topView = false;
  let hoveredCheckpoint = null;
  let calloutPoint = null;
  let hoveringLane = false;
  let ghostAnchor = null;
  let onCallout = null;

  function setLabels(nextLabels) {
    labelLayer.replaceChildren();
    labels = nextLabels.map((label) => {
      const element = document.createElement('span');
      element.textContent = label.text;
      element.className = 'course-label';
      labelLayer.append(element);
      return { ...label, element };
    });
  }
  setLabels(demoLabels);

  const size = new THREE.Vector2();
  const projected = new THREE.Vector3();
  function render() {
    renderer.render(scene, camera);
    renderer.getSize(size);
    pathOverlay?.project(camera, size.x, size.y);
    for (const label of labels) {
      const { point, element } = label;
      projected.copy(point).project(camera);
      label.x = (0.5 + projected.x / 2) * size.x;
      label.y = (0.5 - projected.y / 2) * size.y;
      element.style.transform = 'translate(' + label.x + 'px,' + label.y + 'px) translate(-50%,-125%)';
      label.inFrame = Math.abs(projected.x) <= 1 && Math.abs(projected.y) <= 1;
      element.hidden = !label.inFrame || (pathOverlay?.group.visible && !focusedFork
        && label.text.startsWith('Checkpoint') && label !== hoveredCheckpoint);
    }
    if (onCallout) {
      if (calloutPoint) projected.copy(ghostAnchor ?? calloutPoint).project(camera);
      onCallout(calloutPoint && {
        x: (0.5 + projected.x / 2) * size.x,
        y: (0.5 - projected.y / 2) * size.y,
        inFrame: Math.abs(projected.x) <= 1 && Math.abs(projected.y) <= 1,
        active: Boolean(ghostAnchor) || hoveringLane,
      });
    }
    container.parentElement.style.setProperty('--meter-size', size.x * camera.zoom / (camera.right - camera.left) + 'px');
  }
  function resize() {
    const { clientWidth: width, clientHeight: height } = container;
    if (!width || !height) return;
    const halfWidth = focusedFork?.halfWidth ?? Math.max(8.4, 4.45 * width / height, sceneWidth * 0.58);
    const halfHeight = halfWidth * height / width;
    Object.assign(camera, { left: -halfWidth, right: halfWidth, top: halfHeight, bottom: -halfHeight });
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    render();
  }
  function view(top) {
    topView = top;
    controls.enableRotate = !top;
    const position = top ? TOP_POSITION : ORBIT_POSITION;
    if (importedMap) camera.position.copy(position).sub(CAMERA_TARGET).multiplyScalar(Math.max(1, sceneWidth / 17)).add(target);
    else camera.position.copy(position);
    camera.zoom = 1;
    controls.target.copy(target);
    controls.update();
    resize();
  }

  function showMap(data, focus) {
    const authored = isCourseMap(data);
    const preview = authored ? buildCourseMap(data) : data ? buildGauntlet(data) : null;
    focusedFork = authored ? frameFork(data, focus) : null;
    if (pathOverlay) {
      scene.remove(pathOverlay.group);
      pathOverlay.dispose();
      pathOverlay = null;
    }
    if (importedAtlas) {
      scene.remove(importedAtlas.group);
      importedAtlas.dispose();
      importedAtlas = null;
    }
    if (importedMap) {
      scene.remove(importedMap.group);
      importedMap.dispose();
    }
    importedMap = preview;
    calloutPoint = preview?.bankLane?.point ?? null;
    hoveringLane = false;
    demoGroup.visible = !preview;
    const cutoff = Number.isFinite(data?.fall_below_z) ? data.fall_below_z : -0.85;
    grid.position.y = authored ? Math.min(0, cutoff - 2) : preview?.floorHeight ?? 0;
    if (preview) {
      scene.add(preview.group);
      if (authored) {
        pathOverlay = createRouteOverlay(data, container, onRoute, onPathSelection, onRisk, focusedFork);
        pathOverlay.focusFork(focusedFork);
        scene.add(pathOverlay.group);
      }
      if (focusedFork) target.copy(focusedFork.target);
      else preview.bounds.getCenter(target);
      const extent = preview.bounds.getSize(new THREE.Vector3());
      sceneWidth = Math.hypot(extent.x, extent.z);
      setLabels(preview.labels);
    } else {
      target.copy(CAMERA_TARGET);
      sceneWidth = 0;
      setLabels(demoLabels);
    }
    grid.position.x = target.x;
    grid.position.z = target.z;
    camera.far = Math.max(90, sceneWidth * 3);
    view(topView);
    return preview;
  }
  controls.addEventListener('change', render);
  container.addEventListener('keydown', (event) => {
    const key = event.key;
    if (key === '+' || key === '=' || key === '-') {
      event.preventDefault();
      camera.zoom = THREE.MathUtils.clamp(camera.zoom * (key === '-' ? 0.88 : 1.13), controls.minZoom, controls.maxZoom);
      camera.updateProjectionMatrix();
      render();
    } else if (controls.enableRotate && ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(key)) {
      event.preventDefault();
      const orbit = new THREE.Spherical().setFromVector3(camera.position.clone().sub(controls.target));
      if (key === 'ArrowLeft') orbit.theta -= 0.12;
      if (key === 'ArrowRight') orbit.theta += 0.12;
      if (key === 'ArrowUp') orbit.phi -= 0.1;
      if (key === 'ArrowDown') orbit.phi += 0.1;
      orbit.phi = THREE.MathUtils.clamp(orbit.phi, 0.001, controls.maxPolarAngle);
      camera.position.setFromSpherical(orbit).add(controls.target);
      controls.update();
    }
  });

  container.addEventListener('pointermove', (event) => {
    if (!pathOverlay?.group.visible || focusedFork) return;
    const bounds = container.getBoundingClientRect();
    const x = event.clientX - bounds.left;
    const y = event.clientY - bounds.top;
    hoveredCheckpoint = labels.find((label) => label.inFrame && label.text.startsWith('Checkpoint')
      && Math.hypot(x - label.x, y - label.y) < 26);
    for (const label of labels) {
      if (label.text.startsWith('Checkpoint')) label.element.hidden = label !== hoveredCheckpoint;
    }
  });
  container.addEventListener('pointerleave', () => {
    hoveredCheckpoint = null;
    if (pathOverlay?.group.visible && !focusedFork) for (const label of labels) {
      if (label.text.startsWith('Checkpoint')) label.element.hidden = true;
    }
  });

  // The banked-lane magnifier only shows while the pointer is over the fast lane.
  const laneTester = new THREE.Raycaster();
  const lanePointer = new THREE.Vector2();
  function setLaneHover(next) {
    if (next === hoveringLane) return;
    hoveringLane = next;
    render();
  }
  renderer.domElement.addEventListener('pointermove', (event) => {
    const lane = importedMap?.bankLane?.mesh;
    if (!lane || event.buttons) return setLaneHover(false);
    const bounds = renderer.domElement.getBoundingClientRect();
    lanePointer.set(2 * (event.clientX - bounds.left) / bounds.width - 1, 1 - 2 * (event.clientY - bounds.top) / bounds.height);
    laneTester.setFromCamera(lanePointer, camera);
    setLaneHover(laneTester.intersectObject(lane, false).length > 0);
  });
  renderer.domElement.addEventListener('pointerleave', () => setLaneHover(false));

  const hitTester = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  hitTester.params.Line2 = { threshold: 5 };
  let down;
  renderer.domElement.addEventListener('pointerdown', (event) => {
    down = { x: event.clientX, y: event.clientY };
  });
  renderer.domElement.addEventListener('pointerup', (event) => {
    if (!down || event.button !== 0 || Math.hypot(event.clientX - down.x, event.clientY - down.y) > 5) return;
    const bounds = renderer.domElement.getBoundingClientRect();
    pointer.set(2 * (event.clientX - bounds.left) / bounds.width - 1, 1 - 2 * (event.clientY - bounds.top) / bounds.height);
    hitTester.setFromCamera(pointer, camera);
    if (pathOverlay?.group.visible) {
      const path = hitTester.intersectObjects(pathOverlay.routeObjects)[0]?.object;
      if (path) {
        onRoute(path.userData.routeId);
        return;
      }
    }
    const routes = importedMap?.routes ?? crossings;
    const sections = Array.from(routes.values()).flatMap(({ sections }) => sections);
    const hit = hitTester.intersectObjects(sections)[0]?.object;
    for (const [id, crossing] of routes) {
      if (crossing.sections.includes(hit)) onRoute(id);
    }
  });

  view(false);
  new ResizeObserver(resize).observe(container);
  resize();

  return {
    view,
    showMap,
    attachGhosts(mesh) {
      scene.add(mesh);
      return {
        bankLane: importedMap?.bankLane,
        render(anchor) { ghostAnchor = anchor; render(); },
        remove() { ghostAnchor = null; scene.remove(mesh); render(); },
      };
    },
    setCalloutListener(listener) {
      onCallout = listener;
      render();
    },
    selectWholePath(index) {
      importedMap?.highlight(null);
      pathOverlay?.selectPath(index);
      render();
    },
    togglePaths(visible) {
      pathOverlay?.setVisible(visible);
      render();
    },
    showAtlas(data, geometry) {
      const layers = buildAtlasLayers(data, geometry);
      if (importedAtlas) {
        scene.remove(importedAtlas.group);
        importedAtlas.dispose();
      }
      importedAtlas = layers;
      scene.add(layers.group);
      render();
    },
    toggleAtlasLayer(layer, visible) {
      importedAtlas?.setLayerVisible(layer, visible);
      render();
    },
    highlightMapRoute(id) {
      importedMap?.highlight(id);
      pathOverlay?.select(id);
      render();
    },
    update({ route, surface, wind, run, elapsed }) {
      if (importedMap) return;
      deck.roughness = accent.roughness = surface === 'wet' ? 0.52 : 0.87;
      arrows.visible = wind === 'gusty';
      for (const [id, crossing] of crossings) {
        for (const section of crossing.sections) section.material = id === route ? accent : deck;
      }
      for (const { id, element } of labels) element.classList.toggle('active', id === route);

      const fraction = run && run.time_s > 0 ? elapsed / run.time_s : 1;
      const stop = run?.finished ? 1 : run?.fail_point;
      robot.visible = Boolean(run && (stop != null || fraction === 0));
      if (robot.visible) {
        const path = crossings.get(route).path;
        const progress = fraction * (stop ?? 0);
        robot.position.copy(path.getPoint(progress));
        const forward = path.getTangent(progress);
        robot.rotation.y = -Math.atan2(forward.z, forward.x);
        const stopped = !run.finished && fraction >= 1;
        robot.rotation.x = stopped ? -0.24 : 0;
        const stride = fraction > 0 && fraction < 1 ? Math.sin(elapsed * 12) * 0.24 : 0;
        for (const { leg, order } of legs) leg.rotation.z = order * stride;
      }
      render();
    },
  };
}
