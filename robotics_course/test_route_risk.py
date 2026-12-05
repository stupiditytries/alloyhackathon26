"""Regression tests for Pathproof's route risk and recovery evaluation."""

import json
import unittest

from course_maker.build_pack import CATALOG, build_map
from robotics_course.route_risk import analyze, lower_bound, manifest_sha256, select_path


class RouteRiskTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = next(item for item in json.loads(CATALOG.read_text()) if item['id'] == 'first_footing')
        authored, metadata = build_map(spec)
        cls.course = dict(metadata, course_id=authored.id, surface_friction=.8,
                          scene_sha256='scene-0.8', scene_variants=[
                              {'friction_profile': 'default_course_surface', 'friction_coefficient': .6,
                               'course_revision': 'scene-0.6'}])
        cls.walk = ['s01_right_walkway', 's02_left_climb', 's03_left_wind']
        cls.bank = ['s01_right_walkway', 's02_right_bank_jump', 's03_left_wind']

    def run_rows(self, path, offset=0, recovery=True, *, friction=.8, time=8, failed=0):
        for draw in range(30):
            passed = draw >= failed
            yield {
                'run_id': f"{'/'.join(path)}:{friction}:{offset}:{recovery}:{draw}",
                'draw_id': str(draw), 'environment_seed': draw, 'sweep_id': 'pilot', 'course_id': 'first_footing',
                'course_revision': f'scene-{friction}', 'source_revision': 'source',
                'vehicle_id': 'G1', 'vehicle_revision': 'g1-model', 'controller_revision': 'policy',
                'conditions': {'friction_profile': 'default_course_surface', 'friction_coefficient': friction,
                               'wind_profile_id': 'gust', 'lateral_offset_m': offset, 'yaw_offset_deg': 0,
                               'gyro_fault': 'none', 'imu_recovery_enabled': recovery},
                'planned_route_ids': path, 'actual_route_ids': path if passed else path[:1],
                'outcome': 'finish' if passed else 'fall', 'finished': passed, 'time_s': time,
                'events': [{'type': 'checkpoint', 'gate_id': gate, 'time_s': t}
                           for t, gate in enumerate((['junction_1', 'junction_2', 'finish'] if passed
                                                     else ['junction_1']), 1)] +
                          [{'type': 'trial_end', 'outcome': 'finish' if passed else 'fall', 'time_s': time}],
                'section_results': [{'lane_id': path[0], 'outcome': 'pass', 'recovered': recovery}],
            }

    def treatment(self, *, seeds=range(30), **changes):
        conditions = {'friction_profile': 'default_course_surface', 'friction_coefficient': .8,
                      'wind_profile_id': 'gust', 'lateral_offset_m': 0, 'yaw_offset_deg': 0,
                      'gyro_fault': 'none', 'imu_recovery_enabled': True, **changes}
        return {'conditions': conditions, 'course_revision': f"scene-{conditions['friction_coefficient']}",
                'expected_environment_seeds': list(seeds)}

    def manifest(self, *treatments):
        return {'schema_version': 1, 'sweep_id': 'pilot', 'course_id': 'first_footing',
                'vehicle_id': 'G1', 'vehicle_revision': 'g1-model', 'controller_revision': 'policy',
                'source_revision': 'source', 'evidence_source': 'simulation', 'draw_generator_revision': 'gust-v1',
                'simulated_deadline_s': 120, 'success_target': .9, 'planned_route_ids': self.walk,
                'training_environment_seeds': [900], 'search_environment_seeds': [901],
                'treatments': list(treatments) if treatments else [self.treatment()]}

    def evaluate(self, rows, source='simulation', *, manifest=None, **sweep_fields):
        return analyze(self.course, {'runs': rows, 'sweep_id': 'pilot',
                                    'vehicle_id': 'G1', 'vehicle_revision': 'g1-model', 'controller_revision': 'policy',
                                    'evidence_source': source, 'independent_holdout': True, 'simulated_deadline_s': 120,
                                    'draw_generator_revision': 'gust-v1', 'holdout_manifest_sha256': manifest_sha256(manifest),
                                    **sweep_fields}, holdout_manifest=manifest)

    def walk_setting(self, report, conditions=None):
        path = next(path for path in report['paths'] if path['lane_ids'] == self.walk)
        return next(row for row in path['settings'] if conditions is None or row['conditions'] == conditions)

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
        treatments = [self.treatment(), self.treatment(lateral_offset_m=.05), self.treatment(lateral_offset_m=.1),
                      self.treatment(lateral_offset_m=-.05), self.treatment(lateral_offset_m=.05, imu_recovery_enabled=False),
                      self.treatment(lateral_offset_m=.05, friction_coefficient=.6)]
        result = self.evaluate(walk + list(self.run_rows(self.walk, .05)) +
                               list(self.run_rows(self.walk, .10, failed=9)) +
                               list(self.run_rows(self.walk, -.05, failed=9)) +
                               list(self.run_rows(self.walk, .05, recovery=False, failed=9)) +
                               list(self.run_rows(self.walk, .05, friction=.6, failed=9)) +
                               list(self.run_rows(self.bank, time=5, failed=9)), manifest=self.manifest(*treatments))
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
        self.assertEqual(setting['sections'][1]['finishes'], 30)
        self.assertAlmostEqual(lower_bound(29, 29), .901855, places=5)
        self.assertLess(lower_bound(28, 29), .9)

    def test_off_route_and_invalid_runs_do_not_inflate_success(self):
        rows = list(self.run_rows(self.walk))
        off_route = dict(rows[0], outcome='off_route', finished=False, actual_route_ids=self.bank, events=[])
        invalid = dict(rows[0], run_id='infra-error', outcome='invalid', finished=False)
        result = self.evaluate([off_route, invalid, *rows[1:]], source='synthetic')
        path = next(path for path in result['paths'] if path['lane_ids'] == self.walk)
        setting = path['settings'][0]
        self.assertEqual((setting['finishes'], setting['valid_trials'], setting['invalid_trials']), (29, 30, 1))
        self.assertIsNone(setting['success_margin_pp'])
        self.assertIsNone(select_path(result, rows[0]['conditions']))
        with self.assertRaisesRegex(ValueError, 'contact-verified'):
            self.evaluate([dict(rows[0], actual_route_ids=self.bank)])


    def test_invalid_draw_requires_a_confirmed_retry_for_its_path_and_treatment(self):
        rows = list(self.run_rows(self.walk))
        invalid = dict(rows[0], run_id='infra-error', draw_id='new-draw', environment_seed=100,
                       outcome='invalid', finished=False)
        manifest = self.manifest(self.treatment(seeds=[*range(30), 100]))
        for retry in ([], [dict(invalid, run_id='second-attempt')],
                      [dict(rows[0], run_id='other-path', draw_id='new-draw', environment_seed=100,
                            planned_route_ids=self.bank, actual_route_ids=self.bank)]):
            with self.subTest(retry=retry):
                result = self.evaluate([*rows, invalid, *retry], manifest=manifest)
                setting = next(p['settings'][0] for p in result['paths'] if p['lane_ids'] == self.walk)
                self.assertEqual((setting['finishes'], setting['valid_trials']), (30, 30))
                self.assertIsNone(select_path(result, rows[0]['conditions']))
                self.assertIsNone(setting['success_margin_pp'])
                self.assertEqual(setting['unresolved_invalid_draws'], 1)
        confirmed = dict(rows[0], run_id='confirmed', draw_id='retry-alias', environment_seed=100)
        for attempt in (invalid, dict(invalid, draw_id='retry-alias', environment_seed=None)):
            with self.subTest(attempt=attempt):
                result = self.evaluate([attempt, *rows, confirmed], manifest=manifest)
                setting = next(p['settings'][0] for p in result['paths'] if p['lane_ids'] == self.walk)
                self.assertEqual((setting['finishes'], setting['invalid_trials']), (31, 1))
                self.assertEqual(setting['unresolved_invalid_draws'], 0)
                self.assertEqual(select_path(result, rows[0]['conditions']), '/'.join(self.walk))

    def test_saved_report_with_unaccounted_invalid_attempts_cannot_select(self):
        rows = list(self.run_rows(self.walk))
        result = self.evaluate(rows, manifest=self.manifest())
        setting = next(p['settings'][0] for p in result['paths'] if p['lane_ids'] == self.walk)
        setting['invalid_trials'] = 1
        del setting['unresolved_invalid_draws']
        self.assertIsNone(select_path(result, rows[0]['conditions']))
        setting['unresolved_invalid_draws'] = 1
        self.assertIsNone(select_path(result, rows[0]['conditions']))
        setting['unresolved_invalid_draws'] = 0
        self.assertEqual(select_path(result, rows[0]['conditions']), '/'.join(self.walk))

    def test_no_roster_or_legacy_report_cannot_qualify_a_complete_batch(self):
        rows = list(self.run_rows(self.walk))
        conditions = rows[0]['conditions']
        report = self.evaluate(rows)
        self.assertEqual(self.walk_setting(report)['valid_trials'], 30)
        self.assertIsNone(self.walk_setting(report)['success_lower_95'])
        self.assertIsNone(select_path(report, conditions))
        confirmed = self.evaluate(rows, manifest=self.manifest())
        self.assertIsNone(select_path(dict(confirmed, schema_version=2), conditions))
        self.assertIsNone(select_path(dict(confirmed, holdout_manifest_sha256=None), conditions))
        self.walk_setting(confirmed).pop('draw_roster')
        self.assertIsNone(select_path(confirmed, conditions))

    def test_missing_draw_and_absent_treatment_are_visible_despite_passing_partial_bound(self):
        default = self.treatment()
        wet = self.treatment(friction_coefficient=.6)
        manifest = self.manifest(default, wet)
        rows = list(self.run_rows(self.walk))
        alias = dict(rows[0], run_id='alias', draw_id='renamed')
        other = list(self.run_rows(self.bank, time=4))
        report = self.evaluate([*rows[:-1], alias, *other], manifest=manifest)
        dry_setting = self.walk_setting(report, default['conditions'])
        self.assertGreater(lower_bound(29, 29), .9)
        self.assertEqual((dry_setting['finishes'], dry_setting['valid_trials']), (29, 29))
        self.assertEqual(dry_setting['draw_roster']['missing_environment_seeds'], [29])
        self.assertEqual(dry_setting['draw_roster']['duplicate_valid_runs'],
                         [{'run_id': 'alias', 'counted_run_id': rows[0]['run_id']}])
        absent = self.walk_setting(report, wet['conditions'])
        self.assertEqual(absent['valid_trials'], 0)
        self.assertEqual(absent['draw_roster']['missing_environment_seeds'], list(range(30)))
        for row in (dry_setting, absent):
            self.assertIsNone(row['success_margin_pp'])
            self.assertTrue(all(section['success_margin_pp'] is None for section in row['sections']))
            self.assertIsNone(select_path(report, row['conditions']))
        complete = self.evaluate([*rows, alias, *other], manifest=manifest)
        self.assertEqual(select_path(complete, default['conditions']), '/'.join(self.walk))
        self.assertIsNone(select_path(complete, wet['conditions']))
        self.assertIsNone(next(p['settings'][0] for p in complete['paths'] if p['lane_ids'] == self.bank)['context'])

    def test_unexpected_seed_unverified_terminal_and_cross_treatment_retry(self):
        rows = list(self.run_rows(self.walk))
        manifest = self.manifest()
        extra = dict(rows[0], run_id='extra', draw_id='extra', environment_seed=75)
        report = self.evaluate([*rows, extra], manifest=manifest)
        self.assertEqual(self.walk_setting(report)['draw_roster']['unexpected_environment_seeds'], [75])
        self.assertIsNone(select_path(report, rows[0]['conditions']))
        invalid = dict(rows[-1], run_id='infra', outcome='invalid', finished=False)
        wet_retry = list(self.run_rows(self.walk, friction=.6))[-1]
        unverified = dict(rows[-1], events=[])
        for attempts in ([invalid, wet_retry], [invalid, unverified], [invalid, dict(invalid, run_id='infra2')]):
            with self.subTest(attempts=[r['run_id'] for r in attempts]):
                report = self.evaluate([*rows[:-1], *attempts], manifest=manifest)
                setting = self.walk_setting(report)
                self.assertEqual(setting['draw_roster']['unconfirmed_environment_seeds'], [29])
                self.assertEqual(setting['unresolved_invalid_draws'], 1)
                self.assertIsNone(select_path(report, rows[0]['conditions']))
        failure = list(self.run_rows(self.walk, failed=30))[-1]
        report = self.evaluate([*rows[:-1], failure, invalid], manifest=manifest)
        setting = self.walk_setting(report)
        self.assertEqual(setting['draw_roster']['confirmed_expected_draws'], 30)
        self.assertEqual(setting['draw_roster']['invalid_attempts'][0]['confirmed_run_id'], failure['run_id'])
        self.assertEqual((setting['finishes'], setting['valid_trials'], setting['invalid_trials']), (29, 30, 1))
        self.assertLess(setting['success_lower_95'], .9)
        self.assertIsNone(select_path(report, rows[0]['conditions']))

    def test_seedless_invalid_needs_a_draw_label_from_its_own_treatment(self):
        rows = list(self.run_rows(self.walk))
        invalid = dict(rows[-1], run_id='lost-seed', draw_id='alias', environment_seed=None,
                       outcome='invalid', finished=False)
        alias = dict(rows[-1], run_id='other-treatment', draw_id='alias',
                     conditions=dict(rows[-1]['conditions'], lateral_offset_m=.05))
        report = self.evaluate([invalid, *rows, alias], manifest=self.manifest())
        self.assertEqual(self.walk_setting(report)['unresolved_invalid_draws'], 1)
        self.assertIsNone(select_path(report, rows[0]['conditions']))
        alias = dict(rows[-1], run_id='same-treatment', draw_id='alias')
        report = self.evaluate([*rows, alias, invalid], manifest=self.manifest())
        self.assertEqual(self.walk_setting(report)['valid_trials'], 30)
        self.assertEqual(select_path(report, rows[0]['conditions']), '/'.join(self.walk))

    def test_measured_pilot_keeps_all_four_counts_descriptive(self):
        from robotics_course.map_pack.visualization.pilot_risk import pilot_report

        report = pilot_report()
        observed = {}
        for path in report['paths']:
            for row in path['settings']:
                observed[path['lane_ids'][1], row['conditions']['friction_coefficient']] = (
                    row['finishes'], row['valid_trials'])
                self.assertIsNone(row['success_margin_pp'])
                self.assertIsNone(row['draw_roster'])
                if path['lane_ids'] == self.bank:
                    self.assertEqual(row['sections'][-1]['valid_trials'], 0)
        self.assertEqual(observed, {(lane, friction): (finishes, 2) for lane, finishes in
                                    [(self.walk[1], 2), (self.bank[1], 0)] for friction in (.6, .8)})
        self.assertTrue(all(row['selected_path_id'] is None for row in report['decisions']))

    def test_manifest_pins_and_seed_exclusions_are_enforced(self):
        rows = list(self.run_rows(self.walk))
        for change in ({'controller_revision': 'other'}, {'source_revision': 'other'}, {'sweep_id': 'other'},
                       {'success_target': .89}, {'simulated_deadline_s': 119}, {'planned_route_ids': self.walk[:1]},
                       {'training_environment_seeds': [0]}, {'search_environment_seeds': [29]},
                       {'draw_generator_revision': 'other'}, {'treatments': [self.treatment(seeds=[1, 1])]},
                       {'treatments': [self.treatment(seeds=[True])]}, {'treatments': [self.treatment(seeds=[])]},
                       {'treatments': [self.treatment(), self.treatment()]},
                       {'treatments': [self.treatment(yaw_offset_deg=None)]},
                       {'treatments': [dict(self.treatment(), course_revision='other')]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.evaluate(rows, manifest=dict(self.manifest(), **change))
        for digest in (None, 'wrong'):
            with self.subTest(digest=digest), self.assertRaisesRegex(ValueError, 'holdout_manifest_sha256'):
                self.evaluate(rows, manifest=self.manifest(), holdout_manifest_sha256=digest)
        with self.assertRaisesRegex(ValueError, 'source_revision'):
            self.evaluate(rows, manifest=self.manifest(), source_revision='other')
        for field in ('holdout_manifest_sha256', 'draw_generator_revision', 'simulated_deadline_s', 'evidence_source'):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                self.evaluate([dict(rows[0], **{field: 'other'})], manifest=self.manifest())

    def test_unsupported_trial_bundle_cannot_become_an_empty_report(self):
        for payload in ({'track': 'first_footing', 'outcome': 'finish', 'gate_times_s': [2]},
                        {'version': 1, 'manifests': ['run/manifest.json']}, [], {'runs': {}}, {'runs': [None]}):
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, 'runs array'):
                analyze(self.course, payload)

    def test_terminal_finish_flag_must_agree_with_the_outcome(self):
        rows = list(self.run_rows(self.walk))
        for flag in (False, 'true'):
            with self.subTest(flag=flag):
                for row in rows:
                    row['events'][-1]['finished'] = flag
                with self.assertRaisesRegex(ValueError, 'terminal finished'):
                    self.evaluate(rows)

    def test_renaming_one_draw_cannot_qualify_or_create_recovery_pairs(self):
        rows = list(self.run_rows(self.walk))
        aliases = [dict(row, environment_seed=7) for row in rows]
        result = self.evaluate(aliases, manifest=self.manifest())
        setting = next(path['settings'][0] for path in result['paths'] if path['settings'])
        self.assertEqual((setting['finishes'], setting['valid_trials']), (1, 1))
        self.assertEqual(self.evaluate([aliases[0], *aliases], manifest=self.manifest()), result)
        self.assertIsNone(select_path(result, rows[0]['conditions']))
        off = [dict(row, draw_id='renamed-' + row['draw_id']) for row in self.run_rows(self.walk, recovery=False)]
        paired = self.evaluate(rows + off)
        setting = next(path['settings'][0] for path in paired['paths'] if path['settings'])
        self.assertEqual(setting['imu_comparison']['paired_draws'], 30)
        with self.assertRaisesRegex(ValueError, 'draw ID'):
            self.evaluate([rows[0], dict(rows[1], draw_id=rows[0]['draw_id'])])
        conflict = dict(aliases[-1], outcome='fall', finished=False, actual_route_ids=[], events=[])
        with self.assertRaisesRegex(ValueError, 'Conflicting observations'):
            self.evaluate([aliases[0], conflict])
        with self.assertRaisesRegex(ValueError, 'realization'):
            self.evaluate([dict(rows[0], environment_realization={'phase': .1}),
                           dict(off[0], environment_realization={'phase': .2})])

    def test_sections_and_route_stop_at_first_terminal(self):
        rows = list(self.run_rows(self.walk))
        for row in rows:
            row['events'].insert(1, {'type': 'trial_end', 'time_s': 1.5, 'outcome': 'fall'})
            row['section_results'].append({'lane_id': self.walk[-1], 'outcome': 'pass', 'min_clearance_m': 5})
        result = self.evaluate(rows)
        setting = next(path['settings'][0] for path in result['paths'] if path['settings'])
        self.assertEqual(setting['finishes'], 0)
        self.assertEqual(setting['sections'][0]['finishes'], 30)
        self.assertEqual(setting['sections'][-1]['valid_trials'], 0)
        self.assertIsNone(setting['sections'][-1]['min_clearance_m'])
        for row in rows:
            row.update(outcome='fall', finished=False, actual_route_ids=[], events=[])
        result = self.evaluate(rows)
        setting = next(path['settings'][0] for path in result['paths'] if path['settings'])
        self.assertEqual(setting['sections'][-1]['valid_trials'], 0)

    def test_recommendations_bind_scene_vehicle_and_controller_at_ingest_and_lookup(self):
        rows = list(self.run_rows(self.walk))
        for field in ('course_revision', 'vehicle_id', 'vehicle_revision', 'controller_revision'):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'match'):
                self.evaluate([dict(row, **{field: 'other'}) for row in rows])
        result = self.evaluate(rows, manifest=self.manifest())
        decision = result['decisions'][0]
        self.assertEqual(decision['context']['course_revision'], self.course['scene_sha256'])
        self.assertEqual(select_path(result, rows[0]['conditions'], context=decision['context']), '/'.join(self.walk))
        for field in decision['context']:
            wrong = dict(decision['context'], **{field: 'other'})
            self.assertIsNone(select_path(result, rows[0]['conditions'], context=wrong))
        legacy = self.evaluate([dict(row, environment_seed=None, controller_revision=None) for row in rows],
                               manifest=self.manifest())
        self.assertIsNone(select_path(legacy, rows[0]['conditions']))
        self.assertIsNone(select_path(dict(result, schema_version=1), rows[0]['conditions']))
        self.assertIsNone(select_path(dict(result, independent_holdout=False), rows[0]['conditions']))
        with self.assertRaisesRegex(ValueError, 'boolean'):
            self.evaluate([dict(rows[0], finished='false')])

    def test_untested_gyro_profile_and_unspecified_conditions_stay_unknown(self):
        rows = list(self.run_rows(self.walk))
        for row in rows:
            row['conditions'].update(gyro_fault='bias', gyro_bias_rad_s=.01, gyro_fault_axis='z',
                                     gyro_fault_onset_s=1, gyro_fault_duration_s=3)
        manifest = self.manifest(self.treatment(gyro_fault='bias', gyro_bias_rad_s=.01, gyro_fault_axis='z',
                                                gyro_fault_onset_s=1, gyro_fault_duration_s=3))
        result = self.evaluate(rows, manifest=manifest)
        conditions = rows[0]['conditions']
        self.assertEqual(select_path(result, conditions), '/'.join(self.walk))
        for change in ({'gyro_bias_rad_s': 2}, {'gyro_fault_axis': 'x'}, {'gyro_fault_onset_s': 0},
                       {'gyro_fault_duration_s': .5}, {'unrecognized_fault_setting': 17}):
            with self.subTest(change=change):
                self.assertIsNone(select_path(result, dict(conditions, **change)))
        for row in rows:
            row['conditions'] = None
        self.assertIsNone(select_path(self.evaluate(rows, manifest=manifest), {}))


if __name__ == '__main__':
    unittest.main()
