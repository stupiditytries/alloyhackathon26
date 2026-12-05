import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco as mj
import numpy as np

from course_maker.wind import acceleration_at
from robotics_course.humanoid.sim import DT, Humanoid


def vector(values):
    return " ".join(str(value) for value in values)


def terrain(metadata):
    world = ET.Element("worldbody")
    for platform in metadata["geometry"]["platforms"]:
        friction = platform["friction"]
        if friction is None:
            friction = metadata["surface_friction"]
        priority = (
            metadata.get("_default_contact_priority", 0)
            if platform["friction"] is None
            else 0
        )
        ET.SubElement(
            world,
            "geom",
            name=platform["id"],
            type="box",
            priority=str(metadata.get("surface_contact_priorities", {}).get(platform["id"], priority)),
            pos=vector(platform["center"]),
            size=vector(size / 2 for size in platform["size"]),
            euler=vector(
                math.radians(platform[axis + "_degrees"])
                for axis in ("roll", "pitch", "yaw")
            ),
            friction=f"{friction} .01 .001",
        )
    for ball in metadata["geometry"]["balls"]:
        body = ET.SubElement(world, "body", name=ball["id"], pos=vector(ball["center"]))
        surface = {"friction": ".55 .01 .001"}
        if "springs" in ball:
            for axis, spring in zip(("1 0 0", "0 1 0", "0 0 1"), ball["springs"], strict=True):
                ET.SubElement(body, "joint", type="slide", axis=axis, limited="true",
                              range=vector((spring["low"], spring["high"])),
                              stiffness=str(spring["stiffness"]), damping=str(spring["damping"]),
                              springref=str(spring["rest"]))
            surface = {"name": ball["id"], "friction": "1 .012 .001", "solref": ".018 .48",
                       "rgba": ".91 .12 .16 1"}
        else:
            ET.SubElement(body, "freejoint")
        ET.SubElement(
            body,
            "geom",
            type="sphere",
            size=str(ball["radius"]),
            mass=str(ball["mass"]),
            **surface,
        )
    return "".join(ET.tostring(child, encoding="unicode") for child in world)


class MapTrial(Humanoid):
    def __init__(self, metadata):
        self.metadata = metadata
        super().__init__(terrain(metadata))
        self.torso = self.model.body("torso_link").id
        self.mass = self.model.body_subtreemass[self.model.body("pelvis").id]
        self.platforms = {
            self.model.geom(p["id"]).id: p["id"]
            for p in metadata["geometry"]["platforms"]
        }
        for ball in metadata["geometry"]["balls"]:
            if "springs" in ball:
                self.platforms[self.model.geom(ball["id"]).id] = ball["id"]

    def begin(self):
        x, y, z = self.metadata["start"]["position"]
        self.reset(z)
        self.data.qpos[:2] = [x, y]
        for ball in self.metadata["geometry"]["balls"]:
            if "springs" in ball:
                continue  # reset() already zeroed the three compliant translation joints.
            body = self.model.body(ball["id"]).id
            joint = self.model.body_jntadr[body]
            start = self.model.jnt_dofadr[joint]
            self.data.qvel[start : start + 3] = ball["velocity"]
            self.data.qvel[start + 3 : start + 6] = np.radians(ball["angular_velocity"])
        mj.mj_forward(self.model, self.data)

    def advance_obstacles(self):
        self.data.xfrc_applied[self.torso, :3] = self.mass * np.asarray(
            acceleration_at(
                self.metadata["wind_zones"], self.data.xpos[self.torso], self.data.time
            )
        )

    def grounds(self):
        supported = set()
        for contact in self.data.contact:
            for terrain_geom, robot_geom in (
                (contact.geom1, contact.geom2),
                (contact.geom2, contact.geom1),
            ):
                if (
                    terrain_geom in self.platforms
                    and self.model.geom_bodyid[robot_geom] in self.foot_bodies
                ):
                    supported.add(self.platforms[terrain_geom])
        return supported


def select_routes(metadata, choices):
    options = defaultdict(list)
    for route in metadata["route_graph"]["routes"]:
        options[route["from"]].append(route)
    routes = []
    node = "start"
    while node != "finish":
        candidates = options[node]
        if choices:
            required = choices[len(routes)]
            route = next(r for r in candidates if r["choice"][0] == required)
        else:
            route = min(candidates, key=lambda r: max(r["gap_lengths_m"], default=0.0))
        node = route["to"]
        routes.append(route)
    return routes


def replay(metadata, choices, speed, wind_gain, observe=None):
    routes = select_routes(metadata, choices)
    robot = MapTrial(metadata)
    robot.begin()
    nodes = {node["id"]: node for node in metadata["route_graph"]["nodes"]}
    gates = []
    target_points = []
    for route in routes:
        entry_node = nodes[route["from"]]
        target_points.append((entry_node["center"][0], route["entry"][1], None, ()))
        exit_node = nodes[route["to"]]
        target_points.append((exit_node["center"][0], route["exit"][1], exit_node,
                              route.get("required_contact_order", ())))
    frames = 0
    if observe:
        observe(frames, robot, gates)
    for target_x, target_y, gate, required_contacts in target_points:
        contact_index = 0
        for _ in range(2500):
            x, y, z, w, qx, qy, qz = robot.data.qpos[:7]
            yaw = math.atan2(2 * (w * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
            upright = 1 - 2 * (qx * qx + qy * qy)
            if z < metadata["fall_below_z"] or upright < 0.7:
                return gates, frames, [x, y, z], "fall"
            dx, dy = target_x - x, target_y - y
            if contact_index < len(required_contacts) and required_contacts[contact_index] in robot.grounds():
                contact_index += 1
            if gate is None and abs(dx) < 0.27 and abs(dy) < 0.14:
                break
            if (
                gate
                and abs(dx) < 0.39
                and abs(dy) < 0.33
                and gate["id"] in robot.grounds()
            ):
                if contact_index < len(required_contacts):
                    return gates, frames, [x, y, z], "missed route contact"
                gates.append(gate["id"])
                break
            forward = np.clip(dx * 1.8, -0.22, speed)
            accel = acceleration_at(metadata["wind_zones"], (x, y, z), robot.data.time)
            lateral = np.clip(dy * 3.2 - wind_gain * accel[1], -0.4, 0.4)
            vx = math.cos(yaw) * forward + math.sin(yaw) * lateral
            vy = -math.sin(yaw) * forward + math.cos(yaw) * lateral
            robot.advance(
                (float(vx), float(vy), float(np.clip(-2.5 * yaw, -0.26, 0.26)))
            )
            frames += 1
            if observe and frames % 5 == 0:
                observe(frames, robot, gates)
        else:
            return gates, frames, list(robot.data.qpos[:3]), "checkpoint timeout"
    return gates, frames, list(robot.data.qpos[:3]), "finished"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--route", default="")
    parser.add_argument("--speed", type=float, default=0.78)
    parser.add_argument("--wind-gain", type=float, default=0.85)
    args = parser.parse_args()
    metadata = json.loads(args.path.read_text())
    gates, frames, position, outcome = replay(
        metadata, args.route.lower(), args.speed, args.wind_gain
    )
    print(
        json.dumps(
            dict(
                map=metadata["course_id"],
                scene_sha256=metadata["scene_sha256"],
                outcome=outcome,
                gates=gates,
                frames=frames,
                sim_time_s=frames * DT,
                final_xyz=position,
            )
        )
    )
