const sameRoute = (one, two) => Array.isArray(one) && one.length === two.length
  && one.every((id, index) => id === two[index]);

export function measuredPilot(runs, map, path) {
  if (!map || !path?.length) return [];
  const candidates = Array.from(runs.values(), ({ run }) => run).filter((run) => (
    run.course_id === map.course_id && run.cohort === 'matched_friction'
    && run.sweep_id && run.draw_id && run.map_source_revision
    && Number.isFinite(run.conditions?.friction_coefficient)
  ));
  const anchor = candidates.find((run) => run.course_revision === map.scene_sha256);
  if (!anchor) return [];

  const tested = new Map();
  for (const run of candidates) {
    if (run.sweep_id !== anchor.sweep_id || run.map_source_revision !== anchor.map_source_revision
      || run.policy_source_revision !== anchor.policy_source_revision || run.source_revision !== anchor.source_revision
      || run.conditions.profile !== anchor.conditions.profile || run.conditions.wind_profile !== anchor.conditions.wind_profile
      || !sameRoute(run.planned_route_ids, path)) continue;
    const friction = run.conditions.friction_coefficient;
    if (!tested.has(friction)) tested.set(friction, new Map());
    const draws = tested.get(friction);
    if (!draws.has(run.draw_id)) draws.set(run.draw_id, []);
    draws.get(run.draw_id).push(run);
  }

  return Array.from(tested, ([coefficient, draws]) => {
    const valid = Array.from(draws.values()).map((attempts) => attempts.find(({ outcome }) => outcome !== 'invalid')).filter(Boolean);
    return {
      coefficient,
      finishes: valid.filter((run) => run.finished && (!run.outcome || ['finish', 'finished'].includes(run.outcome))).length,
      trials: valid.length,
      invalid: Array.from(draws.values()).flat().filter(({ outcome }) => outcome === 'invalid').length,
    };
  }).sort((a, b) => a.coefficient - b.coefficient);
}
