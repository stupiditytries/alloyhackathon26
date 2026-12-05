"""Register this path in the runner project's antioch.yaml scenario_paths."""
import antioch
from route_eval.sweep import mock_trial


@antioch.scenario(tags=["route-eval-mock"])
def route_eval_mock(run: antioch.ScenarioRun, map_id: str = antioch.param("mock-course"),
                   route_id: str = antioch.param("beam"),
                   friction: float = antioch.param(0.8, ge=0.4, le=1.0),
                   seed: int = antioch.param(0, ge=0)):
    finished, elapsed = mock_trial(map_id, route_id, friction, seed)
    run.check("finished", finished, detail=f"Synthetic runner: {elapsed:.2f} seconds")
