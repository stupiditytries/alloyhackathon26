import unittest

import mujoco
import numpy as np

from .sim import TRACKS, fly, gate_crossed, load_model, observe, sites


class TrackChecks(unittest.TestCase):
    def test_reference_flights(self):
        expected = (1, 2, 0, 2, 0, 0)
        for track, count in zip(TRACKS, expected, strict=True):
            model = load_model(track)
            for seed in (7, 8, 19):
                with self.subTest(track=track, seed=seed):
                    result = fly(model, seed=seed)
                    self.assertEqual(result["outcome"], "finish")
                    self.assertGreater(result["peak_z_m"], 1.2)
                    self.assertEqual(len(result["located_survivors"]), count)
                    if track == "parking":
                        self.assertIn("decoy_jacket", result["observed"])
                    if track == "first_footing":
                        self.assertEqual(len(result["gate_times_s"]), 6)
                    if track == "switchback":
                        times = result["gate_times_s"]
                        self.assertEqual(len(times), 8)
                        self.assertTrue(all(a < b for a, b in zip(times, times[1:])))

    def test_wall_blocks_marker_and_leaves_score_empty(self):
        model = load_model("ground_floor")
        data = mujoco.MjData(model)
        marker = sites(model, "survivor_")[0]
        data.qpos[:3] = (6, 1.8, 1.35)
        marker.pos[:] = (7.95, 1.8, 1.35)
        camera, body = model.camera("fpv").id, model.body("quad").id
        found = {}
        for north, should_see in [(1.8, False), (0, True)]:
            data.qpos[1] = marker.pos[1] = north
            mujoco.mj_forward(model, data)
            observe(model, data, camera, body, [marker], found)
            self.assertEqual(bool(found), should_see)
        first = found[marker.name].copy()
        data.time = 2
        observe(model, data, camera, body, [marker], found)
        self.assertEqual(found[marker.name], first)

    def test_checkpoint_requires_forward_crossing_inside_aperture(self):
        before, after, center = np.array([-1., 0., 0.]), np.array([1., 0., 0.]), np.zeros(3)
        self.assertTrue(gate_crossed(before, after, center))
        self.assertFalse(gate_crossed(after, before, center))
        self.assertFalse(gate_crossed(before, after, np.array([0., .7, 0.])))
        self.assertFalse(gate_crossed(before, after, np.array([0., 0., .7])))

    def test_later_gates_cannot_replace_missed_first_gate(self):
        model = load_model("first_footing")
        model.site("gate_01").pos[1] += 3.
        result = fly(model)
        self.assertEqual(result["outcome"], "incomplete")
        self.assertEqual(result["gate_times_s"], [])

    def test_switchback_gate_frames_and_finish(self):
        model = load_model("switchback")
        data = mujoco.MjData(model)
        mujoco.mj_forward(model, data)
        gates = sites(model, "gate_")
        np.testing.assert_allclose(data.site_xpos[gates[0].id], data.site_xpos[gates[-1].id])
        np.testing.assert_allclose(data.site_xmat[gates[0].id], data.site_xmat[gates[-1].id])
        crest = model.site("gate_05").id
        axes = data.site_xmat[crest].reshape(3, 3)
        center = data.site_xpos[crest]
        forward, side, up = axes.T
        before, after = center - forward, center + forward
        self.assertLess(forward[0], 0)
        self.assertTrue(gate_crossed(before, after, center, axes))
        self.assertFalse(gate_crossed(after, before, center, axes))
        for offset in (side * .7, up * .7):
            self.assertFalse(gate_crossed(before + offset, after + offset, center, axes))

    def test_collision_ends_run(self):
        model = load_model("ground_floor")
        model.site("wp_01").pos[:] = (-2, 0, .6)
        self.assertEqual(fly(model)["outcome"], "collision")
