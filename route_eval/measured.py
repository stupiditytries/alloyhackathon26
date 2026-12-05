"""Screen the published First Footing pilot with the team's v2 manifest validator."""
import argparse
import json
import random
from pathlib import Path

from robotics_course.map_pack.visualization.pilot_risk import pilot_report
from .reliability import estimate


def screen():
    report = pilot_report()
    routes = []
    for path in report['paths']:
        if not path['settings']:
            continue
        rows = []
        treatments = []
        for setting in path['settings']:
            mu = setting['conditions']['friction_coefficient']
            n = setting['valid_trials']
            k = setting['finishes']
            rows.extend([(mu, True)] * k + [(mu, False)] * (n-k))
            treatments.append({key: setting[key] for key in
                               ('conditions','finishes','valid_trials','invalid_trials','unresolved_invalid_draws')})
        if not rows:
            continue
        result = estimate(rows, .90, 1000, random.Random(723))
        # The same environmental seeds are paired across levels. A row bootstrap
        # is unsuitable for a measured mixed-outcome pilot without draw clusters.
        if result['status'] == 'estimated':
            result.update(status='paired_draw_analysis_required', crossing_interval=None)
        result.update(reliable_friction_limit=None, route=path['id'], treatments=treatments)
        routes.append(result)
    return dict(course_id=report['course_id'], sweep_id=report['sweep_id'],
                scene_variants=report['scene_variants'], controller_revision=report['controller_revision'],
                evidence_source='measured simulation', independent_holdout=False,
                selected_route=None, routes=routes)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(screen(), indent=2, allow_nan=False)+'\n')
