"""AscTec Hummingbird motor and low-speed aerodynamic model for MuJoCo."""
import mujoco
import numpy as np

THRUST_COEFF = 5.57e-6
MOTOR_TIME_S = .005
HUB_DRAG = np.array([1.19e-4, 1.19e-4, 2.32e-4])
FRAME_DRAG = np.array([.005, .005, .010])


class Hummingbird:
    def __init__(self, model):
        self.model = model
        self.body = model.body("quad").id
        self.motors = np.array([model.actuator(f"motor{index}").id for index in range(4)])
        hubs = model.actuator_trnid[self.motors, 0]
        self.arms = model.site_pos[hubs] - model.body_ipos[self.body]
        self.max_speed = np.sqrt(model.actuator_ctrlrange[self.motors, 1] / THRUST_COEFF)
        mix = np.vstack((np.ones(4), self.arms[:, 1], -self.arms[:, 0],
                         model.actuator_gear[self.motors, 5]))
        self.allocate = np.linalg.inv(mix)
        interval = model.opt.timestep / MOTOR_TIME_S
        self.decay = np.exp(-interval)
        self.mean_decay = -np.expm1(-interval) / interval
        self.mean_squared_decay = -np.expm1(-2 * interval) / (2 * interval)

    def target_speeds(self, wrench):
        thrust = np.maximum(self.allocate @ wrench, 0.)
        return np.minimum(np.sqrt(thrust / THRUST_COEFF), self.max_speed)

    def step(self, data, speed_command):
        """Advance one physics step. Commands and the four userdata states are in rad/s."""
        mujoco.mj_step1(self.model, data)
        target = np.clip(speed_command, 0., self.max_speed)
        difference = data.userdata[:4] - target
        mean_speed = target + difference * self.mean_decay
        mean_square = (target**2 + 2 * target * difference * self.mean_decay
                       + difference**2 * self.mean_squared_decay)
        data.userdata[:4] = target + difference * self.decay
        data.ctrl[self.motors] = THRUST_COEFF * mean_square

        rotation = data.xmat[self.body].reshape(3, 3)
        airspeed = rotation.T @ data.qvel[:3]
        hub_airspeeds = airspeed + np.cross(data.qvel[3:6], self.arms)
        hub_forces = -mean_speed[:, None] * HUB_DRAG * hub_airspeeds
        frame_force = -np.linalg.norm(airspeed) * FRAME_DRAG * airspeed
        aero = np.concatenate((rotation @ (frame_force + hub_forces.sum(axis=0)),
                               rotation @ np.cross(self.arms, hub_forces).sum(axis=0)))
        data.xfrc_applied[self.body] += aero
        try:
            mujoco.mj_step2(self.model, data)
        finally:
            data.xfrc_applied[self.body] -= aero
