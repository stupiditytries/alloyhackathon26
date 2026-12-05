"""Deterministic course wind and a small Isaac Sim/PhysX runtime adapter."""

def acceleration_at(zones, position, elapsed_s):
    """Return world-frame wind acceleration (m/s²) at a world-frame point."""
    acceleration = [0.0, 0.0, 0.0]
    for zone in zones:
        if any(abs(p - c) > width / 2 for p, c, width in zip(position, zone["center"], zone["size"])):
            continue
        phase = (elapsed_s + zone["phase_s"]) % zone["period_s"]
        ramp, hold = zone["ramp_s"], zone["hold_s"]
        gust = max(0.0, min(phase / ramp, 1.0, (2 * ramp + hold - phase) / ramp))
        base, peak = zone["base_acceleration_m_s2"], zone["peak_acceleration_m_s2"]
        for axis, direction in enumerate(zone["direction"]):
            acceleration[axis] += direction * (base + (peak - base) * gust)
    return tuple(acceleration)


class IsaacWind:
    """Attach to the robot torso's rigid-body prim and update before each physics step."""

    def __init__(self, body_prim, run_metadata):
        from pxr import Gf, PhysxSchema, UsdPhysics

        if not body_prim or not body_prim.HasAPI(UsdPhysics.RigidBodyAPI):
            raise ValueError("wind requires a torso prim with PhysicsRigidBodyAPI")
        self._vector = Gf.Vec3f
        self._zones = run_metadata.get("wind_zones", ())
        force = PhysxSchema.PhysxForceAPI.Apply(body_prim)
        force.CreateForceEnabledAttr(True)
        force.CreateModeAttr("acceleration")
        force.CreateWorldFrameEnabledAttr(True)
        self._force = force.CreateForceAttr(self._vector(0.0, 0.0, 0.0))

    def update(self, position, elapsed_s):
        """Use the torso's measured world position and seconds since this run began."""
        value = acceleration_at(self._zones, position, elapsed_s)
        self._force.Set(self._vector(*value))
        return value
