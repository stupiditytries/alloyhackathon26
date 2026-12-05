"""Compare the stock G1 walker and recorded OSS2 commands from the same Gauntlet reset."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import warp as wp

from ..artifact_paths import DATA
from .gpu_batch import batch_history, build_execution, contact_gates, policy_targets
from .hard.course import Gauntlet, STAGES
from .sim import POLICY


def compare(sim, tape, speeds, frames):
    controls = [(f"straight_{speed:g}", speed, 0) for speed in speeds]
    settle = next((i for i, cmd in enumerate(tape) if any(cmd[:3])), 0)
    if settle:
        controls.extend((f"settle_then_straight_{speed:g}", speed, settle) for speed in speeds)
    labels = [case[0] for case in controls] + ["recorded_speed_only", "recorded_steering", "recorded_full"]
    worlds = len(labels)
    data, targets, launch, policy, initial, probe = build_execution(sim, worlds, True)
    for field, value in zip((data.qpos, data.qvel, data.qacc_warmstart, data.time), initial):
        field.assign(value)
    history, last = batch_history(sim, worlds)
    head = np.zeros((worlds, 3), dtype=np.float32)
    stage = np.zeros(worlds, dtype=np.int32)
    dwell = np.zeros_like(stage)
    alive = np.ones(worlds, dtype=bool)
    rows = [{"case": label, "gate_frames": []} for label in labels]
    terminal = np.zeros(worlds, dtype=bool)
    for frame in range(1, frames + 1):
        command = tape[frame - 1] if frame <= len(tape) else [tape[-1][0], 0., 0.]
        for i, (_, speed, warmup) in enumerate(controls):
            head[i, 0] = speed if frame > warmup else 0.
        head[-3, 0] = command[0]
        head[-2:] = command[:3]
        desired, _, last = policy_targets(sim, policy, data.qpos.numpy(), data.qvel.numpy(),
                                          head, history, last)
        # Only the full recorded arm receives joint overrides, as in replay_warp.
        overlay = np.asarray(command[3:])
        if overlay.size:
            if overlay.size == sim.model.nu:
                desired[-1] += np.clip(overlay, -sim.overlay_limit, sim.overlay_limit)
            elif overlay.size == 2 * sim.model.nu:
                reference, weight = np.split(overlay, 2)
                desired[-1] += np.clip(weight, 0, 1) * np.clip(
                    reference - desired[-1], -sim.overlay_limit, sim.overlay_limit)
            else:
                raise ValueError(f"Unexpected joint command width at frame {frame}")
            desired[-1] = np.clip(desired[-1], *sim.target_limits.T)
        targets.assign(desired.astype(np.float32))
        launch()
        pos = data.qpos.numpy()
        if not np.isfinite(pos).all():
            raise ValueError(f"Non-finite position at frame {frame}")
        _, landed = contact_gates(sim, data, probe, pos, alive, stage, dwell)
        for i in np.flatnonzero(landed):
            rows[i]["gate_frames"].append(frame)
        ended = ~alive | (stage == len(STAGES))
        for i in np.flatnonzero(~terminal & (ended | (frame == frames))):
            rows[i].update(end_frame=frame, end_xyz_m=pos[i, :3].tolist(),
                           reason="fall" if not alive[i] else "finish" if ended[i] else "horizon")
        terminal |= ended
        if terminal.all():
            break
    return {"settle_frames": settle, "trials": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tape", type=Path, default=DATA / "portfolio_reset_search.json")
    parser.add_argument("--speeds", nargs="+", type=float, default=[.6, 1., 1.3, 1.6, 1.9])
    parser.add_argument("--frames", type=int, default=1500)
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--output", type=Path, default=DATA / "gauntlet_stock_baseline.json")
    args = parser.parse_args()
    tape = json.loads(args.tape.read_text())
    if not tape.get("runup") or tape.get("parked_poles"):
        parser.error("use a full-runup tape with active sweepers")
    if not tape["commands"] or args.frames < len(tape["commands"]):
        parser.error("the horizon must cover the complete reference tape")
    if not all(np.isfinite(args.speeds)) or min(args.speeds) <= 0:
        parser.error("forward speeds must be finite and positive")
    wp.init()
    with wp.ScopedDevice(args.device):
        result = compare(Gauntlet(runup=True), tape["commands"], args.speeds, args.frames)
    report = {"backend": "mujoco_warp", "device": args.device, "tape": args.tape.name,
              "tape_file_sha256": hashlib.sha256(args.tape.read_bytes()).hexdigest(),
              "policy_sha256": hashlib.sha256((POLICY / "exported/policy.onnx").read_bytes()).hexdigest(),
              "stages": [s["id"] for s in STAGES], "source_frames": len(tape["commands"]),
              "horizon_frames": args.frames, "control_hz": 50, "constant_speeds_m_s": args.speeds,
              "after_tape": "All recorded arms hold the final forward command with zero steering and overlays.",
              **result}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    for row in result["trials"]:
        print(row["case"], row["gate_frames"], row["reason"], row["end_frame"])


if __name__ == "__main__":
    main()
