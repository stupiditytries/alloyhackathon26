"""Archive keys for course progress, foothold acquisition and sweeper clearance."""
import math

from .course import ATLAS, BALLS_BY_ID, STAGES, SURFACES_BY_ID

FACET_CFG = ATLAS.get("facets", {})
GATE_WINDOW = float(FACET_CFG.get("gate_window", .60))
NEAR_GAP_BIN = float(FACET_CFG.get("near_gap_bin", .24))
FAR_GAP_BIN = float(FACET_CFG.get("far_gap_bin", .45))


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
    # Godfather Secret #2: pre-obstacle timing lens BEFORE the sideways punching wall (atlas-configured)
    pw_lens = FACET_CFG.get("punch_wall", {"x": [5.75, 7.02], "dist": [-0.15, 0.95], "extended": 0.38, "extending": 0.14})
    if "punch_wall" in ATLAS and pw_lens["x"][0] <= x <= pw_lens["x"][1] and s.stage >= 5:
        for i, ram in enumerate(ATLAS["punch_wall"]["rams"]):
            dist = ram["x"] - x
            if pw_lens["dist"][0] <= dist <= pw_lens["dist"][1]:
                lookahead = min(0.50, max(0.08, max(0.0, dist) / max(0.5, s.velocity[0])))
                wave = 0.5 * (1.0 + math.sin(2.0 * math.pi * (s.obstacle_time + lookahead) / ram["period"] + ram["phase"]))
                ext = ram["stroke"] * (wave ** 3)
                band = "extended" if ext > pw_lens["extended"] else "extending" if ext > pw_lens["extending"] else "retracted"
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
    key = (s.stage, s.support, round(gap/(NEAR_GAP_BIN if near else FAR_GAP_BIN)),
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
        pre_wall = FACET_CFG.get("pre_wall", {"x": [6.30, 7.75], "x_bin": 0.25, "z_ref": 1.38, "z_tol": 0.08})
        if stage["id"] == "warped_wall" and pre_wall["x"][0] <= x <= pre_wall["x"][1]:
            # Pre-riser & middle-ramp lens: preserve approach gait/speed/height before the 12cm riser & 36deg crest!
            key += ("pre_wall", round((x - pre_wall["x"][0]) / pre_wall["x_bin"]), s.stance, side(z - pre_wall["z_ref"], pre_wall["z_tol"]))
        if abs(s.pitch) > .43 or abs(s.yaw) > .7:
            key += ("misaligned",)
    crest_cfg = FACET_CFG.get("crest_clearance")
    if crest_cfg and stage["id"] in ("warped_wall", "finish_hold") and crest_cfg["x"][0] <= x <= crest_cfg["x"][1]:
        # Atlas-configured crest/lip clearance lens: separate high-pelvis upright states from nose-dives.
        key += ("crest_clear", round((x - crest_cfg["x"][0]) / crest_cfg["x_bin"]),
                side(z - crest_cfg["z_ref"], crest_cfg["z_tol"]),
                side(s.pitch, crest_cfg["pitch_tol"]))
    if phase_lenses:
        # A nearby pole is relevant even before the pelvis enters the gate
        # window. Ball motion is keyed only for the local transfer.
        key += tuple(lens for lens in obstacle_lenses(s) if lens[0] == "sweeper" or near)
    return key
