"""Mass runs for the ghost map, and spliced fork + Gauntlet replays, on the forked two-ball Gauntlet.

ghost map: every run's downsampled pelvis path, its outcome, and where it fell, at many frictions.
  - fork section: both routes, lane friction varied, matched draws per seed (see fork.py).
  - balls section: the verified Gauntlet tape (two_ball_gauntlet.json) replayed with the two balls'
    friction varied and a small matched sideways shove per seed (seed 0: no shove). The tape is
    open-loop and was found at ball friction 1.0, so this measures how that one trained run degrades,
    not the best the robot could do at each friction.

    GAUNTLET_ATLAS=robotics_course/humanoid/hard/variants/two_ball.json \
      python -m robotics_course.humanoid.hard.ghosts ghosts --output ghosts.json
    GAUNTLET_ATLAS=... python -m robotics_course.humanoid.hard.ghosts splice --route fast --friction .6 \
      --seed 1 --output spliced_fast.json
"""
import argparse
import json
import math
import os
from multiprocessing import Pool
from pathlib import Path
import random

from ...artifact_paths import DATA
from .course import ATLAS, FORK_LANES, STAGES, Gauntlet
from . import fork

# The three-ball course sets these to Rory's gate-7 tape, its telemetry and a shove window over its balls.
TAPE_PATH = Path(os.environ.get("GHOST_TAPE", DATA / "two_ball_gauntlet.json"))
GAUNTLET_TELEMETRY = Path(os.environ.get("GHOST_GAUNTLET_TELEMETRY",
                                         DATA / "two_ball_telemetry" / "gauntlet_two_ball.json"))
SHOVE_WINDOW = tuple(float(v) for v in os.environ.get("GHOST_SHOVE_WINDOW", "6.0,9.2").split(","))
EVERY = 5  # keep one path point per 5 control frames (0.1 s)
SUPPORT_NAMES = [*(s["id"] for s in ATLAS["surfaces"]), *(b["id"] for b in ATLAS["balls"]),
                 *(l["id"] for l in FORK_LANES)]


def support_names(mask):
    return [name for i, name in enumerate(SUPPORT_NAMES) if mask >> i & 1]


def fork_ghost(args):
    route, friction, seed = args
    path, last = [], {"support": []}

    def capture(sim, frame, state):
        if frame % EVERY == 0 or state.fallen:
            path.append([round(v, 3) for v in state.xyz])
        if state.support:
            last["support"] = support_names(state.support)
    r = fork.run(route, friction, seed, on_frame=capture)
    return {"section": "fork", "route": route, "friction": friction, "seed": seed,
            "outcome": "finish" if r["finished"] else "fell" if "fell_frame" in r else "timeout",
            "time_s": r["time_s"], "fall_frame": r.get("fell_frame"),
            "fall_xyz": [round(v, 3) for v in r["fell_xyz"]] if "fell_xyz" in r else None,
            "last_support": last["support"], "path": path}


def ball_draw(seed):
    if seed == 0:
        return {"seed": 0, "shove_n": 0., "shove_t": 0., "shove_s": 0.}
    rng = random.Random(10_000 + seed)
    return {"seed": seed, "shove_t": rng.uniform(*SHOVE_WINDOW), "shove_n": rng.choice((-1, 1))*rng.uniform(4, 14),
            "shove_s": .2}


def ball_ghost(args):
    friction, seed = args
    tape = json.loads(TAPE_PATH.read_text())["commands"]
    sim = Gauntlet(runup=True)
    m = sim.model
    foot = next(i for i in range(m.ngeom) if m.geom_bodyid[i] in sim.foot_bodies and m.geom_contype[i])
    for ball in ATLAS["balls"]:
        g = m.geom(ball["id"]).id
        # Priority makes MuJoCo use the ball's friction; it would also use the ball's own contact softness,
        # so set that to the 50/50 foot-ball blend MuJoCo applies at equal priority. Only friction changes.
        m.geom_solref[g] = .5*m.geom_solref[g] + .5*m.geom_solref[foot]
        m.geom_solimp[g] = .5*m.geom_solimp[g] + .5*m.geom_solimp[foot]
        m.geom_friction[g, 0] = friction
        m.geom_priority[g] = 1
    sim.reset()
    pelvis = sim.model.body("pelvis").id
    draw = ball_draw(seed)
    path, gates, last, fell = [], [], [], None
    state = sim.read()
    for frame, command in enumerate(tape, 1):
        t = sim.data.time
        sim.data.xfrc_applied[pelvis, 1] = draw["shove_n"] if draw["shove_t"] <= t < draw["shove_t"]+draw["shove_s"] else 0.
        old = sim.stage
        state = sim.step(command)
        if sim.stage > old:
            gates.append([frame, STAGES[old]["id"]])
        if state.support:
            last = support_names(state.support)
        if frame % EVERY == 0 or state.fallen:
            path.append([round(v, 3) for v in state.xyz])
        if state.fallen:
            fell = frame
            break
        if gates and gates[-1][1] == "precision_landing":
            break  # the ball section ends at the landing; later stages are not part of this test
    landed = any(g[1] == "precision_landing" for g in gates)
    return {"section": "balls", "route": "gauntlet", "friction": friction, "seed": seed, "draw": draw,
            "outcome": "landed" if landed else "fell", "gates": gates, "stage": sim.stage,
            "fall_frame": fell, "fall_xyz": [round(v, 3) for v in state.xyz] if fell else None,
            "last_support": last, "path": path}


def ghosts(args):
    jobs_fork = [(r, f, s) for f in args.fork_friction for s in args.fork_seeds for r in ("fast", "safe")]
    jobs_ball = [(f, s) for f in args.ball_friction for s in args.ball_seeds]
    with Pool(args.parallel) as pool:
        runs = pool.map(fork_ghost, jobs_fork, chunksize=4) + pool.map(ball_ghost, jobs_ball, chunksize=4)
    summary = {}
    for r in runs:
        key = f'{r["section"]}/{r["route"]}/{r["friction"]:.2f}'
        s = summary.setdefault(key, {"runs": 0, "ok": 0})
        s["runs"] += 1
        s["ok"] += r["outcome"] in ("finish", "landed")
    out = {"course_id": ATLAS.get("course_id"), "path_every_frames": EVERY, "control_hz": 50,
           "ball_tape": TAPE_PATH.name, "ball_shove_window_s": SHOVE_WINDOW,
           "notes": __doc__.split("\n\n")[1].strip(), "summary": summary, "runs": runs}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(out, separators=(",", ":"))+"\n")
    for key, s in sorted(summary.items()):
        print(f'{key:28s} {s["ok"]:3d}/{s["runs"]}')


def splice(args):
    """Fork replay to the junction, then the Gauntlet replay from its reset, as one frame list."""
    part = fork.telemetry(args.route, args.friction, args.seed, args.output.with_suffix(".fork.json"))
    args.output.with_suffix(".fork.json").unlink()
    if not part["finished"]:
        raise SystemExit("that fork run does not reach the junction; nothing to splice")
    gauntlet = json.loads(GAUNTLET_TELEMETRY.read_text())
    t0, f0 = part["frames"][-1]["elapsed_s"], part["frames"][-1]["frame"]
    frames = [{**f, "section": "fork"} for f in part["frames"]]
    for f in gauntlet["frames"]:
        frames.append({**f, "frame": f0 + f["frame"], "elapsed_s": t0 + f["elapsed_s"], "section": "gauntlet"})
    out = {**{k: v for k, v in part.items() if k != "frames"},
           "section": "spliced", "splice": {"frame": f0, "elapsed_s": t0, "junction": fork.FORK["junction"],
           "note": "Joined where the robot stands still at the junction. The Gauntlet part is the verified tape "
                   "replayed from the Gauntlet's own reset (obstacles start their cycle here), not a continuation "
                   "of the fork physics. Show the join."},
           "gauntlet": {"gate_frames": gauntlet["gate_frames"], "final_state_sha256": gauntlet["final_state_sha256"],
                        "run_id": gauntlet["run_id"]},
           "frames": frames}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(out, separators=(",", ":"))+"\n")
    print(f"spliced {len(part['frames'])} fork + {len(gauntlet['frames'])} Gauntlet frames -> {args.output}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("ghosts")
    g.add_argument("--fork-friction", nargs="+", type=float,
                   default=[1.0, .8, .7, .6, .55, .5, .45, .4, .35, .3, .25, .2])
    g.add_argument("--fork-seeds", nargs="+", type=int, default=list(range(101, 121)))
    g.add_argument("--ball-friction", nargs="+", type=float,
                   default=[1.2, 1.0, .9, .8, .7, .6, .5, .45, .4, .35, .3, .25])
    g.add_argument("--ball-seeds", nargs="+", type=int, default=list(range(0, 21)))
    g.add_argument("--parallel", type=int, default=9)
    g.add_argument("--output", type=Path, required=True)
    s = sub.add_parser("splice")
    s.add_argument("--route", required=True)
    s.add_argument("--friction", type=float, required=True)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    (ghosts if args.cmd == "ghosts" else splice)(args)


if __name__ == "__main__":
    main()
