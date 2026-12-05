"""Stage-local named directive portfolio and ETA for dynamic obstacles."""
from collections import Counter
import math
import random
import mujoco as mj
import numpy as np

from ..directives import Directive
from ..jump import launch_input, plant_reference
from .course import ATLAS, BALLS_BY_ID, STAGES, SURFACES_BY_ID, is_ball_transfer
from .takeoff import BallTakeoff

# Each directive exposes a physically meaningful speed, timing or limb-offset axis.
PORTFOLIO = {
    "accelerate": (.95,1.65,0,0.0),
    "line_up": (.42,.90,0,0.0),
    "sprint": (.90,1.80,0,0.0),
    "time_sweeper": (.65,1.24,32,0.0),
    "exit_line": (.65,1.50,0,.20),
    "edge_line": (.53,1.20,0,.15),
    "bound": (.80,1.68,21,.24),
    "plant": (.36,.90,22,.20),
    "rebound": (.90,1.68,16,.25),
    "parkour_transfer": (.95,2.15,12,.54),
    "spring_release": (1.05,2.15,6,.54),
    "target_ball": (1.1,2.4,8,0.0),
    "center_plant": (.75,2.2,9,0.0),
    "split_takeoff": (1.15,2.35,12,.60),
    "lateral_takeoff": (1.15,2.35,12,.60),
    "phase_takeoff": (1.10,2.4,9,.68),
    "bank_takeoff": (1.10,2.5,8,.68),
    "ankle_reach": (1.05,2.4,8,.50),
    "adaptive_bound": (.95,2.45,9,.58),
    "reorient": (.20,.73,0,0.0),
    "dodge_punch_wall": (.75,1.65,16,.24),
    "wall_drive": (.80,1.48,22,.23),
    "ramp_climb": (1.15,2.25,18,.60),
    "crest_vault": (1.05,2.10,16,.60),
    "whole_body_spline": (.60,2.35,16,.62),
    "finish_press": (.25,.95,12,.58),
    "brake": (.38,.94,0,0.0),
    "recover": (.30,.68,19,.18),
}

SPLINE_OVERLAY_CFG = ATLAS.get("spline_overlay", {
    "knots": 7,
    "horizon": 96,
    "overlay_limit": 0.62,
    "vel_bounds": [[-0.60, 2.45], [-0.55, 0.55], [-0.85, 0.85]],
    "full_dof": True,
})

BALL_DIRECTIVES = ("bound", "rebound", "parkour_transfer", "spring_release", "split_takeoff",
                   "center_plant", "lateral_takeoff", "phase_takeoff", "target_ball",
                   "bank_takeoff", "ankle_reach", "adaptive_bound", "plant", "reorient", "sprint")
TAKEOFF_DIRECTIVES = {"split_takeoff", "lateral_takeoff", "phase_takeoff", "bank_takeoff", "adaptive_bound"}
SPLINE_DIRECTIVES = TAKEOFF_DIRECTIVES | {"bound", "rebound", "parkour_transfer", "spring_release"}


def directive_names(goal):
    if "directives" in goal:
        return goal["directives"]
    if goal["surface"] in BALLS_BY_ID:
        return BALL_DIRECTIVES
    raise ValueError(f"stage {goal['id']} needs explicit directives")


def launch_quality(state):
    """Ballistic reach, lateral miss and centered loading on the compliant source."""
    goal = STAGES[state.stage]
    ball = BALLS_BY_ID.get(goal["surface"])
    target_top = ball["z"] + ball["radius"] if ball else SURFACES_BY_ID[goal["surface"]]["top"]
    vx, vy, vz = state.velocity
    flight = max(.06, (goal["gate_x"]-state.xyz[0])/max(.65, vx))
    launch_deficit = max(0., (target_top+.63-state.xyz[2])/flight + 4.905*flight-vz)
    cross_track = abs(goal["target_y"]-state.xyz[1]-flight*vy)
    normal = state.ball_support_normal
    # Compression and subsequent recoil both have value only while supported.
    loading = normal*min(.7, max(0., -state.support_ball_vz))
    release = normal*max(0., state.support_ball_vz)
    return (normal + .65*loading + .22*release - .55*launch_deficit - 1.4*cross_track
            - .6*abs(state.yaw) - .45*abs(state.pitch) + .65*state.intended_contact)


def eta(state, start_stage):
    if state.fallen:
        return math.inf
    if state.stage > start_stage:
        return 0.0
    stage = STAGES[start_stage]
    distance = max(0., stage["gate_x"]-state.xyz[0])
    lateral = abs(stage["target_y"]-state.xyz[1])
    robot = getattr(state, "robot", None)
    capture_error = math.hypot(*robot.support_error) if robot and robot.support_error else 0.
    seconds = (distance/max(.65, state.velocity[0]) + lateral/.45 + .31*abs(state.yaw)
               + 1.2*capture_error + .35*abs(state.pitch))
    if stage["surface"] in BALLS_BY_ID or is_ball_transfer(start_stage):
        # A bounded time cost keeps launch quality comparable across different gaps.
        seconds += .40*(1.-math.tanh(launch_quality(state)))
    if stage["id"] == "finish_hold":
        seconds += .35*math.hypot(*state.velocity[:2])
    return seconds


def sweeper_control(state, speed, phase_bias):
    """Predict the rod position at arrival and choose a side to pass it."""
    x, y, z = state.xyz
    ahead = [i for i,pole in enumerate(ATLAS["poles"]) if pole["x"]>=x-.12]
    if not ahead:
        return speed, 0.0
    i = ahead[0]
    pole = ATLAS["poles"][i]
    distance = max(0.,pole["x"]-x)
    if distance > .86:
        return speed, 0.0
    arrival = min(.48,distance/max(.48,state.velocity[0],speed*.8))
    angle = min(1.12,max(-1.12,state.pole_angle[i]+arrival*state.pole_omega[i]))
    torso_y = pole["pivot_y"]+(pole["pivot_z"]-z)*math.tan(angle)
    support_y = max(-.135,min(.135,-.65*torso_y+phase_bias))
    if abs(torso_y-y)<.245 and .25<distance<.60:
        speed = min(speed,.27)
    return speed,support_y


def split_takeoff(sim, state, speed, y, tick, gain, lead, *, lateral_gain=0.0,
                  load_stance=False, bank_gain=0.0):
    base = Directive("sprint", speed, 2.2).command(sim, state, y, tick)
    overlay = np.zeros(sim.model.nu)
    for index, side in enumerate(("left", "right")):
        if state.stance & (1 << index):
            offsets = (-.18, .24, -.16) if load_stance else (.17, -.43, .37)
        elif index == lead or state.stance:
            offsets = (-.56, .34, -.12)
        else:
            offsets = (.11, .23, -.13)
        for joint, offset in zip(("hip_pitch", "knee", "ankle_pitch"), offsets):
            overlay[sim.joint_index[f"{side}_{joint}_joint"]] = offset*gain
        if lateral_gain:
            error = y-state.xyz[1]-.20*state.velocity[1]
            roll = max(-.29,min(.29,lateral_gain*error))
            if state.stance & (1 << index):
                roll *= -.55
            overlay[sim.joint_index[f"{side}_hip_roll_joint"]] = roll
        if bank_gain and state.stance & (1 << index):
            drift = y-state.xyz[1]-.26*state.velocity[1]
            bank = max(-.30,min(.30,bank_gain*drift))
            overlay[sim.joint_index[f"{side}_hip_roll_joint"]] += bank
            overlay[sim.joint_index[f"{side}_ankle_roll_joint"]] -= bank
    return (*base, *map(float, overlay))


def ankle_reference(sim, base, side, target, blend):
    """Aim one swing ankle while leaving the support leg on the policy."""
    body = sim.model.body(f"{side}_ankle_roll_link").id
    joints = [sim.joint_index[f"{side}_{joint}_joint"]
              for joint in ("hip_pitch", "hip_roll", "hip_yaw", "knee", "ankle_pitch")]
    jacobian = np.zeros((3,sim.model.nv))
    mj.mj_jacBody(sim.model,sim.data,jacobian,None,body)
    leg = jacobian[:,sim.qvel_ids[joints]]
    error = np.clip(target-sim.data.xpos[body],-.23,.23)
    correction = leg.T @ np.linalg.solve(leg @ leg.T+.025*np.eye(3),error)
    reference = np.zeros(sim.model.nu)
    mask = np.zeros(sim.model.nu)
    reference[joints] = sim.data.qpos[sim.qpos_ids[joints]]+np.clip(correction,-.50,.50)
    mask[joints] = blend
    return (*base,*map(float,reference),*map(float,mask))


def ball_ankle_target(center, ball, dx, dy, project):
    """Keep sampled landing goals over the ball's upward-facing cap."""
    radius = ball["radius"]
    rise = radius
    if project:
        distance = math.hypot(dx,dy)
        scale = min(1.,.66*radius/max(distance,1e-9))
        dx,dy = dx*scale,dy*scale
        rise = math.sqrt(radius**2-dx**2-dy**2)
    return center+np.array((dx,dy,rise+.065))


class Directives:
    def __init__(self, transfer_quality=None, *, pink_noise=0., coupled_noise=False,
                 noise_knots=0, sample_goals=False, seed=0, spline_takeoff=False):
        self.tried = Counter()
        self.met = Counter()
        self.lost = Counter()
        self.elites = {}
        self.active_tag = None
        self.warm_seeds = Counter()
        self.spline_takeoff = spline_takeoff
        self.spline_launches = Counter()
        self.transfer_quality = transfer_quality
        self.pink_noise = pink_noise
        self.coupled_noise = coupled_noise
        self.noise_knots = noise_knots
        self.sample_goals = sample_goals
        self.noise = None
        self.noise_rng = random.Random(seed ^ 0x193A41)
        if pink_noise:
            rng = np.random.default_rng(seed)
            samples = rng.standard_normal((96,6))
            if coupled_noise:
                samples = np.column_stack((samples,rng.standard_normal(96)))
            spectrum = np.fft.rfft(samples, axis=0)
            spectrum[0] = 0.
            # Scale amplitude by 1/sqrt(f) for a 1/f power spectrum.
            spectrum[1:] /= np.sqrt(np.arange(1,len(spectrum)))[:,None]
            shaped = np.fft.irfft(spectrum,n=len(samples),axis=0)
            self.noise = shaped / shaped.std(axis=0)

    def mutate(self, rng, genes):
        mutated = (genes[0],) + tuple(max(0.,min(1.,rng.gauss(value,.25))) for value in genes[1:4])
        mutated += tuple(max(0.,min(1.,self.noise_rng.gauss(value,.25))) for value in genes[4:])
        return mutated

    def choose_directive(self, rng, state):
        stage = state if isinstance(state, int) else state.stage
        goal = STAGES[stage]
        names = directive_names(goal)
        weights = [(self.met[stage,name]+1)/(self.tried[stage,name]+2) for name in names]
        if goal["surface"] in BALLS_BY_ID:
            weights = [weight*(1.55 if name=="parkour_transfer" else 1)
                       for name,weight in zip(names,weights)]
        if stage==1:
            weights = [weight*(1.8 if name=="time_sweeper" else 1)
                       for name,weight in zip(names,weights)]
        # The base probabilities decay on failure, while uniform mixing keeps rare timings alive.
        return rng.choices(range(len(names)), [w+.08 for w in weights])[0]

    def begin_expansion(self, rng, state):
        self.active_tag = (state.stage, self.choose_directive(rng, state))
        self.first_seed = True

    def seed(self, rng, state):
        if self.active_tag is not None and self.active_tag[0] == state.stage:
            i = self.active_tag[1]
            first, self.first_seed = self.first_seed, False
            return self.seed_for(rng, state.stage, i, first=first)
        return self.seed_for(rng, state.stage, self.choose_directive(rng, state), use_bank=False)

    def seed_for(self, rng, stage, i, first=False, *, use_bank=True):
        goal = STAGES[stage]
        names = directive_names(goal)
        tag = (stage, names[i])
        bank = self.elites.get(tag, ()) if use_bank else ()
        if bank and (first or rng.random() < .35):
            self.warm_seeds[tag] += 1
            return bank[0][1] if first else self.mutate(rng, rng.choice(bank)[1])
        genes = ((i+.5)/len(names), rng.random(), rng.random(), rng.random())
        if names[i] == "whole_body_spline":
            knots = int(SPLINE_OVERLAY_CFG.get("knots", 7))
            extra = []
            for _ in range(knots):
                extra.append(max(0.0, min(1.0, self.noise_rng.gauss(0.68, 0.20))))  # vx
                extra.append(max(0.0, min(1.0, self.noise_rng.gauss(0.50, 0.18))))  # vy
                extra.append(max(0.0, min(1.0, self.noise_rng.gauss(0.50, 0.18))))  # yaw
                for _ in range(29):
                    extra.append(max(0.0, min(1.0, self.noise_rng.gauss(0.50, 0.22))))
            return (*genes, *extra)
        if goal["surface"] not in BALLS_BY_ID:
            return genes
        dimensions = 2 if self.sample_goals else 0
        if self.pink_noise:
            dimensions += self.noise_knots*self.noise.shape[1] if self.noise_knots else 1
        return (*genes,*(self.noise_rng.random() for _ in range(dimensions)))

    def remember(self, tag, genes, fitness):
        # A warm start is an input vector. Physics and controller history still
        # start from the newly selected archive cell.
        bank = self.elites.setdefault(tag, [])
        genes = tuple(genes)
        for index, (previous, candidate) in enumerate(bank):
            if candidate == genes:
                if previous >= fitness:
                    return
                bank.pop(index)
                break
        bank.append((fitness, genes))
        bank.sort(reverse=True)
        del bank[3:]

    def rollout(self, sim, cell, genes, *, stop_at_gate=False, min_frames=0,
                max_steps=None, restore=True, record=True):
        if restore:
            sim.restore(cell.snapshot)
        state = cell.state
        stage = state.stage
        goal = STAGES[stage]
        names = directive_names(goal)
        name = names[min(len(names)-1,int(genes[0]*len(names)))]
        low,high,max_wait,max_overlay = PORTFOLIO[name]
        speed = low+(high-low)*genes[1]
        timing = round(max_wait*genes[2])
        alias = {"time_sweeper":"arm_brace","edge_line":"arm_brace","exit_line":"arm_brace","bound":"ball_bound",
                 "plant":"swing_clearance","wall_drive":"ramp_drive"}.get(name,name)
        modifier = max_overlay*genes[3]
        directive = Directive(alias,speed,1.7,timing,modifier)
        if name == "rebound":
            directive = Directive("ball_bound", speed, 2.0, overlay=modifier)
        tag = (stage,name)
        if record:
            self.tried[tag] += 1
        trace, score, best = [], 0.0, 0.0
        remaining = eta(state,stage)
        score_transfer = self.transfer_quality if is_ball_transfer(stage) else None
        initial_transfer = score_transfer(state) if score_transfer else 0.
        horizon = 80 if name != "time_sweeper" else 96
        if name == "whole_body_spline":
            horizon = int(SPLINE_OVERLAY_CFG.get("horizon", 96))
        if max_steps is not None:
            horizon = max_steps
        horizon = max(horizon, min_frames)
        wb_knots = None
        if name == "whole_body_spline":
            k_count = int(SPLINE_OVERLAY_CFG.get("knots", 7))
            ov_lim = float(SPLINE_OVERLAY_CFG.get("overlay_limit", 0.62))
            vb = SPLINE_OVERLAY_CFG.get("vel_bounds", [[-0.60, 2.45], [-0.55, 0.55], [-0.85, 0.85]])
            raw = genes[4:]
            need = k_count * (3 + sim.model.nu)
            if len(raw) >= need:
                arr = np.asarray(raw[:need], dtype=float).reshape(k_count, 3 + sim.model.nu)
                wb_knots = np.zeros_like(arr)
                for c in range(3):
                    lo, hi = vb[c]
                    wb_knots[:, c] = lo + arr[:, c] * (hi - lo)
                wb_knots[:, 3:] = (2.0 * arr[:, 3:] - 1.0) * ov_lim
            else:
                # Fallback 29-DoF whole-body ramp climb prior when called with a 4-tuple gene
                wb_knots = np.zeros((k_count, 3 + sim.model.nu), dtype=float)
                wb_knots[:, 0] = speed
                g_ov = max(0.20, modifier)
                wb_knots[:, 3 + sim.joint_index["left_hip_roll_joint"]] = 0.22 * g_ov
                wb_knots[:, 3 + sim.joint_index["right_hip_roll_joint"]] = -0.22 * g_ov
                wb_knots[:, 3 + sim.joint_index["left_ankle_pitch_joint"]] = -0.55 * g_ov
                wb_knots[:, 3 + sim.joint_index["right_ankle_pitch_joint"]] = -0.55 * g_ov
                wb_knots[:, 3 + sim.joint_index["waist_pitch_joint"]] = 0.18 * g_ov
        airborne=0
        crossed_at = None
        loading_frames = 0
        ball_goal = goal["surface"] in BALLS_BY_ID
        use_spline = (self.spline_takeoff and name in SPLINE_DIRECTIVES and stage > 0
                      and (ball_goal or is_ball_transfer(stage)))
        spline = None
        launch_tick = 0
        perturbations = genes[4:]
        goal_dx,goal_dy = 0.,0.
        if self.sample_goals and ball_goal:
            goal_dx,goal_dy = (.14*(2.*value-1.) for value in perturbations[:2])
            perturbations = perturbations[2:]
        noisy_ball = self.noise is not None and ball_goal
        if noisy_ball:
            noise_joints = [sim.joint_index[f"{side}_{joint}_joint"]
                            for side in ("left","right")
                            for joint in ("hip_pitch","knee","ankle_pitch")]
            amplitudes = self.pink_noise*(2.*np.array(perturbations)-1.)
            if self.noise_knots:
                knots = amplitudes.reshape(self.noise_knots,-1)
                knot_frames = np.linspace(0,24,self.noise_knots)
                amplitudes = np.column_stack(
                    [np.interp(np.arange(horizon),knot_frames,channel) for channel in knots.T]
                )
        # Give even a last-frame crossing seven more controls to prove it
        # survives. The settled final platform already has a dwell check.
        for tick in range(horizon if stop_at_gate or max_steps is not None else horizon + 7):
            if tick >= horizon and crossed_at is None:
                break
            y = goal["target_y"]+goal_dy
            if name == "edge_line":
                y += (genes[2]-.5)*.24
            if name == "exit_line":
                # Sample when to start moving toward the next foothold.
                exit_y = -.18+.34*genes[2]
                onset = 2.17+.38*genes[3]
                blend = max(0.,min(1.,(state.xyz[0]-onset)/.30))
                y = blend*(exit_y-.18*state.velocity[1])
            if name == "bound":
                y += 0.7 * state.ball_motion[1] if state.ball_motion else 0
            if name == "time_sweeper" and not sim.parked_poles:
                controlled_speed,y = sweeper_control(state,speed, .11*(genes[2]-.5))
                directive = Directive("arm_brace",controlled_speed,2.3,overlay=.17*genes[3])
            if name == "adaptive_bound":
                active_goal = STAGES[state.stage]
                active_ball = BALLS_BY_ID.get(active_goal["surface"])
                next_goal = STAGES[min(state.stage+1,len(STAGES)-1)]
                if state.ball_support_normal > .18:
                    # Redirect only after the foot makes contact with the intended ball.
                    target_y = next_goal["target_y"] if state.intended_contact else active_goal["target_y"]+goal_dy
                    load = (state.support_ball_vz < -.06 and state.ball_support_normal > .55
                            and loading_frames < min(timing, 3))
                    loading_frames += int(load)
                    command = split_takeoff(sim,state,speed,target_y,tick,.65+modifier,
                                            int(genes[2]>.5),lateral_gain=1.5,
                                            load_stance=load,bank_gain=.8+genes[3])
                elif active_ball and not state.stance:
                    center = sim.data.geom(active_ball["id"]).xpos
                    base = Directive("sprint",speed,2.4).command(sim,state,float(center[1]),tick)
                    side = "left" if genes[2] < .5 else "right"
                    target = ball_ankle_target(center,active_ball,-.11+goal_dx,
                                               goal_dy+.12*(genes[3]-.5),self.sample_goals)
                    command = ankle_reference(sim,base,side,target,.74)
                else:
                    command = Directive("ball_bound",speed,2.6,overlay=modifier).command(sim,state,y,tick)
            elif name in TAKEOFF_DIRECTIVES:
                next_goal = STAGES[min(stage+1,len(STAGES)-1)]
                if state.stage > stage or state.ball_support_normal > .10 or tick >= timing:
                    load = (name == "phase_takeoff" and state.ball_support_normal > .35
                            and state.support_ball_vz < -.03 and loading_frames < timing)
                    loading_frames += int(load)
                    command = split_takeoff(sim,state,speed,next_goal["target_y"],tick,
                                            .60+modifier,int(genes[2] >= .5),
                                            lateral_gain=1.3 if name != "split_takeoff" else 0.,
                                            load_stance=load,
                                            bank_gain=3.2*(genes[3]-.5) if name == "bank_takeoff" else 0.)
                else:
                    command = directive.command(sim,state,y,tick)
            elif name == "ankle_reach":
                ball = BALLS_BY_ID[goal["surface"]]
                center = sim.data.geom(ball["id"]).xpos
                base = Directive("sprint",speed,2.6).command(sim,state,float(center[1]),tick)
                if state.stance == 3 and tick < timing:
                    command = launch_input(sim,state,0,speed,0,7,0,.86,target_y=float(center[1]))
                else:
                    lead = 1 if state.stance == 1 else 0 if state.stance == 2 else int(genes[2]>.5)
                    side = ("left","right")[lead]
                    target = ball_ankle_target(center,ball,-.14+goal_dx,
                                               goal_dy+.14*(genes[3]-.5),self.sample_goals)
                    command = ankle_reference(sim,base,side,target,.5+modifier)
            elif name in ("target_ball", "center_plant"):
                ball = BALLS_BY_ID[goal["surface"]]
                # The seven-frame follow-through still targets this ball even
                # after the atlas has switched to an unrelated surface.
                bx, by, bz = sim.data.geom(goal["surface"]).xpos
                bx += goal_dx
                by += goal_dy
                base = Directive("sprint",speed,2.6).command(sim,state,by,tick)
                if state.stance and airborne == 0 and tick < timing:
                    command = launch_input(sim,state,0,speed,0,8,0,.8,target_y=by)
                else:
                    airborne += int(not state.stance)
                    lead = 0 if genes[3] < .5 else 1
                    center_plant = name == "center_plant"
                    if center_plant and state.stance in (1, 2):
                        lead = 1 if state.stance == 1 else 0
                    hip_y = .105 if lead == 0 else -.105
                    dx, dy = bx-state.xyz[0]-.17, by-state.xyz[1]
                    forward = dx*math.cos(state.yaw)+dy*math.sin(state.yaw)
                    lateral = dy*math.cos(state.yaw)-dx*math.sin(state.yaw)-hip_y
                    reach = max(.05,min(.51,forward))
                    down = max(.30,min(.555,state.xyz[2]-bz-ball["radius"]-.11))
                    if center_plant:
                        lateral += .15*(genes[3]-.5)
                    command = plant_reference(sim,base,lead,reach,.7+.3*genes[1],
                                              relative_down=down,lateral=lateral,
                                              lead_only=center_plant)
            elif name in ("parkour_transfer", "spring_release"):
                target_x=goal["gate_x"]+.23
                target_in_flight=target_x-state.xyz[0]
                if not state.stance:
                    airborne+=1
                base=Directive("reorient",min(.8,speed),1.9).command(sim,state,y,tick)
                if name == "spring_release" and state.ball_support_normal > .35:
                    # A curved, sprung foothold gives only a short window for leg extension.
                    command = launch_input(sim,state,timing,speed,0,8,0,
                                           .72+.41*genes[3],target_y=y)
                elif abs(state.yaw)>.60 and state.stance and tick<18:
                    command=Directive("reorient",.38,1.55).command(sim,state,y,tick)
                elif state.stance and target_in_flight>.14 and airborne==0:
                    command=launch_input(sim,state,max(0,tick-timing),speed,4,
                                         8+round(genes[2]*4),11,.72+.41*genes[3],target_y=y)
                elif not state.stance and airborne>=3:
                    lead=0 if y>state.xyz[1] else 1
                    reach=max(.18,min(.42,target_in_flight+.12))
                    command=plant_reference(sim,base,lead,reach,.68+.30*genes[3])
                else:
                    command=base
            elif name == "rebound" and tick < timing and state.stance:
                crouch = Directive("swing_clearance", speed*.76, 2.0, overlay=modifier*.65)
                command = crouch.command(sim,state,y,tick)
            elif name == "dodge_punch_wall":
                # Godfather Secret #2: predict sideways punching ram stroke at arrival and
                # shift smoothly into the safe +y lane or hold briefly before the ram window.
                x_now = state.xyz[0]
                dodge_y = y
                ctl_spd = speed
                if getattr(sim, "punch_wall", False) and "punch_wall" in ATLAS:
                    rams = ATLAS["punch_wall"]["rams"]
                    ahead = [r for r in rams if r["x"] >= x_now - 0.18]
                    if ahead:
                        ram = ahead[0]
                        dist = max(0.0, ram["x"] - x_now)
                        if dist < 0.95:
                            arrival = min(0.55, dist / max(0.45, state.velocity[0], speed * 0.75))
                            t_arr = state.obstacle_time + arrival
                            wave = 0.5 * (1.0 + math.sin(2.0 * math.pi * t_arr / ram["period"] + ram["phase"]))
                            ext = ram["stroke"] * (wave ** 3)
                            if ext > 0.22:
                                # Shift toward +y (away from wall_y = -0.68) with arm brace
                                dodge_y = min(0.36, y + 0.24 + 0.14 * genes[2])
                                if 0.20 < dist < 0.55 and ext > 0.42:
                                    ctl_spd = min(speed, 0.38)
                command = Directive("arm_brace", ctl_spd, 2.3, overlay=modifier).command(sim, state, dodge_y, tick)
            elif name in ("ramp_climb", "crest_vault"):
                # Stay on centered sprint (arms slightly tucked) on flat warp_entry until x >= 6.92,
                # then engage slope-aware dorsiflexed uphill climbing on warp_middle (20 deg) & warp_crest (36 deg).
                base = Directive("sprint", speed, 2.2).command(sim, state, y, tick)
                ov = np.zeros(sim.model.nu)
                gain = max(.20, modifier)
                x_now = state.xyz[0]
                if x_now < 6.92:
                    ov[sim.joint_index["left_shoulder_pitch_joint"]] = .25 * gain
                    ov[sim.joint_index["right_shoulder_pitch_joint"]] = .25 * gain
                    ov[sim.joint_index["left_elbow_joint"]] = .18 * gain
                    ov[sim.joint_index["right_elbow_joint"]] = .18 * gain
                    command = (*base, *map(float, ov))
                else:
                    steep = 1.0 if (name == "crest_vault" or x_now >= 7.80) else 0.80
                    taper = float(np.clip((8.78 - x_now) / .35, .15, 1.0)) if x_now > 8.43 else 1.0
                    g = gain * taper
                    ov[sim.joint_index["waist_pitch_joint"]] = .10 * g * steep
                    ov[sim.joint_index["left_shoulder_pitch_joint"]] = .42 * g
                    ov[sim.joint_index["right_shoulder_pitch_joint"]] = .42 * g
                    ov[sim.joint_index["left_elbow_joint"]] = .25 * g
                    ov[sim.joint_index["right_elbow_joint"]] = .25 * g
                    sw_hip = -.50 * g * steep
                    sw_knee = .82 * g
                    sw_ank = -.88 * g * steep
                    st_hip = .32 * g * steep
                    st_knee = -.52 * g
                    st_ank = -.95 * g * steep
                    if state.stance in (1, 2):
                        st_side, sw_side = ("left", "right") if state.stance == 1 else ("right", "left")
                        ov[sim.joint_index[f"{sw_side}_hip_pitch_joint"]] = sw_hip
                        ov[sim.joint_index[f"{sw_side}_knee_joint"]] = sw_knee
                        ov[sim.joint_index[f"{sw_side}_ankle_pitch_joint"]] = sw_ank
                        ov[sim.joint_index[f"{st_side}_hip_pitch_joint"]] = st_hip
                        ov[sim.joint_index[f"{st_side}_knee_joint"]] = st_knee
                        ov[sim.joint_index[f"{st_side}_ankle_pitch_joint"]] = st_ank
                    elif state.stance == 3:
                        lx = float(sim.data.xpos[sim.ordered_feet[0], 0])
                        rx = float(sim.data.xpos[sim.ordered_feet[1], 0])
                        lead, trail = ("left", "right") if lx >= rx else ("right", "left")
                        ov[sim.joint_index[f"{lead}_hip_pitch_joint"]] = .5 * sw_hip
                        ov[sim.joint_index[f"{lead}_knee_joint"]] = .25 * sw_knee
                        ov[sim.joint_index[f"{lead}_ankle_pitch_joint"]] = sw_ank * .6
                        ov[sim.joint_index[f"{trail}_hip_pitch_joint"]] = st_hip
                        ov[sim.joint_index[f"{trail}_knee_joint"]] = st_knee
                        ov[sim.joint_index[f"{trail}_ankle_pitch_joint"]] = st_ank
                    else:
                        lead = "left" if genes[2] < .5 else "right"
                        trail = "right" if lead == "left" else "left"
                        ov[sim.joint_index[f"{lead}_hip_pitch_joint"]] = -.85 * g
                        ov[sim.joint_index[f"{lead}_knee_joint"]] = .45 * g
                        ov[sim.joint_index[f"{lead}_ankle_pitch_joint"]] = sw_ank
                        ov[sim.joint_index[f"{trail}_hip_pitch_joint"]] = .25 * g
                        ov[sim.joint_index[f"{trail}_knee_joint"]] = .50 * g
                        ov[sim.joint_index[f"{trail}_ankle_pitch_joint"]] = sw_ank
                    command = (*base, *map(float, ov))
            elif name == "whole_body_spline" and wb_knots is not None:
                # Full 29-DoF smooth knot-spline directive overlay (configured in atlas.json).
                if (state.stage >= 7 and state.xyz[0] >= 8.78
                        and (state.support & sim.stage_mask[7])):
                    vx = float(np.clip((8.98 - state.xyz[0]) * 1.4, -0.20, 0.55))
                    vy = float(np.clip((0.03 - state.xyz[1]) * 1.6, -0.25, 0.25))
                    yw = float(np.clip(-2.2 * state.yaw, -0.40, 0.40))
                    command = (vx, vy, yw)
                else:
                    k_count = wb_knots.shape[0]
                    span = max(1, horizon - 15)
                    u = min(tick / span, 1.0) * (k_count - 1)
                    i0 = min(int(u), k_count - 1)
                    i1 = min(i0 + 1, k_count - 1)
                    frac = u - i0
                    row = (1.0 - frac) * wb_knots[i0] + frac * wb_knots[i1]
                    command = tuple(float(v) for v in row)
            elif name == "finish_press":
                # Smoothly decelerate on the finish platform and reach forward to press the buzzer.
                stop_x = 8.92 + .18 * genes[2]
                cmd_spd = float(np.clip((stop_x - state.xyz[0]) * 1.9 - .35 * max(0., state.velocity[0]), 0., speed))
                base = Directive("brake", cmd_spd, 2.2).command(sim, state, y, tick)
                ov = np.zeros(sim.model.nu)
                reach = float(np.clip((state.xyz[0] - 8.65) / .28, 0., 1.))
                if reach > 0.0:
                    arm_gain = max(.45, modifier) * reach
                    ov[sim.joint_index["waist_pitch_joint"]] = .32 * arm_gain
                    ov[sim.joint_index["left_shoulder_pitch_joint"]] = -1.0 * arm_gain
                    ov[sim.joint_index["right_shoulder_pitch_joint"]] = -1.0 * arm_gain
                    ov[sim.joint_index["left_shoulder_roll_joint"]] = -.35 * arm_gain
                    ov[sim.joint_index["right_shoulder_roll_joint"]] = .35 * arm_gain
                    ov[sim.joint_index["left_elbow_joint"]] = -1.0 * arm_gain
                    ov[sim.joint_index["right_elbow_joint"]] = -1.0 * arm_gain
                command = (*base, *map(float, ov))
            else:
                command = directive.command(sim,state,y,tick,stop_x=9.12 if name=="brake" else None)
            if use_spline:
                if (spline is None and state.stage == stage and state.support & sim.stage_mask[stage-1]
                        and not state.intended_contact and 0 < goal["gate_x"]-state.xyz[0] < .88):
                    spline = BallTakeoff(sim, state, stage, genes)
                    launch_tick = tick
                    self.spline_launches[tag] += 1
                if spline is not None:
                    command = spline.command(command, tick-launch_tick)
            if noisy_ball:
                offsets = np.zeros(sim.model.nu) if len(command) == 3 else np.array(command[3:])
                noise_tick = min(tick, horizon-1)
                noise = self.noise[noise_tick % len(self.noise)]
                if self.noise_knots:
                    noise = noise*(amplitudes[noise_tick]/self.pink_noise)
                perturbation = noise[:6]
                if self.coupled_noise:
                    support = (.55,-.84,.74)
                    swing = (-.83,.65,-.46)
                    mix = np.array([support if state.stance & (1 << limb) else swing
                                    for limb in range(2)]).ravel()
                    perturbation = mix*noise[6]+np.sqrt(1.-mix**2)*perturbation
                scale = self.pink_noise if self.noise_knots else amplitudes[0]
                perturbation = scale*np.clip(perturbation,-2.,2.)
                if offsets.size == 2*sim.model.nu:
                    perturbation *= offsets[sim.model.nu+np.array(noise_joints)] > 0
                offsets[noise_joints] += perturbation
                command = (*command[:3],*map(float,offsets))
            state = sim.step(command)
            current = eta(state,stage)
            if not math.isfinite(current):
                if record:
                    self.lost[tag] += 1
                return (False,best-.20 if crossed_at is None else score-2.),trace,True
            score += .99**tick*(remaining-current)
            improvement = score
            if score_transfer and state.stage == stage:
                improvement += .35*(score_transfer(state)-initial_transfer)
            best = max(best,improvement)
            remaining = current
            trace.append((command,sim.snapshot(),state))
            if state.stage > stage:
                if crossed_at is None:
                    crossed_at = tick
                if (state.stage < len(STAGES) and
                    (tick+1 < min_frames or (not stop_at_gate and tick-crossed_at < 7))):
                    continue
                if self.transfer_quality and is_ball_transfer(state.stage):
                    score += self.transfer_quality(state)
                fitness = (True, score)
                if record:
                    self.met[tag] += 1
                    self.remember(tag, genes, fitness)
                return fitness,trace,False
        fitness = (False, best)
        if record:
            self.remember(tag, genes, fitness)
        return fitness,trace,False

    def report(self):
        return [{"stage":STAGES[stage]["id"],"directive":name,"tried":tried,
                 "met":self.met[stage,name],"lost":self.lost[stage,name],
                 "elite_count":len(self.elites.get((stage,name), ())),"warm_seeds":self.warm_seeds[stage,name],
                 "spline_launches":self.spline_launches[stage,name]}
                for (stage,name),tried in sorted(self.tried.items())]
