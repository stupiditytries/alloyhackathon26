"""Render the verified MuJoCo trace as an annotated H.264 video."""
from artifact_paths import DATA, VIDEOS

import argparse
import json
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from course import DT, PADS, RADIUS, Course
from oss2 import verify

WIDTH, HEIGHT = 960, 540
COLORS = ["#4697ec", "#43d0bf", "#fa985c", "#7cd995"]


def project(x, y, z):
    return (140 + 210 * x + 75 * y, 418 - 32 * x + 68 * y - 165 * z)


def label(draw, text, x, y, size, fill="#e9f4ff"):
    draw.text((x, y), text, font=ImageFont.load_default(size=size), fill=fill)


def render(trace, idx):
    frame = trace["frames"][idx]
    image = Image.new("RGB", (WIDTH, HEIGHT), "#081827")
    draw = ImageDraw.Draw(image)
    for x in np.arange(-0.7, 4.4, .25):
        draw.line([project(x, -1.65, 0), project(x, 1.65, 0)], fill="#193246")
    for y in np.arange(-1.65, 1.68, .25):
        draw.line([project(-.7, y, 0), project(4.2, y, 0)], fill="#193246")
    for i, pad in enumerate(PADS):
        x, y = pad["center"]
        w, d = (size / 2 for size in pad["size"])
        corners = [(x-w, y-d), (x+w, y-d), (x+w, y+d), (x-w, y+d)]
        top = [project(*p, pad["top"]) for p in corners]
        bottom = [project(*p, 0) for p in corners]
        draw.polygon([top[1], top[2], bottom[2], bottom[1]], fill="#294a62")
        draw.polygon([top[2], top[3], bottom[3], bottom[2]], fill="#203a52")
        draw.polygon(top, fill=COLORS[i], outline="#def6ff")
        tx, ty = project(x, y, 0)
        label(draw, ["START", "LEFT STEP", "RIGHT STEP", "FINISH"][i], tx-32, ty+26, 13)

    trail = [project(*step["xyz"]) for step in trace["frames"][max(0, idx-40):idx+1]]
    if len(trail) > 1:
        draw.line(trail, fill="#ffd475", width=3)
    x, y, z = frame["xyz"]
    foot_x, foot_y = project(x, y, z)
    head_x, head_y = project(x, y, z + .27)
    draw.line([(foot_x, foot_y), (head_x, head_y)], width=12, fill="#d2e8ee")
    draw.ellipse((head_x-12, head_y-12, head_x+12, head_y+12), fill="#edfaff", outline="#081827")
    radius = RADIUS * 110
    draw.ellipse((foot_x-radius, foot_y-radius, foot_x+radius, foot_y+radius), fill="#ffd475")
    label(draw, "Ninja Steps", 40, 30, 38)
    label(draw, "OSS2 robotics  /  MuJoCo replay", 42, 84, 18, "#8eafc8")
    label(draw, f"{(idx+1)*DT:.2f} s    |    {frame['stage']} / 3 obstacles", 42, 465, 22)
    label(draw, f"Scripted baseline  {trace['baseline_frames']*DT:.2f} s", 615, 469, 18, "#8eafc8")
    draw.rounded_rectangle((42, 511, 918, 517), 3, fill="#244157")
    draw.rounded_rectangle((42, 511, 42+876*(idx+1)/len(trace["frames"]), 517), 3, fill="#ffd475")
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, default=DATA / "ninja_steps.json")
    parser.add_argument("--output", type=Path, default=VIDEOS / "01_ninja_steps.mp4")
    args = parser.parse_args()
    trace = json.loads(args.replay.read_text())
    sim = Course()
    if trace["model_sha256"] != sim.fingerprint:
        raise ValueError("video replay model fingerprint differs")
    frames, milestones, digest = verify(sim, [frame["control"] for frame in trace["frames"]])
    if milestones != trace["milestones"] or digest != trace["final_state_sha256"]:
        raise ValueError("video replay verification failed")
    trace["frames"] = frames
    writer = imageio_ffmpeg.write_frames(str(args.output), (WIDTH, HEIGHT), fps=round(1/DT),
                                         codec="libx264", macro_block_size=2,
                                         output_params=["-movflags", "+faststart"])
    writer.send(None)
    try:
        for idx in range(len(frames)):
            writer.send(render(trace, idx).tobytes())
        hold = render(trace, len(frames) - 1).tobytes()
        for _ in range(45):
            writer.send(hold)
    finally:
        writer.close()


if __name__ == "__main__":
    main()
