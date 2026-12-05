"""Deterministic rolling-window tests with scripted physics steps."""
from collections import Counter
from dataclasses import dataclass
import random
from unittest import TestCase
from unittest.mock import Mock, patch

from ..search import Cell
from .hard import directives, window
from .hard.window_anchor import WindowAnchors


@dataclass(frozen=True)
class State:
    stage: int
    frame: int = 0
    fallen: bool = False


class Sim:
    def __init__(self, gates, falls=()):
        self.state = None
        self.gates = gates
        self.falls = falls
        self.restores = 0
        self.stepped = []

    def restore(self, snapshot):
        self.state = snapshot[0]
        self.restores += 1

    def snapshot(self):
        return (self.state,)

    def step(self, genes):
        frame = self.state.frame + 1
        self.stepped.append((self.state.stage, frame, genes))
        stage = self.gates.get(frame, self.state.stage)
        self.state = State(stage, frame, frame in self.falls)
        return self.state


class Book:
    def __init__(self):
        self.tried = Counter()
        self.met = Counter()
        self.lost = Counter()
        self.remembered = []
        self.calls = []
        self.prefer = 0

    def choose_directive(self, _rng, _state):
        return self.prefer

    def seed_for(self, rng, stage, index, first=False):
        names = window.directive_names(window.STAGES[stage])
        return ((index+.5)/len(names), rng.random(), rng.random(), rng.random())

    def mutate(self, rng, genes):
        return genes[:1] + tuple(rng.random() for _ in genes[1:])

    def remember(self, tag, genes, score):
        self.remembered.append((tag, genes, score))

    def rollout(self, sim, cell, genes, *, stop_at_gate, restore, record, max_steps):
        assert stop_at_gate and not restore and not record
        assert cell.state == sim.state
        self.calls.append((cell.state.stage, cell.state.frame, genes, max_steps))
        trace = []
        for _ in range(5 if max_steps is None else max_steps):
            state = sim.step(genes)
            if state.fallen:
                return (False, -.5), trace, True
            trace.append((genes, (state,), state))
            if state.stage != cell.state.stage:
                return (True, 1.), trace, False
        return (False, .5), trace, False


def run_plan(plan, sim, start=0, rng=None):
    rng = rng or random.Random(37)
    initial = State(start)
    plan.begin_expansion(rng, initial)
    genes = plan.seed(rng, initial)
    cell = Cell((initial,), (), initial)
    return genes, plan.rollout(sim, cell, genes)


@patch.object(window, "eta", side_effect=lambda state, _stage: 10. - state.frame)
class RollingWindowTest(TestCase):
    def test_switches_at_each_gate_and_drives_actual_next_objectives_for_minimum(self, _eta):
        book = Book()
        plan = window.RollingDirectives(book, width=2, min_frames=14, target_stage=8)
        sim = Sim({2: 1, 4: 2, 6: 3})
        genes, (fitness, trace, fallen) = run_plan(plan, sim)

        self.assertTrue(fitness[0])
        self.assertFalse(fallen)
        self.assertEqual(sim.restores, 1)
        self.assertEqual([(stage, frame, limit) for stage, frame, _, limit in book.calls],
                         [(0, 0, None), (1, 2, None), (2, 4, 10), (3, 6, 8)])
        self.assertEqual([controls for _, _, controls in sim.stepped[:4]],
                         [genes[0], genes[0], genes[1], genes[1]])
        self.assertEqual([entry[2].frame for entry in trace], list(range(1, 15)))
        self.assertEqual(plan.report()["evaluated_frames"], 14)
        self.assertEqual(plan.report()["post_window_frames"], 10)
        self.assertEqual(sum(book.met.values()), 3)

    def test_post_window_fall_rejects_and_counts_terminal_step_once(self, _eta):
        book = Book()
        plan = window.RollingDirectives(book, width=2, min_frames=0, target_stage=8)
        sim = Sim({2: 1, 4: 2}, falls=(10,))
        _, (fitness, trace, fallen) = run_plan(plan, sim)

        self.assertFalse(fitness[0])
        self.assertTrue(fallen)
        self.assertEqual(len(trace), 9)
        self.assertEqual(len(sim.stepped), 10)
        self.assertEqual(plan.report()["evaluated_frames"], 10)
        self.assertEqual(plan.report()["post_window_frames"], 5)
        self.assertEqual(sum(book.met.values()), 1)
        self.assertEqual(sum(book.lost.values()), 1)

    def test_short_final_window_uses_remaining_course_if_possible(self, _eta):
        book = Book()
        plan = window.RollingDirectives(book, width=3, min_frames=0, target_stage=3)
        sim = Sim({2: 3})
        genes, (fitness, trace, _) = run_plan(plan, sim, start=2)

        self.assertEqual(len(genes), 1)
        self.assertTrue(fitness[0])
        self.assertEqual(len(trace), 9)
        self.assertEqual([entry[:2] for entry in book.calls], [(2, 0), (3, 2)])
        self.assertEqual(book.calls[-1][-1], 7)

    def test_physical_finish_exempts_minimum_and_tail(self, _eta):
        book = Book()
        plan = window.RollingDirectives(book, width=3, min_frames=50, target_stage=8)
        sim = Sim({2: 8})
        genes, (fitness, trace, _) = run_plan(plan, sim, start=7)

        self.assertEqual(len(genes), 1)
        self.assertTrue(fitness[0])
        self.assertEqual(len(trace), 2)
        self.assertEqual(sum(book.met.values()), 1)
        self.assertEqual(len(book.calls), 1)

    def test_sliding_warm_start_preserves_tested_overlapping_controls(self, _eta):
        book = Book()
        plan = window.RollingDirectives(book, width=3, min_frames=0, target_stage=8)
        rng = random.Random(37)
        previous, (fitness, _, _) = run_plan(plan, Sim({1: 1, 2: 2, 3: 3}), rng=rng)
        self.assertTrue(fitness[0])
        book.prefer = 1
        state = State(1)
        plan.begin_expansion(rng, state)
        warm = plan.seed(rng, state)
        fresh = plan.seed(rng, state)
        mutated = plan.mutate(rng, warm)

        self.assertEqual(warm[:2], previous[1:])
        self.assertNotEqual(warm[:2], fresh[:2])
        self.assertEqual([gene[0] for gene in warm], [gene[0] for gene in fresh])
        self.assertEqual([gene[0] for gene in warm], [gene[0] for gene in mutated])
        self.assertEqual(plan.report()["retained_segments"], 2)

    def test_uncompleted_window_ranks_gates_before_same_gate_eta(self, _eta):
        plan = window.RollingDirectives(Book(), width=3, min_frames=0, target_stage=8)
        _, (early, _, _) = run_plan(plan, Sim({}))
        _, (advanced, advanced_trace, _) = run_plan(plan, Sim({2: 1}))
        _, (farther, _, _) = run_plan(plan, Sim({3: 1}))

        self.assertFalse(advanced[0])
        self.assertLess(early, advanced)
        self.assertLess(advanced, farther)
        self.assertEqual(advanced_trace[-1][2].stage, 1)


    def test_long_minimum_extends_initial_segment_without_restarting_state(self, _eta):
        book = Book()
        plan = window.RollingDirectives(book, width=1, min_frames=100, target_stage=8)
        sim = Sim({90: 1})
        _, (fitness, trace, _) = run_plan(plan, sim)

        self.assertTrue(fitness[0])
        self.assertEqual(len(trace), 100)
        self.assertEqual([(stage, frame, limit) for stage, frame, _, limit in book.calls],
                         [(0, 0, 100), (1, 90, 10)])
        self.assertEqual(sim.restores, 1)

    def test_real_segment_api_switches_controller_at_live_gate(self, _eta):
        book = directives.Directives()
        plan = window.RollingDirectives(book, width=1, min_frames=10, target_stage=8)
        sim = Sim({2: 1})

        with (patch.object(book, "choose_directive", return_value=0),
              patch.object(directives, "eta", side_effect=lambda state, stage:
                           0. if state.stage > stage else 1.),
              patch.object(directives.Directive, "command", autospec=True,
                           side_effect=lambda directive, *args, **kwargs: (directive.name,))):
            _, (fitness, trace, _) = run_plan(plan, sim)

        self.assertTrue(fitness[0])
        self.assertEqual([entry[0] for entry in trace], [("accelerate",)]*2 + [("sprint",)]*8)
        self.assertEqual(sim.restores, 1)
        self.assertEqual(book.tried, {(0, "accelerate"): 1, (1, "sprint"): 1})
        self.assertEqual(book.met[0, "accelerate"], 1)


class WindowAnchorTest(TestCase):
    @staticmethod
    def cell(stage, path, frames, *, dead=False):
        state = State(stage, frames)
        return Cell((state,), path[:frames], state, visits=6 if dead else 0)

    def test_rounds_to_latest_eligible_stage_entry_on_the_same_control_path(self):
        path = tuple(range(100))
        prefix = self.cell(1, path, 35)
        rounded_entry = self.cell(2, path, 50)
        mid_stage = self.cell(2, path, 70)
        too_recent = self.cell(3, path, 85)
        unrelated = self.cell(3, (*path[:15], 999, *path[16:]), 70)
        frontier = self.cell(3, path, 100)
        anchors = WindowAnchors(30)
        fallback = Mock(return_value=frontier)

        chosen = anchors.select(
            [frontier, unrelated, too_recent, mid_stage, rounded_entry, prefix],
            frontier, fallback,
        )

        self.assertIs(chosen, rounded_entry)
        fallback.assert_not_called()
        self.assertEqual(anchors.report()["rounded_to_stage"], 1)
        self.assertEqual(anchors.report()["rewound_frames"], 50)

    def test_clamps_single_long_approach_to_nearest_eligible_prefix(self):
        path = tuple(range(120))
        root = self.cell(0, path, 0)
        ancestor = self.cell(1, path, 76)
        dead_at_cutoff = self.cell(1, path, 90, dead=True)
        entry = self.cell(1, path, 14)
        frontier = self.cell(1, path, 120)
        anchors = WindowAnchors(30)

        self.assertIs(anchors.select([entry, dead_at_cutoff, root, ancestor, frontier],
                                     frontier, lambda: frontier), ancestor)
        self.assertEqual(anchors.report()["clamped_to_cutoff"], 1)
        self.assertEqual(anchors.report()["rewound_frames"], 44)

    def test_short_history_rewinds_to_live_root_once_then_mixes_forward(self):
        path = tuple(range(20))
        root = self.cell(0, path, 0)
        frontier = self.cell(1, path, 20)
        anchors = WindowAnchors(30)
        fallback = Mock(return_value=frontier)

        choices = [anchors.select([root, frontier], frontier, fallback) for _ in range(6)]

        self.assertIs(choices[0], root)
        self.assertEqual(choices[1:], [frontier]*5)
        self.assertEqual(fallback.call_count, 5)
        self.assertEqual(anchors.report()["clamped_to_root"], 1)
        self.assertEqual(anchors.report()["insufficient_history"], 1)

    def test_periodic_rewind_mixes_with_normal_forward_expansions(self):
        path = tuple(range(100))
        ancestor = self.cell(1, path, 65)
        frontier = self.cell(2, path, 100)
        anchors = WindowAnchors(30)
        fallback = Mock(return_value=frontier)

        choices = [anchors.select([frontier, ancestor], frontier, fallback) for _ in range(9)]

        self.assertEqual([i for i, cell in enumerate(choices) if cell is ancestor], [0, 4, 8])
        self.assertEqual(fallback.call_count, 6)
        self.assertEqual(anchors.report()["new_frontiers"], 1)
        self.assertEqual(anchors.report()["periodic"], 2)

    def test_no_live_matching_ancestor_uses_unmodified_fallback(self):
        path = tuple(range(70))
        frontier = self.cell(2, path, 70)
        unrelated = self.cell(1, (-1, *path[1:]), 40)
        dead = self.cell(1, path, 35, dead=True)
        anchors = WindowAnchors(30)
        fallback = Mock(return_value=unrelated)

        self.assertIs(anchors.select([frontier, unrelated, dead], frontier, fallback), unrelated)
        fallback.assert_called_once_with()
        self.assertEqual(anchors.report()["missing_ancestor"], 1)
        self.assertEqual(anchors.report()["rewinds"], 0)
