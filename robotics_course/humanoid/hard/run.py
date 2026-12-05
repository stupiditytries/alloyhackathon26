"""Run bounded OSS2 archive exploration and verify the best hard-course prefix."""
from ...artifact_paths import DATA

import argparse
import hashlib
from importlib.metadata import version
import json
import math
from pathlib import Path

from ...search import Cell, search
from .course import ATLAS, BALLS_BY_ID, STAGES, Gauntlet, is_ball_transfer
from .directives import Directives, eta, launch_quality
from ..directives import Directive
from ..fetch_assets import REPOSITORIES
from .facets import facet, obstacle_lenses
from .window import RollingDirectives
from .window_anchor import WindowAnchors


def rank(cell):
    state = cell.state
    if state.stage == len(STAGES):
        return (state.stage,-len(cell.controls))
    return (state.stage,-eta(state,state.stage),-len(cell.controls))


def transfer_rank(cell):
    state = cell.state
    if not is_ball_transfer(state.stage):
        return rank(cell)
    return (state.stage, transfer_quality(state), -len(cell.controls))


def transfer_quality(state):
    return launch_quality(state) - .45*eta(state,state.stage)


def select(rng, cells, frontier, score=rank, diverse_handoffs=False):
    cells = [cell for cell in cells if not cell.dead]
    if not cells:
        raise ValueError("cannot expand an archive without live cells")
    if frontier.dead:
        frontier = max(cells, key=score)
    stage = frontier.state.stage
    if diverse_handoffs and 0 < stage < len(STAGES) and rng.random() < .42:
        handoffs = {}
        for cell in cells:
            state = cell.state
            if not max(1,stage-2) <= state.stage <= stage:
                continue
            if eta(state,state.stage) > 1.15:
                continue
            vx,vy,vz = state.velocity
            key = (state.stage,state.stance,state.intended_contact,
                   round(vx/.45),round(vy/.22),round(vz/.35))
            preference = (cell.visits,-score(cell)[1])
            if key not in handoffs or preference < handoffs[key][0]:
                handoffs[key] = (preference,cell)
        if handoffs:
            return rng.choice(tuple(handoffs.values()))[1]
    if score is transfer_rank and is_ball_transfer(stage) and rng.random() < .30:
        earlier_transfer = is_ball_transfer(stage-1)
        backtrack = 2 if earlier_transfer and rng.random() < .35 else 1
        if earlier_transfer and STAGES[stage]["surface"] in BALLS_BY_ID and rng.random() < .15:
            backtrack = 3
        approach = [cell for cell in cells if cell.state.stage == frontier.state.stage-backtrack
                    and eta(cell.state, cell.state.stage) < .95]
        if approach:
            return rng.choice(approach)
    near = [cell for cell in cells
            if cell.state.stage == frontier.state.stage and score(cell)[1] > score(frontier)[1]-.57]
    if near and rng.random() < .78:
        cells = near
    candidates = rng.sample(cells,min(18,len(cells)))
    return max(candidates,key=lambda c: rng.betavariate(1+c.successes,1+c.visits-c.successes)
               + score(c)[0]*.22 + .04*score(c)[1])


def snapshot_hash(snapshot):
    if len(snapshot) == 5:
        (state,action,history), stage,dwell,fallen,buzzer_pressed = snapshot
        extra = bytes((stage,dwell,int(fallen),int(buzzer_pressed)))
    else:
        (state,action,history), stage,dwell,fallen = snapshot
        extra = bytes((stage,dwell,int(fallen)))
    h = hashlib.sha256(state.tobytes()+action.tobytes()+extra)
    for term in history:
        for sample in term:
            h.update(sample.tobytes())
    return h.hexdigest()


def verify(sim, commands, on_frame=None):
    milestones = []
    sim.reset()
    split = len(commands)//2
    checkpoint = sim.snapshot()
    for frame, command in enumerate(commands,1):
        old = sim.stage
        state = sim.step(command)
        if on_frame:
            on_frame(frame,state)
        if state.fallen:
            raise ValueError(f"prefix fell at frame {frame}")
        if state.stage > old:
            milestones.append(frame)
        if frame == split:
            checkpoint = sim.snapshot()
    first = snapshot_hash(sim.snapshot())
    sim.restore(checkpoint)
    for command in commands[split:]:
        sim.step(command)
    if first != snapshot_hash(sim.snapshot()):
        raise ValueError("hard-course snapshot replay diverged")
    return milestones, first


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expansions",type=int,default=140)
    parser.add_argument("--seconds",type=float,default=120)
    parser.add_argument("--seed",type=int,default=22)
    parser.add_argument("--population", type=int, default=6, help="Candidates per genetic generation.")
    parser.add_argument("--generations", type=int, default=8, help="GA generations per directive expansion.")
    parser.add_argument("--window-size", type=int, default=3,
                        help="Number of successive objectives optimized jointly. Use 1 for the fixed-gate baseline.")
    parser.add_argument("--window-min-frames", type=int, default=50,
                        help="Minimum live control frames to qualify a rolling window at 50 Hz.")
    parser.add_argument("--window-back-frames", type=int,
                        help="Minimum history to revisit when advancing the window; defaults to --window-min-frames.")
    parser.add_argument("--approach-population", type=int,
                        help="Use this CPU width before the first ball contact.")
    parser.add_argument("--pink-noise", type=float, default=0.,
                        help="Optional RMS radian scale for temporally correlated leg-target exploration.")
    parser.add_argument("--coupled-noise", action="store_true",
                        help="Mix a shared pink-noise signal into stance and swing leg joints.")
    parser.add_argument("--noise-knots", type=int, default=0,
                        help="Amplitude knots per noise channel over the first 0.48 seconds.")
    parser.add_argument("--sample-goals", action="store_true",
                        help="Evolve ball approach and foot-placement targets within each obstacle.")
    parser.add_argument("--spline-takeoff", action=argparse.BooleanOptionalAction, default=False,
                        help="Use a contact-triggered five-knot leg and arm reference on ball jumps.")
    parser.add_argument("--random-only", action="store_true",
                        help="Sample directives once per expansion without breeding elites.")
    parser.add_argument("--rollouts", type=int, help="Cap each search at this many candidate evaluations.")
    parser.add_argument("--immigrant-fraction", type=float, default=0.,
                        help="Share of fresh skill candidates in each bred generation.")
    parser.add_argument("--robot-facets", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--seed-replay", type=Path, action="append",
                        help="Seed the archive with a replay. May be repeated.")
    parser.add_argument("--target-stage",type=int,default=len(STAGES))
    parser.add_argument("--runup", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--park-poles", action="store_true", help="Raise the poles clear for a sprung-ball practice run.")
    parser.add_argument("--transfer-rank", action="store_true")
    parser.add_argument("--diverse-handoffs", action="store_true",
                        help="When progress stalls, sample underexplored contact and momentum states near gates.")
    parser.add_argument("--output",type=Path,default=DATA / "gauntlet.json")
    parser.add_argument("--verify", type=Path, help="Replay an artifact using its recorded course layout.")
    parser.add_argument("--telemetry", type=Path, help="Write world-frame telemetry from a verified replay.")
    parser.add_argument("--body-transforms", action="store_true",
                        help="Include the G1 body poses and joint angles in exported telemetry.")
    args = parser.parse_args(argv)
    if args.body_transforms and not args.telemetry:
        parser.error("--body-transforms requires --telemetry")
    if args.telemetry and not args.verify:
        parser.error("--telemetry requires --verify")
    if args.telemetry and args.telemetry.resolve() == args.verify.resolve():
        parser.error("--telemetry must have a different path from the replay")
    if args.verify:
        artifact = json.loads(args.verify.read_text())
        sim = Gauntlet(
            runup=artifact.get("runup", False),
            parked_poles=artifact.get("parked_poles", False),
            buzzer=artifact.get("buzzer", False),
            punch_wall=artifact.get("punch_wall", False),
        )
        frames = []
        if args.body_transforms:
            body_ids = sorted(sim.robot_bodies)
            joint_ids = sim.model.actuator_trnid[:, 0]

        def capture(frame, state):
            balls = {ball["id"]: sim.data.geom(ball["id"]).xpos.tolist()
                     for ball in ATLAS["balls"]}
            poles = {pole["id"]: angle for pole,angle in zip(ATLAS["poles"],state.pole_angle)}
            sample = {"frame":frame,"elapsed_s":float(sim.data.time),
                           "pelvis_xyz_m":state.xyz,"pelvis_quat_wxyz":sim.data.qpos[3:7].tolist(),
                           "velocity_m_s":state.velocity,"gate_count":state.stage,
                           "support_mask":state.support,"stance_mask":state.stance,
                           "ball_xyz_m":balls,"pole_angle_rad":poles,
                           "active_obstacle_lenses":obstacle_lenses(state)}
            if args.body_transforms:
                sample["robot_body_poses"] = [
                    [*sim.data.xpos[body], *sim.data.xquat[body]] for body in body_ids
                ]
                sample["robot_joint_rad"] = sim.data.qpos[sim.qpos_ids].tolist()
            frames.append(sample)

        milestones, digest = verify(sim, artifact["commands"], capture if args.telemetry else None)
        if milestones != artifact["milestones"] or digest != artifact["final_state_sha256"]:
            raise ValueError("replay milestones or final state differ from the artifact")
        if args.telemetry:
            scene = {**ATLAS,"stages":[{key:value for key,value in stage.items() if key != "directives"}
                                      for stage in STAGES]}
            course = {"id":"ninja_gauntlet","runup":artifact.get("runup",False),
                      "parked_poles":artifact.get("parked_poles",False),"atlas":scene}
            course_revision = hashlib.sha256(json.dumps(course,sort_keys=True).encode()).hexdigest()
            run_id = hashlib.sha256(json.dumps(artifact["commands"],separators=(",",":")).encode()).hexdigest()
            telemetry = {"run_id":run_id,"course_id":course["id"],"course_revision":course_revision,"scene":course,
                         "route_ids":[],"seed":artifact.get("seed"),"finished":len(milestones)==len(STAGES),
                         "elapsed_s":frames[-1]["elapsed_s"] if frames else 0.,
                         "gate_frames":milestones,"final_state_sha256":digest,"frames":frames}
            if args.body_transforms:
                telemetry["backend"] = {"name":"mujoco","version":version("mujoco")}
                telemetry["robot"] = {
                    "model_path":"unitree_mujoco/unitree_robots/g1/g1_29dof.xml",
                    "model_revision":REPOSITORIES["unitree_mujoco"],
                    "body_names":[sim.model.body(body).name for body in body_ids],
                    "body_pose_fields":["x_m","y_m","z_m","qw","qx","qy","qz"],
                    "joint_names":[sim.model.joint(int(joint)).name for joint in joint_ids],
                    "joint_unit":"rad",
                }
            args.telemetry.parent.mkdir(parents=True,exist_ok=True)
            args.telemetry.write_text(json.dumps(telemetry,separators=(",",":"))+"\n")
        print(f"Verified {len(artifact['commands'])} frames and {len(milestones)}/{len(STAGES)} contact gates")
        return
    if not 1<=args.target_stage<=len(STAGES):
        parser.error("target stage is outside the atlas")
    if args.window_size < 1 or args.window_min_frames < 1:
        parser.error("window size and minimum control frames must be positive")
    if args.window_back_frames is not None and args.window_back_frames < 0:
        parser.error("window back frames must be nonnegative")
    if args.expansions < 1 or args.seconds <= 0:
        parser.error("expansions and seconds must be positive")
    if args.rollouts is not None and args.rollouts < 1:
        parser.error("rollouts must be positive")
    if not 0. <= args.immigrant_fraction < 1.:
        parser.error("immigrant fraction must be in [0, 1)")
    if args.population < 2 or (args.approach_population is not None and args.approach_population < 2):
        parser.error("population must contain at least two candidates")
    if not math.isfinite(args.pink_noise) or args.pink_noise < 0.:
        parser.error("pink-noise scale must be finite and nonnegative")
    if (args.coupled_noise or args.noise_knots) and not args.pink_noise:
        parser.error("coupling and amplitude knots require a positive --pink-noise scale")
    if not 0 <= args.noise_knots <= 25:
        parser.error("noise knots must be between 0 and 25")
    sim = Gauntlet(use_robot_facets=args.robot_facets,runup=args.runup, parked_poles=args.park_poles)
    book = Directives(transfer_quality if args.transfer_rank else None,
                      pink_noise=args.pink_noise,coupled_noise=args.coupled_noise,
                      noise_knots=args.noise_knots,sample_goals=args.sample_goals,seed=args.seed,
                      spline_takeoff=args.spline_takeoff)
    score = transfer_rank if args.transfer_rank else rank
    previous = (-1, -math.inf)
    best_rank = None
    stalled = 0

    def status(expansion, frontier, incumbent, count):
        nonlocal previous,best_rank,stalled
        current_rank = score(frontier)
        stalled = stalled+1 if current_rank == best_rank else 0
        best_rank = current_rank
        result = (frontier.state.stage, round(frontier.state.xyz[0],1))
        if result != previous or expansion % 10 == 0:
            print(f"batch {expansion:3d} | stage {result[0]}/{len(STAGES)} | "
                  f"x {result[1]:.1f} m | archive {count} | solved {bool(incumbent)}",flush=True)
        previous = result

    anchors = []
    if args.seed_replay:
        for path in args.seed_replay:
            replay = json.loads(path.read_text())
            if (bool(replay.get("runup")) != args.runup
                    or bool(replay.get("parked_poles")) != args.park_poles):
                raise ValueError(f"seed replay {path} and course differ on the course layout")
            sim.reset()
            for tick, command in enumerate(replay["commands"], 1):
                previous_stage = sim.stage
                state = sim.step(command)
                if state.fallen:
                    raise ValueError(f"seed prefix {path} fell at {tick}")
                if tick%4==0 or sim.stage != previous_stage or tick==len(replay["commands"]):
                    anchors.append(Cell(sim.snapshot(),tuple(replay["commands"][:tick]),state))
    elif args.runup:
        sim.reset()
        controls=[]
        for tick in range(600):
            state=sim.read()
            speed=1.30 if state.xyz[0] < .35 else .70
            command=(0,0,0) if tick<28 else Directive("sprint",speed,2.0).command(sim,state,0,tick)
            state=sim.step(command)
            if state.fallen:
                break
            controls.append(command)
            if tick%14==0 or state.stage:
                anchors.append(Cell(sim.snapshot(),tuple(controls),state))
            if state.stage:
                break
    planner = book
    rewindow = None
    if args.window_size > 1:
        planner = RollingDirectives(book, args.window_size, args.window_min_frames, args.target_stage)
        back_frames = args.window_min_frames if args.window_back_frames is None else args.window_back_frames
        rewindow = WindowAnchors(back_frames)

    def choose(rng,cells,frontier):
        def forward():
            return select(rng, cells, frontier, score, args.diverse_handoffs and stalled >= 6)
        return rewindow.select(cells, frontier, forward) if rewindow else forward()

    def initialize(rng, state):
        if rewindow and args.random_only:
            planner.begin_expansion(rng, state)
        return planner.seed(rng, state)

    def width(state):
        if args.approach_population is not None and not is_ball_transfer(state.stage):
            return args.approach_population
        return args.population

    best, stats, archive = search(sim,None,args.seed,args.expansions,key=facet,rollout=planner.rollout,
                                  mutation=planner.mutate,reference_genes=None,stage_count=args.target_stage,
                                  frontier_rank=score,max_frames=1250,max_seconds=args.seconds,
                                  select=choose,progress=status,initialize=initialize,seed_cells=anchors,
                                  population_size=args.population,population_for_state=width,
                                  random_only=args.random_only,max_attempts=args.rollouts,
                                  immigrant_fraction=args.immigrant_fraction, generations=args.generations,
                                  begin_expansion=planner.begin_expansion,qualified_goal_tail=rewindow is not None)
    if not best.controls:
        raise RuntimeError("no verified progress from reset")
    milestones,digest = verify(Gauntlet(runup=args.runup, parked_poles=args.park_poles),best.controls)
    payload = {"atlas":ATLAS,"runup":args.runup,"parked_poles":args.park_poles,"target_stage":args.target_stage,
               "seed":args.seed,"population":args.population,"generations":1 if args.random_only else args.generations,
               "approach_population":args.approach_population,
               "pink_noise_rad":args.pink_noise,
               "coupled_noise":args.coupled_noise,
               "noise_knots":args.noise_knots,
               "sample_goals":args.sample_goals,
               "spline_takeoff":args.spline_takeoff,
               "random_only":args.random_only,
               "rollout_budget":args.rollouts,"immigrant_fraction":args.immigrant_fraction,
               "seed_replays":[path.name for path in (args.seed_replay or ())],
               "diverse_handoffs":args.diverse_handoffs,
               "target_reached":best.state.stage>=args.target_stage,"stage":best.state.stage,"finish":best.state.stage==len(STAGES),
               "final_xyz":best.state.xyz,"milestones":milestones,"frames":len(best.controls),
               "stat":stats,"directives":book.report(),"final_state_sha256":digest,"commands":best.controls}
    if rewindow:
        payload["window"] = {**planner.report(), "back_frames":back_frames, "anchors":rewindow.report()}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(payload,separators=(",",":"))+"\n")
    print(json.dumps({k:v for k,v in payload.items() if k not in {"atlas","commands"}},indent=2))


if __name__ == "__main__":
    main()
