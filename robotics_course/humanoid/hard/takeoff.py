"""Contact-triggered five-knot joint references for a transfer off a beam or ball."""
import numpy as np

from .course import STAGES


class BallTakeoff:
    def __init__(self, sim, state, stage, genes):
        source = sim.model.geom(STAGES[stage-1]["surface"]).id
        on_source = set()
        for contact in sim.data.contact:
            a, b = map(int, contact.geom)
            if source in (a, b):
                on_source.add(sim.model.geom_bodyid[b if a == source else a])
        self.joints = np.array([sim.joint_index[f"{side}_{name}_joint"]
                                for side in ("left", "right")
                                for name in ("hip_pitch", "knee", "ankle_pitch", "shoulder_pitch")])
        current = sim.data.qpos[sim.qpos_ids[self.joints]].copy().reshape(2, 4)
        drive = .65+.35*genes[3]
        poses = [current]
        for phase in range(4):
            pose = []
            for i, body in enumerate(sim.ordered_feet):
                # Columns are hip pitch, knee flexion, ankle pitch and arm swing.
                # While one leg extends into its support, the free leg reaches.
                source_leg = body in on_source
                if phase == 0:
                    goal = (-.52, .93, -.42, .46) if source_leg else (-.53, .88, -.22, .20)
                elif phase == 1:
                    goal = (.14, .10, .27, -.35) if source_leg else (-.64, .77, -.19, -.14)
                elif phase == 2:
                    goal = (-.21, .57, -.20, -.18) if source_leg else (-.68, .42, -.12, .20)
                else:
                    goal = (-.35, .78, -.36, .28)
                pose.append(current[i]+drive*(np.asarray(goal)-current[i]))
            poses.append(pose)
        self.poses = np.clip(np.reshape(poses, (5, -1)), *sim.target_limits[self.joints].T)
        load = 3 + round(4*genes[2])
        extend = load + 3 + round(2*genes[1])
        self.knots = np.array((0, load, extend, extend+6, extend+13))
        self.width = sim.model.nu

    def command(self, base, tick):
        if tick >= self.knots[-1]:
            return base
        i = int(np.searchsorted(self.knots, tick, side="right")) - 1
        u = (tick-self.knots[i])/(self.knots[i+1]-self.knots[i])
        u = u*u*(3-2*u)
        pose = (1-u)*self.poses[i]+u*self.poses[i+1]
        reference = np.zeros(self.width)
        weight = np.zeros(self.width)
        reference[self.joints] = pose
        # Full takeover during loading, extension and reach. Ease back into the
        # low-level walking actor over the final four control frames.
        remain = min(1., (self.knots[-1]-tick)/4)
        weight[self.joints] = remain*remain*(3-2*remain)
        return (*base[:3], *reference, *weight)
