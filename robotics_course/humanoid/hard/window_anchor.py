"""Select live ancestors for the backward part of a rolling objective window."""
from collections import Counter

REWIND_PERIOD = 4


class WindowAnchors:
    def __init__(self, min_frames):
        if min_frames < 0:
            raise ValueError("Window lookback must be nonnegative")
        self.min_frames = min_frames
        self._highest_stage = 0
        self._since_attempt = 0
        self._stats = Counter()

    def _forward(self, fallback):
        self._stats["forward"] += 1
        return fallback()

    def _rewind(self, anchor, frontier_frame, kind):
        self._stats["rewinds"] += 1
        self._stats["rewound_frames"] += frontier_frame - len(anchor.controls)
        self._stats[kind] += 1
        return anchor

    def select(self, cells, frontier, fallback):
        """Use the saved snapshot of an exact control-prefix ancestor when available."""
        if self.min_frames == 0:
            return self._forward(fallback)
        stage = frontier.state.stage
        advanced = stage > self._highest_stage
        if advanced:
            self._highest_stage = stage
        self._since_attempt += 1
        if not advanced and self._since_attempt < REWIND_PERIOD:
            return self._forward(fallback)
        self._since_attempt = 0
        self._stats["new_frontiers" if advanced else "periodic"] += 1

        path = frontier.controls
        frontier_frame = len(path)
        cutoff = frontier_frame - self.min_frames
        eligible = [
            cell for cell in cells
            if not cell.dead and not getattr(cell.state, "fallen", False)
            and cell.state.stage <= stage and len(cell.controls) <= max(0, cutoff)
            and cell.controls == path[:len(cell.controls)]
        ]
        if cutoff < 0:
            if advanced and frontier_frame and eligible:
                root = min(eligible, key=lambda cell: cell.state.stage)
                return self._rewind(root, frontier_frame, "clamped_to_root")
            self._stats["insufficient_history"] += 1
            return self._forward(fallback)
        if not eligible:
            self._stats["missing_ancestor"] += 1
            return self._forward(fallback)

        # Round back to the first available snapshot in the latest stage
        # represented before the cutoff. Long gaps keep the nearest live prefix.
        entry = max(eligible, key=lambda cell: (cell.state.stage, -len(cell.controls)))
        if frontier_frame - len(entry.controls) <= 2*self.min_frames:
            return self._rewind(entry, frontier_frame, "rounded_to_stage")
        nearest = max(eligible, key=lambda cell: len(cell.controls))
        return self._rewind(nearest, frontier_frame, "clamped_to_cutoff")

    def report(self):
        keys = (
            "new_frontiers", "periodic", "rewinds", "rewound_frames", "rounded_to_stage",
            "clamped_to_cutoff", "clamped_to_root", "missing_ancestor",
            "insufficient_history", "forward",
        )
        return {"min_frames": self.min_frames, **{key: self._stats[key] for key in keys}}
