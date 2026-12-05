"""Sample and verify a torque-driven launch from the balance-course finish deck."""
from ..artifact_paths import DATA

import argparse
from copy import copy
import hashlib
import json
import math
from pathlib import Path
import random
import time

import numpy as np

from .course import ATLAS, STAGES, Course, terrain_xml
from .directives import Directive, evaluate_jump
from .run import digest, fingerprint
from .sim import Humanoid

LIP = 5.805
LANDING = 6.305
LAUNCH_SURFACE = 5
LAND_SURFACE = 6


class JumpCourse(Course):
    overlay_limit = .62

    def __init__(self, kicker_rise=0.0, mat_height=.335, legacy=False, use_robot_facets=False):
        # The destination is physically separated from the finish deck by 0.50 m.
        self.mat_height = mat_height
        self.legacy = legacy
        if legacy:
            self.overlay_limit = .48
        softness = "" if legacy else 'solref=".026 .95"'
        xml = terrain_xml(True)+f'''
        <geom name="landing_mat" type="box" size=".68 .60 .075" pos="{LANDING+.68} .17 {mat_height-.075}"
              friction="1 .03 .002" {softness} rgba=".69 .25 .40 1"/>
        '''
        if kicker_rise:
            length=.46
            angle=math.atan2(kicker_rise,length)
            depth=.055
            xml+=f'<geom name="kicker" type="box" pos="{LIP-length/2+depth*math.sin(angle)} .17 {0.58+kicker_rise/2-depth*math.cos(angle)}" euler="0 {-angle} 0" size="{math.hypot(length,kicker_rise)/2} .50 {depth}" friction="1 .01 .002" rgba=".83 .56 .16 1"/>'
        Humanoid.__init__(self,xml)
        self.start_x = -3.45
        self.platforms = {self.model.geom(surface["id"]).id: index
                          for index,surface in enumerate(ATLAS["surfaces"],1)}
        self.platforms[self.model.geom("landing_mat").id] = LAND_SURFACE
        if kicker_rise:
            self.platforms[self.model.geom("kicker").id] = LAUNCH_SURFACE
        self.floor = self.model.geom("floor").id
        from .facets import RobotFacets
        self.robot_facets = RobotFacets(self) if use_robot_facets else None
        self.contact_meter = None
        self.foot_mask = {body: 1<<i for i,body in enumerate(sorted(self.foot_bodies))}
        self.reset()

    def observe_substep(self):
        if self.contact_meter:
            self.contact_meter.collect(self)

    def recoverable_posture(self, x, z, upright):
        if self.legacy:
            return super().recoverable_posture(x,z,upright)
        terrain_height = self.mat_height if x >= LIP-.10 else .58
        minimum_pelvis_height = terrain_height + .48
        return upright >= .65 and z >= minimum_pelvis_height

    def foot_contact_x(self, support):
        for_dist = []
        for contact in self.data.contact:
            a,b = map(int,contact.geom)
            if self.model.geom_bodyid[a] in self.foot_bodies:
                a,b = b,a
            if self.platforms.get(a) == support and self.model.geom_bodyid[b] in self.foot_bodies:
                for_dist.append(float(contact.pos[0]))
        return max(for_dist) if for_dist else None

    def step(self, command):
        if self.contact_meter:
            self.contact_meter.clear()
        if self.stage < 3:
            return super().step(command)
        self.advance(command)
        state = self.read()
        self.fallen = state.fallen
        self.stage = 4 if state.support & (1<<LAND_SURFACE) else 3
        return self.read()


def launch_input(sim, state, tick, speed, crouch, push, extension, gain, target_y=.17):
    target = Directive("sprint",speed,1.4).command(sim,state,target_y,tick)
    overlay = np.zeros(sim.model.nu)
    if tick < crouch:
        # Build room for extension while keeping the pelvis over the stance foot.
        hip, knee, ankle = (-.29,.43,-.18)
    elif tick < crouch+push:
        hip, knee, ankle = (.21,-.45,.36)
    elif not state.stance and tick < crouch+push+extension:
        hip, knee, ankle = (-.20,.38,-.12)
    else:
        return target
    for idx, side in enumerate(("left","right")):
        weight = 1.0 if state.stance & (1<<idx) or not state.stance else .48
        for name,value in (("hip_pitch",hip),("knee",knee),("ankle_pitch",ankle)):
            overlay[sim.joint_index[f"{side}_{name}_joint"]] = value*gain*weight
        if tick < crouch+push:
            overlay[sim.joint_index[f"{side}_shoulder_pitch_joint"]] = -.22*gain
    return (*target,*(float(v) for v in overlay))


class JumpMeasure:
    def __init__(self):
        self.peak_x = 0.
        self.air = 0
        self.takeoff = None
        self.touchdown = None
        self.settled = 0
        self.launch_foot_x = self.land_foot_x = None

    def update(self, tick, before, state, deck_contact, mat_contact):
        self.peak_x = max(self.peak_x,float(state.xyz[0]))
        on_deck = bool(before.support & (1<<LAUNCH_SURFACE))
        if on_deck and not state.stance and state.xyz[0]>5.32:
            self.takeoff = (tick,float(state.xyz[0]),float(state.velocity[2]))
            self.launch_foot_x = deck_contact
            self.air = 1
            self.touchdown = None
        elif not state.stance and self.takeoff and not self.touchdown:
            self.air += 1
        elif state.stance and self.takeoff and not self.touchdown:
            if state.support & (1<<LAND_SURFACE):
                self.touchdown = (tick,float(state.xyz[0]))
                self.land_foot_x = mat_contact
            else:
                self.takeoff = None
                self.air = 0
        if self.touchdown and state.support & (1<<LAND_SURFACE) and math.hypot(*state.velocity[:2]) < .19:
            self.settled += 1
        else:
            self.settled = 0

    @property
    def valid(self):
        return (self.takeoff is not None and self.touchdown is not None and self.air >= 4
                and self.takeoff[2] > .08 and self.launch_foot_x is not None
                and self.land_foot_x is not None and self.land_foot_x-self.launch_foot_x >= LANDING-LIP-.008
                and self.settled >= 9)

    def result(self):
        return {"landing":self.touchdown,"takeoff":self.takeoff,"air_frames":self.air,
                "settled_frames":self.settled,"completed":self.valid,"maximum_x":self.peak_x,
                "launch_foot_x":self.launch_foot_x,"land_foot_x":self.land_foot_x}


def replay(sim, commands, on_frame=None, allow_terminal_fall=False):
    sim.reset()
    result = JumpMeasure()
    split = len(commands)//2
    checkpoint = sim.snapshot()
    marks = []
    for tick,cmd in enumerate(commands,1):
        before = sim.read()
        deck = sim.foot_contact_x(LAUNCH_SURFACE)
        state = sim.step(cmd)
        if state.fallen and (not allow_terminal_fall or tick != len(commands)):
            raise ValueError(f"fell at frame {tick}")
        result.update(tick,before,state,deck,sim.foot_contact_x(LAND_SURFACE))
        if state.stage > before.stage:
            marks.append(tick)
        if tick == split:
            checkpoint = sim.snapshot()
        if on_frame:
            on_frame(tick,state)
    expected = digest(sim.snapshot())
    sim.restore(checkpoint)
    for command in commands[split:]:
        sim.step(command)
    if digest(sim.snapshot()) != expected:
        raise ValueError("jump checkpoint replay diverged")
    return {**result.result(), "fell": state.fallen},marks,expected


def plant_reference(sim, command, lead, reach, weight, *, relative_down=.475, lateral=None,
                    lead_only=False):
    """Plan a reachable sagittal ankle target and blend the selected leg joints."""
    desired,mask=np.zeros(sim.model.nu),np.zeros(sim.model.nu)
    thigh,shank=.28,.295
    for i,side in enumerate(("left","right")):
        if lead_only and i != lead:
            continue
        forward=reach if i==lead else reach*.66
        length=min(thigh+shank-.009,math.hypot(forward,relative_down))
        knee=math.acos(np.clip((length**2-thigh**2-shank**2)/(2*thigh*shank),-1,1))
        hip=math.atan2(-forward,relative_down)-math.atan2(shank*math.sin(knee),thigh+shank*math.cos(knee))
        ankle=-(hip+knee)
        for joint,reference in (("hip_pitch",hip),("knee",knee),("ankle_pitch",ankle)):
            index=sim.joint_index[f"{side}_{joint}_joint"]
            desired[index],mask[index]=reference,weight
        if i == lead and lateral is not None:
            index = sim.joint_index[f"{side}_hip_roll_joint"]
            desired[index] = np.clip(math.atan2(lateral, relative_down), -.37, .37)
            mask[index] = weight
    return (*command,*(float(v) for v in desired),*(float(v) for v in mask))

def settle_from_flight(sim, anchor):
    tick, checkpoint, prefix, base = anchor
    for plan in range(24):
        sim.restore(checkpoint)
        measure = copy(base)
        commands = list(prefix)
        approach = (1.18, 1.45, .90)[plan%3]
        reach = (.32,.45,.56)[(plan//3)%3]
        soften = (.13,.22)[(plan//9)%2]
        first_contact = None
        for frame in range(tick,tick+130):
            state=sim.read()
            if state.support & (1<<LAND_SURFACE) and first_contact is None:
                first_contact = frame
            grounded_frames = frame-first_contact if first_contact is not None else 0
            speed = approach if grounded_frames < 19 else max(.35,approach-.045*(grounded_frames-19))
            command = Directive("plant",speed,1.8).command(
                sim,state,.17,frame,7.13 if grounded_frames>20 else None)
            overlay = np.zeros(sim.model.nu)
            # Plant the aft foot ahead of the pelvis before contact, then absorb the load.
            left, right = sorted(sim.foot_bodies)
            lead = 0 if sim.data.xpos[left,0] > sim.data.xpos[right,0] else 1
            if first_contact is None or grounded_frames < 12:
                for i,side in enumerate(("left","right")):
                    if first_contact is None:
                        hip = -reach if i==lead else -.60*reach
                        knee = -.10 if i==lead else .12
                        ankle = -.12
                    else:
                        hip = -.075 if state.stance & (1<<i) else -.12
                        knee = soften if grounded_frames < 5 else -.08
                        ankle = -.075
                    for joint,val in (("hip_pitch",hip),("knee",knee),("ankle_pitch",ankle)):
                        overlay[sim.joint_index[f"{side}_{joint}_joint"]] = val
                    overlay[sim.joint_index[f"{side}_shoulder_roll_joint"]] = .12 if i==0 else -.12
                if first_contact is None and plan>=18:
                    command=plant_reference(sim,command,lead,.28+.065*(plan%3),.75+.2*(plan//3%2))
                else:
                    command=(*command,*(float(value) for value in overlay))
            deck=sim.foot_contact_x(LAUNCH_SURFACE)
            current=sim.step(command)
            commands.append(command)
            measure.update(frame+1,state,current,deck,sim.foot_contact_x(LAND_SURFACE))
            if current.fallen or measure.valid:
                break
        if measure.valid and not current.fallen:
            return commands,measure
    return None

def search(sim, seed_commands, seconds, gene_seed=None):
    checkpoints = []
    for index,command in enumerate(seed_commands):
        before = sim.read()
        if before.xyz[0] > 4.45 and len(checkpoints)<45:
            checkpoints.append((index,sim.snapshot()))
        sim.step(command)
        if sim.fallen or before.xyz[0]>5.35:
            break
    if not checkpoints:
        raise ValueError("seed replay missed the launch deck")
    rng = random.Random(324)
    started=time.monotonic()
    best=None
    attempt=0
    elite = []
    tried_catches = 0
    while time.monotonic()-started<seconds:
        attempt+=1
        idx = rng.randrange(min(30,len(checkpoints)))
        speed=rng.uniform(.98,1.86)
        launch_x=rng.uniform(5.05,5.66)
        crouch=rng.randint(0,10)
        push=rng.randint(4,12)
        extension=rng.randint(3,15)
        gain=rng.choice((0,.55,.8,1.0))
        if gene_seed and attempt==1:
            idx,speed,launch_x,crouch,push,extension,gain = gene_seed
            idx = min(idx,len(checkpoints)-1)
        elif attempt > 12 and elite and rng.random() < .70:
            _, (idx,speed,launch_x,crouch,push,extension,gain) = rng.choice(elite)
            idx = max(0,min(len(checkpoints)-1,idx+rng.randint(-3,3)))
            speed = min(1.98,max(.82,rng.gauss(speed,.10)))
            launch_x = min(5.72,max(4.97,rng.gauss(launch_x,.059)))
            crouch = max(0,min(15,crouch+rng.randint(-3,3)))
            push = max(3,min(16,push+rng.randint(-2,2)))
            extension = max(2,min(17,extension+rng.randint(-3,3)))
            gain = max(.28,min(1.15,rng.gauss(gain,.14)))
        index,checkpoint = checkpoints[idx]
        sim.restore(checkpoint)
        measure=JumpMeasure()
        begin=None
        anchors=[]
        commands=list(seed_commands[:index])
        for tick in range(index,index+180):
            before=sim.read()
            x=before.xyz[0]
            if before.support & (1<<LAND_SURFACE):
                command=Directive("brake",.67,1.4).command(sim,before,.17,tick,6.98)
            else:
                if begin is None and x>=launch_x:
                    begin=tick
                if begin is None:
                    command=Directive("sprint",speed,1.4).command(sim,before,.17,tick)
                else:
                    command=launch_input(sim,before,tick-begin,speed,crouch,push,extension,gain)
            if measure.takeoff and measure.takeoff[2]>.08 and not measure.touchdown:
                if before.xyz[0] > 6.02 and before.velocity[2] < -.15:
                    foot_z=min(float(sim.data.xpos[foot,2]) for foot in sim.foot_bodies)-.035
                    predicted=evaluate_jump(before,"flight",foot_z=foot_z,mat_height=sim.mat_height,
                                            landing_x=LANDING,mass=0)
                    error=abs(predicted.predicted_touchdown_x-(LANDING+.22))
                    # Keep a range of lead times. Shorter is not better once a step
                    # is required to catch the centre of mass.
                    score=error+.25*abs(predicted.eta_s-.13)
                    anchors.append((score,(tick,sim.snapshot(),tuple(commands),copy(measure))))
            deck = sim.foot_contact_x(LAUNCH_SURFACE)
            state=sim.step(command)
            commands.append(command)
            measure.update(tick+1,before,state,deck,sim.foot_contact_x(LAND_SURFACE))
            if state.fallen or measure.valid:
                break
        launched = bool(measure.takeoff and measure.takeoff[2]>.08)
        rank=(measure.valid,launched and measure.touchdown is not None,launched,
              measure.settled,measure.peak_x,measure.air)
        genes = (idx,speed,launch_x,crouch,push,extension,gain)
        elite.append((rank,genes))
        elite = sorted(elite,reverse=True)[:12]
        if best is None or rank>best[0]:
            print(attempt,rank,measure.result(),flush=True)
            best=(rank,commands,genes)
        if measure.valid and not state.fallen:
            return best,attempt
        if launched and measure.touchdown and anchors and tried_catches < 24:
            tried_catches += 1
            recover = settle_from_flight(sim,min(anchors,key=lambda anchor:anchor[0])[1])
            if recover:
                recovered,land = recover
                print("RECOVERED",attempt,land.result(),flush=True)
                return ((True,True,True,land.settled,land.peak_x,land.air),
                        recovered,genes),attempt
    return best,attempt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds",type=float,default=100)
    parser.add_argument("--kicker-rise",type=float,default=0.0)
    parser.add_argument("--mat-height",type=float,default=.335)
    parser.add_argument("--landing-seed",type=Path)
    parser.add_argument("--approach",type=Path,default=DATA / "fast_balance.json")
    parser.add_argument("--gene-seed",type=Path)
    parser.add_argument("--attempt-output", type=Path, help="Save the best reset-verified failed attempt.")
    parser.add_argument("--output",type=Path,default=DATA / "long_jump.json")
    args=parser.parse_args()
    sim=JumpCourse(args.kicker_rise,args.mat_height)
    seed=json.loads(args.approach.read_text())["commands"]
    genes=json.loads(args.gene_seed.read_text())["genes"] if args.gene_seed else None
    best = None
    attempts = 0
    if args.landing_seed:
        prior=json.loads(args.landing_seed.read_text())
        approach_commands=prior["commands"]
        branch_tick=prior["landing"][0]-7
        measure=JumpMeasure()
        for tick,command in enumerate(approach_commands[:branch_tick],1):
            before=sim.read()
            deck=sim.foot_contact_x(LAUNCH_SURFACE)
            current=sim.step(command)
            measure.update(tick,before,current,deck,sim.foot_contact_x(LAND_SURFACE))
        candidate=settle_from_flight(sim,(branch_tick,sim.snapshot(),approach_commands[:branch_tick],measure))
        if candidate:
            commands,land=candidate
            best=((True,True,True,land.settled,land.peak_x,land.air),commands,())
        sim.reset()
    if best is None:
        best,attempts=search(sim,seed,args.seconds,genes)
    if best is None:
        raise RuntimeError("No jump samples were evaluated")
    _,commands,genes=best
    outcome,marks,checksum=replay(JumpCourse(args.kicker_rise,args.mat_height),commands,allow_terminal_fall=True)
    completed=outcome["completed"] and not outcome["fell"]
    key=hashlib.sha256((fingerprint()+f"|jump:{LIP}:{LANDING}:{args.kicker_rise}:{args.mat_height}").encode()).hexdigest()
    payload={"profile":"long_jump_v1","model_sha256":key,"commands":commands,
             "final_state_sha256":checksum,"milestones":marks,"attempts":attempts,
             "genes":genes,"gap_m":LANDING-LIP,"kicker_rise":args.kicker_rise,"mat_height":args.mat_height,**outcome}
    payload["completed"] = completed
    destination = args.output if completed else args.attempt_output
    if destination:
        destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_text(json.dumps(payload,separators=(",",":"))+"\n")
    if not completed:
        print(f"No settled landing after {attempts} samples; best={best[0]}", flush=True)
    print(json.dumps({k:v for k,v in payload.items() if k!="commands"},indent=2))


if __name__=="__main__":
    main()
