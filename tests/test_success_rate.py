import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tools.success_rate import DEFAULT_SIM, calibration, interval, main, read_trials


class SuccessRateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def run_cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            main([str(arg) for arg in args])
        return output.getvalue()

    def test_exact_intervals(self):
        # Two-sided exact 95% interval for 1/20, including behavior at the extremes.
        low, high = interval(1, 20)
        self.assertAlmostEqual(low, .0012650895)
        self.assertAlmostEqual(high, .2487327628)
        self.assertEqual(interval(0, 20)[0], 0)
        self.assertEqual(interval(20, 20)[1], 1)
        self.assertEqual(interval(0, 0), (0, 1))

    def test_published_fork(self):
        sim = read_trials(DEFAULT_SIM, "sim_success")
        self.assertEqual(len(sim), 720)
        output = self.run_cli("--friction", ".35", "--json")
        landing, fast, safe = json.loads(output)
        self.assertEqual(landing["route"], "gauntlet")
        self.assertEqual(landing["simulation"]["successes"], 0)
        self.assertEqual(landing["simulation"]["trials"], 20)
        self.assertFalse(any(key.seed == 0 for key in sim))
        for row, passes in [(fast, 1), (safe, 17)]:
            self.assertEqual(row["simulation"]["successes"], passes)
            self.assertEqual(row["simulation"]["trials"], 20)
            self.assertEqual(row["hardware"]["status"], "no hardware trials")
            self.assertIsNone(row["hardware"]["rate"])
            self.assertIsNone(row["assumed_disagreement"])

    def test_template_and_calibration(self):
        # Select different fractions of the two sim strata. Pooling would yield 3/4.
        data = "experiment,route,friction,seed,sim_success\n"
        data += "".join(f"bench,arc,0.4,{i},{int(i < 6)}\n" for i in range(8))
        sim = self.folder / "sim.csv"
        sim.write_text(data)
        rows = list(csv.DictReader(io.StringIO(self.run_cli("--sim", sim, "--hardware-template"))))
        hardware = self.folder / "hardware.csv"
        with hardware.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            for row, outcome in zip(rows, ["1", "1", "", "", "", "", "0", "1"]):
                writer.writerow({**row, "hardware_success": outcome})
        result, = json.loads(self.run_cli("--sim", sim, "--hardware", hardware, "--json"))
        hw = result["hardware"]
        self.assertEqual(hw["given_sim_pass"], {"successes": 2, "trials": 2})
        self.assertEqual(hw["given_sim_fail"], {"successes": 1, "trials": 2})
        self.assertEqual(hw["rate"], .875)
        self.assertLess(hw["interval_95"][0], hw["rate"])
        self.assertGreater(hw["interval_95"][1], hw["rate"])

    def test_missing_and_invalid_hardware(self):
        only_pass = calibration(1, 2, [True], [], 0)
        self.assertIsNone(only_pass["rate"])
        self.assertEqual(only_pass["interval_95"][1], 1)
        self.assertLess(only_pass["interval_95"][0], .01)
        all_sim_pass = calibration(2, 2, [True, True], [], 0)
        self.assertEqual(all_sim_pass["rate"], 1)
        self.assertLess(all_sim_pass["interval_95"][0], .1)
        invalid = calibration(1, 2, [True], [False], 1)
        self.assertIsNone(invalid["rate"])
        self.assertIsNone(invalid["interval_95"])

    def test_bounds_allow_hardware_to_reverse_prediction(self):
        # For p(real | sim fail) > p(real | sim pass), the minimum uses the upper sim weight.
        hw = calibration(9, 12, [False] * 9, [True] * 3, 0)
        p_low, p_high = interval(9, 12, .05 / 3)
        _, a_high = interval(0, 9, .05 / 3)
        b_low, _ = interval(3, 3, .05 / 3)
        self.assertEqual(hw["rate"], .25)
        self.assertAlmostEqual(hw["interval_95"][0], (1-p_high) * b_low)
        self.assertAlmostEqual(hw["interval_95"][1], p_low * a_high + 1-p_low)

    def test_assumption_changes_only_scenario(self):
        row, = json.loads(self.run_cli("--friction", ".35", "--route", "fast",
                                      "--max-disagreement", ".1", "--json"))
        self.assertIsNone(row["hardware"]["rate"])
        low, high = row["assumed_disagreement"]["conditional_interval_95"]
        self.assertEqual(low, 0)
        self.assertAlmostEqual(high, row["simulation"]["interval_95"][1] + .1)

    def test_template_outcomes_match_the_original_simulation(self):
        hardware = self.folder / "hardware.csv"
        hardware.write_text("experiment,route,friction,seed,sim_success,hardware_success\n"
                            "g1-fork-fa28486,fast,0.35,101,1,0\n")
        errors = io.StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit):
            self.run_cli("--hardware", hardware)
        self.assertIn("differs from the simulation record", errors.getvalue())

    def test_reject_bad_inputs(self):
        hardware = self.folder / "physical.csv"
        header = "experiment,route,friction,seed,hardware_success\n"
        for body, message in [
            ("g1-fork-fa28486,fast,0.35,101,1\ng1-fork-fa28486,fast,.350,0101,0\n", "duplicate"),
            ("other,fast,0.35,101,1\n", "unmatched"),
            ("g1-fork-fa28486,fast,0.35,101,maybe\n", "invalid hardware_success"),
            ("g1-fork-fa28486,fast,nan,101,1\n", "finite"),
        ]:
            with self.subTest(body=body):
                hardware.write_text(header + body)
                errors = io.StringIO()
                with redirect_stderr(errors), self.assertRaises(SystemExit):
                    self.run_cli("--hardware", hardware)
                self.assertIn(message, errors.getvalue())
        for args in [("--friction", ".37"), ("--max-disagreement", "nan"), ("--hardware", DEFAULT_SIM)]:
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.run_cli(*args)


if __name__ == "__main__":
    unittest.main()
