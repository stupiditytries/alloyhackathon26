"""Run the route fork before the two-ball Gauntlet: fast banked lane vs flat detour, at a set friction.

Both routes use the same stock velocity policy, the same steering controller and cruise speed, and the
same random draw for a given seed (start offset, heading and one sideways shove at the same moment).
The route is the only difference. Only the fork's test lanes take the friction setting; MuJoCo uses
their friction because they are given contact priority over the robot's feet.

    GAUNTLET_ATLAS=robotics_course/humanoid/hard/variants/two_ball.json \
      python -m robotics_course.humanoid.hard.fork --friction 1.0 .6 .4 .3 --seeds 1 2 3 4 5 \
      --output /tmp/fork_runs.jsonl
"""
import argparse
import hashlib
import json
import math
from multiprocessing import Pool
from pathlib import Path
import random

import mujoco as mj
import numpy as np

from .course import ATLAS, FORK_LANES, Gauntlet

FORK = ATLAS.get("fork")
CRUISE = 1.0        # m/s commanded on straights, same for both routes
MAX_FRAMES = 1500   # 30 s at 50 Hz
HOLD_FRAMES = 12    # same stop rule as the Gauntlet finish: 12 frames under .17 m/s


class ForkGauntlet(Gauntlet):
    def __init__(self, friction=None, draw=None):
        if not FORK:
            raise ValueError("GAUNTLET_ATLAS has no fork section; use hard/variants/two_ball.json")
        self.draw = draw or {}
        self.clock_start = None   # obstacles hold still until the robot leaves the junction
        super().__init__(runup=True)
        self.pelvis = self.model.body("pelvis").id
        if friction is not None:
            for lane in FORK["test_lanes"]:
                g = self.model.geom(lane).id
                self.model.geom_friction[g, 0] = friction
                self.model.geom_priority[g] = 1
        self.reset()

    def reset(self):
        super().reset()
        x, y = FORK["start"]
        yaw = self.draw.get("yaw", 0.)
        self.data.qpos[0] = x
        self.data.qpos[1] = y + self.draw.get("dy", 0.)
        self.data.qpos[3:7] = (math.cos(yaw/2), 0, 0, math.sin(yaw/2))
        mj.mj_forward(self.model, self.data)
        self.clock_start = None

    def obstacle_dofs(self):
        q = [*self.pole_q, *(a+k for a in self.ball_q for k in range(3))]
        v = [*self.pole_v, *(self.model.jnt_dofadr[self.model.jnt_qposadr.tolist().index(a)]+k
                              for a in self.ball_q for k in range(3))]
        return q, v

    def advance_obstacles(self):
        """Poles and balls stay at their reset state during the fork, then start their cycle at the junction,
        so the Gauntlet begins exactly as it does from its own reset."""
        if self.clock_start is None:
            q, v = self.obstacle_dofs()
            self.data.qpos[q] = 0.
            self.data.qvel[v] = 0.
            return
        for i, pole in enumerate(ATLAS["poles"]):
            qi, vi = self.pole_q[i], self.pole_v[i]
            sign = 1 if i == 0 else -1
            t = self.data.time - self.clock_start
            target = sign * (.45 + .64*math.sin(2*math.pi*t/pole["period"]+pole["phase"]))
            self.data.qfrc_applied[vi] = np.clip(70*(target-self.data.qpos[qi])-6*self.data.qvel[vi], -72, 72)

    def start_gauntlet(self):
        self.clock_start = float(self.data.time)


def make_draw(seed):
    rng = random.Random(seed)
    return {"seed": seed, "dy": rng.uniform(-.04, .04), "yaw": rng.uniform(-.04, .04),
            "gust_t": rng.uniform(1.5, 4.0), "gust_n": rng.choice((-1, 1))*rng.uniform(15, 40),
            "gust_s": .25}


def path_frame(waypoints, x, y, index):
    """Project (x, y) onto the polyline from segment `index` on. Returns segment, along, cross, heading."""
    best = None
    for i in range(max(0, index-1), len(waypoints)-1):
        (ax, ay), (bx, by) = waypoints[i], waypoints[i+1]
        dx, dy = bx-ax, by-ay
        length = math.hypot(dx, dy)
        u = max(0., min(1., ((x-ax)*dx+(y-ay)*dy)/length**2))
        px, py = ax+u*dx, ay+u*dy
        d = math.hypot(x-px, y-py)
        if best is None or d < best[0]-1e-9:
            cross = ((x-ax)*dy-(y-ay)*dx)/length   # + means right of travel
            best = (d, i, u, cross, math.atan2(dy, dx), length)
    return best


def lookahead_point(waypoints, i, u, ahead):
    (ax, ay), (bx, by) = waypoints[i], waypoints[i+1]
    remaining = (1-u)*math.dist((ax, ay), (bx, by))
    while ahead > remaining and i < len(waypoints)-2:
        ahead -= remaining
        i += 1
        remaining = math.dist(waypoints[i], waypoints[i+1])
    (ax, ay), (bx, by) = waypoints[i], waypoints[i+1]
    t = 1 if remaining == 0 else min(1., 1-(remaining-ahead)/math.dist((ax, ay), (bx, by)))
    return ax+t*(bx-ax), ay+t*(by-ay)


def steer(state, waypoints, index):
    """Path following: heading toward a lookahead point, sideways correction for drift, slow in turns."""
    x, y = state.xyz[:2]
    _, i, u, cross, heading, _ = path_frame(waypoints, x, y, index)
    tx, ty = lookahead_point(waypoints, i, u, .7)
    goal = waypoints[-1]
    distance = math.dist((x, y), goal)
    error = math.atan2(ty-y, tx-x) - state.yaw
    error = math.atan2(math.sin(error), math.cos(error))
    speed = CRUISE*max(.15, math.cos(error))**3
    speed = min(speed, .9*distance)
    yaw_rate = float(np.clip(1.6*error, -.6, .6))
    lateral = float(np.clip(1.2*cross, -.3, .3))   # step left when right of the line, in body frame
    if distance < .35:
        # Line up on the Gauntlet's start: face straight down the course, centred, then stand.
        jx, jy = goal
        c, s_ = math.cos(state.yaw), math.sin(state.yaw)
        ex, ey = jx-x, jy-y
        speed = float(np.clip(1.2*(c*ex+s_*ey), -.15, .3))
        lateral = float(np.clip(1.5*(-s_*ex+c*ey), -.2, .2))
        yaw_rate = float(np.clip(-2.0*state.yaw, -.4, .4))
    return (float(speed), lateral, yaw_rate), i


def run(route, friction, seed, gauntlet_tape=None, on_frame=None):
    """Walk one route to the junction. With gauntlet_tape, release the obstacles and play the tape on."""
    draw = make_draw(seed)
    sim = ForkGauntlet(friction, draw)
    waypoints = FORK["routes"][route]["waypoints"]
    index, hold, commands = 0, 0, []
    state = sim.read()
    result = {"route": route, "friction": friction, "seed": seed, "draw": draw, "finished": False}
    for frame in range(1, MAX_FRAMES+1):
        command, index = steer(state, waypoints, index)
        t = sim.data.time
        sim.data.xfrc_applied[sim.pelvis, 1] = draw["gust_n"] if draw["gust_t"] <= t < draw["gust_t"]+draw["gust_s"] else 0.
        state = sim.step(command)
        commands.append(command)
        if on_frame:
            on_frame(sim, frame, state)
        if state.fallen:
            result.update(fell_frame=frame, fell_xyz=list(state.xyz))
            break
        at_junction = (math.dist(state.xyz[:2], FORK["junction"]) < .08 and abs(state.yaw) < .04)
        hold = hold+1 if at_junction and math.hypot(*state.velocity[:2]) < .17 else 0
        if hold >= HOLD_FRAMES:
            result["finished"] = True
            break
    sim.data.xfrc_applied[:] = 0
    result.update(frames=len(commands), time_s=round(len(commands)*.02, 2), final_xyz=list(state.xyz),
                  junction_yaw=state.yaw,
                  tape_sha256=hashlib.sha256(json.dumps(commands).encode()).hexdigest(), commands=commands)
    if gauntlet_tape is not None and result["finished"]:
        sim.start_gauntlet()
        gates, fell = [], None
        for frame, command in enumerate(gauntlet_tape, 1):
            old = sim.stage
            state = sim.step(command)
            if sim.stage > old:
                gates.append(frame)
            if state.fallen:
                fell = frame
                break
        result["gauntlet"] = {"gate_frames": gates, "stage": sim.stage, "fell_frame": fell,
                              "frames": frame, "final_xyz": list(state.xyz)}
    return result


def telemetry(route, friction, seed, path):
    """Write a frame-by-frame replay in the same layout as hard.run --telemetry --body-transforms."""
    frames, holder = [], {}

    def capture(sim, frame, state):
        if "bodies" not in holder:
            holder["sim"] = sim
            holder["bodies"] = sorted(sim.robot_bodies)
        frames.append({"frame": frame, "elapsed_s": float(sim.data.time), "pelvis_xyz_m": list(state.xyz),
                       "pelvis_quat_wxyz": sim.data.qpos[3:7].tolist(), "velocity_m_s": list(state.velocity),
                       "support_mask": state.support, "stance_mask": state.stance,
                       "gust_n": float(sim.data.xfrc_applied[sim.pelvis, 1]),
                       "robot_body_poses": [[*sim.data.xpos[b], *sim.data.xquat[b]] for b in holder["bodies"]],
                       "robot_joint_rad": sim.data.qpos[sim.qpos_ids].tolist()})
    result = run(route, friction, seed, on_frame=capture)
    sim = holder["sim"]
    scene = {**ATLAS, "stages": [{k: v for k, v in st.items() if k != "directives"} for st in ATLAS["stages"]]}
    from ..fetch_assets import REPOSITORIES
    out = {"course_id": ATLAS.get("course_id"), "section": "fork", "route": route,
           "route_label": FORK["routes"][route]["label"], "lane_friction": friction, "seed": seed,
           "draw": result["draw"], "finished": result["finished"], "fell_frame": result.get("fell_frame"),
           "elapsed_s": result["time_s"], "tape_sha256": result["tape_sha256"], "scene": scene,
           "robot": {"model_path": "unitree_mujoco/unitree_robots/g1/g1_29dof.xml",
                     "model_revision": REPOSITORIES["unitree_mujoco"],
                     "body_names": [sim.model.body(b).name for b in holder["bodies"]],
                     "body_pose_fields": ["x_m", "y_m", "z_m", "qw", "qx", "qy", "qz"],
                     "joint_names": [sim.model.joint(int(j)).name for j in sim.model.actuator_trnid[:, 0]],
                     "joint_unit": "rad"},
           "frames": frames}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, separators=(",", ":"))+"\n")
    return out


def _job(args):
    return run(*args)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--routes", nargs="+", default=sorted(FORK["routes"]) if FORK else [])
    parser.add_argument("--friction", nargs="+", type=float, default=[1.0])
    parser.add_argument("--seeds", nargs="+", type=int, default=[1])
    parser.add_argument("--parallel", type=int, default=8)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--telemetry", action="store_true",
                        help="Write one frame-by-frame replay per run to --output (a directory) instead of a summary.")
    args = parser.parse_args(argv)
    if args.telemetry:
        for f in args.friction:
            for s in args.seeds:
                for r in args.routes:
                    t = telemetry(r, f, s, args.output / f"fork_{r}_mu{f:.2f}_seed{s}.json")
                    print(f"{r} mu={f:.2f} seed={s} {'FINISH' if t['finished'] else 'FELL'} -> {args.output}")
        return
    jobs = [(r, f, s) for f in args.friction for s in args.seeds for r in args.routes]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with Pool(args.parallel) as pool, args.output.open("a") as out:
        for result in pool.imap_unordered(_job, jobs):
            out.write(json.dumps(result, separators=(",", ":"))+"\n")
            out.flush()
            print(f"{result['route']:4s} mu={result['friction']:.2f} seed={result['seed']:3d} "
                  f"{'FINISH' if result['finished'] else 'FELL' if 'fell_frame' in result else 'TIMEOUT'} "
                  f"{result['time_s']:5.2f}s", flush=True)


if __name__ == "__main__":
    main()
