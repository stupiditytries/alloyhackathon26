"""Bounded actuator policies for approaching, jumping and landing."""
from dataclasses import dataclass

import numpy as np

from course import PADS


@dataclass(frozen=True)
class Directive:
    name: str
    speed: float = 2.7
    impulse: float = 225.0
    lead: float = 0.11

    def controls(self, state, stage, tick):
        source = np.array(PADS[stage]["center"])
        target = np.array(PADS[stage + 1]["center"])
        direction = target - source
        direction /= np.linalg.norm(direction)
        position = np.array(state.xyz[:2])
        velocity = np.array(state.velocity[:2])
        launch = self.name == "vault" and tick == 0 and state.support == stage
        if self.name == "runup":
            target = source + direction * self.lead
        error = target - position
        requested = error * (7.0 if self.name == "vault" else 5.0)
        limit = self.speed
        if np.linalg.norm(requested) > limit:
            requested *= limit / np.linalg.norm(requested)
        force = np.clip((requested - velocity) * 30, -42, 42)
        return tuple(float(v) for v in (*force, self.impulse if launch else 0.0))

    @property
    def limit(self):
        return {"runup": 13, "vault": 53, "settle": 25}[self.name]
