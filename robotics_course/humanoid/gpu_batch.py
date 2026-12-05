"""Sample G1 command variants in parallel on the Antioch CUDA GPU."""
from ..artifact_paths import DATA

import argparse
import json
from pathlib import Path
import time

import mujoco_warp as mjw
import numpy as np
import onnx
import onnxruntime as ort
import warp as wp

from .course import Course
from .sim import POLICY, SUBSTEPS


@wp.kernel
def pd_targets(q: wp.array2d(dtype=float), v: wp.array2d(dtype=float),
               target: wp.array2d(dtype=float), q_indices: wp.array(dtype=int),
               v_indices: wp.array(dtype=int), gains_p: wp.array(dtype=float),
               gains_d: wp.array(dtype=float), bounds: wp.array2d(dtype=float),
               controls: wp.array2d(dtype=float)):
    world, joint = wp.tid()
    torque = gains_p[joint]*(target[world,joint]-q[world,q_indices[joint]])-gains_d[joint]*v[world,v_indices[joint]]
    controls[world,joint] = wp.clamp(torque,bounds[joint,0],bounds[joint,1])


def batch_policy():
    graph = onnx.load(POLICY/"exported/policy.onnx")
    for value in [*graph.graph.input,*graph.graph.output]:
        dim = value.type.tensor_type.shape.dim[0]
        dim.ClearField("dim_value")
        dim.dim_param = "batch"
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    return ort.InferenceSession(graph.SerializeToString(),options,providers=["CPUExecutionProvider"])



def initial_population(rng, worlds, frames):
    bounds=np.array([[.62,1.92],[.85,2.45],[-.13,.15],[10.,float(frames)],[-.14,.21]])
    return rng.uniform(bounds[:,0],bounds[:,1],size=(worlds,len(bounds))),bounds


def breed(rng, population, scores, bounds):
    worlds=len(population)
    elites=max(2,worlds//8)
    bank=population[np.argsort(scores)[-elites:][::-1]]
    next_population=population.copy()
    next_population[:elites]=bank
    immigrants=max(1,worlds//4)
    next_population[-immigrants:]=rng.uniform(bounds[:,0],bounds[:,1],size=(immigrants,population.shape[1]))
    children=worlds-elites-immigrants
    if children>0:
        parent_a=bank[rng.integers(0,elites,children)]
        parent_b=bank[rng.integers(0,elites,children)]
        mask=rng.random(parent_a.shape)<.5
        mutated=np.where(mask,parent_a,parent_b)
        amplitude=(bounds[:,1]-bounds[:,0])*rng.choice((.05,.13,.27),size=(children,1),p=(.36,.49,.15))
        mutated+=rng.normal(0,1,mutated.shape)*amplitude
        next_population[elites:elites+children]=np.clip(mutated,*bounds.T)
    return next_population


def generation(sim, d, target, graph, policy, baseline, population, frames):
    worlds=len(population)
    initial_pos, initial_vel, initial_warm, initial_time=baseline
    d.qpos.assign(initial_pos)
    d.qvel.assign(initial_vel)
    d.qacc_warmstart.assign(initial_warm)
    d.time.assign(initial_time)
    speed,gains,lateral,planned,arm_bias=population.T
    history=[np.repeat(np.stack(term)[None],worlds,axis=0).astype(np.float32) for term in sim.history]
    last=np.broadcast_to(sim.last_action,(worlds,sim.model.nu)).copy()
    x_max=initial_pos[:,0].copy()
    alive=np.ones(worlds,dtype=bool)
    commands=[]
    overlay=np.zeros((worlds,sim.model.nu),dtype=np.float32)
    overlay[:,sim.joint_index["left_shoulder_roll_joint"]]=arm_bias
    overlay[:,sim.joint_index["right_shoulder_roll_joint"]]=-arm_bias
    started=time.perf_counter()
    for tick in range(frames):
        pos,vel=d.qpos.numpy(),d.qvel.numpy()
        qw,qx,qy,qz=pos[:,3:7].T
        gravity=-np.array((2*(qx*qz-qy*qw),2*(qy*qz+qx*qw),1-2*(qx*qx+qy*qy))).T
        yaw=np.arctan2(2*(qw*qz+qx*qy),1-2*(qy*qy+qz*qz))
        vx=np.where(tick<planned,speed,.58)
        vy=np.clip(gains*(lateral-pos[:,1])-.4*yaw,-.3,.3)
        cmd=np.column_stack((vx,vy,np.clip(-2.3*yaw,-.28,.28))).astype(np.float32)
        commands.append(np.concatenate((cmd,overlay),axis=1))
        features=(vel[:,3:6]*.2,gravity,cmd,(pos[:,sim.qpos_ids]-sim.nominal)[:,sim.order],
                  vel[:,sim.qvel_ids][:,sim.order]*.05,last)
        for buffer,fresh in zip(history,features):
            buffer[:,:-1]=buffer[:,1:].copy()
            buffer[:,-1]=fresh
        obs=np.concatenate([buffer.reshape(worlds,-1) for buffer in history],axis=1)
        last=policy.run(None,{policy.get_inputs()[0].name:obs})[0]
        next_targets=np.broadcast_to(sim.nominal,(worlds,sim.model.nu)).copy()
        next_targets[:,sim.order]+=sim.scale*last
        target.assign(np.clip(next_targets+overlay,*sim.target_limits.T).astype(np.float32))
        wp.capture_launch(graph)
        alive&=(pos[:,2]>.96)&(-gravity[:,2]>.73)
        x_max=np.where(alive,np.maximum(x_max,pos[:,0]),x_max)
    wp.synchronize()
    wall=time.perf_counter()-started
    pos=d.qpos.numpy()
    if not np.isfinite(pos).all():
        raise RuntimeError("non-finite states in CUDA batch")
    if worlds>1 and np.ptp(pos[:,0])<.00001:
        raise RuntimeError("distinct command candidates produced identical CUDA trajectories")
    upright=1-2*np.sum(pos[:,4:6]**2,axis=1)
    alive&=(pos[:,2]>.96)&(upright>.73)
    scores=np.where(alive,x_max-.35*np.abs(pos[:,1])-.22*(1-upright),-6+x_max)
    result={"worlds":worlds,"control_frames":frames,"wall_s":wall,
            "gpu_physics_steps_per_s":worlds*frames*SUBSTEPS/wall,
            "policy_frames_per_s":worlds*frames/wall,"gpu_survivors":int(alive.sum()),
            "top_score":float(scores.max()),"top_x":float(x_max[scores.argmax()])}
    return result,scores,alive,x_max,commands


def run(sim,worlds,frames,seed,generations):
    rng=np.random.default_rng(seed)
    m=mjw.put_model(sim.model)
    m.opt.deterministic=int(mjw.DeterminismType.ALL)
    d=mjw.put_data(sim.model,sim.data,nworld=worlds,nconmax=104,njmax=256)
    policy=batch_policy()
    target=wp.array(np.broadcast_to(sim.nominal,(worlds,sim.model.nu)).astype(np.float32),ndim=2)
    kernel=[d.qpos,d.qvel,target,wp.array(sim.qpos_ids.astype(np.int32)),
            wp.array(sim.qvel_ids.astype(np.int32)),wp.array(sim.kp.astype(np.float32)),
            wp.array(sim.kd.astype(np.float32)),wp.array(sim.model.actuator_ctrlrange.astype(np.float32),ndim=2),d.ctrl]
    baseline=tuple(arr.numpy().copy() for arr in (d.qpos,d.qvel,d.qacc_warmstart,d.time))
    for _ in range(2):
        wp.launch(pd_targets,dim=(worlds,sim.model.nu),inputs=kernel)
        mjw.step(m,d)
    with wp.ScopedCapture() as capture:
        for _ in range(SUBSTEPS):
            wp.launch(pd_targets,dim=(worlds,sim.model.nu),inputs=kernel)
            mjw.step(m,d)
    wp.synchronize()
    checkpoint=sim.snapshot()
    population,bounds=initial_population(rng,worlds,frames)
    stats=[]
    for index in range(generations):
        result,scores,alive,x_max,commands=generation(sim,d,target,capture.graph,policy,baseline,population,frames)
        result["generation"]=index+1
        candidates=np.argsort(scores)[-min(8,worlds):]
        winners=[]
        for worker in candidates[::-1]:
            if not alive[worker]:
                continue
            sim.restore(checkpoint)
            for frame in commands:
                state=sim.step(frame[worker])
                if state.fallen or state.stage==4:
                    break
            winners.append({"worker":int(worker),"gpu_x":float(x_max[worker]),
                            "cpu_x":float(state.xyz[0]),"cpu_gate":state.stage,"cpu_fell":state.fallen,
                            "genome":population[worker].tolist()})
        sim.restore(checkpoint)
        result["cpu_verified_candidates"]=winners
        stats.append(result)
        print(json.dumps(result),flush=True)
        if index+1<generations:
            population=breed(rng,population,scores,bounds)
    return stats

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worlds",type=int,nargs="+",default=[32,128,512])
    parser.add_argument("--frames",type=int,default=64)
    parser.add_argument("--generations",type=int,default=1)
    parser.add_argument("--output",type=Path,default=Path("/tmp/g1-gpu-batch.json"))
    args = parser.parse_args()
    if args.frames < 10 or min(args.worlds)<2 or args.generations<1:
        parser.error("use at least two worlds, ten frames and one generation")
    wp.init()
    device = wp.get_device("cuda:0")
    print(f"Sampling on {device.name}",flush=True)
    sim = Course(long_approach=True)
    replay = json.loads((DATA / "fast_balance.json").read_text())
    for command in replay["commands"][:80]:
        sim.step(command)
    results=[]
    with wp.ScopedDevice(device):
        for worlds in args.worlds:
            results.extend(run(sim,worlds,args.frames,12,args.generations))
    args.output.write_text(json.dumps(results,indent=2)+"\n")


if __name__ == "__main__":
    main()
