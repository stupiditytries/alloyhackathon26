import * as THREE from 'three';
import { sourceRotation } from './course-map.js';

const stride = 37; // frame, pelvis xyz in mm, quaternion wxyz, 29 joint angles
const basis = sourceRotation();
const offscreen = new THREE.Matrix4().makeScale(0, 0, 0).setPosition(0, -1000, 0);
const directory = './measured/claude-gauntlet-3/';
let recordings;

async function read(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error('Could not load ' + url.split('/').at(-1));
  return response;
}

export function loadGhostRecordings() {
  recordings ??= Promise.all([
    read('./measured/robot/g1-batch-rig.json').then(r => r.json()),
    read(directory + 'ghost-motion.json').then(r => r.json()),
    read(directory + 'ghost-motion.pack').then(async response => {
      const stream = response.body.pipeThrough(new DecompressionStream('gzip'));
      return new Int16Array(await new Response(stream).arrayBuffer());
    }),
  ]).then(([rig, index, samples]) => {
    const tracks = new Map();
    let offset = 0;
    for (const [key, rows] of index) {
      tracks.set(key, samples.subarray(offset, offset + rows * stride));
      offset += rows * stride;
    }
    if (offset !== samples.length) throw new Error('Incomplete ghost motion download.');
    return { rig, tracks };
  }).catch(error => { recordings = null; throw error; });
  return recordings;
}

export function trackKey(run) {
  return [run.section, run.route, run.friction, run.seed].join('/');
}

export function lastFrame(track) {
  return track[track.length - stride];
}

// All instances share the G1 rest hierarchy, with one instanced draw per link.
// The stored angles use the actuator order of the original MuJoCo model.
export function buildGhostRig(rig, runs, colors) {
  const group = new THREE.Group();
  group.add(new THREE.HemisphereLight(0xffffff, 0xb2becc, 1.8));
  const light = new THREE.DirectionalLight(0xffffff, 1.8);
  light.position.set(-4, 7, 2);
  group.add(light);
  const surface = new THREE.MeshLambertMaterial({ transparent: false, opacity: 1, depthWrite: true });
  const links = rig.links.map(link => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(link.positions.map(v => v / 100000), 3));
    geometry.setIndex(link.indices);
    geometry.computeVertexNormals();
    const mesh = new THREE.InstancedMesh(geometry, surface, runs.length);
    mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    mesh.frustumCulled = false;
    runs.forEach((r, i) => mesh.setColorAt(i, new THREE.Color(colors.get(r.friction))));
    group.add(mesh);
    return { ...link, mesh, position: new THREE.Vector3(...link.rest),
      restRotation: new THREE.Quaternion(...link.rotation), axis: new THREE.Vector3(...(link.axis ?? [0,0,1])),
      matrix: new THREE.Matrix4() };
  });
  const position = new THREE.Vector3(), scale = new THREE.Vector3(1, 1, 1);
  const rotation = new THREE.Quaternion(), target = new THREE.Quaternion();
  const previous = new Float64Array(runs.length).fill(-1);
  return {
    group,
    draw(run, instance, seconds, ragdoll) {
      const track = run.track;
      const last = lastFrame(track);
      const falling = ragdoll && run.fall_frame != null;
      const frame = Math.min(seconds * 50, falling ? last : run.fall_frame ?? last);
      if (previous[instance] === frame) return;
      previous[instance] = frame;
      if (falling && frame === last && last > run.fall_frame && track[track.length - stride + 3] < -10000) {
        for (const link of links) link.mesh.setMatrixAt(instance, offscreen);
        return;
      }
      let lo = 0, hi = track.length / stride - 1;
      while (hi - lo > 1) {
        const mid = (lo + hi) >>> 1;
        if (track[mid * stride] <= frame) lo = mid;
        else hi = mid;
      }
      const a = lo * stride, b = hi * stride;
      const fraction = THREE.MathUtils.clamp((frame - track[a]) / (track[b] - track[a] || 1), 0, 1);
      const mix = j => THREE.MathUtils.lerp(track[a+j], track[b+j], fraction);
      position.set(mix(1) / 1000, mix(3) / 1000, -mix(2) / 1000);
      rotation.set(track[a+5], track[a+6], track[a+7], track[a+4]).normalize();
      target.set(track[b+5], track[b+6], track[b+7], track[b+4]).normalize();
      rotation.slerp(target, fraction).premultiply(basis);
      for (const link of links) {
        if (link.parent < 0) link.matrix.compose(position, rotation, scale);
        else {
          rotation.setFromAxisAngle(link.axis, mix(8 + link.joint) / 8192).premultiply(link.restRotation);
          link.matrix.compose(link.position, rotation, scale).premultiply(links[link.parent].matrix);
        }
        link.mesh.setMatrixAt(instance, link.matrix);
      }
    },
    pelvisPosition(instance, target) {
      return target.fromArray(links[0].mesh.instanceMatrix.array, instance * 16 + 12);
    },
    flush() { for (const link of links) link.mesh.instanceMatrix.needsUpdate = true; },
    dispose() {
      for (const { mesh } of links) { mesh.geometry.dispose(); mesh.dispose(); }
      surface.dispose();
    },
  };
}

// Imported telemetry may supply the same 29 angles in a different named order.
export function packJointFrames(run, batch, jointNames) {
  const names = (run.robot ?? batch.robot)?.joint_names;
  if (batch.control_hz !== 50 || !Array.isArray(names) || names.length !== 29
    || !Array.isArray(run.frames) || !run.frames.length) throw new Error('Expected named 50 Hz G1 telemetry.');
  const order = jointNames.map(name => names.indexOf(name));
  if (order.includes(-1)) throw new Error('The recording uses a different G1 rig.');
  const data = new Int16Array(run.frames.length * stride);
  let previous = -1;
  run.frames.forEach((sample, i) => {
    const frame = sample.frame ?? Math.round(sample.elapsed_s * 50);
    const xyz = sample.pelvis_xyz_m, q = sample.pelvis_quat_wxyz, joints = sample.robot_joint_rad;
    if (!Number.isInteger(frame) || frame <= previous || xyz?.length !== 3 || q?.length !== 4 || joints?.length !== 29
      || !(Math.hypot(...q) > 0)) throw new Error('Invalid G1 telemetry sample.');
    const length = Math.hypot(...q);
    const row = [frame, ...xyz.map(v => v * 1000), ...q.map(v => v / length * 32767), ...order.map(j => joints[j] * 8192)];
    if (row.some(v => !Number.isFinite(v) || Math.abs(v) > 32767.5)) throw new Error('G1 telemetry exceeds the pose range.');
    data.set(row.map(Math.round), i * stride);
    previous = frame;
  });
  return data;
}
