"""Headless Hummingbird cross-check of the browser's fictional branching race."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import subprocess
from xml.etree import ElementTree as ET

import mujoco
import numpy as np

from .dynamics import FRAME_DRAG, HUB_DRAG, Hummingbird
from .sim import BASELINE, DT, MAPS, command


ROOT = Path(__file__).resolve().parents[1]
# The wet treatment matches a browser scenario. Rain is a synthetic guidance
# disturbance; the reference pilot still has access to simulator pose.
PRESETS = {
    "calm": dict(rain_pct=0, wind_ms=0, motor0_loss_pct=0),
    "shower": dict(rain_pct=20, wind_ms=5, motor0_loss_pct=4),
    "squall": dict(rain_pct=35, wind_ms=15, motor0_loss_pct=20),
}


def load_course(path=None):
    if path:
        return json.loads(Path(path).read_text())
    result = subprocess.run(
        ["node", "--input-type=module", "-e",
         'import {COURSE} from "./web/race-model.js"; console.log(JSON.stringify(COURSE));'],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )
    return json.loads(result.stdout)


@dataclass
class Gate:
    centre: np.ndarray
    normal: np.ndarray
    right: np.ndarray
    up: np.ndarray
    clearance: float
    exposure: float

    def crossing(self, before, after):
        """Return (crossing fraction, normalized elliptical radius) or None."""
        d0 = (before - self.centre) @ self.normal
        d1 = (after - self.centre) @ self.normal
        if not d0 < 0 <= d1:
            return None
        fraction = -d0 / (d1 - d0)
        offset = before + fraction * (after - before) - self.centre
        radius = np.hypot(offset @ self.right, (offset @ self.up) / .8)
        return float(fraction), float(radius / self.clearance)


def route_gates(course, route):
    sections = course["sections"]
    if len(route) != len(sections) or any(ch not in "01" for ch in route):
        raise ValueError(f"expected one 0 or 1 per section, got {route!r}")
    gates = []
    for section, choice in zip(sections, route, strict=True):
        line = section["options"][int(choice)]
        points = np.asarray(line["points"], dtype=float)
        for centre, delta in zip(points[1:], np.diff(points, axis=0), strict=True):
            normal = delta / np.linalg.norm(delta)
            right = np.cross([0., 0., 1.], normal)
            right /= np.linalg.norm(right)
            gates.append(Gate(centre, normal, right, np.cross(normal, right),
                              line["clearanceM"], line["exposure"]))
    start = sections[0]["options"][int(route[0])]["points"][0]
    return np.asarray(start, dtype=float), gates


def numbers(values):
    return " ".join(str(float(v)) for v in values)


def scene(start, gates):
    root = ET.Element("mujoco", model="Breakwater native rotor check")
    ET.SubElement(root, "option", timestep=".01")
    world = ET.SubElement(root, "worldbody")
    ET.SubElement(world, "geom", name="ground", type="plane", size="160 30 .1")
    for gate in gates:
        # Bar centre clearance includes virtual craft span beyond the effective
        # scoring ellipse. Swept rotor contacts with bars still terminate a run.
        h = (gate.clearance + .29) * gate.right
        v = (.8 * gate.clearance + .29) * gate.up
        corners = [gate.centre - h - v, gate.centre + h - v,
                   gate.centre + h + v, gate.centre - h + v]
        for a, b in zip(corners, corners[1:] + corners[:1], strict=True):
            ET.SubElement(world, "geom", type="capsule", size=".04",
                          fromto=numbers([*a, *b]), rgba=".9 .45 .04 1")
    body = ET.parse(MAPS / "airframe.xml").getroot().find("body")
    body.set("pos", numbers(start))
    world.append(body)
    root.extend(ET.parse(MAPS / "propulsion.xml").getroot())
    return mujoco.MjModel.from_xml_string(ET.tostring(root, encoding="unicode"))


def wind_force(data, body, wind):
    # Difference between moving-air and still-air translational drag. The
    # Hummingbird plant already integrates the still-air hub/frame contribution.
    rotation = data.xmat[body].reshape(3, 3)
    velocity = rotation.T @ data.qvel[:3]
    body_wind = rotation.T @ wind
    relative = velocity - body_wind
    hub = data.userdata[:4].sum() * HUB_DRAG * body_wind
    frame = FRAME_DRAG * (np.linalg.norm(velocity) * velocity - np.linalg.norm(relative) * relative)
    return rotation @ (hub + frame)


def fly_route(course, route, preset, seed):
    cfg = PRESETS[preset]
    start, gates = route_gates(course, route)
    model = scene(start, gates)
    data = mujoco.MjData(model)
    vehicle = Hummingbird(model)
    body = vehicle.body
    random = np.random.default_rng(seed)
    data.qpos[1] += random.uniform(-.10, .10)
    hover = model.body_mass[body] * -model.opt.gravity[2]
    data.userdata[:4] = vehicle.target_speeds([hover, 0., 0., 0.])
    mujoco.mj_forward(model, data)

    # Matched spawn, gate-level guidance noise and time-dependent gust phases
    # across routes and treatments with the same seed.
    phases = random.uniform(0, 2 * np.pi, 2)
    aim = random.uniform(-1., 1., (len(gates), 2)) * cfg["rain_pct"] / 100
    targets = [g.centre + .85 * g.normal + .8 * (a[0] * g.right + a[1] * g.up)
               for g, a in zip(gates, aim, strict=True)]
    base_wind = np.array([-.6, .8, 0.]) * cfg["wind_ms"]
    speed, gain = BASELINE
    speed *= 1 - .22 * cfg["rain_pct"] / 100
    retained_speed = np.sqrt(1 - cfg["motor0_loss_pct"] / 100)
    events = []
    outcome = "timeout"
    end_time = None
    for _ in range(round(180 / DT)):
        i = len(events)
        gate = gates[i]
        desired = gain * (targets[i] - data.qpos[:3])
        desired *= min(1., speed / max(np.linalg.norm(desired), 1e-8))
        heading = gate.normal[:2] / np.linalg.norm(gate.normal[:2])
        motor = vehicle.target_speeds(command(model, data, body, desired, heading))
        motor[0] *= retained_speed
        if cfg["wind_ms"]:
            gust = 1 + .20 * np.sin(.83 * data.time + phases[0]) + .12 * np.sin(1.81 * data.time + phases[1])
            data.xfrc_applied[body, :3] = wind_force(data, body, base_wind * gate.exposure * gust)
        before = data.qpos[:3].copy()
        time_before = data.time
        collision = False
        for _ in range(round(DT / model.opt.timestep)):
            vehicle.step(data, motor)
            if data.ncon:
                collision = True
                break
        mujoco.mj_forward(model, data)
        if collision or data.ncon:
            outcome = "contact"
            break
        cross = gate.crossing(before, data.qpos[:3])
        if cross is None:
            continue
        fraction, radius = cross
        cross_time = time_before + fraction * (data.time - time_before)
        if radius > 1:
            outcome, end_time = "gate miss", cross_time
            break
        events.append(round(float(cross_time), 4))
        if len(events) == len(gates):
            outcome, end_time = "finish", cross_time
            break
    return dict(route=route, preset=preset, seed=seed, outcome=outcome,
                time_s=round(float(data.time if end_time is None else end_time), 4),
                gates_cleared=len(events), total_gates=len(gates), gate_times_s=events)


def execute(job):
    return fly_route(*job)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", nargs="+", default=["000", "111"])
    parser.add_argument("--presets", nargs="+", choices=PRESETS, default=list(PRESETS))
    parser.add_argument("--seed-start", type=int, default=0)
    parser.add_argument("--count", type=int, default=1, help="number of paired seeds")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--course-json", type=Path, help="pre-exported race-model.js COURSE")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.seed_start < 0 or args.count < 1 or args.workers < 1:
        parser.error("seed-start must be nonnegative and count/workers positive")
    course = load_course(args.course_json)
    for route in args.routes:
        route_gates(course, route)
    jobs = [(course, route, preset, seed)
            for seed in range(args.seed_start, args.seed_start + args.count)
            for preset in args.presets for route in args.routes]
    if args.workers == 1:
        rows = [execute(job) for job in jobs]
    else:
        with ProcessPoolExecutor(max_workers=min(len(jobs), args.workers)) as pool:
            rows = list(pool.map(execute, jobs))
    result = dict(vehicle_model="hummingbird_rotors_v1", course=course["name"],
                  geometry_sha256=hashlib.sha256(json.dumps(course, sort_keys=True).encode()).hexdigest(),
                  mujoco_version=mujoco.__version__, sim_timestep_s=.01,
                  baseline_speed_ms=BASELINE[0], control_interval_s=DT, presets=PRESETS, runs=rows)
    payload = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload)
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
