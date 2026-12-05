"""Start-conditioned gait directives with optional limb-target overlays."""
from dataclasses import dataclass
import math

import numpy as np


@dataclass(frozen=True)
class Directive:
    name: str
    speed: float
    lateral_gain: float
    phase_frames: int = 0
    overlay: float = 0.0

    def eligible(self, state):
        if state.fallen:
            return False
        if self.name in {"push_off", "swing_clearance"}:
            return state.stance in (1, 2)
        return True

    def command(self, sim, state, target_y, tick, stop_x=None):
        speed = self.speed
        if self.name == "wait_window" and tick < self.phase_frames:
            speed = 0
        if self.name == "reorient":
            speed *= max(.2, math.cos(state.yaw)**4)
        if self.name == "recover" or not self.eligible(state):
            speed = min(speed, .6)
        if stop_x is not None:
            speed = min(speed, max(0, (stop_x-state.xyz[0])*1.9))
        y = float(np.clip((target_y-state.xyz[1])*self.lateral_gain, -.28, .28))
        yaw_limit = .55 if self.name == "reorient" else .2
        yaw = float(np.clip(-2.4*state.yaw, -yaw_limit, yaw_limit))
        vx = math.cos(state.yaw)*speed + math.sin(state.yaw)*y
        vy = -math.sin(state.yaw)*speed + math.cos(state.yaw)*y
        command = (float(max(0, vx)), float(np.clip(vy, -.3, .3)), yaw)
        if not self.overlay:
            return command
        offsets = np.zeros(sim.model.nu)
        gain = self.overlay
        if self.phase_frames:
            gain *= max(0, 1-tick/self.phase_frames)
        if state.stance in (1, 2):
            stance, swing = ("left", "right") if state.stance == 1 else ("right", "left")
            if self.name in {"swing_clearance", "ball_bound", "ramp_drive"}:
                offsets[sim.joint_index[f"{swing}_hip_pitch_joint"]] -= gain*.55
                offsets[sim.joint_index[f"{swing}_knee_joint"]] += gain
                offsets[sim.joint_index[f"{swing}_ankle_pitch_joint"]] -= gain*.35
            if self.name in {"push_off", "ball_bound", "ramp_drive"}:
                offsets[sim.joint_index[f"{stance}_knee_joint"]] -= gain*.55
                offsets[sim.joint_index[f"{stance}_ankle_pitch_joint"]] += gain*.35
        if self.name in {"arm_brace", "ball_bound", "recover"}:
            offsets[sim.joint_index["left_shoulder_roll_joint"]] += gain
            offsets[sim.joint_index["right_shoulder_roll_joint"]] -= gain
        return (*command, *(float(value) for value in offsets))


@dataclass(frozen=True)
class JumpEvaluation:
    phase: str
    eta_s: float
    launch_deficit_ns: float | None = None
    predicted_touchdown_x: float | None = None


def evaluate_jump(state, phase, *, foot_z, mat_height, landing_x, mass):
    """Estimate the next event and expose jump feasibility separately."""
    g=9.81
    if state.fallen:
        return JumpEvaluation("lost",math.inf)
    x,y,_ = state.xyz
    vx,vy,vz = state.velocity
    if phase=="complete":
        return JumpEvaluation(phase,0.0)
    if phase in ("approach","load"):
        distance=max(0.,landing_x-.565-x)
        flight_time=max(.14,(landing_x-x)/max(vx,.6))
        required_vz=max(.16,(mat_height-foot_z+.5*g*flight_time**2)/flight_time)
        # Current measured vertical speed already incorporates applied impulse.
        deficit=max(0.,mass*(required_vz-vz))
        return JumpEvaluation(phase,distance/max(vx,.55)+.17+deficit/(2*mass*g),deficit)
    if phase=="flight":
        discriminant=max(0.,vz*vz+2*g*(foot_z-mat_height))
        flight=max(0.,(vz+math.sqrt(discriminant))/g)
        return JumpEvaluation(phase,flight,predicted_touchdown_x=x+vx*flight)
    return JumpEvaluation("settle",.18+math.hypot(vx,vy)/2.5+abs(y-.17)/.55)
