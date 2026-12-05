"""Render a fixed Warp practice replay from recorded poses without stepping physics."""

import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

os.environ.setdefault("MUJOCO_GL", "osmesa")

import imageio_ffmpeg
import mujoco as mj
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..sim import DT
from .course import PracticeCourse

FPS = 25
STRIDE = round(1 / (FPS * DT))
SIZE = (768, 432)


def video_samples(replay, course):
    """Select the real-time sampling lattice and retain an odd terminal tick."""
    if replay.get("verified") is not True or not replay.get("backend", "").startswith("warp:"):
        raise ValueError("expected a verified Warp replay with recorded poses")
    if replay.get("control_hz") != round(1 / DT):
        raise ValueError("replay control frequency differs from the G1 runtime")
    if replay.get("atlas") != json.loads(json.dumps(course.atlas)):
        raise ValueError("replay atlas differs from the requested course geometry")
    poses = replay["poses"]
    ticks = [sample["frame"] for sample in poses]
    terminal = replay["end_frame"]
    if not ticks or ticks[0] != 0 or ticks[-1] != terminal or sorted(set(ticks)) != ticks:
        raise ValueError("pose samples must be ordered from reset to the exact terminal frame")
    gates = replay["gate_frames"]
    if (sorted(set(gates)) != gates or any(not 0 < gate <= terminal for gate in gates)
            or len(gates) != replay["gate"] or len(gates) > len(course.stages)):
        raise ValueError("invalid replay gate history")
    if replay["finished"] != (len(gates) == len(course.stages)) or (replay["finished"] and replay["fell"]):
        raise ValueError("replay outcome disagrees with its gate history")
    by_tick = {}
    for sample in poses:
        tick = sample["frame"]
        pose = np.asarray(sample["qpos"], dtype=float)
        expected_stage = sum(gate <= tick for gate in gates)
        if pose.shape != (course.model.nq,) or not np.isfinite(pose).all():
            raise ValueError(f"invalid robot pose at frame {tick}")
        if sample["stage"] != expected_stage or sample["fallen"] != (replay["fell"] and tick == terminal):
            raise ValueError(f"pose status disagrees with replay at frame {tick}")
        by_tick[tick] = (pose, expected_stage, sample["fallen"])
    required = list(range(0, terminal + 1, STRIDE))
    if required[-1] != terminal:
        required.append(terminal)
    missing = [tick for tick in required if tick not in by_tick]
    if missing:
        raise ValueError(f"missing real-time pose at frame {missing[0]}; replay with sample_every={STRIDE}")
    return [(tick, *by_tick[tick]) for tick in required]


def render_video(replay, course, output):
    samples = video_samples(replay, course)
    width, height = SIZE
    camera = mj.MjvCamera()
    camera.type = mj.mjtCamera.mjCAMERA_FREE
    camera.azimuth, camera.elevation, camera.distance = 110, -29, 3.25
    title = "Winding thin path" if course.atlas["profile"] == "winding" else "Alternating tilted tiles"
    if course.atlas["profile"] == "tilted":
        tilt = course.atlas["tilt_degrees"]
        title += " · progressive" if tilt is None else f" · ±{tilt:g}°"
        if "tile_gap" in course.atlas:
            title += f" · {course.atlas['tile_gap'] * 100:g} cm gaps"
    heading = ImageFont.load_default(size=23)
    label = ImageFont.load_default(size=15)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp, mj.Renderer(course.model, height=height, width=width) as renderer:
        pending = Path(tmp) / "practice.mp4"
        writer = imageio_ffmpeg.write_frames(
            str(pending), SIZE, fps=FPS, codec="libx264", quality=7,
            pix_fmt_out="yuv420p", macro_block_size=2, output_params=["-movflags", "+faststart"],
        )
        writer.send(None)
        centerline_y = samples[0][1][1]
        try:
            for tick, pose, stage, fallen in samples:
                course.data.qpos[:] = pose
                course.data.time = tick * DT
                mj.mj_forward(course.model, course.data)
                x, y, _ = pose[:3]
                centerline_y += .32 * (y - centerline_y)
                camera.lookat[:] = (x + .50, centerline_y, .89)
                renderer.update_scene(course.data, camera=camera)
                renderer.scene.flags[mj.mjtRndFlag.mjRND_SHADOW] = False
                image = Image.fromarray(renderer.render())
                draw = ImageDraw.Draw(image)
                title_width = int(draw.textlength(title, font=heading))
                draw.rounded_rectangle((width-title_width-38, 14, width-14, 58), 7, fill="#102030")
                draw.text((width-26, 23), title, anchor="rt", font=heading, fill="#f6fbff")
                status = ("Fell" if fallen else "Settled finish" if stage == len(course.stages)
                          else "Replay ended" if tick == samples[-1][0] else "Warp replay")
                draw.rounded_rectangle((14, height-45, width-14, height-14), 7, fill="#102030")
                draw.text((26, height-39), f"{tick*DT:05.2f} s  |  {status}", font=label, fill="#f6fbff")
                draw.text((width-28, height-39), f"{stage} / {len(course.stages)} gates",
                          anchor="rt", font=label, fill="#8adbcf")
                writer.send(image.tobytes())
        finally:
            writer.close()
        subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-xerror", "-i", str(pending),
             "-map", "0:v:0", "-f", "null", "-"],
            check=True,
        )
        pending.replace(output)
    return len(samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--course", choices=("winding", "tilted"), required=True)
    parser.add_argument("--tilt-degrees", type=float)
    parser.add_argument("--gap", type=float, help="Override the tile gap declared in the replay atlas.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    replay = json.loads(args.replay.read_text())
    gap = replay["atlas"].get("tile_gap") if args.gap is None else args.gap
    course = PracticeCourse(args.course, args.tilt_degrees, tile_gap=gap)
    frames = render_video(replay, course, args.output)
    print(f"Decoded {frames} frames at {FPS} fps: {args.output}")


if __name__ == "__main__":
    main()
