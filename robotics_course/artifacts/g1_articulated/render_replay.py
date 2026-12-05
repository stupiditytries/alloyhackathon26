"""Render a 50 Hz reset reproduction with the native MuJoCo model and Unitree meshes."""

import argparse
from bisect import bisect_right
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import mujoco as mj
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from map_trial import MapTrial

WIDTH, HEIGHT, FPS = 960, 540, 25
TITLES = {"first_footing": "First Footing", "orchard_switch": "Orchard Switch"}
INK = "#f3f6f8"
MUTED = "#b9cedc"
TINT = "#76e2bd"


def scene_colors(scene):
    records = re.findall(
        r'def (?:Cube|Sphere) "([^"]+)"[^{}]*\{[^{}]*'
        r'primvars:displayColor = \[\(([^)]*)\)\]', scene.read_text()
    )
    return {name: tuple(float(c) for c in values.split(",")) for name, values in records}


def set_visuals(robot, metadata, colors):
    model = robot.model
    terrain = set(robot.platforms)
    for geom_id, name in robot.platforms.items():
        model.geom_rgba[geom_id] = (*colors[name], 1)
    for obstacle in metadata["geometry"]["balls"]:
        body = model.body(obstacle["id"]).id
        geom_id = int(model.body_geomadr[body])
        model.geom_rgba[geom_id] = (*colors[obstacle["id"]], 1)
        terrain.add(geom_id)
    # Show vendor mesh geometry and hide the small collision-only foot probes.
    for geom_id in range(model.ngeom):
        if geom_id not in terrain and model.geom_type[geom_id] != mj.mjtGeom.mjGEOM_MESH:
            model.geom_group[geom_id] = 5
    option = mj.MjvOption()
    option.geomgroup[5] = 0
    return option


class Labels:
    def __init__(self, metadata, colors, report):
        self.title = TITLES[report["course_id"]]
        self.stage = report["actual_route_contacts"]
        self.visited = [stage["gate_frame"] for stage in self.stage]
        self.contacts = set(name for stage in self.stage for name in stage["lane_contact_windows_frames"])
        platform_ids = [platform["id"] for platform in metadata["geometry"]["platforms"]]
        self.receipts = [platform_id in self.contacts for platform_id in platform_ids]
        self.large = ImageFont.load_default(size=27)
        self.small = ImageFont.load_default(size=15)
        self.mini = ImageFont.load_default(size=12)
        self.map = self.plan_map(metadata, colors)
        self.labels = [f"{row['route_id'][4:].replace('_', ' ').title()}" for row in self.stage]
        self.duration = report["verified"]["elapsed_s"]

    def plan_map(self, metadata, colors):
        platforms = [p for p in metadata["geometry"]["platforms"] if p["id"] != "catch_floor"]
        self.xmin = min(p["center"][0] - p["size"][0] / 2 for p in platforms)
        xmax = max(p["center"][0] + p["size"][0] / 2 for p in platforms)
        self.map_scale = 221 / (xmax - self.xmin)
        plan = Image.new("RGBA", (250, 95))
        draw = ImageDraw.Draw(plan)
        draw.rounded_rectangle((0, 0, 249, 94), 8, fill=(12, 24, 34, 225))
        draw.text((13, 10), "COURSE OVERVIEW", font=self.mini, fill=MUTED)
        for p in platforms:
            px, py = self.map_point(p["center"][:2])
            w, h = (dimension * self.map_scale / 2 for dimension in p["size"][:2])
            rgb = colors[p["id"]]
            opacity = 230 if p["id"] in self.contacts or p["id"] in {"start", "finish"} else 123
            draw.rectangle((px-w, py-h, px+w, py+h),
                           fill=(*tuple(int(v * 255) for v in rgb), opacity))
        return plan

    def map_point(self, xy):
        return 13 + (xy[0] - self.xmin) * self.map_scale, 57 - xy[1] * self.map_scale

    def composite(self, rgb, frame, seconds, pose, ground_rows):
        layer = Image.new("RGBA", (WIDTH, HEIGHT))
        draw = ImageDraw.Draw(layer)
        draw.rounded_rectangle((20, 18, 312, 93), 8, fill=(12, 24, 34, 233))
        draw.text((34, 24), self.title, font=self.large, fill=INK)
        draw.text((36, 63), "UNITREE G1  /  LOCAL RESET REPRODUCTION", font=self.mini, fill=MUTED)
        plan = self.map.copy()
        px, py = self.map_point(pose[:2])
        ImageDraw.Draw(plan).ellipse((px-4, py-4, px+4, py+4), fill=INK, outline="#293d46")
        layer.alpha_composite(plan, (WIDTH - 270, 18))

        gate = bisect_right(self.visited, frame)
        done = gate == len(self.stage)
        label = "Finish verified" if done else self.labels[gate]
        contact = any(hit and lane for hit, lane in zip(ground_rows, self.receipts))
        draw.rounded_rectangle((20, HEIGHT-68, WIDTH-20, HEIGHT-18), 8, fill=(12, 24, 34, 233))
        draw.text((35, HEIGHT-57), f"{seconds:06.2f} s", font=self.small, fill=INK)
        draw.text((125, HEIGHT-57), label, font=self.small, fill=TINT if done else INK)
        draw.text((650, HEIGHT-57), "Lane contact" if contact and not done else "",
                  font=self.small, fill=TINT)
        draw.text((WIDTH-37, HEIGHT-57), f"{gate}/{len(self.stage)} gates verified",
                  font=self.small, fill=TINT if done else MUTED, anchor="ra")
        draw.rounded_rectangle((35, HEIGHT-33, WIDTH-35, HEIGHT-30), 1, fill="#36505c")
        progress = 35 + (WIDTH - 70) * seconds / self.duration
        if seconds > 0:
            draw.rounded_rectangle((35, HEIGHT-33, progress, HEIGHT-30), 1, fill=TINT)
        return Image.alpha_composite(Image.fromarray(rgb).convert("RGBA"), layer).convert("RGB")


def render(course, capture_dir, output, preview, preview_seconds):
    scene = Path("maps") / f"{course}.usda"
    metadata = json.loads(scene.with_suffix(".run.json").read_text())
    report = json.loads((capture_dir / f"{course}.json").read_text())
    checksums = (sha256(scene.read_bytes()).hexdigest(), metadata["scene_sha256"], report["scene_sha256"])
    if len(set(checksums)) != 1:
        raise ValueError("Render scene differs from the recorded scene")
    with np.load(capture_dir / f"{course}.npz") as data:
        qpos, qvel, time_s, ground_rows = (data[name] for name in (
            "qpos", "qvel", "time_s", "foot_platform_contacts"
        ))
    robot = MapTrial(metadata)
    colors = scene_colors(scene)
    option = set_visuals(robot, metadata, colors)
    labels = Labels(metadata, colors, report)
    camera = mj.MjvCamera()
    camera.type = mj.mjtCamera.mjCAMERA_FREE
    camera.distance = 4.05
    camera.azimuth = 116
    camera.elevation = -16
    stride = round(1 / (FPS * report["controller_dt_s"]))
    frames = range(0, len(qpos), stride)
    if frames[-1] != len(qpos) - 1:
        frames = [*frames, len(qpos) - 1]
    with mj.Renderer(robot.model, height=HEIGHT, width=WIDTH) as renderer:
        def image_at(frame):
            pose = qpos[frame]
            robot.data.qpos[:] = pose
            robot.data.qvel[:] = qvel[frame]
            robot.data.time = time_s[frame]
            mj.mj_forward(robot.model, robot.data)
            camera.lookat[:] = (pose[0] + 0.54, pose[1], pose[2] + 0.03)
            renderer.update_scene(robot.data, camera=camera, scene_option=option)
            return labels.composite(renderer.render(), frame, time_s[frame], pose, ground_rows[frame])

        if preview:
            image_at(round(preview_seconds / report["controller_dt_s"])).save(output)
            return

        with tempfile.TemporaryDirectory(dir=output.parent) as temp:
            pending = Path(temp) / output.name
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
                "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-",
                "-c:v", "libx264", "-crf", "21", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", str(pending),
            ]
            with subprocess.Popen(cmd, stdin=subprocess.PIPE) as ffmpeg:
                for n, frame in enumerate(frames):
                    image = image_at(frame)
                    frame_bytes = image.tobytes()
                    ffmpeg.stdin.write(frame_bytes)
                    if n and n % (FPS * 15) == 0:
                        print(f"{course} {time_s[frame]:.0f}/{time_s[-1]:.2f} s rendered", flush=True)
                for _ in range(FPS):
                    ffmpeg.stdin.write(frame_bytes)
                ffmpeg.stdin.close()
                if ffmpeg.wait():
                    sys.exit("ffmpeg failed")
            pending.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("course_id", choices=TITLES)
    parser.add_argument("capture_dir", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--preview", type=float, help="Render only this simulation second to PNG")
    args = parser.parse_args()
    render(args.course_id, args.capture_dir, args.output, args.preview is not None, args.preview)
