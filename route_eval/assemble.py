"""Assemble a connected candidate from observed lane outcomes at one treatment."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from robotics_course.map_pack.visualization.pilot_risk import pilot_report
from .sweep import wilson


def assemble(report, conditions, context=None):
    evidence = defaultdict(list)
    for path in report['paths']:
        for setting in path['settings']:
            if setting['conditions'] != conditions or setting.get('context') != context:
                continue
            if setting['unresolved_invalid_draws']:
                raise ValueError('Resolve invalid draws before using this treatment')
            for section in setting['sections']:
                k, n = section['finishes'], section['valid_trials']
                if n:
                    evidence[section['lane_id']].append(dict(source_path=path['id'], finishes=k, trials=n))
    lanes = {lane['id']: lane for lane in report['lanes']}
    candidates = []
    for path in report['paths']:
        node = 'start'
        sections = []
        for lane_id in path['lane_ids']:
            lane = lanes[lane_id]
            if lane['from'] != node or not evidence[lane_id]:
                break
            # Retain the weakest observed context; shared seeds across routes
            # are not additional independent draws for the same lane.
            score = min(wilson(obs['finishes'], obs['trials'])[0] for obs in evidence[lane_id])
            if score <= 1e-12:
                break
            sections.append(dict(lane_id=lane_id, screening_score=score, observations=evidence[lane_id]))
            node = lane['to']
        if node == 'finish' and len(sections) == len(path['lane_ids']):
            candidates.append(dict(planned_route_ids=path['lane_ids'], sections=sections,
                                   weakest_section_score=min(s['screening_score'] for s in sections)))
    winner = min(candidates,key=lambda c:(-c['weakest_section_score'],c['planned_route_ids']),default=None)
    return dict(course_id=report['course_id'], sweep_id=report['sweep_id'], conditions=conditions,
                context=context, candidate=winner, eligible_paths=len(candidates), confirmed=False)


def confirmation_requests(result, scene_revision, seeds, previously_used):
    if len(set(seeds)) != len(seeds) or set(seeds) & set(previously_used):
        raise ValueError('Confirmation seeds must be unique and disjoint from screening draws')
    if not result['candidate']:
        return []
    return [dict(course_id=result['course_id'], course_revision=scene_revision,
                 planned_route_ids=result['candidate']['planned_route_ids'],
                 conditions=result['conditions'], environment_seed=seed, start='course_reset')
            for seed in seeds]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--friction', type=float, required=True)
    args = parser.parse_args()
    pilot = pilot_report()
    settings = [s for path in pilot['paths'] for s in path['settings']
                if s['conditions']['friction_coefficient'] == args.friction]
    if not settings or any((s['conditions'],s.get('context')) !=
                           (settings[0]['conditions'],settings[0].get('context')) for s in settings):
        parser.error('Provide one observed, unambiguous pilot treatment')
    result = assemble(pilot, settings[0]['conditions'], settings[0].get('context'))
    variant, = [v for v in pilot['scene_variants'] if v['friction_coefficient']==args.friction
                and v['friction_profile']==result['conditions']['friction_profile']]
    # This published pilot used 101/102; 201-205 were reserved for further screening.
    result['proposed_confirmation_requests'] = confirmation_requests(
        result,variant['course_revision'],list(range(4001,4030)),[101,102,*range(201,206)])
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
