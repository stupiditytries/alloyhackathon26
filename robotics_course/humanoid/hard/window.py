"""Rolling objectives that share continuous controls across overlapping GA windows."""
from collections import Counter
from dataclasses import dataclass

from ...search import Cell
from .course import STAGES
from .directives import directive_names, eta

GATE_SURVIVAL_FRAMES = 7


@dataclass(frozen=True)
class Segment:
    stage: int
    genes: tuple
    crossed_at: int | None
    score: float
    fallen: bool


class RollingDirectives:
    def __init__(self, book, width, min_frames, target_stage):
        if width < 1 or min_frames < 0 or not 1 <= target_stage <= len(STAGES):
            raise ValueError("Invalid rolling window width, minimum duration or stage limit")
        self.book = book
        self.width = width
        self.min_frames = min_frames
        self.target_stage = target_stage
        self._start = None
        self._indices = {}
        self._lookahead = {}
        self._elites = {}
        self._retained = {}
        self._first = True
        self._telemetry = Counter()

    def begin_expansion(self, rng, state):
        start = state.stage
        if not 0 <= start < self.target_stage:
            raise ValueError("Cannot start a window after the target stage")
        end = min(self.target_stage, start + self.width)
        previous = self._start
        self._retained = {}
        if previous is not None and previous < start:
            # Keep the jointly tested suffix when the next anchor advances.
            prior = self._elites.get(previous)
            if prior is not None:
                _, carry = prior
                self._retained = {stage: pair for stage, pair in carry.items()
                                  if start <= stage < end}
        self._start = start
        self._end = end
        self._first = True
        self._indices = {}
        self._lookahead = {}
        for stage in range(start, len(STAGES)):
            if stage in self._retained:
                index, _ = self._retained[stage]
            else:
                index = self.book.choose_directive(rng, state if stage == start else stage)
            self._indices[stage] = index
            if stage >= end:
                self._lookahead[stage] = self.book.seed_for(rng, stage, index)
        self._telemetry["expansions"] += 1
        self._telemetry["slid"] += int(bool(self._retained))
        self._telemetry["retained_segments"] += len(self._retained)

    def seed(self, rng, state):
        if self._start != state.stage:
            self.begin_expansion(rng, state)
        first, self._first = self._first, False
        genome = []
        for stage in range(self._start, self._end):
            index = self._indices[stage]
            if first and stage in self._retained:
                genome.append(self._retained[stage][1])
            else:
                genome.append(self.book.seed_for(rng, stage, index, first=first))
        return tuple(genome)

    def mutate(self, rng, genes):
        return tuple(self.book.mutate(rng, segment) for segment in genes)

    def _record_segments(self, segments, frames, finished):
        for segment in segments:
            names = directive_names(STAGES[segment.stage])
            name = names[min(len(names)-1, int(segment.genes[0]*len(names)))]
            tag = (segment.stage, name)
            self.book.tried[tag] += 1
            met = segment.crossed_at is not None and (
                (finished and segment.stage == len(STAGES)-1)
                or frames - segment.crossed_at >= GATE_SURVIVAL_FRAMES
            )
            self.book.met[tag] += met
            self.book.lost[tag] += segment.fallen
            if not segment.fallen:
                self.book.remember(tag, segment.genes, (met, segment.score))

    def rollout(self, sim, cell, genes):
        start = cell.state.stage
        if start != self._start or len(genes) != self._end - start:
            raise ValueError("Rolling genome does not match the active window")
        sim.restore(cell.snapshot)
        current = cell
        trace, segments = [], []
        crossing = None
        fallen = False
        while current.state.stage < len(STAGES):
            stage = current.state.stage
            if crossing is None:
                directive = genes[stage-start]
                name = directive_names(STAGES[stage])[self._indices[stage]]
                horizon = 96 if name == "time_sweeper" else 80
                required = self.min_frames - len(trace)
                remaining = required if required > horizon else None
            else:
                remaining = max(self.min_frames, crossing + GATE_SURVIVAL_FRAMES) - len(trace)
                if remaining <= 0:
                    break
                directive = self._lookahead[stage]
            fitness, part, fallen = self.book.rollout(
                sim, current, directive, stop_at_gate=True, max_steps=remaining,
                restore=False, record=False,
            )
            trace.extend(part)
            crossed_at = None
            if part:
                _, snapshot, state = part[-1]
                current = Cell(snapshot, (), state)
                if state.stage > stage:
                    crossed_at = len(trace)
                    if crossing is None and state.stage >= self._end:
                        crossing = crossed_at
            segments.append(Segment(stage, directive, crossed_at, fitness[1], fallen))
            if fallen or crossed_at is None:
                break

        finished = not fallen and current.state.stage == len(STAGES)
        duration = len(trace)
        succeeded = not fallen and (finished or (
            crossing is not None and duration >= max(self.min_frames, crossing + GATE_SURVIVAL_FRAMES)
        ))
        reached = min(current.state.stage, self._end) - start
        if succeeded:
            # Prefer earlier qualified crossings when both candidates solve the window.
            rank = (succeeded, True, reached, -crossing, -duration)
        else:
            progress = -eta(current.state, current.state.stage)
            rank = (succeeded, not fallen, reached, progress, -duration)
        self._record_segments(segments, duration, finished)
        self._telemetry["attempts"] += 1
        self._telemetry["successes"] += succeeded
        self._telemetry["falls"] += fallen
        self._telemetry["evaluated_frames"] += duration + fallen
        if crossing is not None:
            self._telemetry["crossed_windows"] += 1
            self._telemetry["post_window_frames"] += duration - crossing
        if not fallen:
            best = self._elites.get(start)
            if best is None or rank > best[0]:
                self._elites[start] = (rank, {
                    segment.stage: (self._indices[segment.stage], segment.genes)
                    for segment in segments if segment.stage < self._end
                })
        return rank, trace, fallen

    def report(self):
        return {"width": self.width, "min_frames": self.min_frames, **dict(self._telemetry)}
