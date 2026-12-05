"""Build per-path Pathproof risk data from a course export and a single sweep.

A sweep declares its source, ID and runs in the v2 measured-run format.
Qualification requires a separately frozen manifest with the candidate path
and expected environmental seeds at each exact treatment.
"""

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path


CONDITIONS = (
    'friction_profile', 'friction_coefficient', 'wind_profile_id',
    'lateral_offset_m', 'yaw_offset_deg', 'gyro_fault', 'imu_recovery_enabled',
)
FAULT_FIELDS = ('gyro_bias_rad_s', 'gyro_fault_axis', 'gyro_fault_onset_s',
                'gyro_fault_duration_s', 'gyro_fault_profile_id')
IDENTITY = ('vehicle_id', 'vehicle_revision', 'controller_revision')
FAILURES = {'fall', 'timeout', 'off_route', 'collision', 'incomplete'}


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def text_id(value):
    return isinstance(value, str) and bool(value.strip())


def lower_bound(finishes, trials):
    """One-sided 95% exact binomial lower bound for independent holdout draws."""
    if not trials:
        return None
    if not finishes:
        return 0.0
    if finishes == trials:
        return .05 ** (1 / trials)
    log_terms = [
        (k, math.lgamma(trials + 1) - math.lgamma(k + 1) - math.lgamma(trials - k + 1))
        for k in range(finishes, trials + 1)
    ]
    low, high = 0.0, 1.0
    for _ in range(48):
        p = (low + high) / 2
        tail = math.fsum(math.exp(c + k * math.log(p) + (trials - k) * math.log1p(-p))
                         for k, c in log_terms)
        if tail < .05:
            low = p
        else:
            high = p
    return low


def read_conditions(run):
    conditions = run.get('conditions') or {}
    if not isinstance(conditions, dict) or conditions.keys() - set(CONDITIONS + FAULT_FIELDS):
        raise ValueError('Unrecognized condition field')
    values = tuple(conditions.get(name) for name in CONDITIONS + FAULT_FIELDS)
    profile, friction, wind, offset, yaw, gyro_fault, recovery = values[:len(CONDITIONS)]
    bias, axis, onset, duration, fault_profile = values[len(CONDITIONS):]
    if any(value is not None and not text_id(value) for value in (profile, wind, axis, fault_profile)):
        raise ValueError('Condition profiles and axes must be nonempty strings')
    if any(value is not None and not finite(value) for value in (friction, offset, yaw, bias, onset, duration)):
        raise ValueError('Numeric conditions must be finite')
    if any(value is not None and value < 0 for value in (friction, onset, duration)):
        raise ValueError('Friction and fault times must be non-negative')
    if gyro_fault is not None and gyro_fault not in ('none', 'dropout', 'bias'):
        raise ValueError('gyro_fault must be none, dropout, bias or null')
    if recovery is not None and type(recovery) is not bool:
        raise ValueError('imu_recovery_enabled must be boolean or null')
    if gyro_fault == 'none' and any(value is not None for value in (bias, axis, onset, duration, fault_profile)):
        raise ValueError('No-fault treatment cannot carry injected fault settings')
    return values


def condition_record(values):
    return {name: value for name, value in zip(CONDITIONS + FAULT_FIELDS, values)
            if name in CONDITIONS or value is not None}


def fully_specified(values):
    if None in values[:len(CONDITIONS)]:
        return False
    fault = values[5]
    bias, axis, onset, duration, profile = values[len(CONDITIONS):]
    return (fault == 'none' or profile is not None or
            (None not in (axis, onset, duration) and (fault != 'bias' or bias is not None)))


def pinned_scenes(course):
    """Only the independently loaded course can authorize a material variant."""
    if not text_id(course.get('scene_sha256')):
        return {}
    base = (course.get('friction_profile', 'default_course_surface'), course.get('surface_friction'))
    variants = {base: course['scene_sha256']}
    for variant in course.get('scene_variants', []):
        key = (variant['friction_profile'], variant['friction_coefficient'])
        revision = variant['course_revision']
        if not text_id(revision) or variants.setdefault(key, revision) != revision:
            raise ValueError('Conflicting course scene variant pin')
    return variants


def map_paths(graph):
    outgoing = defaultdict(list)
    nodes = [node['id'] for node in graph['nodes']]
    if len(set(nodes)) != len(nodes) or not nodes:
        raise ValueError('The route graph needs unique ordered nodes')
    order = {node: i for i, node in enumerate(nodes)}
    routes = {lane['id']: lane for lane in graph['routes']}
    if len(routes) != len(graph['routes']):
        raise ValueError('The route graph has duplicate lane IDs')
    for lane in routes.values():
        if order[lane['from']] >= order[lane['to']]:
            raise ValueError(f"Lane {lane['id']} must advance through the graph")
        outgoing[lane['from']].append(lane)

    paths = [(nodes[0], ())]
    finished = []
    while paths:
        node, prefix = paths.pop()
        if node == nodes[-1]:
            finished.append(prefix)
            continue
        paths.extend((lane['to'], (*prefix, lane['id'])) for lane in outgoing[node])
    return routes, sorted(finished)


def lane_risk(course, lane):
    platforms = {item['id']: item for item in course.get('geometry', {}).get('platforms', [])}
    decks = [platforms[key] for key in lane.get('platforms', [])]
    points = [lane['entry']]
    for deck in decks:
        x, y, z = deck['center']
        tilt = math.cos(math.radians(deck.get('pitch_degrees', 0))) * math.cos(
            math.radians(deck.get('roll_degrees', 0)))
        points.append([x, y, z + deck['size'][2] * tilt / 2])
    points.append(lane['exit'])
    wind = [zone for zone in course.get('wind_zones', []) if zone['id'] in lane.get('wind_zones', [])]
    return {
        'id': lane['id'], 'from': lane['from'], 'to': lane['to'], 'choice': lane['choice'],
        'obstacle': lane['obstacle'], 'points_m': points, 'risk_anchor_m': points[len(points) // 2],
        'risk_factors': {
            'material': {'authored_default_friction': course.get('surface_friction'),
                         'platform_overrides': {deck['id']: deck['friction'] for deck in decks
                                                if deck.get('friction') is not None}},
            'weather': {'wind_zones': wind},
            'angle': {'peak_pitch_deg': max((abs(deck.get('pitch_degrees', 0)) for deck in decks), default=None),
                      'peak_roll_deg': max((abs(deck.get('roll_degrees', 0)) for deck in decks), default=None)},
            'speed': {'max_gap_m': max(lane.get('gap_lengths_m', []), default=0.0) if decks else None},
            'position': {'narrowest_platform_width_m': min((deck['size'][1] for deck in decks), default=None)},
            'moving_obstacles': lane.get('balls', []), 'flight_limits': lane.get('flight_limits'),
        },
    }


def trial_outcome(run, path):
    outcome = run['outcome']
    if outcome == 'finished':
        outcome = 'finish'
    if outcome not in {'finish', 'invalid', *FAILURES}:
        raise ValueError(f'Unknown trial outcome {outcome!r}')
    if type(run.get('finished')) is not bool or run['finished'] != (outcome == 'finish'):
        raise ValueError('The finished flag must be a boolean consistent with the outcome')
    if outcome == 'finish' and tuple(run.get('actual_route_ids') or ()) != path:
        raise ValueError('A finish requires the contact-verified full assigned route')
    return outcome


def checked_trace(run, path, routes):
    """Use ordered downstream gate exits and stop at the first terminal record."""
    reported = trial_outcome(run, path)
    verified = dict(run, outcome=reported, section_results=[], verified_terminal=False)
    if reported == 'invalid':
        return verified
    end = run['time_s']
    if not finite(end) or end < 0:
        raise ValueError('Valid trials require a finite non-negative time_s')
    sections = {item['lane_id']: item for item in run.get('section_results', [])}
    if len(sections) != len(run.get('section_results', [])) or not sections.keys() <= set(path):
        raise ValueError('Section results must name unique assigned lanes')
    if any(item['outcome'] not in {'pass', 'fail'} for item in sections.values()):
        raise ValueError('Section outcomes must be pass or fail')
    events = run.get('events')
    if isinstance(events, dict):
        if events.get('run_id', run['run_id']) != run['run_id']:
            raise ValueError('Event run ID must match the trial')
        events = events['events']
    if not isinstance(events, list):
        return verified  # An unresolved events file supplies no gate or terminal proof.
    actual = run.get('actual_route_ids') or []
    passed = []
    times = [event['time_s'] for event in events]
    if any(not finite(t) or t < 0 for t in times) or any(b < a for a, b in zip(times, times[1:])):
        raise ValueError('Events must carry ordered non-negative times')
    for event, t in zip(events, times):
        if t > end:
            break
        kind = event['type']
        outcome = event.get('outcome') if kind == 'trial_end' else kind
        if outcome == 'finished':
            outcome = 'finish'
        if kind == 'trial_end' or outcome in FAILURES or outcome == 'finish':
            if outcome not in {'finish', *FAILURES}:
                raise ValueError('Unknown terminal event')
            if 'finished' in event and event['finished'] is not (outcome == 'finish'):
                raise ValueError('The terminal finished flag must be a boolean consistent with the outcome')
            if outcome == 'finish' and (reported != 'finish' or len(passed) != len(path)):
                raise ValueError('A terminal finish must match the reported finish and ordered gate exits')
            verified.update(outcome=outcome, finished=outcome == 'finish', time_s=t, verified_terminal=True)
            break
        if kind in ('checkpoint', 'gate_exit') and len(passed) < min(len(path), len(actual)):
            lane = path[len(passed)]
            if (actual[len(passed)] == lane and event.get('gate_id') == routes[lane]['to']
                    and event.get('lane_id', lane) == lane):
                passed.append(lane)
    if not verified['verified_terminal']:
        return verified
    end = verified['time_s']
    for lane in passed:
        observation = sections.get(lane, {})
        # Metrics on an untimed row may refer to a later segment of a truncated replay.
        observed_at = observation.get('time_s', run['time_s'])
        metrics = observation if finite(observed_at) and 0 <= observed_at <= end else {}
        verified['section_results'].append({**metrics, 'lane_id': lane, 'outcome': 'pass'})
    index = len(passed)
    if (verified['outcome'] in FAILURES and index < min(len(path), len(actual))
            and actual[:index + 1] == list(path[:index + 1])):
        lane = path[index]
        observation = sections.get(lane, {})
        observed_at = observation.get('time_s', run['time_s'])
        if (verified['outcome'] == reported and run['time_s'] == end
                and finite(observed_at) and 0 <= observed_at <= end):
            metrics = observation if observation.get('outcome') == 'fail' else {}
            verified['section_results'].append({**metrics, 'lane_id': lane, 'outcome': 'fail'})
    return verified


def summarize(outcomes, target, holdout):
    valid = sum(outcome != 'invalid' for outcome in outcomes)
    finishes = outcomes.count('finish')
    lower = lower_bound(finishes, valid) if holdout else None
    return {
        'finishes': finishes, 'valid_trials': valid, 'invalid_trials': len(outcomes) - valid,
        'failure_counts': {kind: outcomes.count(kind) for kind in sorted(FAILURES) if kind in outcomes},
        'success_lower_95': lower, 'success_margin_pp': 100 * (lower - target) if lower is not None else None,
        'risk': ('unknown' if lower is None else 'red' if lower < target
                 else 'amber' if lower - target < .05 else 'green'),
    }


def observed_sections(group, path, target, holdout):
    output = []
    for lane in path:
        observations = [section for run in group if run['outcome'] != 'invalid'
                        for section in run.get('section_results', []) if section['lane_id'] == lane]
        if any(section['outcome'] not in {'pass', 'fail'} for section in observations):
            raise ValueError('Section outcomes must be pass or fail')
        outcomes = ['finish' if section['outcome'] == 'pass' else 'fall' for section in observations]
        tracks = {}
        for field, reduce in (('min_clearance_m', min), ('entry_speed_m_s', max), ('peak_tilt_deg', max),
                              ('peak_angular_speed_rad_s', max), ('entry_lateral_error_m', lambda a: max(a, key=abs)),
                              ('entry_yaw_error_deg', lambda a: max(a, key=abs)),
                              ('min_thrust_headroom_pct', min), ('min_battery_reserve_pct', min)):
            values = [section[field] for section in observations if section.get(field) is not None]
            tracks[field] = reduce(values) if values else None
        observed_recovery = [section for section in observations if type(section.get('recovered')) is bool]
        output.append({'lane_id': lane, **summarize(outcomes, target, holdout), **tracks,
                       'recovery_observations': len(observed_recovery),
                       'recovered_passes': sum(section['outcome'] == 'pass' and section['recovered']
                                               for section in observed_recovery) if observed_recovery else None})
    return output


def passing_limits(rows, index):
    """Find tested limits within each profile, with every other condition held fixed."""
    others = defaultdict(list)
    for values, summary in rows.items():
        if values[index] is not None:
            others[values[:index] + values[index + 1:]].append((values[index], summary))
    for samples in others.values():
        by_value = dict(samples)
        if index == 1:
            passing = []
            for setting, at_setting in sorted(samples, reverse=True):
                if at_setting['risk'] not in {'amber', 'green'}:
                    break
                passing.append(setting)
            limit = min(passing) if passing else None
            for setting, summary in samples:
                if summary['risk'] == 'unknown':
                    continue
                summary['min_qualified_friction_coefficient'] = limit
                summary['friction_margin'] = setting - limit if limit is not None else None
        elif 0 in by_value and by_value[0]['risk'] in {'amber', 'green'}:
            for sign in (-1, 1):
                tested = sorted((sign * setting, at_setting) for setting, at_setting in samples if sign * setting >= 0)
                limit = 0.0
                for magnitude, at_setting in tested:
                    if at_setting['risk'] not in {'amber', 'green'}:
                        break
                    limit = magnitude
                for magnitude, at_setting in tested:
                    if at_setting['risk'] == 'unknown':
                        continue
                    key = 'tested_offset_left_m' if sign > 0 else 'tested_offset_right_m'
                    at_setting[key] = limit
                    if magnitude:
                        at_setting['tested_position_margin_m'] = limit - magnitude
            zero = by_value[0]
            zero['tested_position_margin_m'] = min(zero['tested_offset_left_m'], zero['tested_offset_right_m'])


def recovery_comparison(groups, values, path):
    recovery = CONDITIONS.index('imu_recovery_enabled')
    if values[recovery] is not True:
        return None
    disabled = (*values[:recovery], False, *values[recovery + 1:])

    def measured(setting):
        return {trial['environment_seed']: trial for trial in groups.get(setting, [])
                if trial['outcome'] != 'invalid' and trial.get('environment_seed') is not None
                and trial['verified_terminal'] and trial['pinned']}

    on, off = measured(values), measured(disabled)
    paired = on.keys() & off.keys()
    if not paired:
        return None
    helped = hurt = 0
    for draw in paired:
        helped += trial_outcome(on[draw], path) == 'finish' and trial_outcome(off[draw], path) != 'finish'
        hurt += trial_outcome(on[draw], path) != 'finish' and trial_outcome(off[draw], path) == 'finish'
    return {'paired_draws': len(paired), 'enabled_only_passes': helped, 'disabled_only_passes': hurt}


def sweep_runs(evidence):
    runs = evidence.get('runs') if isinstance(evidence, dict) else None
    if not isinstance(runs, list) or not all(isinstance(run, dict) for run in runs):
        raise ValueError('Trial bundle must contain a runs array of trial objects')
    return runs


def manifest_sha256(manifest):
    canonical = json.dumps(manifest, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def seed_set(record, field):
    seeds = record.get(field)
    if not isinstance(seeds, list) or any(type(seed) is not int for seed in seeds):
        raise ValueError(f'{field} must be an array of integer environmental seeds')
    if len(set(seeds)) != len(seeds):
        raise ValueError(f'{field} must contain unique environmental seeds')
    return set(seeds)


def read_holdout_manifest(manifest, paths, scenes, deployment):
    version = manifest.get('schema_version') if isinstance(manifest, dict) else None
    if type(version) is not int or version != 1:
        raise ValueError('Expected a version 1 holdout manifest')
    for field, actual in deployment.items():
        declared = manifest.get(field)
        if field in ('success_target', 'simulated_deadline_s'):
            valid = finite(declared)
        else:
            valid = text_id(declared)
        if not valid or declared != actual:
            raise ValueError(f'Holdout manifest {field} must match the deployment')
    if not text_id(manifest.get('source_revision')):
        raise ValueError('Holdout manifest must pin the runner source_revision')
    lanes = manifest.get('planned_route_ids')
    if not isinstance(lanes, list) or not lanes or tuple(lanes) not in paths:
        raise ValueError('Holdout manifest must freeze one authored complete path')
    excluded = seed_set(manifest, 'training_environment_seeds') | seed_set(manifest, 'search_environment_seeds')
    treatments = manifest.get('treatments')
    if not isinstance(treatments, list) or not treatments:
        raise ValueError('Holdout manifest requires a nonempty treatment grid')
    rosters = {}
    for treatment in treatments:
        if not isinstance(treatment, dict):
            raise ValueError('Each holdout treatment must be an object')
        values = read_conditions(treatment)
        if not fully_specified(values) or values in rosters:
            raise ValueError('Holdout treatments must be fully specified and unique')
        if not text_id(treatment.get('course_revision')) or treatment['course_revision'] != scenes.get(values[:2]):
            raise ValueError('Holdout treatment must match the pinned course variant')
        seeds = seed_set(treatment, 'expected_environment_seeds')
        if not seeds or seeds & excluded:
            raise ValueError('Expected environmental seeds must be nonempty and disjoint from training and search')
        rosters[values] = seeds
    return tuple(lanes), rosters


def reconcile_draws(group, expected):
    """Join infrastructure attempts to verified outcomes inside one path and treatment."""
    valid, invalid, label_seeds, aliases = {}, [], {}, []
    for run in group:
        seed, label = run.get('environment_seed'), run['draw_id']
        if seed is not None:
            label_seeds[label] = seed
        if run['outcome'] == 'invalid':
            invalid.append(run)
            continue
        key = ('seed', seed) if seed is not None else ('label', label)
        if key in valid:
            previous = valid[key]
            facts = ('outcome', 'time_s', 'actual_route_ids', 'section_results', 'verified_terminal',
                     'pinned', 'environment_realization', 'source_revision', 'course_revision', *IDENTITY)
            if any(previous.get(field) != run.get(field) for field in facts):
                raise ValueError('Conflicting observations of the same environmental draw')
            aliases.append({'run_id': run['run_id'], 'counted_run_id': previous['run_id']})
        else:
            valid[key] = run
    confirmed = {run['environment_seed']: run['run_id'] for run in valid.values()
                 if run.get('environment_seed') is not None and run['pinned'] and run['verified_terminal']}
    unresolved = set()
    attempts = []
    for run in invalid:
        seed = label_seeds.get(run['draw_id'])
        if seed not in confirmed:
            unresolved.add(('seed', seed) if seed is not None else ('label', run['draw_id']))
        attempts.append({'run_id': run['run_id'], 'draw_id': run['draw_id'], 'environment_seed': seed,
                         'confirmed_run_id': confirmed.get(seed)})
    accounting = None
    if expected is not None:
        observed = set(label_seeds.values())
        accounting = {
            'expected_environment_seeds': sorted(expected),
            'missing_environment_seeds': sorted(expected - observed),
            'unconfirmed_environment_seeds': sorted((expected & observed) - confirmed.keys()),
            'unexpected_environment_seeds': sorted(observed - expected),
            'confirmed_expected_draws': len(expected & confirmed.keys()),
            'invalid_attempts': attempts, 'duplicate_valid_runs': aliases,
        }
    return [*valid.values(), *invalid], len(unresolved), accounting


def complete_roster(accounting, valid_trials):
    if not isinstance(accounting, dict):
        return False
    expected = accounting.get('expected_environment_seeds')
    return (isinstance(expected, list) and valid_trials > 0 and len(expected) == valid_trials
            and accounting.get('confirmed_expected_draws') == valid_trials
            and all(accounting.get(field) == [] for field in (
                'missing_environment_seeds', 'unconfirmed_environment_seeds', 'unexpected_environment_seeds')))


def analyze(course, evidence, target=.9, *, holdout_manifest=None):
    if not 0 < target < 1:
        raise ValueError('The success target must be between zero and one')
    graph = course['route_graph']
    routes, paths = map_paths(graph)
    runs = [] if evidence == {} else sweep_runs(evidence)
    evidence_source = evidence.get('evidence_source', 'none')
    if evidence_source not in {'none', 'synthetic', 'simulation', 'hardware'}:
        raise ValueError('Unknown evidence source')
    if runs and (evidence_source == 'none' or not evidence.get('sweep_id')):
        raise ValueError('Trial evidence must declare its source and one sweep_id')
    holdout = evidence_source in {'simulation', 'hardware'} and evidence.get('independent_holdout') is True
    deadline = evidence.get('simulated_deadline_s')
    if deadline is not None and (type(deadline) not in (int, float) or not math.isfinite(deadline) or deadline <= 0):
        raise ValueError('The declared deadline must be a finite positive number')
    if holdout and deadline is None:
        raise ValueError('Independent holdout evidence requires a shared simulated_deadline_s')
    evidence_by_path = {path: defaultdict(list) for path in paths}
    scenes = pinned_scenes(course)
    pins = {}
    for field in IDENTITY:
        if course.get(field) is not None and evidence.get(field, course[field]) != course[field]:
            raise ValueError(f'Sweep {field} must match the loaded course')
        pins[field] = course.get(field) or evidence.get(field)
    candidate, rosters = None, {}
    if holdout_manifest is not None:
        deployment = dict(pins, course_id=course['course_id'], sweep_id=evidence.get('sweep_id'),
                          evidence_source=evidence_source, simulated_deadline_s=deadline, success_target=target,
                          draw_generator_revision=evidence.get('draw_generator_revision'))
        candidate, rosters = read_holdout_manifest(holdout_manifest, paths, scenes, deployment)
        if 'source_revision' in evidence and evidence['source_revision'] != holdout_manifest['source_revision']:
            raise ValueError('Sweep source_revision must match the holdout manifest')
        if evidence.get('holdout_manifest_sha256') != manifest_sha256(holdout_manifest):
            raise ValueError('Sweep must pin the predeclared holdout_manifest_sha256')
        for values in rosters:
            evidence_by_path[candidate][values] = []  # Include treatments with zero received attempts.
    run_ids, label_seeds = {}, {}
    revisions, observed_scenes, realizations = set(), {}, {}
    for run in runs:
        path = tuple(run['planned_route_ids'])
        values = read_conditions(run)
        if run['course_id'] != course['course_id'] or run['sweep_id'] != evidence['sweep_id'] or path not in evidence_by_path:
            raise ValueError('Every trial must match the course, sweep and an authored complete path')
        if not all(text_id(run.get(field)) for field in ('course_revision', 'source_revision', 'run_id', 'draw_id')):
            raise ValueError('Every trial needs scene/source revisions, run ID and draw ID')
        if run['run_id'] in run_ids:
            if run_ids[run['run_id']] != run:
                raise ValueError('Conflicting records for the same run ID')
            continue
        run_ids[run['run_id']] = run
        if holdout_manifest is not None:
            if run['source_revision'] != holdout_manifest['source_revision']:
                raise ValueError('Trial source_revision must match the holdout manifest')
            for field in ('holdout_manifest_sha256', 'draw_generator_revision', 'simulated_deadline_s', 'evidence_source'):
                if field in run and run[field] != evidence[field]:
                    raise ValueError(f'Trial {field} must match the sweep')
        revisions.add(run['source_revision'])
        material = values[:2]
        scene = scenes.get(material)
        if scene and run['course_revision'] != scene:
            raise ValueError('Trial scene must match the pinned course variant')
        if observed_scenes.setdefault(material, run['course_revision']) != run['course_revision']:
            raise ValueError('A friction setting must identify one exact scene variant')
        for field, expected in pins.items():
            if expected is not None and run.get(field) is not None and run[field] != expected:
                raise ValueError(f'Trial {field} must match the pinned sweep')
        trial = checked_trace(run, path, routes)
        trial['pinned'] = bool(scene) and all(text_id(value) and run.get(key) == value for key, value in pins.items())
        if trial['outcome'] == 'finish' and deadline is not None and trial['time_s'] > deadline:
            raise ValueError('A finish must be within the declared deadline')
        seed = run.get('environment_seed')
        if seed is not None and type(seed) is not int:
            raise ValueError('environment_seed must be an integer or null')
        label = run['draw_id']
        if trial['outcome'] != 'invalid' or seed is not None:
            if label_seeds.setdefault((values[2], label), seed) != seed:
                raise ValueError('A draw ID must match one environmental seed within a wind profile')
        if seed is not None and trial['outcome'] != 'invalid':
            realization = run.get('environment_realization')
            if realizations.setdefault((values[2], seed), realization) != realization:
                raise ValueError('One environmental seed and profile must reproduce the same realization')
        evidence_by_path[path][values].append(trial)
    if len(revisions) > 1:
        raise ValueError('Compare evidence from a single controller and runner source revision')
    output_paths = []
    for path in paths:
        groups = evidence_by_path[path]
        summaries = {}
        for values, group in groups.items():
            expected = rosters.get(values) if path == candidate else None
            group, unresolved, accounting = reconcile_draws(group, expected)
            outcomes = [trial_outcome(run, path) for run in group]
            times = sorted(run['time_s'] for run in group if run['outcome'] == 'finish')
            valid_trials = len(outcomes) - outcomes.count('invalid')
            qualify = holdout and not unresolved and complete_roster(accounting, valid_trials)
            context = dict(pins, course_id=course['course_id'], course_revision=scenes[values[:2]]) if qualify else None
            summaries[values] = {
                'conditions': condition_record(values), 'context': context, **summarize(outcomes, target, qualify),
                'unresolved_invalid_draws': unresolved, 'draw_roster': accounting,
                'p90_finish_time_s': times[math.ceil(.9 * len(times)) - 1] if times else None,
                'sections': observed_sections(group, path, target, qualify),
                'imu_comparison': recovery_comparison(groups, values, path),
                'min_qualified_friction_coefficient': None, 'friction_margin': None,
                'tested_position_margin_m': None, 'tested_offset_left_m': None, 'tested_offset_right_m': None,
            }
        passing_limits(summaries, 1)
        passing_limits(summaries, 3)
        section_ids = [routes[key]['id'] for key in path]
        for section_index in range(len(section_ids)):
            section_rows = {values: row['sections'][section_index] for values, row in summaries.items()}
            passing_limits(section_rows, 3)
        output_paths.append({'id': '/'.join(path), 'lane_ids': section_ids, 'settings': list(summaries.values())})
    result = {
        'schema_version': 3, 'frozen_path_id': '/'.join(candidate) if candidate else None,
        'holdout_manifest_sha256': evidence['holdout_manifest_sha256'] if candidate else None,
        **pins, 'scene_variants': [
            {'friction_profile': key[0], 'friction_coefficient': key[1], 'course_revision': scene}
            for key, scene in scenes.items()],
        'course_id': course['course_id'], 'title': course.get('title', course['course_id']),
        'sweep_id': evidence.get('sweep_id'), 'evidence_source': evidence_source,
        'independent_holdout': holdout and candidate is not None,
        'success_target': target, 'simulated_deadline_s': deadline, 'nodes': graph['nodes'],
        'platforms': [deck for deck in course.get('geometry', {}).get('platforms', [])
                      if deck['id'] != 'catch_floor'],
        'lanes': [lane_risk(course, lane) for lane in routes.values()], 'paths': output_paths,
    }
    settings = dict.fromkeys(values for groups in evidence_by_path.values() for values in groups)
    result['decisions'] = []
    for values in settings:
        conditions = condition_record(values)
        context = next((row['context'] for path in output_paths for row in path['settings']
                        if row['conditions'] == conditions and row['context']), None)
        result['decisions'].append({'conditions': conditions, 'context': context,
                                    'selected_path_id': select_path(result, conditions, context=context)})
    return result


def select_path(result, conditions, *, context=None):
    """Use this report's deployment, or require the caller's exact deployment."""
    if (result.get('schema_version') != 3 or not text_id(result.get('holdout_manifest_sha256'))
            or result.get('independent_holdout') is not True
            or result.get('evidence_source') not in ('simulation', 'hardware')):
        return None
    try:
        values = read_conditions({'conditions': conditions})
    except ValueError:
        return None
    if not fully_specified(values) or not all(text_id(result.get(key)) for key in IDENTITY):
        return None
    variants = [variant['course_revision'] for variant in result['scene_variants']
                if (variant['friction_profile'], variant['friction_coefficient']) == values[:2]]
    if len(variants) != 1 or not text_id(variants[0]):
        return None
    expected = {key: result[key] for key in ('course_id', *IDENTITY)}
    expected['course_revision'] = variants[0]
    if context is not None and context != expected:
        return None
    for path in result['paths']:
        if path['id'] != result.get('frozen_path_id'):
            continue
        for setting in path['settings']:
            if (setting.get('context') == expected and read_conditions(setting) == values
                    and setting.get('unresolved_invalid_draws') == 0
                    and complete_roster(setting.get('draw_roster'), setting['valid_trials'])
                    and setting['risk'] in {'amber', 'green'}):
                return path['id']
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('course', type=Path, help='Course maker .run.json')
    parser.add_argument('--trials', type=Path, help='JSON object with evidence_source, sweep_id and runs')
    parser.add_argument('--holdout-manifest', type=Path, help='Separately frozen candidate and expected draws JSON')
    parser.add_argument('--target', type=float, default=.9, help='Minimum completion probability')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    evidence = {}
    if args.trials:
        evidence = json.loads(args.trials.read_text())
        for run in sweep_runs(evidence):
            if isinstance(run.get('events'), str):
                run['events'] = json.loads((args.trials.parent / run['events']).read_text())
    manifest = json.loads(args.holdout_manifest.read_text()) if args.holdout_manifest else None
    if args.holdout_manifest and manifest is None:
        parser.error('--holdout-manifest requires a manifest object')
    output = analyze(json.loads(args.course.read_text()), evidence, args.target, holdout_manifest=manifest)
    args.out.write_text(json.dumps(output, indent=2, allow_nan=False) + '\n')


if __name__ == '__main__':
    main()
