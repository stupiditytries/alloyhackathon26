"""Deterministic checks for hard-course search recovery and admissions."""
from dataclasses import dataclass, replace
import random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from ..search import Cell, search
from .hard import directives, facets
from .hard.takeoff import BallTakeoff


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
    stance: int = 1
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
    def test_rolling_goal_keeps_certified_followthrough_even_for_merged_cells(self):
        sim = ScriptedSim([])
        def rollout(_sim, _cell, _genes):
            states = [ScriptedState(1, tick) for tick in range(1, 11)]
            return (True, 1.), [(s.tick, (s,), s) for s in states], False
        best, _, _ = search(sim, None, 0, 1, key=lambda s: s.stage,
                            rollout=rollout, mutation=lambda _, g: g, reference_genes=(),
                            stage_count=1, frontier_rank=lambda c: c.state.stage,
                            qualified_goal_tail=True, max_attempts=1)
        self.assertEqual(best.controls, tuple(range(1, 11)))
        self.assertEqual(best.snapshot[0].tick, 10)

    def test_uncertified_target_prefix_cannot_win_the_window(self):
        sim = ScriptedSim([])
        def rollout(_sim, _cell, _genes):
            states = [ScriptedState(1, tick) for tick in range(1, 4)]
            return (False, 1.), [(s.tick, (s,), s) for s in states], False
        best, _, _ = search(sim, None, 0, 1, key=lambda s: s.stage,
                            rollout=rollout, mutation=lambda _, g: g, reference_genes=(),
                            stage_count=1, frontier_rank=lambda c: c.state.stage,
                            qualified_goal_tail=True, max_attempts=1)
        self.assertEqual(best.state.stage, 0)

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


class HardDirectiveBankTest(TestCase):
    def test_expansion_keeps_one_directive_through_mutation_and_immigration(self):
        book = directives.Directives()
        attempted = []

        def rollout(_sim, _cell, genes):
            attempted.append(genes)
            return (False, genes[1]), [], False

        with patch.object(book, "choose_directive", side_effect=(1, 0)) as choose:
            _, stats, _ = search(
                ScriptedSim([]), None, 4, 2,
                key=lambda state: state.stage,
                rollout=rollout,
                mutation=book.mutate,
                reference_genes=None,
                stage_count=8,
                initialize=book.seed,
                begin_expansion=book.begin_expansion,
                population_size=3,
                generations=2,
                immigrant_fraction=.34,
                max_attempts=11,
            )

        self.assertEqual(choose.call_count, 2)
        self.assertEqual(stats["attempts"], 11)
        self.assertEqual({genes[0] for genes in attempted[:6]}, {.75})
        self.assertEqual({genes[0] for genes in attempted[6:]}, {.25})

    def test_top_three_warm_start_is_unique_and_scoped_to_stage_and_directive(self):
        book = directives.Directives()
        rng = random.Random(7)
        tag = (0, "line_up")
        rows = [(.75, v, .2, .5) for v in (.1, .2, .3, .4, .5)]
        for i, row in enumerate(rows):
            book.remember(tag, row, (i == 0, float(i)))
        book.remember(tag, rows[2], (True, 2.))
        book.remember(tag, rows[2], (False, 100.))

        self.assertEqual([genes for _, genes in book.elites[tag]], [rows[2], rows[0], rows[4]])
        with patch.object(book, "choose_directive", return_value=1):
            book.begin_expansion(rng, ScriptedState(0))
            self.assertEqual(book.seed(rng, ScriptedState(0)), rows[2])
            standby = ScriptedState(1)
            book.begin_expansion(rng, standby)
            self.assertNotEqual(book.seed(rng, standby), rows[2])
        with patch.object(book, "choose_directive", return_value=0):
            book.begin_expansion(rng, ScriptedState(0))
            self.assertEqual(book.seed(rng, ScriptedState(0))[0], .25)
        self.assertEqual(book.warm_seeds[tag], 1)
        fresh = directives.Directives()
        self.assertFalse(fresh.elites)
        self.assertFalse(fresh.warm_seeds)

    def test_random_only_runs_one_generation_without_starting_a_batch(self):
        attempted = []
        book = directives.Directives()

        def rollout(_sim, _cell, genes):
            attempted.append(genes)
            return (False, 0.), [], False

        with patch.object(book, "begin_expansion") as start:
            _, stats, _ = search(
                ScriptedSim([]), None, 0, 1,
                key=lambda state: state.stage,
                rollout=rollout,
                mutation=book.mutate,
                reference_genes=None,
                stage_count=8,
                initialize=book.seed,
                begin_expansion=start,
                population_size=4,
                generations=8,
                random_only=True,
            )
        start.assert_not_called()
        self.assertEqual(stats["attempts"], 4)
        self.assertEqual(len(attempted), 4)


class HardFacetTest(TestCase):
    def test_sweeper_window_uses_observed_angle_and_rate(self):
        pole = facets.ATLAS["poles"][0]
        common = dict(xyz=(pole["x"]-.4, 0., 1.2), velocity=(1., 0., 0.),
                      nearby_balls=(), pole_angle=(0., 0.), pole_omega=(0., 0.))
        open_sweeper = SimpleNamespace(**common)
        approaching = SimpleNamespace(**{**common, "pole_omega": (1.4, 0.)})
        blocked = SimpleNamespace(**{**common, "pole_angle": (.48, 0.)})
        for state, window in ((open_sweeper, "open"), (approaching, "approaching"),
                              (blocked, "blocked")):
            with self.subTest(window=window):
                self.assertIn(("sweeper", 0, window), facets.obstacle_lenses(state))

    def test_far_gate_key_ignores_small_gait_and_position_jitter(self):
        common = dict(stage=0, support=1, pitch=.06, yaw=.02, nearby_balls=(),
                      xyz=(.17, 0., 1.22), velocity=(.8, .03, .11), stance=1)
        state = SimpleNamespace(**common)
        variant = SimpleNamespace(**{**common, "xyz": (.21, .025, 1.29),
                                    "velocity": (.85, -.01, -.05), "stance": 2})
        self.assertGreater(facets.STAGES[0]["gate_x"] - variant.xyz[0], facets.GATE_WINDOW)
        self.assertEqual(facets.facet(state), facets.facet(variant))

    def test_near_ball_landing_keeps_touchdown_foot_and_flight(self):
        stage = 2
        goal = facets.STAGES[stage]
        common = dict(stage=stage, support=1, pitch=.06, yaw=.02, robot=None,
                      nearby_balls=(), pole_angle=(0., 0.), pole_omega=(0., 0.),
                      xyz=(goal["gate_x"]-.13, goal["target_y"], 1.22),
                      velocity=(.8, 0., -.6), support_ball_vz=-.03,
                      ball_landing_offsets=((-.08, -.04, .11), (.03, .04, .11)))
        states = [SimpleNamespace(**common, stance=stance) for stance in (0, 1, 2, 3)]
        keys = [facets.facet(state) for state in states]
        self.assertEqual(len(set(keys)), 4)
        rising = SimpleNamespace(**{**common, "velocity": (.8, 0., .6)}, stance=0)
        self.assertNotEqual(keys[0], facets.facet(rising))


class HardTakeoffTest(TestCase):
    def spline_fixture(self):
        joints = {
            f"{side}_{name}_joint": i*4+j
            for i, side in enumerate(("left", "right"))
            for j, name in enumerate(("hip_pitch", "knee", "ankle_pitch", "shoulder_pitch"))
        }
        qpos = np.linspace(-.13, .13, 17)
        model = SimpleNamespace(
            geom=lambda _name: SimpleNamespace(id=0),
            geom_bodyid=(100, 20, 21),
            nu=10,
        )
        sim = SimpleNamespace(
            model=model,
            data=SimpleNamespace(qpos=qpos, contact=[SimpleNamespace(geom=(1, 0))]),
            joint_index=joints,
            qpos_ids=np.arange(7, 17),
            ordered_feet=(20, 21),
            target_limits=np.tile([-.55, .68], (10, 1)),
        )
        return sim, BallTakeoff(sim, ScriptedState(4), 4, (.4, .5, .5, 1.))

    def test_five_knots_start_from_measured_pose_and_stay_within_limits(self):
        sim, spline = self.spline_fixture()
        self.assertEqual(len(spline.knots), 5)
        self.assertTrue(np.all(np.diff(spline.knots) > 0))
        np.testing.assert_array_equal(spline.poses[0], sim.data.qpos[sim.qpos_ids[spline.joints]])
        self.assertEqual(spline.poses[1, 1], .68)
        self.assertGreater(spline.poses[1, 1], spline.poses[2, 1])
        self.assertGreater(spline.poses[2, 5], spline.poses[2, 1])
        for tick in np.linspace(0, spline.knots[-1]-.01, 120):
            command = np.array(spline.command((.75, .1, -.2), tick))
            refs = command[3:13][spline.joints]
            lo, hi = sim.target_limits[spline.joints].T
            self.assertTrue(np.all((refs >= lo-1e-12) & (refs <= hi+1e-12)))
        for tick in spline.knots[1:-1]:
            at = spline.command((.75, .1, -.2), tick)[3:13]
            for side in (-1, 1):
                beside = spline.command((.75, .1, -.2), tick+side*1e-5)[3:13]
                np.testing.assert_allclose(at, beside, atol=1e-9, rtol=0.)

    def test_full_selected_joint_mask_eases_back_to_original_command(self):
        _, spline = self.spline_fixture()
        base = (.75, .1, -.2, *np.linspace(-.1, .1, 20))
        for tick in spline.knots[:3]:
            command = spline.command(base, tick)
            self.assertEqual(command[:3], base[:3])
            np.testing.assert_array_equal(command[13:], [1.]*8 + [0.]*2)
        remaining = [spline.command(base, tick)[13] for tick in range(spline.knots[-1]-4, spline.knots[-1])]
        self.assertEqual(remaining[0], 1.)
        self.assertTrue(all(a > b > 0. for a, b in zip(remaining, remaining[1:])))
        self.assertIs(spline.command(base, spline.knots[-1]), base)
        self.assertIs(spline.command(base, spline.knots[-1]+1), base)

    @patch.object(directives.Directive, "command", return_value=(.8, 0., 0.))
    @patch.object(directives, "split_takeoff", return_value=(.8, 0., 0.))
    def test_rollout_only_starts_spline_before_gate_on_the_source_surface(self, _split, _command):
        stage = 4
        names = directives.directive_names(directives.STAGES[stage])
        genes = ((names.index("split_takeoff")+.5)/len(names), .5, 1., .5)
        target_mask, source_mask = 16, 8
        before = ScriptedState(stage, 450, support=source_mask)
        target = ScriptedState(stage, 450, support=target_mask, intended_contact=True)
        after = ScriptedState(stage+1, 451, support=source_mask)
        for initial, expected in ((before, 1), (replace(before, support=0, stance=0), 0),
                                  (replace(before, support=1), 0), (target, 0),
                                  (replace(before, tick=390), 0), (replace(before, tick=490), 0)):
            with self.subTest(initial=initial):
                sim = ScriptedSim([after]*8)
                sim.stage_mask = (1, 2, 4, source_mask, target_mask)
                book = directives.Directives(spline_takeoff=True)
                with patch.object(directives, "BallTakeoff") as spline:
                    book.rollout(sim, Cell((initial,), (), initial), genes)
                self.assertEqual(spline.call_count, expected)
                if expected:
                    spline.assert_called_once_with(sim, initial, stage, genes)
