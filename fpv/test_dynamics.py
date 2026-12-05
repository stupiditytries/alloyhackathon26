import unittest
from pathlib import Path

import mujoco
import numpy as np

from .dynamics import Hummingbird, THRUST_COEFF


class RotorPhysics(unittest.TestCase):
    def setUp(self):
        self.model = mujoco.MjModel.from_xml_path(str(Path(__file__).with_name("maps") / "hummingbird.xml"))
        self.vehicle = Hummingbird(self.model)
        self.data = mujoco.MjData(self.model)
        self.mass = self.model.body_mass[self.vehicle.body]
        self.hover = np.full(4, np.sqrt(self.mass * 9.81 / (4 * THRUST_COEFF)))

    def test_balanced_hover(self):
        self.data.userdata[:] = self.hover
        start = self.data.qpos.copy()
        for _ in range(200):
            self.vehicle.step(self.data, self.hover)
        np.testing.assert_allclose(self.data.qpos, start, atol=1e-9)
        np.testing.assert_allclose(self.data.qvel, 0., atol=1e-9)
        self.assertAlmostEqual(self.data.actuator_force.sum(), self.mass * 9.81)

    def test_unpowered_free_fall(self):
        self.vehicle.step(self.data, np.zeros(4))
        np.testing.assert_allclose(self.data.qacc, [0, 0, -9.81, 0, 0, 0], atol=1e-10)

    def test_thrust_follows_tilt(self):
        angle = np.deg2rad(30.)
        self.data.qpos[3:] = [np.cos(angle/2), 0., np.sin(angle/2), 0.]
        self.data.userdata[:] = self.hover
        self.vehicle.step(self.data, self.hover)
        expected = 9.81 * np.array([np.sin(angle), 0., np.cos(angle)-1])
        np.testing.assert_allclose(self.data.qacc[:3], expected, atol=1e-9)

    def test_motor_lag_limits_and_quadratic_thrust(self):
        target = np.array([2000., -10., 600., 300.])
        self.vehicle.step(self.data, target)
        expected = np.array([1500., 0., 600., 300.]) * (1 - np.exp(-.01/.005))
        np.testing.assert_allclose(self.data.userdata, expected, atol=1e-8)
        self.assertAlmostEqual(self.data.actuator_force[2] / self.data.actuator_force[3], 4.)
        self.assertLess(self.data.actuator_force[0], THRUST_COEFF * expected[0]**2)

    def test_opposite_pairs_generate_yaw_without_roll_or_pitch(self):
        for direction in (-1, 1):
            with self.subTest(direction=direction):
                data = mujoco.MjData(self.model)
                speeds = self.hover * np.sqrt(1 + direction * .15 * np.array([1, -1, 1, -1]))
                data.userdata[:] = speeds
                self.vehicle.step(data, speeds)
                np.testing.assert_allclose(data.qacc[:5], 0., atol=1e-8)
                expected = direction * 1.36e-7 * .15 * np.sum(self.hover**2)
                self.assertAlmostEqual(data.qacc[5] * self.model.body_inertia[self.vehicle.body, 2],
                                       expected, places=8)

    def test_single_front_left_rotor_produces_arm_moments(self):
        speeds = np.array([600., 0., 0., 0.])
        self.data.userdata[:] = speeds
        self.vehicle.step(self.data, speeds)
        thrust = THRUST_COEFF * speeds[0]**2
        expected = thrust * .17 / np.sqrt(2) * np.array([1, -1])
        moments = self.data.qacc[3:5] * self.model.body_inertia[self.vehicle.body, :2]
        np.testing.assert_allclose(moments, expected, rtol=2e-6)

    def test_horizontal_drag_opposes_motion(self):
        self.data.userdata[:] = self.hover
        self.data.qvel[0] = 1.
        self.vehicle.step(self.data, self.hover)
        expected = -(.005 + 1.19e-4 * self.hover.sum()) / self.mass
        self.assertAlmostEqual(self.data.qacc[0], expected)
