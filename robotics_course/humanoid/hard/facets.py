"""Compact keys with obstacle-local phase and compliance lenses."""
import math

from ..facets import ball_landing_facet, local_locomotion, universal
from .course import ATLAS, BALLS_BY_ID, STAGES


def obstacle_lenses(s):
    x, y, _ = s.xyz
    lenses = []
    for i, pole in enumerate(ATLAS["poles"]):
        if abs(x-pole["x"]) < .68 and abs(y) < .65:
            phase = (s.obstacle_time/pole["period"]+pole["phase"]/math.tau) % 1.
            lenses.append(("sweeper", i, int(phase*12), round(s.pole_angle[i]/.28),
                           round(s.pole_omega[i]/.9)))
    for i, motion, velocity_z in s.nearby_balls:
        lenses.append(("ball", i, round(motion[1]/.05), round(motion[2]/.04),
                       round(velocity_z/.22)))
    return tuple(lenses)


def facet(s, *, phase_lenses=True):
    x,y,z = s.xyz
    vx,vy,vz = s.velocity
    key = (s.stage,s.support,s.stance,round(x/.12),round(y/.09),round(z/.1),
           round(vx/.25),round(vy/.22),round(s.yaw/.18))
    if s.robot is not None:
        key = universal(s,s.robot)
        if s.stage < len(STAGES):
            stage = STAGES[s.stage]
            if stage["surface"] in BALLS_BY_ID:
                key += ball_landing_facet(s.stance, s.robot, s.ball_landing_offsets)
            else:
                key += local_locomotion(stage["id"],s,s.robot,stage["gate_x"])
    if phase_lenses:
        key += obstacle_lenses(s)
    if s.ball_support_normal > 0:
        key += (round(s.ball_support_normal/.16), round(s.ball_support_normal_y/.19),
                round(s.support_ball_vz/.24))
    return key
