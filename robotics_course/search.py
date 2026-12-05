"""Shared OSS2 first-or-faster archive and directive expansion."""
from collections import Counter
from dataclasses import dataclass
import random
import time


@dataclass
class Cell:
    snapshot: tuple
    controls: tuple
    state: object
    visits: int = 0
    successes: int = 0


def search(sim, reference, seed, budget, *, key, rollout, mutation, reference_genes,
           stage_count, seed_cells=(), frontier_rank=None, max_frames=2400,
           max_seconds=None, select=None, progress=None, initialize=None, population_size=6,
           population_for_state=None, random_only=False, max_attempts=None,
           immigrant_fraction=0.):
    if population_size < 2:
        raise ValueError("population must contain at least two candidates")
    rng = random.Random(seed)
    sim.reset()
    initial = Cell(sim.snapshot(), (), sim.read())
    archive = {key(initial.state): initial}
    for cell in seed_cells:
        cell_key = key(cell.state)
        old = archive.get(cell_key)
        if old is None or len(cell.controls) < len(old.controls):
            archive[cell_key] = cell
    incumbent = reference
    frontier = max(archive.values(), key=frontier_rank) if frontier_rank else initial
    stats = Counter()
    started = time.monotonic()
    deadline = started+max_seconds if max_seconds is not None else float("inf")

    def exhausted():
        return time.monotonic() >= deadline or (max_attempts is not None and stats["attempts"] >= max_attempts)

    for _ in range(budget):
        if exhausted():
            break
        frame_limit = len(incumbent.controls) if incumbent else max_frames
        eligible = [cell for cell in archive.values()
                    if cell.state.stage < stage_count and len(cell.controls) + 1 < frame_limit]
        if not eligible:
            break
        sample = rng.sample(eligible, min(12, len(eligible)))
        cell = (select(rng, eligible, frontier) if select else
                max(sample, key=lambda c: rng.betavariate(1 + c.successes, 1 + c.visits - c.successes)
                    + 0.22 * c.state.stage))
        cell.visits += 1
        width = population_for_state(cell.state) if population_for_state else population_size
        if width < 2:
            raise ValueError("population must contain at least two candidates")
        population = ([initialize(rng, cell.state) for _ in range(width)] if initialize else
                      [reference_genes] + [mutation(rng, reference_genes) for _ in range(width-1)])
        improved = False
        for _ in range(1 if random_only else 3):
            ranked = []
            for genes in population:
                if exhausted():
                    break
                fitness, trace, fallen = rollout(sim, cell, genes)
                stats["attempts"] += 1
                stats["directive_goals"] += fitness[0]
                stats["pit_contacts"] += fallen
                stats["control_frames"] += len(trace) + fallen
                ranked.append((fitness, genes))
                if not trace:
                    continue
                # Keep the fastest rollout prefix for each encountered facet.
                prefix = list(cell.controls)
                for action, snapshot, state in trace:
                    prefix.append(action)
                    if len(prefix) > max_frames:
                        break
                    cell_key = key(state)
                    old = archive.get(cell_key)
                    if old is not None and len(old.controls) <= len(prefix):
                        continue
                    new = Cell(snapshot, tuple(prefix), state)
                    archive[cell_key] = new
                    improved = True
                    if frontier_rank and frontier_rank(new) > frontier_rank(frontier):
                        frontier = new
                    if state.stage == stage_count and (incumbent is None or len(prefix) < len(incumbent.controls)):
                        incumbent = new
            if random_only or len(ranked) < len(population):
                break
            elite = [genes for _, genes in sorted(ranked, reverse=True)[:2]]
            immigrants = min(width-1,round(width*immigrant_fraction)) if initialize else 0
            population = [mutation(rng, elite[i % len(elite)]) for i in range(width-immigrants)]
            population.extend(initialize(rng,cell.state) for _ in range(immigrants))
        cell.successes += improved
        stats["expansions"] += 1
        if progress:
            progress(stats["expansions"], frontier, incumbent, len(archive))

    if reference is not None and incumbent is reference:
        raise RuntimeError("OSS2 search did not improve the reference within the budget")
    stats.update({"archive_cells": len(archive), "search_seconds": round(time.monotonic() - started, 3)})
    cells = [{"xyz": cell.state.xyz, "stage": cell.state.stage, "support": cell.state.support,
              "frame": len(cell.controls), "visits": cell.visits} for cell in archive.values()]
    return incumbent or frontier, dict(stats), cells
