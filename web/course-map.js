import * as THREE from 'three';
import { courseSilhouette, courseStroke, outlineEdges } from './course-outline.js';

const SOURCE_TO_WORLD = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), -Math.PI / 2);
const AXIS_UP = new THREE.Vector3(0, 1, 0);
const OBSTACLE_COLORS = new Map([
  ['walkway', 0xe8f2ed],
  ['balance', 0xf6e9cc],
  ['ice', 0xe7f3fb],
  ['bank', 0xf0e8df],
  ['bank_jump', 0xdaf0eb],
  ['zigzag_jump', 0xeee1ef],
  ['climb', 0xefe7f7],
  ['precision', 0xf8eee0],
  ['leap', 0xf8e5e2],
  ['wind', 0xe5ebf7],
  ['rollers', 0xf4eee4],
  ['sprung_balls', 0xf3e3d9],
  ['slippery_slope', 0xddebfa],
]);
const deg = THREE.MathUtils.degToRad;

function isVector(value) {
  return Array.isArray(value) && value.length === 3 && value.every(Number.isFinite);
}

export function isCourseMap(data) {
  return Boolean(data?.geometry && data?.route_graph && data?.course_id);
}

export function world([x, y, z]) {
  return new THREE.Vector3(x, z, -y);
}

export function sourceRotation({ roll_degrees: roll = 0, pitch_degrees: pitch = 0, yaw_degrees: yaw = 0 } = {}) {
  const object = new THREE.Quaternion().setFromEuler(new THREE.Euler(deg(roll), deg(pitch), deg(yaw), 'ZYX'));
  return SOURCE_TO_WORLD.clone().multiply(object);
}

function shape(platform, previewColor) {
  const { center, size, yaw_degrees: yaw, pitch_degrees: pitch = 0, roll_degrees: roll = 0, color } = platform;
  if (!isVector(center) || !isVector(size) || size.some((dimension) => dimension <= 0)
    || !isVector(color) || ![yaw, pitch, roll].every(Number.isFinite)) {
    throw new Error('Invalid platform geometry: ' + platform.id);
  }
  const tint = previewColor ?? new THREE.Color(...color);
  const material = new THREE.MeshBasicMaterial({ color: tint });
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(...size), material);
  mesh.position.copy(world(center));
  mesh.quaternion.copy(sourceRotation(platform));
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
  const outline = courseStroke();
  const floorOutline = courseStroke({ color: 0xe0e6ec, linewidth: 1.25 });
  const sphereOutline = courseSilhouette();
  const platformMeshes = new Map();
  const bounds = new THREE.Box3();
  for (const platform of geometry.platforms) {
    if (typeof platform?.id !== 'string' || platformMeshes.has(platform.id)) {
      throw new Error('Missing or duplicate platform ID.');
    }
    const mesh = shape(platform, platformColors.get(platform.id));
    outlineEdges(mesh, platform.id === 'catch_floor' ? floorOutline : outline);
    group.add(mesh);
    platformMeshes.set(platform.id, mesh);
    if (platform.id !== 'catch_floor') bounds.expandByObject(mesh);
  }
  if (bounds.isEmpty()) throw new Error('The course export has no visible platforms.');

  const ballMaterial = new THREE.MeshBasicMaterial({ color: 0xeacabe });
  const ballMeshes = new Map();
  for (const ball of geometry.balls) {
    if (!isVector(ball?.center) || !Number.isFinite(ball.radius) || ball.radius <= 0) {
      throw new Error('Invalid ball geometry: ' + (ball?.id ?? 'missing ID'));
    }
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(ball.radius, 32, 20), ballMaterial);
    mesh.position.copy(world(ball.center));
    mesh.add(new THREE.Mesh(mesh.geometry, sphereOutline));
    group.add(mesh);
    ballMeshes.set(ball.id, mesh);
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
      sections: [...route.platforms.map((name) => platformMeshes.get(name)),
        ...(route.balls ?? []).map((name) => ballMeshes.get(name)).filter(Boolean)],
    });
  }

  const originalMaterials = new Map([...platformMeshes.values(), ...ballMeshes.values()].map((mesh) => [mesh, mesh.material]));
  const selectedMaterial = new THREE.MeshBasicMaterial({ color: 0xb2d3eb });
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
      const materials = new Set([...originalMaterials.values(), selectedMaterial, ballMaterial, outline, floorOutline, sphereOutline]);
      group.traverse((object) => {
        object.geometry?.dispose();
        if (object.material) materials.add(object.material);
      });
      for (const material of materials) material.dispose();
    },
  };
}
