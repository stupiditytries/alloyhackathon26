import { world } from './course-map.js';

export function frameFork(course, focus) {
  if (!focus) return null;
  const { nodes, routes } = course.route_graph;
  const from = nodes.find(({ id }) => id === focus.from);
  const to = nodes.find(({ id }) => id === focus.to);
  if (!from || !to || !routes.some((route) => route.from === from.id && route.to === to.id)) return null;
  const target = world(from.center).lerp(world(to.center), 0.5);
  const span = Math.hypot(to.center[0] - from.center[0], to.center[1] - from.center[1]);
  return { target, halfWidth: Math.max(5.3, span * 0.69), from: from.id, to: to.id, plannedPaths: focus.plannedPaths };
}
