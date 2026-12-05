"""Regression tests for Pathproof's route risk and recovery evaluation."""

import json
import unittest

from course_maker.build_pack import CATALOG, build_map
from robotics_course.route_risk import analyze, lower_bound, select_path


class RouteRiskTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = next(item for item in json.loads(CATALOG.read_text()) if item['id'] == 'first_footing')
        authored, metadata = build_map(spec)
        cls.course = dict(metadata, course_id=authored.id, surface_friction=authored.surface_friction)
        cls.walk = ['s01_right_walkway', 's02_left_climb', 's03_left_wind']
        cls.bank = ['s01_right_walkway', 's02_right_bank_jump', 's03_left_wind']

    def run_rows(self, path, offset=0, recovery=True, *, friction=.8, time=8, failed=0):
        for draw in range(30):
            passed = draw >= failed
            yield {
                'run_id': f"{'/'.join(path)}:{friction}:{offset}:{recovery}:{draw}",
                'draw_id': str(draw), 'sweep_id': 'pilot', 'course_id': 'first_footing',
                'course_revision': f'scene-{friction}', 'source_revision': 'controller',
                'conditions': {'friction_profile': 'default_course_surface', 'friction_coefficient': friction,
                               'wind_profile_id': 'gust', 'lateral_offset_m': offset, 'yaw_offset_deg': 0,
                               'gyro_fault': 'none', 'imu_recovery_enabled': recovery},
                'planned_route_ids': path, 'actual_route_ids': path if passed else path[:1],
                'outcome': 'finish' if passed else 'fall', 'finished': passed, 'time_s': time,
                'section_results': [{'lane_id': path[0], 'outcome': 'pass', 'recovered': recovery}],
            }

    def evaluate(self, rows, source='simulation'):
        return analyze(self.course, {'runs': rows, 'sweep_id': 'pilot',
                                    'evidence_source': source, 'independent_holdout': True, 'simulated_deadline_s': 120})

    def test_all_paths_are_exported_before_measurements(self):
        result = analyze(self.course, {})
        self.assertEqual(len(result['paths']), 8)
        self.assertEqual(len(result['lanes']), 6)
        self.assertTrue(all(not path['settings'] for path in result['paths']))
        bank = next(lane for lane in result['lanes'] if lane['id'] == self.bank[1])
        self.assertEqual(bank['risk_factors']['angle']['peak_roll_deg'], 45)
        self.assertEqual(set(bank['risk_factors']['material']['platform_overrides'].values()), {1.2})

    def test_flight_routes_can_be_exported_without_contact_material(self):
        course = {'course_id': 'fpv-test', 'route_graph': {
            'nodes': [{'id': 'start'}, {'id': 'finish'}],
            'routes': [{'id': 'gate', 'from': 'start', 'to': 'finish', 'choice': 'center',
                        'obstacle': 'flight_gate', 'entry': [0, 0, 1], 'exit': [3, 0, 2],
                        'flight_limits': {'gate_width_m': 1.0}}],
        }}
        lane = analyze(course, {})['lanes'][0]
        self.assertEqual(lane['risk_factors']['flight_limits']['gate_width_m'], 1.0)
        self.assertIsNone(lane['risk_factors']['material']['authored_default_friction'])

    def test_selection_and_offset_limits_require_exact_holdout_settings(self):
        walk = list(self.run_rows(self.walk))
        result = self.evaluate(walk + list(self.run_rows(self.walk, .05)) +
                               list(self.run_rows(self.walk, .10, failed=9)) +
                               list(self.run_rows(self.walk, -.05, failed=9)) +
                               list(self.run_rows(self.walk, .05, recovery=False, failed=9)) +
                               list(self.run_rows(self.walk, .05, friction=.6, failed=9)) +
                               list(self.run_rows(self.bank, time=5, failed=9)))
        self.assertEqual(select_path(result, walk[0]['conditions']), '/'.join(self.walk))
        self.assertEqual(result['decisions'][0]['selected_path_id'], '/'.join(self.walk))
        self.assertIsNone(select_path(result, {**walk[0]['conditions'], 'lateral_offset_m': .025}))
        path = next(path for path in result['paths'] if path['lane_ids'] == self.walk)
        setting = next(row for row in path['settings'] if row['conditions'] == {
            **walk[0]['conditions'], 'lateral_offset_m': .05,
        })
        self.assertEqual(setting['tested_offset_left_m'], .05)
        self.assertEqual(setting['tested_position_margin_m'], 0)
        self.assertEqual(setting['min_qualified_friction_coefficient'], .8)
        self.assertEqual(setting['imu_comparison']['enabled_only_passes'], 9)
        self.assertEqual(setting['sections'][0]['recovered_passes'], 30)
        self.assertEqual(setting['sections'][1]['risk'], 'unknown')
        self.assertAlmostEqual(lower_bound(29, 29), .901855, places=5)
        self.assertLess(lower_bound(28, 29), .9)

    def test_off_route_and_invalid_runs_do_not_inflate_success(self):
        rows = list(self.run_rows(self.walk))
        off_route = dict(rows[0], outcome='off_route', finished=False, actual_route_ids=self.bank)
        invalid = dict(rows[0], run_id='infra-error', outcome='invalid', finished=False)
        result = self.evaluate([off_route, invalid, *rows[1:]], source='synthetic')
        path = next(path for path in result['paths'] if path['lane_ids'] == self.walk)
        setting = path['settings'][0]
        self.assertEqual((setting['finishes'], setting['valid_trials'], setting['invalid_trials']), (29, 30, 1))
        self.assertIsNone(setting['success_margin_pp'])
        self.assertIsNone(select_path(result, rows[0]['conditions']))
        with self.assertRaisesRegex(ValueError, 'contact-verified'):
            self.evaluate([dict(rows[0], actual_route_ids=self.bank)])


if __name__ == '__main__':
    unittest.main()
