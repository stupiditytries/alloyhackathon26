"""Export a Ninja Warrior course as collidable OpenUSD geometry and run metadata."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile


Vector = tuple[float, float, float]


@dataclass(frozen=True)
class Platform:
    id: str
    center: Vector
    size: Vector
    yaw_degrees: float
    color: Vector
    pitch_degrees: float = 0.0
    roll_degrees: float = 0.0
    friction: float | None = None


@dataclass(frozen=True)
class Ball:
    id: str
    center: Vector
    radius: float
    mass: float
    velocity: Vector
    angular_velocity: Vector


@dataclass(frozen=True)
class SpringAxis:
    low: float
    high: float
    stiffness: float
    damping: float
    rest: float = 0.0


@dataclass(frozen=True)
class SprungBall(Ball):
    # Translation limits and compliance from humanoid/hard/course.py.
    springs: tuple[SpringAxis, ...] = (
        SpringAxis(-0.085, 0.085, 1700, 21),
        SpringAxis(-0.12, 0.12, 1200, 17),
        SpringAxis(-0.14, 0.09, 2200, 16, 0.035),
    )


@dataclass(frozen=True)
class Region:
    id: str
    center: Vector
    size: Vector


@dataclass(frozen=True)
class Course:
    id: str
    start: Vector
    heading_degrees: float
    fall_below_z: float
    surface_friction: float
    platforms: list[Platform]
    checkpoints: list[Region]
    finish: Region
    balls: tuple[Ball, ...] = ()


def object_value(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def identifier(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"{label} must be a valid USD prim name")
    return value


def number(value, label):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    return float(value)


def vector(value, label):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(f"{label} must contain three numbers")
    return tuple(number(component, label) for component in value)


def read_region(value, label):
    value = object_value(value, label)
    name = identifier(value.get("id"), f"{label} id")
    center = vector(value.get("center"), f"{name}.center")
    size = vector(value.get("size"), f"{name}.size")
    if min(size) <= 0:
        raise ValueError(f"{name}.size must be positive on every axis")
    return Region(name, center, size)


def read_platform(value):
    region = read_region(value, "platform")
    yaw = number(value.get("yaw_degrees", 0), f"{region.id}.yaw_degrees")
    color = vector(value.get("color", [0.25, 0.55, 0.65]), f"{region.id}.color")
    if min(color) < 0 or max(color) > 1:
        raise ValueError(f"{region.id}.color components must be between 0 and 1")
    pitch = number(value.get("pitch_degrees", 0), f"{region.id}.pitch_degrees")
    roll = number(value.get("roll_degrees", 0), f"{region.id}.roll_degrees")
    friction = value.get("friction")
    if friction is not None:
        friction = number(friction, f"{region.id}.friction")
        if friction < 0:
            raise ValueError(f"{region.id}.friction must be non-negative")
    return Platform(region.id, region.center, region.size, yaw, color, pitch, roll, friction)


def read_ball(value):
    value = object_value(value, "ball")
    ball_id = identifier(value.get("id"), "ball id")
    radius = number(value.get("radius"), f"{ball_id}.radius")
    mass = number(value.get("mass"), f"{ball_id}.mass")
    if min(radius, mass) <= 0:
        raise ValueError(f"{ball_id} radius and mass must be positive")
    return Ball(
        ball_id,
        vector(value.get("center"), f"{ball_id}.center"),
        radius,
        mass,
        vector(value.get("velocity", [0, 0, 0]), f"{ball_id}.velocity"),
        vector(value.get("angular_velocity", [0, 0, 0]), f"{ball_id}.angular_velocity"),
    )


def ensure_unique(items, label):
    names = {item.id for item in items}
    if len(names) != len(items):
        raise ValueError(f"{label} ids must be unique")


def read_course(path, friction_override=None):
    data = object_value(json.loads(path.read_text(encoding="utf-8")), "course")
    if not isinstance(data.get("platforms"), list) or not data["platforms"]:
        raise ValueError("the course must contain at least one platform")
    if not isinstance(data.get("checkpoints"), list):
        raise ValueError("checkpoints must be a list")
    if not isinstance(data.get("balls", []), list):
        raise ValueError("balls must be a list")

    platforms = [read_platform(item) for item in data["platforms"]]
    balls = tuple(read_ball(item) for item in data.get("balls", []))
    checkpoints = [read_region(item, "checkpoint") for item in data["checkpoints"]]
    finish = read_region(data.get("finish"), "finish")
    ensure_unique(platforms, "platform")
    ensure_unique(balls, "ball")
    ensure_unique([*checkpoints, finish], "checkpoint and finish")

    start = object_value(data.get("start"), "start")
    position = vector(start.get("position"), "start.position")
    fall_below_z = number(data.get("fall_below_z"), "fall_below_z")
    if fall_below_z >= position[2]:
        raise ValueError("fall_below_z must be below the start")

    friction = number(data.get("surface_friction"), "surface_friction")
    if friction_override is not None:
        friction = number(friction_override, "--friction")
    if friction < 0:
        raise ValueError("surface friction must be non-negative")

    return Course(
        identifier(data.get("id"), "course id"),
        position,
        number(start.get("heading_degrees", 0), "start.heading_degrees"),
        fall_below_z,
        friction,
        platforms,
        checkpoints,
        finish,
        balls,
    )


def usd_vector(values):
    return "(" + ", ".join(map(str, values)) + ")"


def render_platform(platform, material="Surface"):
    # Keep the original rotateZ op for flat legacy platforms.
    rotation_op = "rotateZ"
    rotation = f"double xformOp:rotateZ = {platform.yaw_degrees}"
    if platform.pitch_degrees or platform.roll_degrees:
        rotation_op = "rotateXYZ"
        angles = (platform.roll_degrees, platform.pitch_degrees, platform.yaw_degrees)
        rotation = f"double3 xformOp:rotateXYZ = {usd_vector(angles)}"
    return f'''        def Cube "{platform.id}" (
            prepend apiSchemas = ["PhysicsCollisionAPI", "MaterialBindingAPI"]
        )
        {{
            double size = 1
            float3[] extent = [(-0.5, -0.5, -0.5), (0.5, 0.5, 0.5)]
            double3 xformOp:translate = {usd_vector(platform.center)}
            {rotation}
            double3 xformOp:scale = {usd_vector(platform.size)}
            uniform token[] xformOpOrder = ["xformOp:translate", "xformOp:{rotation_op}", "xformOp:scale"]
            color3f[] primvars:displayColor = [{usd_vector(platform.color)}]
            rel material:binding:physics = </Course/Materials/{material}>
        }}'''


def render_ball(ball):
    extent = usd_vector((ball.radius,) * 3)
    negative_extent = usd_vector((-ball.radius,) * 3)
    material = "SprungBall" if isinstance(ball, SprungBall) else "Ball"
    return f'''        def Sphere "{ball.id}" (
            prepend apiSchemas = ["PhysicsCollisionAPI", "PhysicsRigidBodyAPI", "PhysicsMassAPI", "MaterialBindingAPI"]
        )
        {{
            double radius = {ball.radius}
            float3[] extent = [{negative_extent}, {extent}]
            double3 xformOp:translate = {usd_vector(ball.center)}
            uniform token[] xformOpOrder = ["xformOp:translate"]
            float physics:mass = {ball.mass}
            vector3f physics:velocity = {usd_vector(ball.velocity)}
            vector3f physics:angularVelocity = {usd_vector(ball.angular_velocity)}
            color3f[] primvars:displayColor = [(0.92, 0.27, 0.14)]
            rel material:binding:physics = </Course/Materials/{material}>
        }}'''


def render_spring_mount(ball):
    schemas = []
    properties = []
    for axis, spring in zip("XYZ", ball.springs):
        schemas.extend([f"PhysicsLimitAPI:trans{axis}", f"PhysicsDriveAPI:trans{axis}",
                        f"PhysicsLimitAPI:rot{axis}"])
        limit = f"limit:trans{axis}:physics"
        drive = f"drive:trans{axis}:physics"
        properties.extend([
            f"float {limit}:low = {spring.low}", f"float {limit}:high = {spring.high}",
            f"float {drive}:stiffness = {spring.stiffness}", f"float {drive}:damping = {spring.damping}",
            f"float {drive}:targetPosition = {spring.rest}",
            f"float limit:rot{axis}:physics:low = 1", f"float limit:rot{axis}:physics:high = -1",
        ])
    fields = "\n            ".join(properties)
    return f'''        def PhysicsJoint "{ball.id}_mount" (
            prepend apiSchemas = {json.dumps(schemas)}
        )
        {{
            rel physics:body1 = </Course/Geometry/{ball.id}>
            point3f physics:localPos0 = {usd_vector(ball.center)}
            {fields}
        }}'''


def render_material(name, friction, *, friction_combine=None, ball=False):
    schema = ', "PhysxMaterialAPI"' if friction_combine or ball else ""
    properties = ""
    if friction_combine:
        properties += f'\n            uniform token physxMaterial:frictionCombineMode = "{friction_combine}"'
    if ball:
        properties += '\n            float physics:restitution = 0.62'
        properties += '\n            uniform token physxMaterial:restitutionCombineMode = "max"'
    return f'''        def Material "{name}" (
            prepend apiSchemas = ["PhysicsMaterialAPI"{schema}]
        )
        {{
            float physics:staticFriction = {friction}
            float physics:dynamicFriction = {friction}{properties}
        }}'''


def render_scene(course):
    friction_values = sorted({p.friction for p in course.platforms if p.friction is not None})
    surface_names = {value: f"Traction_{i}" for i, value in enumerate(friction_values, 1)}
    materials = [render_material("Surface", course.surface_friction)]
    materials.extend(
        render_material(name, value, friction_combine="min" if value < course.surface_friction else "max")
        for value, name in surface_names.items()
    )
    if any(not isinstance(ball, SprungBall) for ball in course.balls):
        materials.append(render_material("Ball", 0.55, ball=True))
    if any(isinstance(ball, SprungBall) for ball in course.balls):
        materials.append(render_material("SprungBall", 1.0))
    material_text = "\n\n".join(materials)
    platforms = [render_platform(p, surface_names.get(p.friction, "Surface")) for p in course.platforms]
    mounts = [render_spring_mount(ball) for ball in course.balls if isinstance(ball, SprungBall)]
    geometry = "\n\n".join([*platforms, *(render_ball(ball) for ball in course.balls), *mounts])
    return f'''#usda 1.0
(
    defaultPrim = "Course"
    metersPerUnit = 1
    upAxis = "Z"
)

def Xform "Course"
{{
    def Scope "Materials"
    {{
{material_text}
    }}

    def Xform "Geometry"
    {{
{geometry}
    }}
}}
'''


def replace_file(path, content):
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        temporary_path.write_bytes(content)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def write_course(course, output, extra_metadata=None):
    if output.suffix != ".usda":
        raise ValueError("--out filename must end in .usda")
    metadata_path = output.with_suffix(".run.json")
    scene = render_scene(course).encode("utf-8")
    metadata = {
        **(extra_metadata or {}),
        "course_id": course.id,
        "scene": output.name,
        "scene_sha256": hashlib.sha256(scene).hexdigest(),
        "surface_friction": course.surface_friction,
        "start": {"position": course.start, "heading_degrees": course.heading_degrees},
        "checkpoints": [asdict(region) for region in course.checkpoints],
        "finish": asdict(course.finish),
        "fall_below_z": course.fall_below_z,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    replace_file(output, scene)
    replace_file(metadata_path, (json.dumps(metadata, indent=2) + "\n").encode("utf-8"))
    return metadata_path


def export_course(source, output, friction):
    if source.resolve() in {output.resolve(), output.with_suffix(".run.json").resolve()}:
        raise ValueError("output files must differ from the source file")
    return write_course(read_course(source, friction), output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="course JSON")
    parser.add_argument("--out", required=True, type=Path, help="output .usda file")
    parser.add_argument("--friction", type=float, help="override the course surface coefficient")
    args = parser.parse_args()
    try:
        metadata_path = export_course(args.source, args.out, args.friction)
    except (OSError, ValueError, OverflowError) as error:
        parser.error(str(error))
    print(f"{args.out}\n{metadata_path}")


if __name__ == "__main__":
    main()
