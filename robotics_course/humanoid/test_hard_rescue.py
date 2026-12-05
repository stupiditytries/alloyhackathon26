"""Deterministic checks for hard-course search recovery and admissions."""
from dataclasses import dataclass, replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from ..search import Cell, search
from .hard import directives


@dataclass(frozen=True)
class ScriptedState:
    stage: int
    tick: int = 0
    fallen: bool = False
    support: int = 1
    yaw: float = 0.
    pitch: float = 0.
    ball_support_normal: float = 0.
    support_ball_vz: float = 0.
    intended_contact: bool = False
    robot: object = None
    velocity: tuple = (1., 0., 0.)

    @property
    def xyz(self):
        return (.01 * self.tick, 0., 1.2)


class ScriptedSim:
    def __init__(self, script, initial_stage=0):
        self.script = script
        self.initial_stage = initial_stage

    def reset(self):
        self.state = ScriptedState(self.initial_stage)

    def step(self, _command):
        self.state = next(self.transitions)
        return self.state

    def snapshot(self):
        return (self.state,)

    def restore(self, snapshot):
        self.state, = snapshot
        self.transitions = iter(self.script)

    def read(self):
        return self.state


def run_search(sim, rollout, genes, **options):
    return search(
        sim, None, 0, 1,
        key=lambda state: (state.stage, state.tick),
        rollout=rollout,
        mutation=lambda _rng, parent: parent,
        reference_genes=genes,
        stage_count=8,
        frontier_rank=lambda cell: (cell.state.stage, cell.state.tick),
        population_size=2,
        random_only=True,
        max_attempts=1,
        **options,
    )


class HardRescueTest(TestCase):
    @patch.object(directives.Directive, "command", return_value=(.8, 0., 0.))
    def test_fall_excludes_last_fifteen_poses_but_counts_all_steps(self, _command):
        fall_frame = 21
        sim = ScriptedSim([ScriptedState(0, tick, fallen=tick == fall_frame)
                           for tick in range(1, fall_frame+1)])
        book = directives.Directives()
        best, stats, cells = run_search(sim, book.rollout, (0., .5, 0., .5))
        self.assertEqual(stats["control_frames"], fall_frame)
        self.assertEqual(stats["pit_contacts"], 1)
        self.assertEqual(stats["discarded_pre_fall_frames"], 15)
        self.assertEqual(stats["frames_per_attempt"], fall_frame)
        self.assertEqual(best.state.tick, 5)
        self.assertEqual({cell["frame"] for cell in cells}, set(range(6)))

    @patch.object(directives.Directive, "command", return_value=(.8, 0., 0.))
    @patch.object(directives, "split_takeoff", return_value=(.8, 0., 0.))
    def test_failed_post_gate_tail_does_not_credit_directive(self, _takeoff, _command):
        stage = 2
        crossing_frame = 21
        fall_frame = crossing_frame + 7
        sim = ScriptedSim(
            [ScriptedState(stage + (tick >= crossing_frame), tick, fallen=tick == fall_frame)
             for tick in range(1, fall_frame+1)],
            initial_stage=stage,
        )
        book = directives.Directives()
        names = directives.directive_names(directives.STAGES[stage])
        genes = ((names.index("split_takeoff")+.5)/len(names), .5, 1., .5)
        sim.reset()
        result = book.rollout(sim, Cell(sim.snapshot(), (), sim.read()), genes)
        fitness = result[0]
        self.assertIs(fitness[0], False)
        self.assertEqual(book.met[stage, "split_takeoff"], 0)
        self.assertEqual(book.tried[stage, "split_takeoff"], 1)
        self.assertEqual(sim.state.tick, fall_frame)

    def test_dead_frontier_falls_back_to_latest_live_stage(self):
        sim = ScriptedSim([])
        live_state = ScriptedState(1, 1)
        dead_state = ScriptedState(2, 2)
        live = Cell((live_state,), ((.8, 0., 0.),), live_state)
        dead = Cell((dead_state,), ((.8, 0., 0.),)*2, dead_state, visits=6)

        def select(_rng, candidates, frontier):
            self.assertNotIn(dead, candidates)
            self.assertIs(frontier, live)
            return frontier

        def rollout(_sim, cell, _genes):
            self.assertIs(cell, live)
            return (False, 0.), [], False

        best, stats, archive = run_search(sim, rollout, (), seed_cells=(dead, live), select=select)
        self.assertIs(best, live)
        self.assertEqual(stats["dead_cells"], 1)
        self.assertIn(dead_state.stage, [cell["stage"] for cell in archive])


class HardEtaTest(TestCase):
    def test_eta_respects_speed_floor_then_rewards_forward_speed(self):
        state = ScriptedState(0, velocity=(.1, 0., 0.))
        low_eta = directives.eta(state, 0)
        self.assertEqual(low_eta, directives.eta(replace(state, velocity=(.5, 0., 0.)), 0))
        self.assertGreater(low_eta, directives.eta(replace(state, velocity=(.9, 0., 0.)), 0))
        self.assertGreater(directives.eta(replace(state, velocity=(.9, 0., 0.)), 0),
                           directives.eta(replace(state, velocity=(1.4, 0., 0.)), 0))

    def test_capture_error_and_either_pitch_sign_raise_eta(self):
        state = ScriptedState(0, robot=SimpleNamespace(support_error=(.02, 0.)))
        nominal = directives.eta(state, 0)
        off_support = replace(state, robot=SimpleNamespace(support_error=(.14, -.06)))
        self.assertGreater(directives.eta(off_support, 0), nominal)
        for pitch in (-.35, .35):
            with self.subTest(pitch=pitch):
                self.assertGreater(directives.eta(replace(state, pitch=pitch), 0), nominal)
        self.assertEqual(directives.eta(replace(state, pitch=-.35), 0),
                         directives.eta(replace(state, pitch=.35), 0))

    def test_supported_loading_and_upward_velocity_lower_ball_eta(self):
        state = ScriptedState(3, tick=383, ball_support_normal=.7,
                              velocity=(1.1, 0., .2))
        compressed = replace(state, support_ball_vz=-.5)
        launched = replace(state, velocity=(1.1, 0., 1.1))
        self.assertLess(directives.eta(compressed, state.stage), directives.eta(state, state.stage))
        self.assertLess(directives.eta(launched, state.stage), directives.eta(state, state.stage))
        unsupported = replace(state, ball_support_normal=0.)
        unsupported_motion = replace(unsupported, support_ball_vz=-.5)
        self.assertEqual(directives.eta(unsupported_motion, state.stage),
                         directives.eta(unsupported, state.stage))

    def test_crossed_gate_zero_and_fall_infinite(self):
        crossed = ScriptedState(3, tick=404)
        self.assertEqual(directives.eta(crossed, 2), 0.)
        self.assertEqual(directives.eta(replace(crossed, fallen=True), 2), float("inf"))
