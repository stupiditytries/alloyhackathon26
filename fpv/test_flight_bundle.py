"""First Footing record -> replay -> route-risk CLI regressions."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from .flight_bundle import COURSE_FILE, SCENE_FILE, SWEEP_FILE, TAPE_FILE, record, replay
from .sim import BASELINE


PATH = ["s01_right_walkway", "s02_left_climb", "s03_right_zigzag_jump"]


class FlightBundleChecks(unittest.TestCase):
    def test_measured_finish_and_collision(self):
        cases = [
            (BASELINE, "finish", 28.40, 6, PATH, [(1, 1), (1, 1), (1, 1)]),
            ((7., 4.), "collision", 7.38, 3, PATH[:2], [(1, 1), (0, 1), (0, 0)]),
        ]
        runs = []
        with TemporaryDirectory() as tmp:
            for policy, outcome, end, count, actual, sections in cases:
                with self.subTest(outcome=outcome):
                    directory = Path(tmp) / outcome
                    run = record(directory, 7, policy)
                    self.assertEqual(replay(directory), run)
                    runs.append(run)
                    self.assertEqual(run["planned_route_ids"], PATH)
                    self.assertEqual(run["actual_route_ids"], actual)
                    self.assertEqual((run["outcome"], run["time_s"]), (outcome, end))
                    events = run["events"]
                    self.assertEqual([e["flight_gate_id"] for e in events[:-1]],
                                     [f"gate_{i:02}" for i in range(1, count + 1)])
                    self.assertEqual([e["gate_id"] for e in events if e["type"] == "gate_exit"],
                                     ["junction_1", "junction_2", "finish"][:count // 2])
                    self.assertEqual(events[-1], dict(type="trial_end", outcome=outcome,
                                                      finished=outcome == "finish", time_s=end))
                    for event in events[:-1]:
                        self.assertEqual(event["direction"], "forward")
                        self.assertLessEqual(event["plane_crossing_time_s"], event["time_s"])
                        self.assertLessEqual(event["time_s"] - event["plane_crossing_time_s"], .05)
                    self.assertEqual(hashlib.sha256((directory / SCENE_FILE).read_bytes()).hexdigest(),
                                     run["course_revision"])
                    self.assertEqual(run["environment_seed"], 7)
                    self.assertTrue(all(v is None for v in run["conditions"].values()))
                    with np.load(directory / TAPE_FILE) as tape:
                        self.assertEqual((tape["time_s"][0], tape["time_s"][-1]), (0., end))
                        self.assertAlmostEqual(tape["qpos"][0, 1], run["environment_realization"]["spawn_lateral_offset_m"])
                    report_file = directory / "risk.json"
                    subprocess.run([sys.executable, "-m", "robotics_course.route_risk", directory / COURSE_FILE,
                                    "--trials", directory / SWEEP_FILE, "--out", report_file], check=True)
                    report = json.loads(report_file.read_bytes())
                    self.assertEqual(len(report["paths"]), 8)
                    setting, = [s for path in report["paths"] for s in path["settings"]]
                    self.assertEqual((setting["finishes"], setting["valid_trials"]), (int(outcome == "finish"), 1))
                    self.assertEqual(setting["failure_counts"], {"collision": 1} if outcome == "collision" else {})
                    self.assertEqual([(s["finishes"], s["valid_trials"]) for s in setting["sections"]], sections)
                    self.assertEqual(setting["risk"], "unknown")
                    self.assertIsNone(setting["success_margin_pp"])
                    self.assertIsNone(report["decisions"][0]["selected_path_id"])
        finish, collision = runs
        for key in ("course_revision", "vehicle_revision", "environment_realization"):
            self.assertEqual(finish[key], collision[key])
        for key in ("controller_revision", "sweep_id", "run_id"):
            self.assertNotEqual(finish[key], collision[key])

    def test_replay_rejects_changed_scene_events_and_state(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp) / "flight"
            record(directory, 7, (7., 4.))
            scene = directory / SCENE_FILE
            original = scene.read_bytes()
            scene.write_bytes(original + b"\n")
            with self.assertRaisesRegex(ValueError, "scene SHA-256"):
                replay(directory)
            scene.write_bytes(original)
            trials = directory / SWEEP_FILE
            original = trials.read_bytes()
            altered = json.loads(original)
            altered["runs"][0]["events"][0]["direction"] = "backward"
            trials.write_text(json.dumps(altered))
            with self.assertRaisesRegex(ValueError, "gates, outcome or provenance"):
                replay(directory)
            trials.write_bytes(original)
            filename = directory / TAPE_FILE
            with np.load(filename) as saved:
                channels = dict(saved)
            channels["qpos"][-1, 0] += .1
            np.savez_compressed(filename, **channels)
            with self.assertRaisesRegex(AssertionError, "Replay qpos"):
                replay(directory)
