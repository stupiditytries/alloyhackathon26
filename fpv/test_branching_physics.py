import unittest

import numpy as np

from .branching_physics import fly_route, load_course, route_gates


class BranchingPhysicsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course = load_course()

    def test_native_gates_come_from_the_selected_lines_in_order(self):
        route = "010"
        start, gates = route_gates(self.course, route)
        expected = []
        for section, bit in zip(self.course["sections"], route, strict=True):
            line = section["options"][int(bit)]
            expected.extend(line["points"][1:])
        np.testing.assert_allclose(start, self.course["sections"][0]["options"][0]["points"][0])
        np.testing.assert_allclose([gate.centre for gate in gates], expected)
        gate = gates[3]
        a, b = gate.centre - gate.normal, gate.centre + gate.normal
        fraction, radius = gate.crossing(a, b)
        self.assertAlmostEqual(fraction, .5)
        self.assertAlmostEqual(radius, 0.)
        self.assertIsNone(gate.crossing(b, a))
        for offset in (gate.clearance * 1.01 * gate.right, gate.clearance * .81 * gate.up):
            self.assertGreater(gate.crossing(a + offset, b + offset)[1], 1)

    def test_rotor_plant_finishes_calm_course_through_every_ordered_gate(self):
        result = fly_route(self.course, "000", "calm", 0)
        self.assertEqual(result["outcome"], "finish")
        self.assertEqual(result["gates_cleared"], result["total_gates"])
        times = result["gate_times_s"]
        self.assertTrue(all(b > a for a, b in zip(times, times[1:])))
        self.assertEqual(times[-1], result["time_s"])
