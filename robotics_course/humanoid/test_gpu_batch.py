"""Regression checks for ranking terminal members of a Warp shard."""
import unittest

import numpy as np

from .gpu_batch import padded_shards, update_ranked_motion


class TerminalRankingTest(unittest.TestCase):
    def test_terminal_rank_is_independent_of_peer_horizon(self):
        x_max = np.zeros(3)
        y = np.zeros(3)
        update_ranked_motion(x_max, y, np.array([[.4, .2], [.5, .3], [.6, .1]]),
                             np.array([False, False, False]), np.array([True, True, True]))
        # Candidate zero falls on this frame. Candidate one finishes.
        update_ranked_motion(x_max, y, np.array([[.7, .4], [.8, .1], [.9, .2]]),
                             np.array([False, False, False]), np.array([False, True, True]))
        short_shard_x = x_max.copy()
        short_shard_y = y.copy()
        # A different third candidate keeps the same physical shard running.
        update_ranked_motion(x_max, y, np.array([[1.7, 1.4], [1.8, -1.1], [1.9, .5]]),
                             np.array([True, True, False]), np.array([False, True, True]))
        np.testing.assert_array_equal(x_max[:2], short_shard_x[:2])
        np.testing.assert_array_equal(y[:2], short_shard_y[:2])
        np.testing.assert_array_equal(x_max, [.4, .8, 1.9])
        np.testing.assert_array_equal(y, [.4, .1, .5])

    def test_final_singleton_counts_only_once(self):
        population = np.arange(15).reshape(5, 3)
        shards = list(padded_shards(population, 4))
        self.assertEqual([count for _, count, _ in shards], [4, 1])
        self.assertEqual(shards[-1][0], 4)
        np.testing.assert_array_equal(shards[-1][2], np.repeat(population[-1:], 4, axis=0))


if __name__ == "__main__":
    unittest.main()
