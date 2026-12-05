"""Headless MuJoCo FPV routes, directed gates and synthetic rescue-marker observations."""
from pathlib import Path

import mujoco
import numpy as np

from .dynamics import Hummingbird

MAPS = Path(__file__).with_name("maps")
TRACKS = ("ground_floor", "stairwell", "parking", "interior", "first_footing")
BASELINE = (1.55, 1.9)
FRAME_WIDTH, FRAME_HEIGHT = 320, 240
DT = .05


def load_model(track):
    if track == "first_footing":
        from .first_footing import scene
        return mujoco.MjModel.from_xml_string(scene())
    if track not in TRACKS:
        raise ValueError(f"unknown track {track!r}")
    return mujoco.MjModel.from_xml_path(str(MAPS / f"{track}.xml"))


def sites(model, prefix):
    return [model.site(index) for index in range(model.nsite) if model.site(index).name.startswith(prefix)]


def gate_crossed(before, after, center):
    if not before[0] < center[0] <= after[0]:
        return False
    fraction = (center[0] - before[0]) / (after[0] - before[0])
    offset = before + fraction * (after - before) - center
    return abs(offset[1]) <= .56 and abs(offset[2]) <= .54


def observe(model, data, camera, body, markers, found):
    origin = data.cam_xpos[camera]
    axes = data.cam_xmat[camera].reshape(3, 3)
    focal = FRAME_HEIGHT / (2 * np.tan(np.deg2rad(model.cam_fovy[camera]) / 2))
    for marker in markers:
        if marker.name in found:
            continue
        delta = data.site_xpos[marker.id] - origin
        distance = np.linalg.norm(delta)
        right, up, backward = axes.T @ delta
        depth = -backward
        if distance > 2.3 or depth <= .1:
            continue
        pixel = focal * np.array([right, up]) / depth
        if np.any(np.abs(pixel) >= (FRAME_WIDTH / 2, FRAME_HEIGHT / 2)):
            continue
        hit = mujoco.mj_ray(model, data, origin, delta / distance, None, True, body, np.empty(1, np.int32))
        if 0 <= hit < distance:
            continue
        quantized_depth = round(depth / .05) * .05
        horizontal, vertical = np.rint(pixel) * quantized_depth / focal
        estimate = origin + axes @ np.array([horizontal, vertical, -quantized_depth])
        found[marker.name] = dict(time_s=round(data.time, 2), xyz_m=estimate.round(3).tolist(),
                                  error_m=round(float(np.linalg.norm(estimate - data.site_xpos[marker.id])), 4))


def command(model, data, body, desired_velocity):
    rotation = data.xmat[body].reshape(3, 3)
    mass = model.body_mass[body]
    acceleration = np.clip(4.5 * (desired_velocity - data.qvel[:3]), -4, 4)
    acceleration -= model.opt.gravity
    desired_up = acceleration / np.linalg.norm(acceleration)
    body_up = rotation[:, 2]
    collective = mass * np.dot(acceleration, body_up)
    angular_accel = 155. * (rotation.T @ np.cross(body_up, desired_up))
    angular_accel[2] = -65. * rotation[1, 0]
    torque = model.body_inertia[body] * (angular_accel - 19. * data.qvel[3:6])
    return np.r_[collective, torque]


def capture(model, data, destination):
    with mujoco.Renderer(model, height=FRAME_HEIGHT, width=FRAME_WIDTH) as renderer:
        renderer.update_scene(data, camera="fpv")
        frame = renderer.render()
    Path(destination).write_bytes(f"P6\n{FRAME_WIDTH} {FRAME_HEIGHT}\n255\n".encode() + frame.tobytes())


def fly(model, policy=BASELINE, seed=0, frame=None):
    speed, gain = policy
    random = np.random.default_rng(seed)
    data = mujoco.MjData(model)
    data.qpos[1] += random.uniform(-.10, .10)
    mujoco.mj_forward(model, data)
    body, camera = model.body("quad").id, model.camera("fpv").id
    vehicle = Hummingbird(model)
    waypoints = sites(model, "wp_")
    markers = sites(model, "survivor_") + sites(model, "decoy_")
    gates = sites(model, "gate_")
    found, gate_events = {}, []
    current = 0
    peak_z = data.qpos[2]
    outcome = "timeout"
    for _ in range(2400):
        error = waypoints[current].pos - data.qpos[:3]
        desired = gain * error
        desired *= min(1., speed / max(np.linalg.norm(desired), 1e-8))
        motor_speeds = vehicle.target_speeds(command(model, data, body, desired))
        before = data.qpos[:3].copy()
        collision = False
        for _ in range(round(DT / model.opt.timestep)):
            vehicle.step(data, motor_speeds)
            if data.ncon:
                collision = True
                break
        mujoco.mj_forward(model, data)
        peak_z = max(peak_z, data.qpos[2])
        if collision or data.ncon:
            outcome = "collision"
            break
        if len(gate_events) < len(gates) and gate_crossed(before, data.qpos[:3], gates[len(gate_events)].pos):
            gate_events.append(round(data.time, 2))
        previous_count = len(found)
        observe(model, data, camera, body, markers, found)
        if frame and (len(found) > previous_count or (not markers and gate_events)):
            capture(model, data, frame)
            frame = None
        if np.linalg.norm(waypoints[current].pos - data.qpos[:3]) < .14:
            current += 1
            if current == len(waypoints):
                outcome = "finish"
                break
    survivors = [site.name for site in markers if site.name.startswith("survivor_")]
    located = sorted(name for name in survivors if name in found and found[name]["error_m"] <= .20)
    if outcome == "finish" and (len(gate_events) != len(gates) or len(located) != len(survivors)):
        outcome = "incomplete"
    return dict(vehicle_model="hummingbird_rotors_v1", outcome=outcome, time_s=round(data.time, 2),
                seed=seed, peak_z_m=round(float(peak_z), 3),
                waypoints=current, total_waypoints=len(waypoints), gate_times_s=gate_events, total_gates=len(gates),
                observed=found, located_survivors=located, expected_survivors=len(survivors))
