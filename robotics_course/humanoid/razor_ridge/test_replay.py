"""Measured reset regression. Run with the pinned map-runner environment."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from course_maker.build_pack import CATALOG, export_pack
from robotics_course.humanoid.razor_ridge.replay import HERE, load_scene, run_trial


class RazorRidgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.map_dir = Path(cls.temp.name)
        export_pack(CATALOG, cls.map_dir, "razor_ridge")
        cls.map_file = cls.map_dir / "razor_ridge.run.json"
        cls.plan = json.loads((HERE / "plan.json").read_text())
        cls.expected = json.loads((HERE / "measured.json").read_text())

    def test_matched_reset_and_measured_outcomes(self):
        metadata = load_scene(self.map_file, self.plan)
        runs, commands = {}, {}
        with np.load(HERE / "commands.npz", allow_pickle=False) as tapes:
            for variant in ("baseline", "candidate"):
                result, tape = run_trial(metadata, self.plan, self.plan["waypoints"][variant])
                self.assertEqual(result, self.expected[variant], variant)
                self.assertEqual(tape.shape, (result["frames"], 3))
                np.testing.assert_array_equal(tape, tapes[variant])
                runs[variant], commands[variant] = result, tape
        base, candidate = runs["baseline"], runs["candidate"]
        for key in ("reset_state_sha256", "bank_approach_state_sha256"):
            self.assertEqual(base[key], candidate[key])
        self.assertEqual(base["stages"][:4], candidate["stages"][:4])
        frame = base["stages"][3]["frame"]
        np.testing.assert_array_equal(commands["baseline"][:frame], commands["candidate"][:frame])
        for run in (base, candidate):
            self.assertEqual(len(run["stages"]), 5)
            bank = run["stages"][-1]
            self.assertEqual(bank["outcome"], "fall")
            self.assertIsNone(bank["gate"])
            self.assertEqual(set(bank["first_last_foot_contact_frames"]),
                             {"s05_right_bank_entry", "s05_right_bank_crossing"})
        measure = "max_pelvis_x_in_bank_foot_contact_m"
        self.assertGreater(candidate[measure] - base[measure], 5.7)

    def test_rejects_changed_geometry_with_original_hash_label(self):
        data = json.loads(self.map_file.read_text())
        data["surface_friction"] += 0.1
        other = self.map_dir / "changed.run.json"
        other.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "course"):
            load_scene(other, self.plan)


if __name__ == "__main__":
    unittest.main()
