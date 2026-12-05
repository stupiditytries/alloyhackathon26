"""Flat winding and banked-tile courses on the free-base G1 runtime."""

from dataclasses import dataclass, replace
import json
import math
from pathlib import Path

from ..facets import RobotFacets
from ..sim import Humanoid

ATLAS = json.loads(Path(__file__).with_name("atlas.json").read_text())


def course_atlas(name, tilt_degrees=None, *, tile_gap=None):
    """Resolve the authored course into top-face geometry and ordered gate markers."""
    if name not in ATLAS:
        raise ValueError(f"unknown practice course {name!r}; choose {', '.join(ATLAS)}")
    if tilt_degrees is not None and (name != "tilted" or not 0 <= tilt_degrees <= 45):
        raise ValueError("tilt_degrees must be between 0 and 45 on the tilted course")
    if tile_gap is not None and (name != "tilted" or not math.isfinite(tile_gap) or tile_gap < 0):
        raise ValueError("tile_gap must be a finite nonnegative distance on the tilted course")
    authored = ATLAS[name]
    top = authored["start_height"]
    surfaces, stages = [], []

    def add_surface(id_, center, size, marker=None, yaw=0., roll=0., friction=.9):
        xyz = (*center, top)
        surfaces.append({"id":id_,"center":xyz,"size":(*size, .16),
                         "yaw_degrees":yaw,"roll_degrees":roll,"friction":friction})
        if marker is not None:
            stages.append({"id":id_,"surface":id_,"gate_x":marker[0],"target_y":center[1],
                           "target_top":top,"yaw_degrees":yaw,"roll_degrees":roll,
                           "center":xyz,"marker":(*marker, top)})

    launch = authored["launch"]
    add_surface("launch", **launch)
    if name == "winding":
        path = authored["path"]
        for i, ((x0, y0), (x1, y1)) in enumerate(zip(path["points"], path["points"][1:]), 1):
            dx, dy = x1-x0, y1-y0
            yaw = math.degrees(math.atan2(dy, dx))
            add_surface(f"bend_{i}", ((x0+x1)/2, (y0+y1)/2),
                        (math.hypot(dx, dy)+path["seam_overlap"], path["width"]),
                        marker=(x0+.25*dx, y0+.25*dy), yaw=yaw)
    else:
        tiles = authored["tiles"]
        size = tiles["size"]
        previous_edge = launch["center"][0] + launch["size"][0]/2
        for i, ((x, y), roll) in enumerate(zip(tiles["centers"], tiles["roll_degrees"], strict=True), 1):
            if tilt_degrees is not None:
                roll = math.copysign(tilt_degrees, roll)
            if tile_gap is not None:
                x = previous_edge + tile_gap + size[0]/2
                previous_edge = x + size[0]/2
            add_surface(f"tile_{i}", (x, y), size, marker=(x-size[0]/2+.22, y),
                        roll=roll, friction=tiles["friction"])

    finish = authored["finish"]
    x, y = finish["center"]
    if tile_gap is not None:
        x = previous_edge + tile_gap + finish["size"][0]/2
    add_surface("finish", (x, y), finish["size"], marker=(x-finish["size"][0]/2+.30, y))
    resolved = {"profile":name, "start_height":top, "tilt_degrees":tilt_degrees,
                "surfaces":surfaces, "stages":stages}
    if tile_gap is not None:
        resolved["tile_gap"] = tile_gap
    return resolved


def terrain_xml(atlas):
    obstacles = ['<geom name="pit" type="plane" size="12 7 .1" rgba=".055 .095 .14 1"/>']
    for surface in atlas["surfaces"]:
        yaw = math.radians(surface["yaw_degrees"])
        roll = math.radians(surface["roll_degrees"])
        cy, sy = math.cos(yaw/2), math.sin(yaw/2)
        cr, sr = math.cos(roll/2), math.sin(roll/2)
        quaternion = (cy*cr, cy*sr, sy*sr, sy*cr)
        normal = (math.sin(yaw)*math.sin(roll), -math.cos(yaw)*math.sin(roll), math.cos(roll))
        size = tuple(s/2 for s in surface["size"])
        center = tuple(c-size[2]*n for c,n in zip(surface["center"], normal, strict=True))
        color = ".22 .58 .71 1" if surface["id"] != "finish" else ".24 .68 .40 1"
        obstacles.append(
            f'<geom name="{surface["id"]}" type="box" pos="{" ".join(map(str,center))}" '
            f'quat="{" ".join(map(str,quaternion))}" size="{" ".join(map(str,size))}" '
            f'friction="{surface["friction"]} .012 .001" rgba="{color}"/>'
        )
    return "".join(obstacles)


@dataclass(frozen=True)
class State:
    xyz: tuple
    velocity: tuple
    stage: int
    support: int
    stance: int
    yaw: float
    pitch: float
    fallen: bool
    intended_contact: bool
    robot: object = None


class PracticeCourse(Humanoid):
    """Each gate requires ordered foot contact on its distinct collidable surface."""

    overlay_limit = .62
    minimum_z = .73
    minimum_upright = .68
    start_x = 0.

    def __init__(self, name, tilt_degrees=None, use_robot_facets=False, *, tile_gap=None):
        self.atlas = course_atlas(name, tilt_degrees, tile_gap=tile_gap)
        self.stages = self.atlas["stages"]
        super().__init__(terrain_xml(self.atlas))
        self.pit = self.model.geom("pit").id
        self.robot_bodies = set(range(1, self.model.nbody))
        self.foot_mask = {self.model.body(f"{side}_ankle_roll_link").id:1<<i
                          for i,side in enumerate(("left", "right"))}
        self.supports = {self.model.geom(surface["id"]).id:i
                         for i,surface in enumerate(self.atlas["surfaces"])}
        self.stage_mask = [1<<self.supports[self.model.geom(stage["surface"]).id]
                           for stage in self.stages]
        self.robot_facets = RobotFacets(self) if use_robot_facets else None
        self.reset()

    def reset(self):
        super().reset(self.atlas["start_height"])
        self.stage = self.dwell = 0
        self.fallen = False

    def read(self):
        x, y, z, w, qx, qy, qz = self.data.qpos[:7]
        yaw = math.atan2(2*(w*qz+qx*qy), 1-2*(qy*qy+qz*qz))
        pitch = math.asin(max(-1., min(1., 2*(w*qy-qz*qx))))
        fallen = self.fallen or bool(1-2*(qx*qx+qy*qy) < self.minimum_upright or z < self.minimum_z)
        support = stance = 0
        support_contacts = []
        for contact in self.data.contact:
            a, b = map(int, contact.geom)
            if self.model.geom_bodyid[a] != 0:
                a, b = b, a
            body = self.model.geom_bodyid[b]
            if self.model.geom_bodyid[a] != 0 or body == 0:
                continue
            platform = self.supports.get(a)
            if a == self.pit:
                fallen = True
            if self.robot_facets and (platform is not None or a == self.pit):
                support_contacts.append((a,body,contact.pos.copy()))
            if platform is not None:
                foot = self.foot_mask.get(body, 0)
                if foot:
                    stance |= foot
                    support |= 1<<platform
                else:
                    fallen = True
        expected = self.stage < len(self.stages) and bool(support & self.stage_mask[self.stage])
        state = State(tuple(float(v) for v in (x,y,z)), tuple(float(v) for v in self.data.qvel[:3]),
                      self.stage,support,stance,yaw,pitch,fallen,expected)
        if self.robot_facets:
            return replace(state, robot=self.robot_facets.observe(self,state,support_contacts))
        return state

    def step(self, command):
        self.advance(command)
        state = self.read()
        self.fallen = state.fallen
        if state.fallen or self.stage == len(self.stages):
            return state
        landed = state.intended_contact and state.xyz[0] >= self.stages[self.stage]["gate_x"]
        if self.stage == len(self.stages)-1:
            settled = landed and math.hypot(*state.velocity[:2]) < .17
            self.dwell = self.dwell+1 if settled else 0
            landed = self.dwell >= 12
        if landed:
            self.stage += 1
            return self.read()
        return state

    def snapshot(self):
        return super().snapshot(), self.stage, self.dwell, self.fallen

    def restore(self, snapshot):
        physics, self.stage, self.dwell, self.fallen = snapshot
        super().restore(physics)
