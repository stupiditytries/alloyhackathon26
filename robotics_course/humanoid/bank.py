"""Steer the G1 across a continuous cross-sloped deck on a +X map-pack route."""

from dataclasses import dataclass
import math


def clamp(value, limit):
    return max(-limit, min(limit, value))


@dataclass(frozen=True)
class BankCrossing:
    start_x: float
    end_x: float
    center_y: float
    half_width: float
    roll: float

    @classmethod
    def from_route(cls, metadata, route):
        if route["obstacle"] != "bank":
            raise ValueError(f"{route['id']} is not a continuous bank")
        (deck,) = (p for p in metadata["geometry"]["platforms"]
                   if p["id"] in route["platforms"] and p["roll_degrees"])
        if deck["yaw_degrees"] or deck["pitch_degrees"]:
            raise ValueError("bank steering requires a +X crossing with pure roll")
        x, _, _ = deck["center"]
        length, width, _ = deck["size"]
        roll = math.radians(deck["roll_degrees"])
        return cls(x - length / 2, x + length / 2, route["exit"][1],
                   width * math.cos(roll) / 2, roll)

    def command(self, nominal, x, y, yaw, lateral_velocity, *, lateral_offset=0.0):
        # Allow the policy to turn uphill before the first foot hits the slope.
        # The width check prevents applying the command on the adjacent lane.
        if not (self.start_x - 0.25 < x < self.end_x + 0.10
                and abs(y - self.center_y) <= self.half_width):
            return nominal
        forward = 0.85
        lateral = clamp(2.0 * (self.center_y + lateral_offset - y) - 0.55 * lateral_velocity
                        + 3.0 * self.roll, 0.55)
        heading = clamp(0.8 * math.atan2(lateral, forward), 1.1)
        cosine, sine = math.cos(yaw), math.sin(yaw)
        return (cosine * forward + sine * lateral,
                -sine * forward + cosine * lateral,
                clamp(2.5 * math.remainder(heading - yaw, 2 * math.pi), 0.85),
                *nominal[3:])
