// Coordinates in this module are the authored Z-up course coordinates.
const ELEVATION = 0.32;
const lift = ([x, y, z], amount = ELEVATION, horizontalOffset = 0) => [x + horizontalOffset, y, z + amount];

function deckTop(platform) {
  const [x, y, z] = platform.center;
  const pitch = (platform.pitch_degrees ?? 0) * Math.PI / 180;
  const roll = (platform.roll_degrees ?? 0) * Math.PI / 180;
  const half = platform.size[2] / 2;
  return [
    x + half * Math.sin(pitch) * Math.cos(roll),
    y - half * Math.sin(roll),
    z + half * Math.cos(pitch) * Math.cos(roll),
  ];
}

export function authoredPaths(map) {
  const nodes = new Map(map.route_graph.nodes.map((node) => [node.id, node.center]));
  const platforms = new Map(map.geometry.platforms.map((platform) => [platform.id, platform]));
  const balls = new Map(map.geometry.balls.map((ball) => [ball.id, ball]));
  const windZones = new Map((map.wind_zones ?? []).map((zone) => [zone.id, zone]));
  return map.route_graph.routes.map((route) => {
    const lane = route.platforms.map((id) => platforms.get(id));
    const walking = lane.filter(({ id }) => !id.includes('_rail_')).toSorted((a, b) => a.center[0] - b.center[0]);
    const steppingTargets = (route.balls ?? [])
      .map((id) => balls.get(id))
      .filter((ball) => ball?.springs?.length)
      .map(({ center, radius }) => lift(center, radius));
    const waypoints = [...walking.map(deckTop), ...steppingTargets].sort((a, b) => a[0] - b[0]);
    const points = [lift(nodes.get(route.from), -0.32), lift(route.entry), ...waypoints.map((point) => lift(point)),
      lift(route.exit), lift(nodes.get(route.to), -0.32)];
    const risks = [];
    for (const id of route.wind_zones ?? []) {
      const zone = windZones.get(id);
      if (zone) risks.push({
        id, type: 'Wind', position: zone.center,
        observed: { value: zone.peak_acceleration_m_s2, units: 'm/s²', label: 'Configured peak acceleration' },
      });
    }
    const traction = walking.find(({ friction }) => Number.isFinite(friction));
    if (traction) risks.push({
      id: traction.id + '-traction', type: 'Traction', position: lift(deckTop(traction), 0.84, -0.28),
      observed: { value: traction.friction, units: '', label: 'Configured surface coefficient' },
    });
    const slope = walking.reduce((steepest, platform) => {
      const angle = Math.max(Math.abs(platform.pitch_degrees ?? 0), Math.abs(platform.roll_degrees ?? 0));
      return angle > (steepest?.angle ?? 0) ? { platform, angle } : steepest;
    }, null);
    if (slope) risks.push({
      id: slope.platform.id + '-angle', type: 'Slope', position: lift(deckTop(slope.platform), 1.15, 0.28),
      observed: { value: slope.angle, units: '°', label: 'Configured platform angle' },
    });
    if (route.gap_lengths_m?.length) risks.push({
      id: route.id + '-approach', type: 'Approach speed', position: lift(route.entry, 0.95),
      observed: null,
    });
    return { id: route.id, from: route.from, to: route.to, choice: route.choice, obstacle: route.obstacle, points, risks };
  });
}

