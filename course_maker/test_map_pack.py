"""Regression checks for the branching map pack and course metadata."""

from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest

from .build_course import export_course
from .build_pack import (
    BANK_JUMP_GAPS, BUILD_LANE, CATALOG, DIFFICULTIES, LONG_GAPS, ZIGZAG_GAPS, build_map, export_pack,
)
from .wind import acceleration_at


class MapPackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.specs = json.loads(CATALOG.read_text(encoding="utf-8"))

    def test_map_variety(self):
        self.assertEqual(len({spec["id"] for spec in self.specs}), 20)
        self.assertEqual(Counter(spec["difficulty"] for spec in self.specs), dict.fromkeys(DIFFICULTIES, 5))
        layouts = {tuple(tuple(stage) for stage in spec["stages"]) for spec in self.specs}
        self.assertEqual(len(layouts), 20)
        for difficulty in DIFFICULTIES:
            obstacles = {
                obstacle for spec in self.specs if spec["difficulty"] == difficulty
                for stage in spec["stages"] for obstacle in stage[2:]
            }
            self.assertTrue(set(BUILD_LANE) - {"walkway"} <= obstacles)

    def test_every_pre_finish_deck_offers_two_separate_choices(self):
        for spec in self.specs:
            with self.subTest(map=spec["id"]):
                course, metadata = build_map(spec)
                graph = metadata["route_graph"]
                nodes = graph["nodes"]
                routes = defaultdict(list)
                platform_ids = {p.id for p in course.platforms}
                self.assertEqual(len(platform_ids), len(course.platforms))
                for route in graph["routes"]:
                    routes[route["from"]].append(route)
                    self.assertTrue(set(route["platforms"]) <= platform_ids)
                for current, following in zip(nodes, nodes[1:]):
                    right, left = routes[current["id"]]
                    self.assertEqual({right["choice"], left["choice"]}, {"right", "left"})
                    self.assertEqual({right["to"], left["to"]}, {following["id"]})
                    self.assertNotEqual(right["obstacle"], left["obstacle"])
                    self.assertTrue(set(right["platforms"]).isdisjoint(left["platforms"]))
                    self.assertLess(right["entry"][1], left["entry"][1])
                    for route in (left, right):
                        self.assertLess(route["entry"][0], route["exit"][0])
                        for node, position in ((current, route["entry"]), (following, route["exit"])):
                            self.assertLess(abs(node["center"][1] - position[1]), node["size"][1] / 2)
                self.assertNotIn(nodes[-1]["id"], routes)
                self.assertEqual([p.id for p in course.checkpoints], [n["id"] for n in nodes[1:-1]])

    def test_wind_has_bounded_repeatable_gusts(self):
        _, metadata = build_map(self.specs[0])
        zone, = metadata["wind_zones"]
        point = zone["center"]
        at_base = zone["period_s"] - zone["phase_s"]
        at_peak = at_base + zone["ramp_s"]
        self.assertAlmostEqual(abs(acceleration_at([zone], point, at_base)[1]), zone["base_acceleration_m_s2"])
        self.assertAlmostEqual(abs(acceleration_at([zone], point, at_peak)[1]), zone["peak_acceleration_m_s2"])
        self.assertEqual(
            acceleration_at([zone], point, at_peak),
            acceleration_at([zone], point, at_peak + zone["period_s"]),
        )
        self.assertEqual(acceleration_at([zone], (0.0, 0.0, 0.0), at_peak), (0.0, 0.0, 0.0))

    def test_every_map_has_three_separate_alternating_45_degree_pads(self):
        for spec in self.specs:
            with self.subTest(map=spec["id"]):
                course, metadata = build_map(spec)
                routes = metadata["route_graph"]["routes"]
                bank_jump, = [route for route in routes if route["obstacle"] == "bank_jump"]
                platforms = {platform.id: platform for platform in course.platforms}
                lane = [platforms[name] for name in bank_jump["platforms"]]
                first_angle = -45 if bank_jump["choice"] == "right" else 45
                self.assertEqual([p.roll_degrees for p in lane], [0, first_angle, -first_angle, first_angle, 0])
                self.assertEqual([p.friction for p in lane[1:-1]], [1.2] * 3)
                target_gap = BANK_JUMP_GAPS[DIFFICULTIES.index(spec["difficulty"])]
                for left, right in zip(lane, lane[1:]):
                    clearance = right.center[0] - left.center[0] - (left.size[0] + right.size[0]) / 2
                    self.assertAlmostEqual(clearance, target_gap)
                self.assertEqual(bank_jump["gap_lengths_m"], [target_gap] * 4)

    def test_zigzag_requires_longitudinal_and_lateral_motion(self):
        verified_tiers = Counter()
        for spec in self.specs:
            course, metadata = build_map(spec)
            platforms = {platform.id: platform for platform in course.platforms}
            for route in metadata["route_graph"]["routes"]:
                if route["obstacle"] != "zigzag_jump":
                    continue
                with self.subTest(map=spec["id"]):
                    verified_tiers[spec["difficulty"]] += 1
                    lane = [platforms[name] for name in route["platforms"]]
                    pads = lane[1:-1]
                    first_angle = -45 if route["choice"] == "right" else 45
                    self.assertEqual([p.roll_degrees for p in pads], [first_angle, -first_angle] * 2)
                    target_gap = ZIGZAG_GAPS[DIFFICULTIES.index(spec["difficulty"])]
                    centerline = route["entry"][1]
                    for current, following in zip(pads, pads[1:]):
                        dx = following.center[0] - current.center[0]
                        dy = abs(following.center[1] - current.center[1])
                        forward_gap = dx - (current.size[0] + following.size[0]) / 2
                        # At 45°, width and thickness contribute equally to the Y projection.
                        lateral_span = (sum(current.size[1:]) + sum(following.size[1:])) / (2 * math.sqrt(2))
                        self.assertAlmostEqual(forward_gap, target_gap)
                        self.assertGreaterEqual(dy - lateral_span, 0.50)
                        self.assertLess((current.center[1] - centerline) * (following.center[1] - centerline), 0)
                    for current, beyond_next in zip(lane, lane[2:]):
                        skip_distance = beyond_next.center[0] - current.center[0]
                        combined_half_lengths = (current.size[0] + beyond_next.size[0]) / 2
                        self.assertGreater(skip_distance - combined_half_lengths, max(LONG_GAPS))
        self.assertEqual(verified_tiers, dict.fromkeys(DIFFICULTIES, 1))

    def test_export_and_legacy_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            index = export_pack(CATALOG, output)
            self.assertEqual(len(index), 20)
            self.assertEqual(json.loads((output / "index.json").read_text()), index)
            for item in index:
                with self.subTest(map=item["id"]):
                    scene = (output / item["scene"]).read_bytes()
                    run = json.loads((output / item["metadata"]).read_text())
                    self.assertEqual(hashlib.sha256(scene).hexdigest(), run["scene_sha256"])
                    self.assertEqual(run["course_id"], item["id"])
                    self.assertTrue(run["geometry"]["platforms"])
            legacy = export_course(CATALOG.with_name("split_beam.json"), output / "legacy.usda", 0.4)
            run = json.loads(legacy.read_text())
            self.assertEqual(run["surface_friction"], 0.4)
            self.assertEqual(run["checkpoints"][0]["id"], "landing")
            self.assertNotIn("route_graph", run)


if __name__ == "__main__":
    unittest.main()
