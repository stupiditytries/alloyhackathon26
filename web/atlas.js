import * as THREE from 'three';
import { sourceRotation, world } from './course-map.js';

const sameList = (first, second) => Array.isArray(first) && first.length === second.length
  && first.every((value, index) => value === second[index]);

function sameShape(first, second) {
  return first?.id === second.id && sameList(first.center, second.center) && sameList(first.size, second.size);
}

function alignAtlas(atlas, course) {
  if (atlas.schema_version !== 1 || atlas.course_id !== course.course_id
    || atlas.world_frame?.up_axis !== 'Z' || atlas.world_frame?.units !== 'm'
    || (atlas.source_scene_sha256 && atlas.source_scene_sha256 !== course.scene_sha256)
    || !Array.isArray(atlas.gates) || !Array.isArray(atlas.routes) || !Array.isArray(atlas.platforms)
    || !Array.isArray(atlas.phase_lenses)) throw new Error('Atlas format or course revision does not match.');

  const { nodes, routes } = course.route_graph;
  const expectedPlatforms = new Set(routes.flatMap((route) => route.platforms));
  const platforms = new Map(course.geometry.platforms.map((platform) => [platform.id, platform]));
  if (atlas.gates.length !== nodes.length || !atlas.gates.every((gate, index) => sameShape(gate, nodes[index]))
    || atlas.routes.length !== routes.length || !atlas.routes.every((route, index) => {
      const expected = routes[index];
      return route?.id === expected.id && route.from === expected.from && route.to === expected.to
        && sameList(route.platforms, expected.platforms) && sameList(route.entry, expected.entry) && sameList(route.exit, expected.exit);
    })) throw new Error('Atlas gates or routes differ from the loaded map.');

  for (const platform of atlas.platforms) {
    const expected = platforms.get(platform?.id);
    if (!expectedPlatforms.delete(platform?.id) || !expected || !sameShape(platform, expected)
      || platform.yaw_degrees !== expected.yaw_degrees || platform.pitch_degrees !== expected.pitch_degrees
      || platform.roll_degrees !== expected.roll_degrees) throw new Error('Atlas platform geometry differs from the loaded map.');
  }
  if (expectedPlatforms.size) throw new Error('The atlas is missing route platforms.');

  const wind = new Map((course.wind_zones ?? []).map((zone) => [zone.id, zone]));
  const balls = new Map(course.geometry.balls.map((ball) => [ball.id, ball]));
  for (const lens of atlas.phase_lenses) {
    if (lens?.kind === 'wind') {
      const zone = wind.get(lens.id);
      if (lens.shape !== 'box' || !zone || !sameShape(lens, zone)) throw new Error('Atlas wind region differs from the loaded map.');
    } else if (lens?.kind === 'ball') {
      const ball = balls.get(lens.follow_object_id);
      if (lens.shape !== 'sphere' || !ball || !sameList(lens.center, ball.center)
        || !Number.isFinite(lens.radius) || lens.radius <= 0) throw new Error('Atlas ball region differs from the loaded map.');
    } else {
      throw new Error('Unknown atlas region kind.');
    }
  }
}

function boxFeatures(gates, footprints, phase) {
  const paint = new Map([
    [gates, 0x447497],
    [footprints, 0x356455],
    [phase, 0x95626b],
  ]);
  return (group, meshGeometry, position, rotation) => {
    const color = paint.get(group);
    const fill = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.10, depthWrite: false });
    const mesh = new THREE.Mesh(meshGeometry, fill);
    mesh.position.copy(position);
    mesh.quaternion.copy(rotation);
    mesh.add(new THREE.LineSegments(
      new THREE.EdgesGeometry(meshGeometry, 20),
      new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.86, depthWrite: false }),
    ));
    group.add(mesh);
  };
}

export function buildAtlasLayers(atlas, course) {
  alignAtlas(atlas, course);
  const group = new THREE.Group();
  const layers = { gates: new THREE.Group(), footprints: new THREE.Group(), phase: new THREE.Group() };
  const addShape = boxFeatures(layers.gates, layers.footprints, layers.phase);
  for (const layer of Object.values(layers)) {
    layer.visible = false;
    group.add(layer);
  }
  for (const gate of atlas.gates) {
    addShape(layers.gates, new THREE.BoxGeometry(...gate.size), world(gate.center), sourceRotation());
  }
  for (const platform of atlas.platforms) {
    const rotation = sourceRotation(platform);
    const [length, width, depth] = platform.size;
    const center = world(platform.center).add(new THREE.Vector3(0, 0, depth / 2 + 0.022).applyQuaternion(rotation));
    addShape(layers.footprints, new THREE.BoxGeometry(length, width, 0.012), center, rotation);
  }
  for (const lens of atlas.phase_lenses) {
    const geometry = lens.shape === 'box'
      ? new THREE.BoxGeometry(...lens.size)
      : new THREE.SphereGeometry(lens.radius, 16, 10);
    addShape(layers.phase, geometry, world(lens.center), sourceRotation());
  }

  return {
    group,
    setLayerVisible(name, visible) {
      layers[name].visible = visible;
    },
    dispose() {
      group.traverse((object) => {
        object.geometry?.dispose();
        object.material?.dispose();
      });
    },
  };
}
