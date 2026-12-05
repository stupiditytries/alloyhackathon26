import random
import unittest

from route_eval.reliability import estimate


class SeparatedTrials(unittest.TestCase):
    def test_observed_boundary_requires_enough_independent_draws(self):
        for n in (15, 29):
            rows = [(mu, mu >= .55) for mu in (.40,.50,.55,.60,1.) for _ in range(n)]
            result = estimate(rows, .90, 1000, random.Random(1))
            self.assertEqual(result['status'], 'separated')
            self.assertEqual(result['highest_all_fail_friction'], .50)
            self.assertEqual(result['lowest_all_pass_friction'], .55)
            self.assertAlmostEqual(result['pointwise_success_lower_95'], .05**(1/n))
            self.assertEqual(result['reliable_friction_limit'], .55 if n==29 else None)
