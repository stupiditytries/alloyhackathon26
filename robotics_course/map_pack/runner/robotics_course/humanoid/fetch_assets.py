"""Fetch the pinned Unitree model and controller without vendoring their assets."""

import os
from pathlib import Path
import subprocess
import tempfile

DEFAULT_ASSETS = Path(__file__).resolve().parents[2] / ".antioch/g1-assets"
ASSETS = Path(os.environ.get("ALLOY_G1_ASSETS", DEFAULT_ASSETS)).resolve()
REPOSITORIES = {
    "unitree_mujoco": "1eb6642e3f3fdfb7fb13a9794fd6a2dd93ea0e7d",
    "unitree_rl_lab": "4960b84732b0c2ec593dccbfe963fda1bcd7b1e3",
}


def main():
    ASSETS.mkdir(parents=True, exist_ok=True)
    for name, revision in REPOSITORIES.items():
        destination = ASSETS / name
        if destination.exists():
            head = subprocess.check_output(
                ["git", "-C", destination, "rev-parse", "HEAD"], text=True
            ).strip()
            if head != revision:
                raise ValueError(f"{destination} is at {head}; expected {revision}")
            continue
        with tempfile.TemporaryDirectory(dir=ASSETS) as temp:
            checkout = Path(temp) / name
            subprocess.run(["git", "init", "--quiet", checkout], check=True)
            subprocess.run(
                [
                    "git",
                    "-C",
                    checkout,
                    "fetch",
                    "--depth",
                    "1",
                    f"https://github.com/unitreerobotics/{name}.git",
                    revision,
                ],
                check=True,
            )
            subprocess.run(
                [
                    "git",
                    "-C",
                    checkout,
                    "checkout",
                    "--quiet",
                    "--detach",
                    "FETCH_HEAD",
                ],
                check=True,
            )
            checkout.rename(destination)


if __name__ == "__main__":
    main()
