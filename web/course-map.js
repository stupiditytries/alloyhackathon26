import * as THREE from 'three';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { LineSegments2 } from 'three/addons/lines/LineSegments2.js';
import { LineSegmentsGeometry } from 'three/addons/lines/LineSegmentsGeometry.js';

const SOURCE_TO_WORLD = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), -Math.PI / 2);
const AXIS_UP = new THREE.Vector3(0, 1, 0);
const OBSTACLE_COLORS = new Map([
  ['walkway', 0xe8f2ed],
  ['balance', 0xf6e9cc],
  ['ice', 0xe7f3fb],
  ['bank', 0xf0e8df],
  ['bank_jump', 0xdaf0eb],
  ['climb', 0xefe7f7],
  ['precision', 0xf8eee0],
  ['leap', 0xf8e5e2],
  ['wind', 0xe5ebf7],
  ['rollers', 0xf4eee4],
]);
const deg = THREE.MathUtils.degToRad;

function isVector(value) {
  return Array.isArray(value) && value.length === 3 && value.every(Number.isFinite);
}

export function isCourseMap(data) {
  return Boolean(data?.geometry && data?.route_graph && data?.course_id);
}

function world([x, y, z]) {
  return new THREE.Vector3(x, z, -y);
}

function shape(platform, previewColor) {
  const { center, size, yaw_degrees: yaw, pitch_degrees: pitch = 0, roll_degrees: roll = 0, color } = platform;
  if (!isVector(center) || !isVector(size) || size.some((dimension) => dimension <= 0)
    || !isVector(color) || ![yaw, pitch, roll].every(Number.isFinite)) {
    throw new Error('Invalid platform geometry: ' + platform.id);
  }
  const tint = previewColor ?? new THREE.Color(...color);
  const material = platform.id === 'catch_floor'
    ? new THREE.MeshBasicMaterial({ color: tint })
    : new THREE.MeshStandardMaterial({ color: tint, roughness: 0.82 });
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(...size), material);
  const sourceRotation = new THREE.Quaternion().setFromEuler(new THREE.Euler(deg(roll), deg(pitch), deg(yaw), 'ZYX'));
  mesh.position.copy(world(center));
  mesh.quaternion.copy(SOURCE_TO_WORLD).multiply(sourceRotation);
  return mesh;
}

function windArrow(zone) {
  if (!isVector(zone.center) || !isVector(zone.direction) || !isVector(zone.size)) {
    throw new Error('Invalid wind zone: ' + zone.id);
  }
  const direction = world(zone.direction);
  if (!direction.lengthSq()) throw new Error('Missing wind direction: ' + zone.id);
  direction.normalize();
  const origin = world(zone.center);
  return new THREE.ArrowHelper(direction, origin, 1.3, 0x486e89, 0.27, 0.17);
}

export function buildCourseMap(data) {
  const { course_id: id, title, start, finish, checkpoints, geometry, route_graph: graph, wind_zones: wind = [] } = data;
  if (typeof id !== 'string' || !Array.isArray(geometry.platforms) || !geometry.platforms.length
    || !Array.isArray(graph.nodes) || !Array.isArray(geometry.balls) || !Array.isArray(graph.routes) || !graph.routes.length
    || !Array.isArray(checkpoints) || !Array.isArray(wind) || !isVector(start?.position) || !isVector(finish?.center)) {
    throw new Error('The course export is missing geometry, routes, or run markers.');
  }

  const platformColors = new Map([
    ...graph.nodes.map((node) => [node?.id, node?.id === 'finish' ? 0xe6f1e8 : 0xe1ebf3]),
    ['catch_floor', 0xf9fafc],
  ]);
  for (const route of graph.routes) {
    const color = OBSTACLE_COLORS.get(route?.obstacle);
    if (color === undefined || !Array.isArray(route.platforms)) continue;
    for (const platform of route.platforms) platformColors.set(platform, color);
  }

  const group = new THREE.Group();
  const outline = new LineMaterial({ color: 0x171717, linewidth: 1.3, alphaToCoverage: true });
  const sphereOutline = new THREE.MeshBasicMaterial({ color: 0x111111, side: THREE.BackSide });
  const platformMeshes = new Map();
  const bounds = new THREE.Box3();
  for (const platform of geometry.platforms) {
    if (typeof platform?.id !== 'string' || platformMeshes.has(platform.id)) {
      throw new Error('Missing or duplicate platform ID.');
    }
    const mesh = shape(platform, platformColors.get(platform.id));
    const edges = new THREE.EdgesGeometry(mesh.geometry);
    const stroke = new LineSegmentsGeometry().fromEdgesGeometry(edges);
    edges.dispose();
    mesh.add(new LineSegments2(stroke, outline));
    group.add(mesh);
    platformMeshes.set(platform.id, mesh);
    if (platform.id !== 'catch_floor') bounds.expandByObject(mesh);
  }
  if (bounds.isEmpty()) throw new Error('The course export has no visible platforms.');

  const ballMaterial = new THREE.MeshStandardMaterial({ color: 0xeacabe, roughness: 0.75 });
  for (const ball of geometry.balls) {
    if (!isVector(ball?.center) || !Number.isFinite(ball.radius) || ball.radius <= 0) {
      throw new Error('Invalid ball geometry: ' + (ball?.id ?? 'missing ID'));
    }
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(ball.radius, 16, 10), ballMaterial);
    mesh.position.copy(world(ball.center));
    const perimeter = new THREE.Mesh(mesh.geometry.clone(), sphereOutline);
    perimeter.scale.setScalar(1.055);
    mesh.add(perimeter);
    group.add(mesh);
  }
  for (const zone of wind) group.add(windArrow(zone));

  const labels = [
    { text: 'Start', point: world(start.position).addScaledVector(AXIS_UP, 0.7) },
    ...checkpoints.map((checkpoint, index) => {
      if (!isVector(checkpoint?.center)) throw new Error('Invalid checkpoint ' + (index + 1));
      return { text: 'Checkpoint ' + (index + 1), point: world(checkpoint.center) };
    }),
    { text: 'Finish', point: world(finish.center) },
  ];

  const routes = new Map();
  const stages = new Map(graph.nodes.map((node, index) => [node?.id, index + 1]));
  for (const route of graph.routes) {
    if (typeof route?.id !== 'string' || routes.has(route.id) || typeof route.obstacle !== 'string'
      || !Array.isArray(route.platforms) || !route.platforms.length || !isVector(route.entry) || !isVector(route.exit)
      || !route.platforms.every((name) => platformMeshes.has(name))) {
      throw new Error('Invalid course route: ' + (route?.id ?? 'missing ID'));
    }
    routes.set(route.id, {
      name: route.obstacle.replaceAll('_', ' '),
      stage: stages.get(route.from),
      sections: route.platforms.map((name) => platformMeshes.get(name)),
    });
  }

  const originalMaterials = new Map(Array.from(platformMeshes.values(), (mesh) => [mesh, mesh.material]));
  const selectedMaterial = new THREE.MeshStandardMaterial({ color: 0xb2d3eb, roughness: 0.75 });
  return {
    title: typeof title === 'string' && title.trim() ? title : id,
    group,
    labels,
    routes,
    bounds,
    highlight(id) {
      for (const [mesh, material] of originalMaterials) mesh.material = material;
      for (const mesh of routes.get(id)?.sections ?? []) mesh.material = selectedMaterial;
    },
    dispose() {
      const materials = new Set([...originalMaterials.values(), selectedMaterial, ballMaterial, outline, sphereOutline]);
      group.traverse((object) => {
        object.geometry?.dispose();
        if (object.material) materials.add(object.material);
      });
      for (const material of materials) material.dispose();
    },
  };
}
