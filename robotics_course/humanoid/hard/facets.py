"""Archive keys for course progress, foothold acquisition and sweeper clearance."""
import math

from .course import ATLAS, BALLS_BY_ID, STAGES, SURFACES_BY_ID

GATE_WINDOW = .60


def side(value, tolerance):
    return 1 if value > tolerance else -1 if value < -tolerance else 0


def obstacle_lenses(s):
    x, y, z = s.xyz
    lenses = []
    for i, pole in enumerate(ATLAS["poles"]):
        if abs(x-pole["x"]) >= .68 or abs(y) >= .65:
            continue
        angle = s.pole_angle[i]
        lookahead = min(.40, max(.12, (pole["x"]-x)/max(.5, s.velocity[0])))
        predicted = max(-1.24, min(1.24, angle + lookahead*s.pole_omega[i]))
        height = pole["pivot_z"] - z
        now = pole["pivot_y"] + height*math.tan(angle) - y
        future = pole["pivot_y"] + height*math.tan(predicted) - y
        if abs(now) <= .245:
            window = "blocked"
        elif abs(future) <= .245 or now*future < 0:
            window = "approaching"
        else:
            window = "open"
        lenses.append(("sweeper", i, window))
    for ball, _, vz in s.nearby_balls:
        lenses.append(("ball", ball, side(vz, .18)))
    # Godfather Secret #2: pre-obstacle timing lens BEFORE the sideways punching wall (x in [5.75, 7.00])
    if "punch_wall" in ATLAS and 5.75 <= x <= 7.02 and s.stage >= 5:
        for i, ram in enumerate(ATLAS["punch_wall"]["rams"]):
            dist = ram["x"] - x
            if -0.15 <= dist <= 0.95:
                lookahead = min(0.50, max(0.08, max(0.0, dist) / max(0.5, s.velocity[0])))
                wave = 0.5 * (1.0 + math.sin(2.0 * math.pi * (s.obstacle_time + lookahead) / ram["period"] + ram["phase"]))
                ext = ram["stroke"] * (wave ** 3)
                band = "extended" if ext > 0.38 else "extending" if ext > 0.14 else "retracted"
                lenses.append(("punch_ram", i, band))
    return tuple(lenses)


def landing_region(s):
    offsets = s.ball_landing_offsets
    if not offsets:
        return ()
    if s.stance in (1, 2):
        foot = offsets[1 if s.stance == 1 else 0]
    else:
        foot = min(offsets, key=lambda off: math.hypot(off[0], off[1]))
    dx, dy, dz = foot
    if abs(dy) > .17:
        return ("wide", side(dy, .17))
    if abs(dx) > .23:
        return ("reach", side(dx, .23))
    return ("cap", side(dz, .16))


def facet(s, *, phase_lenses=True):
    x, y, z = s.xyz
    vx, vy, vz = s.velocity
    if s.stage >= len(STAGES):
        return (s.stage, s.support)
    stage = STAGES[s.stage]
    gap = stage["gate_x"] - x
    near = abs(gap) <= GATE_WINDOW
    # Coarse progress, projected lateral miss and useful approach speed.
    key = (s.stage, s.support, round(gap/(.24 if near else .45)),
           side(y+.15*vy-stage["target_y"], .14), side(vx-.8, .42))
    if near:
        key += ("gate", s.stance)
        if stage["surface"] in BALLS_BY_ID:
            key += (side(vz, .40) if not s.stance else side(s.support_ball_vz, .18),)
            key += landing_region(s)
        elif stage["id"] == "warped_wall":
            key += (side(z-SURFACES_BY_ID[stage["surface"]]["top"]-.65, .13),)
        if s.robot and s.robot.support_error:
            key += (side(s.robot.support_error[1], .15),)
    else:
        if stage["id"] == "warped_wall" and 6.30 <= x <= 7.75:
            # Pre-riser & middle-ramp lens: preserve approach gait/speed/height before the 12cm riser & 36deg crest!
            key += ("pre_wall", round((x - 6.30) / 0.25), s.stance, side(z - 1.38, 0.08))
        if abs(s.pitch) > .43 or abs(s.yaw) > .7:
            key += ("misaligned",)
    if phase_lenses:
        # A nearby pole is relevant even before the pelvis enters the gate
        # window. Ball motion is keyed only for the local transfer.
        key += tuple(lens for lens in obstacle_lenses(s) if lens[0] == "sweeper" or near)
    return key
