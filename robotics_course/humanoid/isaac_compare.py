"""Run the same G1, velocity policy and course on Isaac Sim / PhysX."""
import argparse
from collections import deque
import json
import math
from pathlib import Path
import tempfile
import time

import antioch
import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-frames", type=int, default=1400)
    parser.add_argument("--output", type=Path, default=Path("/tmp/g1-isaac-compare.json"))
    args = parser.parse_args()
    antioch.start_simulation(antioch.SimulationConfig(
        physics_dt=.002, render_dt=.02, viewport_updates=False,
        extensions=["isaacsim.asset.importer.mjcf"],
    ))
    from isaacsim.asset.importer.mjcf import MJCFImporter, MJCFImporterConfig
    from isaacsim.core.experimental.prims import Articulation
    import mujoco as mj
    import omni.physics.tensors as tensors
    import omni.usd
    from pxr import Gf, PhysxSchema, Sdf, UsdGeom, UsdPhysics, UsdShade

    from ..artifact_paths import DATA
    from .course import ATLAS, STAGES, Course, State, control
    from .run import REFERENCE
    from .sim import DT, MODEL, SUBSTEPS

    reference = Course()
    replay = json.loads((DATA / "balance.json").read_text())
    stage = antioch.stage()
    world = antioch.world()
    temporary = tempfile.TemporaryDirectory()
    target = Path(temporary.name) / "g1.usd"
    imported = MJCFImporter(MJCFImporterConfig(
        mjcf_path=str(MODEL / "g1_29dof.xml"), usd_path=str(target),
        import_scene=False, robot_type="Humanoid",
    )).import_mjcf()
    layer = Sdf.Layer.FindOrOpen(str(imported))
    robot = UsdGeom.Xform.Define(stage, "/World/G1")
    robot.GetPrim().GetReferences().AddReference(layer.identifier)
    art_paths = [str(prim.GetPath()) for prim in stage.Traverse()
                 if prim.HasAPI(UsdPhysics.ArticulationRootAPI)]
    if len(art_paths) != 1:
        raise RuntimeError(f"Expected one floating articulation, found {art_paths}")
    # External effort targets apply the same explicit vendor PD control as MuJoCo.
    for prim in stage.Traverse():
        if not prim.HasAPI(UsdPhysics.DriveAPI, "angular"):
            continue
        drive = UsdPhysics.DriveAPI.Get(prim, "angular")
        drive.GetStiffnessAttr().Set(0)
        drive.GetDampingAttr().Set(0)
    material = UsdShade.Material.Define(stage, "/World/CourseMaterial")
    physics_material = UsdPhysics.MaterialAPI.Apply(material.GetPrim())
    physics_material.CreateDynamicFrictionAttr(.9)
    physics_material.CreateStaticFrictionAttr(.9)
    terrain = []
    for surface in [{"id": "floor", "pose": [3, 0, 0], "size": [14, 8]}, *ATLAS["surfaces"]]:
        name = surface["id"]
        x, y, top = surface["pose"]
        length, width = surface["size"]
        rise = surface.get("rise", 0)
        angle = math.atan2(rise, length)
        depth = .08
        path = f"/World/Terrain/{name}"
        cube = UsdGeom.Cube.Define(stage, path)
        cube.CreateSizeAttr(2.0)
        cube.AddTranslateOp().Set(Gf.Vec3d(x + depth*math.sin(angle), y, top + rise/2 - depth*math.cos(angle)))
        cube.AddRotateYOp().Set(-math.degrees(angle))
        cube.AddScaleOp().Set(Gf.Vec3f(math.hypot(length,rise)/2, width/2, depth))
        UsdPhysics.CollisionAPI.Apply(cube.GetPrim())
        UsdShade.MaterialBindingAPI.Apply(cube.GetPrim()).Bind(material, materialPurpose="physics")
        terrain.append(path)

    bodies = [prim for prim in stage.Traverse()
              if str(prim.GetPath()).startswith("/World/G1/") and prim.HasAPI(UsdPhysics.RigidBodyAPI)]
    feet_indices = [i for i, prim in enumerate(bodies)
                    if prim.GetName() in {"left_ankle_roll_link", "right_ankle_roll_link"}]
    if len(feet_indices) != 2:
        raise RuntimeError(f"Expected two imported foot links, found indices {feet_indices}")
    nonfeet = [i for i in range(len(bodies)) if i not in feet_indices]
    paths = [str(prim.GetPath()) for prim in bodies]
    for prim in bodies:
        PhysxSchema.PhysxContactReportAPI.Apply(prim).CreateThresholdAttr(0)
    art = Articulation(art_paths[0])
    model_names = [reference.model.joint(joint).name for joint, _ in reference.model.actuator_trnid]
    world.reset()
    order = np.array([art.dof_names.index(name) for name in model_names])
    put = np.argsort(order)
    index = np.array([0], dtype=np.int32)
    initial = reference.data.qpos.copy()
    root_pose = np.array([[*initial[:3], *initial[4:7], initial[3]]], dtype=np.float32)
    zero_root = np.zeros((1, 6), dtype=np.float32)
    zero_dof = np.zeros((1, len(order)), dtype=np.float32)
    print(f"Imported {len(order)} actuators and {len(paths)} rigid links", flush=True)

    def trial(label, commands=None):
        world.reset()
        world.step(render=False)
        physics = tensors.create_simulation_view("numpy", stage_id=omni.usd.get_context().get_stage_id())
        physics.set_subspace_roots("/")
        body = physics.create_articulation_view(art_paths[0])
        contacts_view = physics.create_rigid_contact_view(paths, [terrain]*len(paths), 512)
        if body.count != 1 or body.max_dofs != 29 or contacts_view.sensor_count != len(paths):
            raise RuntimeError("Imported articulation or contact tensors have unexpected shape")
        body.set_root_transforms(root_pose, index)
        body.set_root_velocities(zero_root, index)
        body.set_dof_positions(reference.nominal[put][None].astype(np.float32), index)
        body.set_dof_velocities(zero_dof, index)
        history = None
        action = np.zeros(29, dtype=np.float32)
        progress = dwell = 0
        state = State(tuple(initial[:3]), (0, 0, 0), 0, 0, 0, 0, False)
        milestones, trajectory = [], []
        begin = time.perf_counter()
        for tick in range(min(len(commands), args.max_frames) if commands else args.max_frames):
            command = commands[tick] if commands else ((0, 0, 0) if tick < 33 else control(state, REFERENCE))
            transform = body.get_root_transforms()[0].copy()
            velocity = body.get_root_velocities()[0].copy()
            wxyz = transform[[6, 3, 4, 5]]
            rotation = np.empty(9)
            mj.mju_quat2Mat(rotation, wxyz.astype(np.float64))
            matrix = rotation.reshape(3, 3)
            q = body.get_dof_positions()[0, order]
            dq = body.get_dof_velocities()[0, order]
            terms = (matrix.T @ velocity[3:]*.2, -matrix[2], np.asarray(command),
                     (q-reference.nominal)[reference.order], dq[reference.order]*.05, action)
            if history is None:
                history = [deque([term]*5, maxlen=5) for term in terms]
            else:
                for buffer, term in zip(history, terms):
                    buffer.append(term.copy())
            obs = np.concatenate([value for buffer in history for value in buffer]).astype(np.float32)
            action = reference.policy.run(None, {reference.input_name: obs[None]})[0][0]
            target = reference.nominal.copy()
            target[reference.order] += reference.scale*action
            for _ in range(SUBSTEPS):
                q = body.get_dof_positions()[0, order]
                dq = body.get_dof_velocities()[0, order]
                tau = np.clip(reference.kp*(target-q)-reference.kd*dq, *reference.model.actuator_ctrlrange.T)
                body.set_dof_actuation_forces(tau[put][None].astype(np.float32), index)
                world.step(render=False)
            pose = body.get_root_transforms()[0].copy()
            velocity = body.get_root_velocities()[0].copy()
            qx, qy, qz, qw = pose[3:]
            touches = np.linalg.norm(contacts_view.get_contact_force_matrix(.002), axis=-1) > 1
            support = touches[feet_indices].any(axis=0)
            threshold = STAGES[progress]
            support_index = next(i for i, path in enumerate(terrain) if path.endswith("/" + threshold["support"]))
            if pose[0] >= threshold["gate_x"] and support[support_index]:
                dwell = dwell+1 if np.linalg.norm(velocity[:2]) < .15 else 0
                if threshold["directive"] != "brake" or dwell >= 12:
                    progress += 1
                    milestones.append(tick+1)
            else:
                dwell = 0
            tilt = float(1-2*(qx*qx+qy*qy))
            fallen = bool(touches[:, 0].any() or touches[nonfeet].any()
                          or tilt < .73 or pose[2] < ATLAS["start_height"]+.53)
            yaw = math.atan2(2*(qw*qz+qx*qy), 1-2*(qy*qy+qz*qz))
            state = State(tuple(pose[:3]), tuple(velocity[:3]), progress, 0, 0, yaw, fallen)
            trajectory.append(pose.tolist())
            if tick % 100 == 0:
                print(label, tick+1, "position", pose[:3].round(3).tolist(), "contacts", support.tolist(), flush=True)
            if fallen or progress == len(STAGES):
                break
        wall = time.perf_counter()-begin
        result = {"trial": label, "frames": len(trajectory), "gates": milestones, "fall": fallen, "wall_s": wall,
                  "frames_per_s": len(trajectory)/wall, "trajectory": trajectory}
        print(json.dumps({key: value for key, value in result.items() if key != "trajectory"}), flush=True)
        return result

    trials = [trial("MuJoCo commands", replay["commands"]), trial("Isaac feedback controller")]
    args.output.write_text(json.dumps(trials) + "\n")
    temporary.cleanup()


if __name__ == "__main__":
    main()
