"""Shared output locations for replays, measurements, and videos."""
from pathlib import Path

ARTIFACTS = Path(__file__).resolve().parent / "artifacts"
DATA = ARTIFACTS / "data"
VIDEOS = ARTIFACTS / "videos"
