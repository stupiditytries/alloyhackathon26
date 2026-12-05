"""Stage an isolated Antioch base project. Prints the new project path."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCES = (
    "web/package.json", "web/race-model.js", "web/race-decision.js",
    "fpv/race_sweep.mjs", "fpv/race_grid.mjs", "fpv/branching_physics.py",
    "fpv/sim.py", "fpv/dynamics.py", "fpv/maps/airframe.xml", "fpv/maps/propulsion.xml",
)


def main():
    project = Path(tempfile.mkdtemp(prefix="branching-fpv-")).resolve()
    subprocess.run(["antioch", "init", "--engine", "base"], cwd=project,
                   check=True, stdout=sys.stderr)
    for name in SOURCES:
        dst = project / name
        dst.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / name, dst)
    shutil.copyfile(HERE / "Dockerfile", project / "Dockerfile")
    shutil.copyfile(HERE / "scenarios.py", project / "src/scenarios.py")
    print(project)


if __name__ == "__main__":
    main()
