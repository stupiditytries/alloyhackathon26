"""Render the verified G1 trajectory using the vendor meshes in MuJoCo."""
from ..artifact_paths import DATA, VIDEOS

import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("MUJOCO_GL", "osmesa")

import imageio_ffmpeg
import mujoco as mj
from PIL import Image, ImageDraw, ImageFont

from .course import STAGES, Course
from .run import fingerprint, verify
from .sim import DT

WIDTH, HEIGHT = 960, 540
FPS = 25
STRIDE = round(1/(FPS*DT))


def annotate(rgb, frame, state, total, stages, title):
    image = Image.fromarray(rgb).convert("RGBA")
    overlay = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle((25, 24, 363, 111), 9, fill=(8, 20, 33, 225))
    draw.text((42, 34), title, fill="white", font=ImageFont.load_default(size=28))
    draw.text((42, 76), "UNITREE G1   /   29 ACTUATED JOINTS", fill="#a9c9da",
              font=ImageFont.load_default(size=14))
    name = ("COMPLETE — LIGHT ON!" if (state.stage == len(stages) and getattr(state, "buzzer_pressed", False))
            else "COMPLETE" if state.stage == len(stages)
            else "BUZZER PRESSED!" if getattr(state, "buzzer_pressed", False)
            else stages[state.stage]["id"].replace("_", " ").upper())
    if state.fallen:
        name = "FALL"
    draw.rounded_rectangle((25, 462, 935, 515), 9, fill=(8, 20, 33, 225))
    draw.text((42, 473), f"{frame*DT:05.2f} s    |    {name}",
              fill="#6ef78c" if getattr(state, "buzzer_pressed", False) else "white",
              font=ImageFont.load_default(size=18))
    draw.text((780, 473), f"{state.stage} / {len(stages)} GATES", fill="#a9c9da",
              font=ImageFont.load_default(size=18))
    draw.rectangle((42, 502, 916, 505), fill="#365465")
    draw.rectangle((42, 502, 42+874*frame/total, 505), fill="#60dacb")
    return Image.alpha_composite(image, overlay).convert("RGB")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path, default=DATA / "balance.json")
    parser.add_argument("--output", type=Path, default=VIDEOS / "02_balance.mp4")
    parser.add_argument("--hard", action="store_true", help="Render an explored Gauntlet prefix.")
    parser.add_argument("--fast", action="store_true", help="Use a smaller viewport and skip shadows.")
    parser.add_argument("--preview", type=Path, help="Write a single frame instead of a movie.")
    args = parser.parse_args()
    replay = json.loads(args.replay.read_text())
    if args.hard:
        from .hard.course import Gauntlet, STAGES as stages
        from .hard.run import verify as verify_replay

        sim = Gauntlet(runup=replay.get("runup",False), parked_poles=replay.get("parked_poles",False),
                       buzzer=replay.get("buzzer",False), punch_wall=replay.get("punch_wall",False))
        title = "Ninja Gauntlet"
    elif replay.get("profile") == "long_jump_v1":
        from .jump import JumpCourse, replay as verify_jump

        sim = JumpCourse(replay["kicker_rise"],replay.get("mat_height",.335),legacy="mat_height" not in replay)
        stages = (*STAGES[:3], {"id": "long_jump"}, {"id": "landing"})
        title = "G1 Long Jump" if replay["completed"] else "G1 Jump Attempt"
        def verify_replay(sim, commands, capture):
            _, milestones, digest = verify_jump(
                sim,commands,capture,allow_terminal_fall=not replay["completed"])
            return milestones,digest
    else:
        if replay["model_sha256"] != fingerprint():
            raise ValueError("model fingerprint mismatch")
        sim = Course(long_approach=replay.get("profile") == "sprint_balance_v1")
        stages = STAGES
        verify_replay = verify
        title = "Ninja Balance Course"
    viewport = (640, 360) if args.fast else (WIDTH, HEIGHT)
    commands = replay["commands"]
    camera = mj.MjvCamera()
    camera.type = mj.mjtCamera.mjCAMERA_FREE
    camera.azimuth = 112
    camera.elevation = -20
    camera.distance = 3.65
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with (TemporaryDirectory(dir=args.output.parent) as temporary,
          mj.Renderer(sim.model, height=viewport[1], width=viewport[0]) as renderer):
        pending = Path(temporary) / "replay.mp4"
        last_frame = None
        writer = None
        if not args.preview:
            writer = imageio_ffmpeg.write_frames(str(pending), (WIDTH, HEIGHT), fps=FPS,
                                                 codec="libx264", quality=8, macro_block_size=2,
                                                 output_params=["-movflags", "+faststart"])
            writer.send(None)

        def capture(tick, state):
            nonlocal last_frame
            if args.preview and tick != len(commands)//3:
                return
            if not args.preview and (tick-1) % STRIDE and tick != len(commands):
                return
            x, y, z = state.xyz
            look_z = .94 + max(0., z - 1.32) * .72
            camera.lookat[:] = (x+.38, y, look_z)
            renderer.update_scene(sim.data, camera=camera)
            if args.fast:
                renderer.scene.flags[mj.mjtRndFlag.mjRND_SHADOW] = False
            rgb = renderer.render()
            if args.fast:
                import numpy as np
                rgb = np.asarray(Image.fromarray(rgb).resize((WIDTH, HEIGHT)))
            image = annotate(rgb, tick, state, len(commands), stages, title)
            if args.preview:
                image.save(args.preview)
            else:
                last_frame = image.tobytes()
                writer.send(last_frame)

        try:
            milestones, digest = verify_replay(sim, commands, capture)
            if milestones != replay["milestones"] or digest != replay["final_state_sha256"]:
                raise ValueError("video replay differs")
            if writer:
                for _ in range(FPS):
                    writer.send(last_frame)
        finally:
            if writer:
                writer.close()
        if writer:
            pending.replace(args.output)


if __name__ == "__main__":
    main()
