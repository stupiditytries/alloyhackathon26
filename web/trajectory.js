import * as THREE from 'three';
import { courseStroke, outlineEdges } from './course-outline.js';
import { frameFork } from './course-focus.js';
import { buildGauntlet } from './gauntlet.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { buildCourseMap, sourceRotation, world } from './course-map.js';

const markerColor = 0x284e70;
const count = (value) => value.toFixed(2) + ' s';
const mix = THREE.MathUtils.lerp;
const finiteVector = (value, length) => Array.isArray(value) && value.length === length && value.every(Number.isFinite);

function align(data, run, packMap) {
  if (data.run_id !== run.run_id || data.course_id !== run.course_id || data.course_revision !== run.course_revision) {
    throw new Error('The trajectory does not match this run and course revision.');
  }
  if (!Array.isArray(data.frames) || !data.frames.length) throw new Error('This run has no recorded pose frames.');
  if (packMap) {
    if (packMap.course_id !== run.course_id || packMap.scene_sha256 !== run.course_revision
      || data.scene?.format !== 'course_maker_run' || data.scene.up_axis !== 'Z'
      || data.scene.forward_axis !== '+X' || data.scene.length_unit !== 'm') {
      throw new Error('The authored scene does not match this run and coordinate frame.');
    }
  } else if (data.scene?.id !== run.course_id || !data.scene?.atlas) {
    throw new Error('The recording does not include its matching scene geometry.');
  }
  const { balls, poles, surfaces } = packMap ? { balls: [], poles: [], surfaces: [] } : data.scene.atlas;
  const staticObstacles = data.section === 'fork' && Boolean(data.scene.atlas?.fork);
  if (![balls, poles, surfaces].every(Array.isArray)) throw new Error('The recording is missing obstacle geometry.');
  let elapsed = -Infinity;
  for (const frame of data.frames) {
    if (!Number.isFinite(frame?.elapsed_s) || frame.elapsed_s < 0 || frame.elapsed_s <= elapsed) {
      throw new Error('Recorded trajectory timestamps are out of order.');
    }
    if (!finiteVector(frame.pelvis_xyz_m, 3) || !finiteVector(frame.pelvis_quat_wxyz, 4)
      || !frame.pelvis_quat_wxyz.some(Boolean)
      || (!staticObstacles && frame.section !== 'fork' && (!balls.every(({ id }) => finiteVector(frame.ball_xyz_m?.[id], 3))
        || !poles.every(({ id }) => Number.isFinite(frame.pole_angle_rad?.[id]))))) {
      throw new Error('The recording has a missing or invalid pose.');
    }
    elapsed = frame.elapsed_s;
  }
  const lastSampleTolerance = packMap ? 0.101 : 0.001;
  if (!Number.isFinite(data.elapsed_s) || Math.abs(data.elapsed_s - run.time_s) > 0.001
    || Math.abs(elapsed - data.elapsed_s) > lastSampleTolerance) throw new Error('Trajectory duration differs from the manifest.');
}

function makeMesh(scene, geometry, color) {
  const material = new THREE.MeshBasicMaterial({ color });
  const mesh = new THREE.Mesh(geometry, material);
  scene.add(mesh);
  return mesh;
}

// Drive the finish effects from replay time so pause, seek and replay agree.
function addVictoryBuzzer(scene, spec, pressedAt) {
  const { x, y, base_z: base, pedestal_height: height, button_radius: radius } = spec;
  const place = (geometry, color, dx, z) => {
    const mesh = makeMesh(scene, geometry, color);
    mesh.position.set(x + dx, z, -y);
    return mesh;
  };
  const top = base + height;
  place(new THREE.CylinderGeometry(.085, .085, height, 16), 0x404852, 0, base + height/2);
  place(new THREE.BoxGeometry(.32,.06,.32), 0x535b65, 0, top);
  const mast = spec.light_z - base;
  place(new THREE.CylinderGeometry(.032,.032,mast,12), 0x535b65, .14, base + mast/2);
  const button = place(new THREE.CylinderGeometry(radius,radius,.06,24), 0xd83537, 0, top + .065);
  const light = place(new THREE.SphereGeometry(spec.light_radius,16,12), 0x731e22, .14, spec.light_z);
  const confetti = new THREE.InstancedMesh(new THREE.BoxGeometry(.08,.14,.012),
    new THREE.MeshBasicMaterial(), 110);
  const pose = new THREE.Object3D();
  const palette = [0xf9bc43,0x278b72,0xf16c4c,0x597ec9,0xb55ea4];
  for (let i = 0; i < confetti.count; i++) confetti.setColorAt(i, new THREE.Color(palette[i % palette.length]));
  confetti.frustumCulled = false;
  scene.add(confetti);
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
  return time => {
    const t = time - pressedAt;
    const hit = t >= 0;
    light.material.color.setHex(hit ? 0x36d76e : 0x731e22);
    button.material.color.setHex(hit ? 0xeab332 : 0xd83537);
    button.position.y = top + (hit ? .04 : .065);
    confetti.visible = hit && t < 1.5 && !reducedMotion.matches;
    if (!confetti.visible) return;
    for (let i = 0; i < confetti.count; i++) {
      const angle = i * 2.39996;
      const speed = 1 + (i % 9) * .21;
      pose.position.set(x + Math.cos(angle)*speed*t,
        spec.light_z + (2.5 + (i % 13)*.16)*t - 3.8*t*t, -y + Math.sin(angle)*speed*t);
      pose.rotation.set(angle + t*5, angle + t*7, t*4);
      pose.scale.setScalar(Math.min(1,(1.5-t)*4));
      pose.updateMatrix();
      confetti.setMatrixAt(i,pose.matrix);
    }
    confetti.instanceMatrix.needsUpdate = true;
  };
}

function makePoseMarker(scene) {
  const marker = new THREE.Group();
  scene.add(marker);
  makeMesh(marker, new THREE.SphereGeometry(0.09, 16, 12), markerColor);
  const heading = makeMesh(marker, new THREE.BoxGeometry(0.22, 0.022, 0.022), markerColor);
  heading.position.x = 0.13;
  return marker;
}

function initializeScene(target, worldSize, floorHeight = -0.008) {
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xffffff);
  const grid = new THREE.GridHelper(worldSize, Math.ceil(worldSize), 0xd9e2e9, 0xe9eef2);
  grid.position.set(target.x, floorHeight, target.z);
  scene.add(grid);
  return scene;
}

function authoredScene(metadata, focus) {
  const fork = frameFork(metadata, focus);
  const map = buildCourseMap(metadata);
  const target = fork?.target ?? map.bounds.getCenter(new THREE.Vector3());
  const size = map.bounds.getSize(new THREE.Vector3());
  const horizontalSize = Math.hypot(size.x, size.z);
  const floorHeight = Number.isFinite(metadata.fall_below_z) ? metadata.fall_below_z - 2 : -0.008;
  const scene = initializeScene(target, Math.max(36, Math.ceil(horizontalSize * 1.55)), floorHeight);
  scene.add(map.group);
  return {
    scene, body: makePoseMarker(scene), balls: [], poles: [], target,
    halfWidth: fork?.halfWidth ?? Math.max(8.1, horizontalSize * 0.60), distanceScale: Math.max(1, horizontalSize / 17), map,
  };
}

function gauntletScene(data) {
  const gauntlet = buildGauntlet(data.scene);
  const scene = initializeScene(gauntlet.target, 36, gauntlet.floorHeight);
  scene.add(gauntlet.group);
  const staticObstacles = data.section === 'fork';
  return {
    scene, body: makePoseMarker(scene), balls: staticObstacles ? [] : gauntlet.balls, bankLane: gauntlet.bankLane,
    poles: staticObstacles ? [] : gauntlet.poles, target: gauntlet.target,
    halfWidth: Math.max(8.4, gauntlet.width * 0.57), distanceScale: 1,
    map: null, overviewOffset: new THREE.Vector3(-5.7, 8.65, 15.8),
  };
}

function span(frames, seconds) {
  let left = 0;
  let right = frames.length - 1;
  while (right - left > 1) {
    const middle = Math.floor((left + right) / 2);
    if (frames[middle].elapsed_s <= seconds) left = middle;
    else right = middle;
  }
  const start = frames[left];
  const end = frames[right];
  const duration = end.elapsed_s - start.elapsed_s;
  const fraction = duration ? THREE.MathUtils.clamp((seconds - start.elapsed_s) / duration, 0, 1) : 0;
  return { start, end, fraction, left, right, lastRecordedIndex: fraction === 1 ? right : left };
}

function recordedQuaternion([w, x, y, z]) {
  return new THREE.Quaternion(x, z, -y, w).normalize();
}

export function disposeArticulation(articulation) {
  if (!articulation) return;
  const geometries = new Set();
  const materials = new Set();
  articulation.model.traverse((object) => {
    if (object.geometry) geometries.add(object.geometry);
    const items = Array.isArray(object.material) ? object.material : [object.material];
    for (const material of items) if (material) materials.add(material);
  });
  for (const geometry of geometries) geometry.dispose();
  for (const material of materials) { material.map?.dispose(); material.dispose(); }
}

const worldBasis = sourceRotation();

export async function prepareArticulation(original, observed, modelURL) {
  const names = observed.robot?.body_names;
  const jointNames = observed.robot?.joint_names;
  const recordedQpos = observed.body_pose_source === 'recorded_qpos';
  const matchesTerminalHash = typeof original.final_state_sha256 === 'string' && observed.final_state_sha256 === original.final_state_sha256;
  const sameRecording = original === observed;
  if (observed.run_id !== original.run_id || observed.course_id !== original.course_id
    || observed.course_revision !== original.course_revision || observed.frames?.length !== original.frames.length
    || (!recordedQpos && !matchesTerminalHash && !sameRecording) || !Array.isArray(names) || !names.includes('pelvis')
    || !Array.isArray(jointNames) || jointNames.length !== 29) {
    throw new Error('Articulated motion does not match the run and course.');
  }
  for (const [index, frame] of observed.frames.entries()) {
    const originalFrame = original.frames[index];
    const jointsMatch = finiteVector(frame.robot_joint_rad, jointNames.length)
      && (!recordedQpos || frame.robot_joint_rad.every((angle, joint) => angle === originalFrame.qpos?.[7 + joint]));
    if (frame.elapsed_s !== originalFrame.elapsed_s || frame.robot_body_poses?.length !== names.length || !jointsMatch
      || !frame.robot_body_poses.every((pose) => finiteVector(pose, 7) && pose.slice(3).some(Boolean))) {
      throw new Error('Articulated motion has an invalid or misaligned frame.');
    }
  }

  const { scene: model } = await new GLTFLoader().loadAsync(modelURL);
  const byName = new Map(names.map((name, index) => [name, index]));
  const jointsByName = new Map(jointNames.map((name, index) => [name, index]));
  const links = [];
  const pelvis = model.getObjectByName('pelvis');
  model.traverse((node) => {
    const hinge = node.userData.hinge;
    if (!hinge || !byName.has(node.name) || !jointsByName.has(hinge.name)) return;
    links.push({
      node, index: jointsByName.get(hinge.name),
      restPosition: node.position.clone(),
      restRotation: node.quaternion.clone(),
      axis: new THREE.Vector3(...hinge.axis).normalize(),
      anchor: new THREE.Vector3(...hinge.anchor),
      reference: hinge.reference,
    });
  });
  const articulation = { model, pelvis, pelvisIndex: byName.get('pelvis'), links, frames: observed.frames, recordedQpos };
  try {
    if (!pelvis || links.length !== jointNames.length) throw new Error('The G1 model is missing an articulated body.');
    verifyRig(articulation, names);
  } catch (error) {
    disposeArticulation(articulation);
    throw error;
  }
  return articulation;
}

function sourceQuaternion([w, x, y, z]) {
  return new THREE.Quaternion(x, y, z, w).normalize();
}

function interpolateBodies(articulation, left, right, fraction) {
  const begin = articulation.frames[left];
  const end = articulation.frames[right];
  const first = begin.robot_body_poses?.[articulation.pelvisIndex] ?? [...begin.pelvis_xyz_m, ...begin.pelvis_quat_wxyz];
  const last = end.robot_body_poses?.[articulation.pelvisIndex] ?? [...end.pelvis_xyz_m, ...end.pelvis_quat_wxyz];
  articulation.pelvis.position.copy(world(first).lerp(world(last), fraction));
  articulation.pelvis.quaternion.copy(sourceQuaternion(first.slice(3)).slerp(sourceQuaternion(last.slice(3)), fraction)).premultiply(worldBasis);

  const hinge = new THREE.Quaternion();
  const correction = new THREE.Vector3();
  for (const { node, index, restPosition, restRotation, axis, anchor, reference } of articulation.links) {
    const angle = mix(begin.robot_joint_rad[index], end.robot_joint_rad[index], fraction) - reference;
    hinge.setFromAxisAngle(axis, angle);
    node.quaternion.copy(restRotation).multiply(hinge);
    correction.copy(anchor).applyQuaternion(hinge).negate().add(anchor).applyQuaternion(restRotation);
    node.position.copy(restPosition).add(correction);
  }
}

function verifyRig(articulation, names) {
  const sampleFrames = [0, Math.floor(articulation.frames.length / 2), articulation.frames.length - 1];
  const renderedPosition = new THREE.Vector3();
  const renderedRotation = new THREE.Quaternion();
  const nodes = names.map((name) => articulation.model.getObjectByName(name));
  for (const sample of sampleFrames) {
    interpolateBodies(articulation, sample, sample, 0);
    articulation.model.updateMatrixWorld(true);
    for (const [index, node] of nodes.entries()) {
      const pose = articulation.frames[sample].robot_body_poses[index];
      const orientation = sourceQuaternion(pose.slice(3)).premultiply(worldBasis);
      if (!node || node.getWorldPosition(renderedPosition).distanceTo(world(pose)) > 0.00003
        || node.getWorldQuaternion(renderedRotation).angleTo(orientation) > 0.0001) {
        throw new Error('The rendered G1 rig does not line up with the recorded body poses.');
      }
    }
  }
}

function flattenRobot(model) {
  const links = [];
  model.traverse((object) => {
    if (object.isMesh) links.push(object);
  });
  const originalMaterials = new Set();
  const edge = courseStroke({ color: 0x35404a, linewidth: 1.45, transparent: true, opacity: 0.68, depthWrite: false });
  for (const mesh of links) {
    function flat(material) {
      originalMaterials.add(material);
      return new THREE.MeshBasicMaterial({ color: material.color, opacity: material.opacity, transparent: material.transparent });
    }
    mesh.material = Array.isArray(mesh.material) ? mesh.material.map(flat) : flat(mesh.material);
    outlineEdges(mesh, edge, 53);
  }
  for (const material of originalMaterials) material.dispose();
}

export function openTrajectory(data, run, container, {
  packMap = null, checkpoints = [], articulation = null, focus = null, startTime = 0, keepModel = false, followInitially = false,
} = {}) {
  align(data, run, packMap);
  const { scene, body, balls, poles, target, halfWidth, distanceScale, map, overviewOffset, bankLane } = packMap
    ? authoredScene(packMap, focus)
    : gauntletScene(data);
  if (articulation) {
    if (!articulation.flattened) {
      flattenRobot(articulation.model);
      articulation.flattened = true;
    }
    scene.add(articulation.model);
    body.visible = false;
  }
  container.dataset.humanoid = articulation ? 'articulated' : 'pelvis-only';
  const victory = Number.isFinite(data.buzzer_time_s) && data.gauntlet?.buzzer
    ? addVictoryBuzzer(scene, data.gauntlet.buzzer, data.buzzer_time_s) : null;
  const trailGeometry = new THREE.BufferGeometry().setFromPoints(data.frames.map((frame) => world(frame.pelvis_xyz_m)));
  const trail = new THREE.Line(trailGeometry, new THREE.LineBasicMaterial({ color: markerColor, transparent: true, opacity: 0.62 }));
  scene.add(trail);
  const camera = new THREE.OrthographicCamera(-8, 8, 4, -4, 0.02, 80 * distanceScale);
  camera.position.copy(overviewOffset ?? new THREE.Vector3(-6.7, 7.86, 14)).multiplyScalar(distanceScale).add(target);
  const overview = camera.position.clone();
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  const cameraControls = new OrbitControls(camera, renderer.domElement);
  cameraControls.target.copy(target);
  cameraControls.enablePan = false;
  cameraControls.maxPolarAngle = Math.PI * 0.47;
  cameraControls.update();

  const view = container.querySelector('.trajectory-view');
  const play = container.querySelector('.trajectory-play');
  const follow = container.querySelector('.trajectory-follow');
  follow.textContent = articulation ? 'Follow G1' : 'Follow pose';
  const scrub = container.querySelector('.trajectory-timeline input');
  const label = container.querySelector('#trajectory-time');
  const markers = container.querySelector('.trajectory-markers');
  view.replaceChildren(renderer.domElement);
  let elapsed = 0;
  let animation = null;
  let tracking = false;
  follow.setAttribute('aria-pressed', 'false');
  const duration = data.elapsed_s;
  const render = () => renderer.render(scene, camera);
  const robotBounds = new THREE.Box3();
  const followTarget = new THREE.Vector3();

  function draw(time) {
    elapsed = time;
    victory?.(time);
    const { start, end, fraction, left, right, lastRecordedIndex } = span(data.frames, time);
    if (articulation) interpolateBodies(articulation, left, right, fraction);
    trailGeometry.setDrawRange(0, lastRecordedIndex + 1);
    const pelvis = world(start.pelvis_xyz_m).lerp(world(end.pelvis_xyz_m), fraction);
    if (!articulation) {
      body.position.copy(pelvis);
      body.quaternion.copy(recordedQuaternion(start.pelvis_quat_wxyz).slerp(recordedQuaternion(end.pelvis_quat_wxyz), fraction));
    }
    if (bankLane) {
      // Tell the page while the pelvis is over the banked lane so it can pop the 5° magnifier.
      const x = pelvis.x;
      const y = -pelvis.z;
      const onLane = x >= bankLane.x[0] && x <= bankLane.x[1] && Math.abs(y - bankLane.y) <= bankLane.width / 2;
      const projected = pelvis.clone().project(camera);
      const { clientWidth: width, clientHeight: height } = view;
      window.dispatchEvent(new CustomEvent('bank-callout', { detail: {
        x: (0.5 + projected.x / 2) * width, y: (0.5 - projected.y / 2) * height,
        inFrame: Math.abs(projected.x) <= 1 && Math.abs(projected.y) <= 1, active: onLane, replay: true,
      } }));
    }
    // Spliced runs have no obstacle state on their fork frames; obstacles wait at their reset pose.
    const obstacleStart = start.ball_xyz_m ? start : end;
    const obstacleEnd = end.ball_xyz_m ? end : start;
    if (obstacleStart.ball_xyz_m) {
      for (const { id, mesh } of balls) mesh.position.copy(world(obstacleStart.ball_xyz_m[id]).lerp(world(obstacleEnd.ball_xyz_m[id]), fraction));
      for (const { id, pivot } of poles) pivot.rotation.x = mix(obstacleStart.pole_angle_rad[id], obstacleEnd.pole_angle_rad[id], fraction);
    }
    scrub.value = duration ? time / duration : 0;
    scrub.setAttribute('aria-valuetext', count(time) + ' of ' + count(duration));
    label.textContent = count(time) + ' / ' + count(duration);
    if (tracking) {
      if (articulation) {
        articulation.model.updateMatrixWorld(true);
        robotBounds.setFromObject(articulation.model).getCenter(followTarget);
      } else {
        followTarget.copy(pelvis);
      }
      camera.position.add(followTarget.clone().sub(cameraControls.target));
      cameraControls.target.copy(followTarget);
      cameraControls.update();
    }
    render();
  }

  function size() {
    const { clientWidth: width, clientHeight: height } = view;
    if (!width || !height) return;
    const halfHeight = halfWidth * height / width;
    Object.assign(camera, { left: -halfWidth, right: halfWidth, top: halfHeight, bottom: -halfHeight });
    camera.updateProjectionMatrix();
    renderer.setSize(width, height);
    render();
  }

  function pause() {
    if (animation !== null) cancelAnimationFrame(animation);
    animation = null;
    play.textContent = 'Play';
  }

  function togglePlayback() {
    if (animation !== null) {
      pause();
      return;
    }
    if (elapsed >= duration) draw(0);
    const start = performance.now() - elapsed * 1000;
    play.textContent = 'Pause';
    function tick(now) {
      draw(Math.min(duration, (now - start) / 1000));
      if (elapsed >= duration) pause();
      else animation = requestAnimationFrame(tick);
    }
    animation = requestAnimationFrame(tick);
  }

  function toggleFollow() {
    tracking = !tracking;
    follow.setAttribute('aria-pressed', String(tracking));
    const trackedHeight = 1.22;
    const closeUpZoom = halfWidth * view.clientHeight / Math.max(1, view.clientWidth) / trackedHeight;
    camera.zoom = tracking ? Math.max(1, closeUpZoom) : 1;
    if (!tracking) {
      camera.position.copy(overview);
      cameraControls.target.copy(target);
      cameraControls.update();
    }
    camera.updateProjectionMatrix();
    draw(elapsed);
  }

  function seek() {
    pause();
    draw(Number(scrub.value) * duration);
  }

  const frames = new Map(data.frames.map((frame) => [frame.frame, frame.elapsed_s]));
  const timelineEvents = checkpoints.length
    ? checkpoints
    : (data.gate_frames ?? []).map((number, index) => ({ checkpoint: index + 1, time_s: frames.get(number) }));
  markers.replaceChildren(...timelineEvents.flatMap(({ checkpoint, time_s: checkpointTime }) => {
    if (!Number.isFinite(checkpointTime)) return [];
    const marker = document.createElement('button');
    marker.type = 'button';
    marker.className = 'trajectory-marker';
    marker.textContent = String(checkpoint);
    marker.title = 'Checkpoint ' + checkpoint + ' · ' + count(checkpointTime);
    marker.setAttribute('aria-label', marker.title);
    marker.style.left = (duration ? checkpointTime / duration * 100 : 0) + '%';
    marker.addEventListener('click', () => {
      pause();
      draw(checkpointTime);
    });
    return [marker];
  }));
  if (victory) {
    const marker = document.createElement('button');
    marker.type = 'button';
    marker.className = 'trajectory-marker trajectory-join';
    marker.textContent = 'Buzzer';
    marker.title = 'Recorded button press · ' + count(data.buzzer_time_s);
    marker.style.left = data.buzzer_time_s / duration * 100 + '%';
    marker.addEventListener('click', () => { pause(); draw(data.buzzer_time_s); });
    markers.append(marker);
  }
  if (Number.isFinite(data.splice?.elapsed_s)) {
    // Mark where the fork recording ends and the separately reset Gauntlet tape begins.
    const join = document.createElement('button');
    join.type = 'button';
    join.className = 'trajectory-marker trajectory-join';
    join.textContent = 'Join';
    join.title = 'Join at the junction · ' + count(data.splice.elapsed_s)
      + ' · the Gauntlet part is a separate recording from its own reset';
    join.setAttribute('aria-label', join.title);
    join.style.left = (duration ? data.splice.elapsed_s / duration * 100 : 0) + '%';
    join.addEventListener('click', () => {
      pause();
      draw(data.splice.elapsed_s);
    });
    markers.append(join);
  }

  const observer = new ResizeObserver(size);
  observer.observe(view);
  cameraControls.addEventListener('change', render);
  play.addEventListener('click', togglePlayback);
  follow.addEventListener('click', toggleFollow);
  scrub.addEventListener('input', seek);
  draw(THREE.MathUtils.clamp(startTime, 0, duration));
  size();
  if (followInitially) toggleFollow();

  return () => {
    window.dispatchEvent(new CustomEvent('bank-callout', { detail: { active: false, replay: true } }));
    pause();
    observer.disconnect();
    cameraControls.dispose();
    play.removeEventListener('click', togglePlayback);
    follow.removeEventListener('click', toggleFollow);
    scrub.removeEventListener('input', seek);
    if (articulation) {
      scene.remove(articulation.model);
      if (!keepModel) disposeArticulation(articulation);
    }
    if (map) {
      scene.remove(map.group);
      map.dispose();
    }
    const materials = new Set();
    scene.traverse((object) => {
      if (object.isInstancedMesh) object.dispose();
      object.geometry?.dispose();
      const items = Array.isArray(object.material) ? object.material : [object.material];
      for (const material of items) if (material) materials.add(material);
    });
    for (const material of materials) { material.map?.dispose(); material.dispose(); }
    renderer.dispose();
    renderer.forceContextLoss();
    renderer.domElement.remove();
    markers.replaceChildren();
    delete container.dataset.humanoid;
  };
}
