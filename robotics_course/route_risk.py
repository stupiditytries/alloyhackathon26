"""Build per-path Pathproof risk data from a course export and a single sweep.

A sweep declares its source, ID and runs in the v2 measured-run format. Trial
conditions carry the signed lateral and yaw offsets, gyro fault, and recovery
mode. Optional section_results report only observed or attempted lanes.
"""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path


CONDITIONS = (
    'friction_profile', 'friction_coefficient', 'wind_profile_id',
    'lateral_offset_m', 'yaw_offset_deg', 'gyro_fault', 'imu_recovery_enabled',
)
FAILURES = {'fall', 'timeout', 'off_route'}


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
    values = tuple(conditions.get(name) for name in CONDITIONS)
    profile, friction, wind, offset, yaw, gyro_fault, recovery = values
    if any(value is not None and not isinstance(value, str) for value in (profile, wind)):
        raise ValueError('Condition profiles must be strings')
    if any(value is not None and (type(value) not in (float, int) or not math.isfinite(value))
           for value in (friction, offset, yaw)) or (friction is not None and friction < 0):
        raise ValueError('Friction, lateral offset and yaw must be finite numeric values')
    if gyro_fault is not None and gyro_fault not in ('none', 'dropout', 'bias'):
        raise ValueError('gyro_fault must be none, dropout, bias or null')
    if recovery is not None and type(recovery) is not bool:
        raise ValueError('imu_recovery_enabled must be boolean or null')
    return values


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
    if outcome not in {'finish', 'invalid', *FAILURES}:
        raise ValueError(f'Unknown trial outcome {outcome!r}')
    if outcome == 'finish' and (not run.get('finished') or tuple(run.get('actual_route_ids') or ()) != path):
        raise ValueError('A finish requires the contact-verified full assigned route')
    if outcome != 'finish' and run.get('finished'):
        raise ValueError('Only a finish can set finished to true')
    return outcome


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
                    key = 'tested_offset_left_m' if sign > 0 else 'tested_offset_right_m'
                    at_setting[key] = limit
                    if magnitude:
                        at_setting['tested_position_margin_m'] = limit - magnitude
            zero = by_value[0]
            zero['tested_position_margin_m'] = min(zero['tested_offset_left_m'], zero['tested_offset_right_m'])


def recovery_comparison(groups, values, path):
    if values[-1] is not True:
        return None
    on = {trial['draw_id']: trial for trial in groups[values] if trial['outcome'] != 'invalid'}
    off = {trial['draw_id']: trial for trial in groups.get((*values[:-1], False), [])
           if trial['outcome'] != 'invalid'}
    paired = sorted(on.keys() & off.keys())
    if not paired:
        return None
    helped = hurt = 0
    for draw in paired:
        helped += trial_outcome(on[draw], path) == 'finish' and trial_outcome(off[draw], path) != 'finish'
        hurt += trial_outcome(on[draw], path) != 'finish' and trial_outcome(off[draw], path) == 'finish'
    return {'paired_draws': len(paired), 'enabled_only_passes': helped, 'disabled_only_passes': hurt}


def analyze(course, evidence, target=.9):
    if not 0 < target < 1:
        raise ValueError('The success target must be between zero and one')
    graph = course['route_graph']
    routes, paths = map_paths(graph)
    evidence_source = evidence.get('evidence_source', 'none')
    if evidence_source not in {'none', 'synthetic', 'simulation', 'hardware'}:
        raise ValueError('Unknown evidence source')
    runs = evidence.get('runs', [])
    if runs and (evidence_source == 'none' or not evidence.get('sweep_id')):
        raise ValueError('Trial evidence must declare its source and one sweep_id')
    holdout = evidence_source in {'simulation', 'hardware'} and evidence.get('independent_holdout') is True
    deadline = evidence.get('simulated_deadline_s')
    if deadline is not None and (type(deadline) not in (int, float) or not math.isfinite(deadline) or deadline <= 0):
        raise ValueError('The declared deadline must be a finite positive number')
    if holdout and deadline is None:
        raise ValueError('Independent holdout evidence requires a shared simulated_deadline_s')
    evidence_by_path = {path: defaultdict(list) for path in paths}
    draws, run_ids, revisions, variants = set(), set(), set(), {}
    for run in runs:
        path = tuple(run['planned_route_ids'])
        values = read_conditions(run)
        if run['course_id'] != course['course_id'] or run['sweep_id'] != evidence['sweep_id'] or path not in evidence_by_path:
            raise ValueError('Every trial must match the course, sweep and an authored complete path')
        if not all(isinstance(run.get(field), str) and run[field]
                   for field in ('course_revision', 'source_revision', 'run_id', 'draw_id')):
            raise ValueError('Every trial needs scene/source revisions, run ID and draw ID')
        if run['run_id'] in run_ids:
            raise ValueError('Duplicate run ID')
        run_ids.add(run['run_id'])
        revisions.add(run['source_revision'])
        material = values[:2]
        variant = variants.setdefault(material, run['course_revision'])
        if variant != run['course_revision']:
            raise ValueError('A friction setting must identify one exact scene variant')
        key = (path, values, run['draw_id'])
        outcome = trial_outcome(run, path)
        if outcome != 'invalid':
            if key in draws:
                raise ValueError('Duplicate valid environmental draw at one path and setting')
            draws.add(key)
        tv = run.get('time_s')
        if run['outcome'] != 'invalid' and (type(tv) not in (int, float) or not math.isfinite(tv) or tv < 0):
            raise ValueError('Valid trials require a finite non-negative time_s')
        if outcome == 'finish' and deadline is not None and tv > deadline:
            raise ValueError('A finish must be within the declared deadline')
        section_ids = [section['lane_id'] for section in run.get('section_results', [])]
        if len(set(section_ids)) != len(section_ids) or not set(section_ids) <= set(path):
            raise ValueError('Section results must name unique assigned lanes')
        evidence_by_path[path][values].append(run)
    if len(revisions) > 1:
        raise ValueError('Compare evidence from a single controller and runner source revision')
    output_paths = []
    for path in paths:
        groups = evidence_by_path[path]
        summaries = {}
        for values, group in groups.items():
            outcomes = [trial_outcome(run, path) for run in group]
            times = sorted(run['time_s'] for run in group if run['outcome'] == 'finish')
            summaries[values] = {
                'conditions': dict(zip(CONDITIONS, values)), **summarize(outcomes, target, holdout),
                'p90_finish_time_s': times[math.ceil(.9 * len(times)) - 1] if times else None,
                'sections': observed_sections(group, path, target, holdout),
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
        'schema_version': 1, 'course_id': course['course_id'], 'title': course.get('title', course['course_id']),
        'sweep_id': evidence.get('sweep_id'), 'evidence_source': evidence_source, 'independent_holdout': holdout,
        'success_target': target, 'simulated_deadline_s': deadline, 'nodes': graph['nodes'],
        'platforms': [deck for deck in course.get('geometry', {}).get('platforms', [])
                      if deck['id'] != 'catch_floor'],
        'lanes': [lane_risk(course, lane) for lane in routes.values()], 'paths': output_paths,
    }
    settings = dict.fromkeys(values for groups in evidence_by_path.values() for values in groups)
    result['decisions'] = [
        {'conditions': dict(zip(CONDITIONS, values)),
         'selected_path_id': select_path(result, dict(zip(CONDITIONS, values)))}
        for values in settings
    ]
    return result


def select_path(result, conditions):
    """Choose the fastest qualifying path at the exact requested condition."""
    values = read_conditions({'conditions': conditions})
    choices = []
    for path in result['paths']:
        for setting in path['settings']:
            if read_conditions(setting) == values and setting['risk'] in {'amber', 'green'}:
                choices.append((setting['p90_finish_time_s'], -setting['success_margin_pp'], path['id']))
    return min(choices)[2] if choices else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('course', type=Path, help='Course maker .run.json')
    parser.add_argument('--trials', type=Path, help='JSON object with evidence_source, sweep_id and runs')
    parser.add_argument('--target', type=float, default=.9, help='Minimum completion probability')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    evidence = json.loads(args.trials.read_text()) if args.trials else {}
    output = analyze(json.loads(args.course.read_text()), evidence, args.target)
    args.out.write_text(json.dumps(output, indent=2, allow_nan=False) + '\n')


if __name__ == '__main__':
    main()
