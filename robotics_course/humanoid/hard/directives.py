"""Stage-local named directive portfolio and ETA for dynamic obstacles."""
from collections import Counter
import math
import numpy as np

from ..directives import Directive
from ..jump import launch_input, plant_reference
from .course import ATLAS, BALLS_BY_ID, STAGES, is_ball_transfer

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
    "reorient": (.20,.73,0,0.0),
    "wall_drive": (.80,1.48,22,.23),
    "brake": (.38,.94,0,0.0),
    "recover": (.30,.68,19,.18),
}

BALL_DIRECTIVES = ("bound", "rebound", "parkour_transfer", "spring_release", "split_takeoff",
                   "center_plant", "lateral_takeoff", "phase_takeoff", "target_ball",
                   "plant", "reorient", "sprint")


def directive_names(goal):
    if "directives" in goal:
        return goal["directives"]
    if goal["surface"] in BALLS_BY_ID:
        return BALL_DIRECTIVES
    raise ValueError(f"stage {goal['id']} needs explicit directives")


def eta(state, start_stage):
    if state.fallen:
        return math.inf
    if state.stage > start_stage:
        return 0.0
    stage = STAGES[start_stage]
    distance = max(.05, stage["gate_x"]-state.xyz[0])
    lateral = abs(stage["target_y"]-state.xyz[1])
    return (distance/.95 + lateral/.45 + .31*abs(state.yaw) + .08*abs(state.pitch)
            + (.35*math.hypot(*state.velocity[:2]) if stage["id"] == "finish_hold" else 0.0))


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
                  load_stance=False):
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
    return (*base, *map(float, overlay))


class Directives:
    def __init__(self, transfer_quality=None):
        self.tried = Counter()
        self.met = Counter()
        self.lost = Counter()
        self.transfer_quality = transfer_quality

    def mutate(self, rng, genes):
        return tuple(max(0.0,min(1.0,rng.gauss(value,.25))) for value in genes)

    def seed(self, rng, state):
        goal = STAGES[state.stage]
        names = directive_names(goal)
        weights = [(self.met[state.stage,name]+1)/(self.tried[state.stage,name]+2) for name in names]
        if goal["surface"] in BALLS_BY_ID:
            weights = [weight*(1.55 if name=="parkour_transfer" else 1)
                       for name,weight in zip(names,weights)]
        if state.stage==1:
            weights = [weight*(1.8 if name=="time_sweeper" else 1)
                       for name,weight in zip(names,weights)]
        # The base probabilities decay on failure, while uniform mixing keeps rare timings alive.
        i = rng.choices(range(len(names)), [w+.08 for w in weights])[0]
        return ((i+.5)/len(names), rng.random(), rng.random(), rng.random())

    def rollout(self, sim, cell, genes):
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
        self.tried[tag] += 1
        trace, score, best = [], 0.0, 0.0
        remaining = eta(state,stage)
        horizon = 80 if name != "time_sweeper" else 96
        airborne=0
        crossed_at = None
        loading_frames = 0
        for tick in range(horizon):
            y = goal["target_y"]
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
            if name in ("split_takeoff", "lateral_takeoff", "phase_takeoff"):
                next_goal = STAGES[min(stage+1,len(STAGES)-1)]
                if state.stage > stage or state.ball_support_normal > .10 or tick >= timing:
                    load = (name == "phase_takeoff" and state.ball_support_normal > .35
                            and state.support_ball_vz < -.03 and loading_frames < timing)
                    loading_frames += int(load)
                    command = split_takeoff(sim,state,speed,next_goal["target_y"],tick,
                                            .60+modifier,int(genes[2] >= .5),
                                            lateral_gain=1.3 if name != "split_takeoff" else 0.,
                                            load_stance=load)
                else:
                    command = directive.command(sim,state,y,tick)
            elif name in ("target_ball", "center_plant"):
                ball = BALLS_BY_ID[goal["surface"]]
                bx, by, bz = (ball[axis]+deflection for axis,deflection
                              in zip("xyz",state.ball_motion))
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
            else:
                command = directive.command(sim,state,y,tick,stop_x=9.12 if name=="brake" else None)
            state = sim.step(command)
            current = eta(state,stage)
            if not math.isfinite(current):
                if crossed_at is not None:
                    return (True,score-2.),trace,True
                self.lost[tag] += 1
                return (False,best-.20),trace,True
            score += .99**tick*(remaining-current)
            best = max(best,score)
            remaining = current
            trace.append((command,sim.snapshot(),state))
            if state.stage > stage:
                if crossed_at is None:
                    self.met[tag] += 1
                    crossed_at = tick
                if name in ("split_takeoff", "lateral_takeoff", "phase_takeoff") and state.stage == stage+1 and tick-crossed_at < 7:
                    continue
                if self.transfer_quality and is_ball_transfer(state.stage):
                    score += self.transfer_quality(state)
                return (True,score),trace,False
        return (False,best),trace,False

    def report(self):
        return [{"stage":STAGES[stage]["id"],"directive":name,"tried":tried,
                 "met":self.met[stage,name],"lost":self.lost[stage,name]}
                for (stage,name),tried in sorted(self.tried.items())]
