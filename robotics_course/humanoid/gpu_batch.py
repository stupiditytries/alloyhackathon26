"""Sample G1 command variants in parallel on the Antioch CUDA GPU."""
from ..artifact_paths import DATA

import argparse
import hashlib
import json
from pathlib import Path
import time

import mujoco_warp as mjw
import numpy as np
import onnx
import onnxruntime as ort
import warp as wp

from .course import Course
from .hard.course import ATLAS as HARD_ATLAS, STAGES as HARD_STAGES, Gauntlet
from .hard.run import verify as verify_hard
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


@wp.kernel
def sweeper_pd(q: wp.array2d(dtype=float), v: wp.array2d(dtype=float),
               clock: wp.array(dtype=float), q_indices: wp.array(dtype=int),
               v_indices: wp.array(dtype=int), periods: wp.array(dtype=float),
               phases: wp.array(dtype=float), forces: wp.array2d(dtype=float)):
    world, pole = wp.tid()
    sign = 1.0 if pole == 0 else -1.0
    target = sign*(0.45+0.64*wp.sin(6.283185307179586*clock[world]/periods[pole]+phases[pole]))
    forces[world,v_indices[pole]] = wp.clamp(70.0*(target-q[world,q_indices[pole]])
                                           -6.0*v[world,v_indices[pole]],-72.0,72.0)


@wp.kernel
def punch_ram_pd(q: wp.array2d(dtype=float), v: wp.array2d(dtype=float),
                 clock: wp.array(dtype=float), q_indices: wp.array(dtype=int),
                 v_indices: wp.array(dtype=int), periods: wp.array(dtype=float),
                 phases: wp.array(dtype=float), strokes: wp.array(dtype=float),
                 forces: wp.array2d(dtype=float)):
    world, ram = wp.tid()
    wave = 0.5 * (1.0 + wp.sin(6.283185307179586 * clock[world] / periods[ram] + phases[ram]))
    target = strokes[ram] * wave * wave * wave
    forces[world, v_indices[ram]] = wp.clamp(420.0 * (target - q[world, q_indices[ram]])
                                             - 28.0 * v[world, v_indices[ram]], -260.0, 260.0)


@wp.kernel
def mark_contacts(geom: wp.array(dtype=wp.vec2i), worlds: wp.array(dtype=int),
                  count: wp.array(dtype=int), robot: wp.array(dtype=int),
                  feet: wp.array(dtype=int), mask: wp.array(dtype=int), pit: int,
                  supports: wp.array(dtype=int), falls: wp.array(dtype=int),
                  track_feet: bool, foot_supports: wp.array2d(dtype=int)):
    i = wp.tid()
    if i < count[0]:
        pair = geom[i]
        a = pair[0]
        b = pair[1]
        if robot[a] != 0:
            a = pair[1]
            b = pair[0]
        if robot[b] != 0:
            world = worlds[i]
            if a == pit or (mask[a] != 0 and feet[b] == 0):
                wp.atomic_or(falls,world,1)
            elif mask[a] != 0:
                wp.atomic_or(supports,world,mask[a])
                if track_feet:
                    wp.atomic_or(foot_supports,world,feet[b]-1,mask[a])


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


def batch_history(sim,worlds):
    return ([np.repeat(np.stack(term)[None],worlds,axis=0).astype(np.float32) for term in sim.history],
            np.broadcast_to(sim.last_action,(worlds,sim.model.nu)).copy())


def policy_targets(sim, policy, pos, vel, cmd, history, last):
    qw,qx,qy,qz=pos[:,3:7].T
    gravity=-np.array((2*(qx*qz-qy*qw),2*(qy*qz+qx*qw),1-2*(qx*qx+qy*qy))).T
    features=(vel[:,3:6]*.2,gravity,cmd,(pos[:,sim.qpos_ids]-sim.nominal)[:,sim.order],
              vel[:,sim.qvel_ids][:,sim.order]*.05,last)
    for buffer,fresh in zip(history,features):
        buffer[:,:-1]=buffer[:,1:].copy()
        buffer[:,-1]=fresh
    obs=np.concatenate([buffer.reshape(len(pos),-1) for buffer in history],axis=1)
    action=policy.run(None,{policy.get_inputs()[0].name:obs})[0]
    targets=np.broadcast_to(sim.nominal,(len(pos),sim.model.nu)).copy()
    targets[:,sim.order]+=sim.scale*action
    return targets,gravity,action


def contact_gates(sim, d, probe, pos, alive, stage, dwell):
    supports,falls=probe()
    upright=1-2*np.sum(pos[:,4:6]**2,axis=1)
    finished=stage==len(HARD_STAGES)
    alive&=finished|((pos[:,2]>=.73)&(upright>=.68)&~falls)
    target_stage=np.minimum(stage,len(HARD_STAGES)-1)
    x=np.array([goal["gate_x"] for goal in HARD_STAGES])
    mask=np.array(sim.stage_mask)
    landed=(~finished)&(pos[:,0]>=x[target_stage])&((supports&mask[target_stage])!=0)&alive
    finish=(stage==len(HARD_STAGES)-1)
    if finish.any():
        slow=np.linalg.norm(d.qvel.numpy()[:,:2],axis=1)<.17
        dwell[:]=np.where(finish&landed&slow,dwell+1,0)
        landed&=~finish|(dwell>=12)
    stage+=landed
    return supports,landed


def update_ranked_motion(x_max, terminal_y, pos, was_terminal, alive):
    """Record terminal position once and only advance the x peak while alive."""
    ongoing=~was_terminal
    np.copyto(terminal_y,pos[:,1],where=ongoing)
    np.maximum(x_max,pos[:,0],out=x_max,where=ongoing&alive)


def padded_shards(population, worlds):
    """Pad only the final GPU launch while retaining the actual candidate count."""
    for start in range(0,len(population),worlds):
        candidates=population[start:start+worlds]
        count=len(candidates)
        if count<worlds:
            candidates=np.concatenate((candidates,np.repeat(candidates[-1:],worlds-count,axis=0)),axis=0)
        yield start,count,candidates


def generation(sim, d, target, launch, policy, baseline, population, frames, probe=None, native_seed=None):
    worlds=len(population)
    initial_pos, initial_vel, initial_warm, initial_time=baseline
    d.qpos.assign(initial_pos)
    d.qvel.assign(initial_vel)
    d.qacc_warmstart.assign(initial_warm)
    d.time.assign(initial_time)
    speed,gains,lateral,planned,arm_bias=population[:,:5].T
    history,last=batch_history(sim,worlds)
    if native_seed is not None:
        initial_history,initial_action,initial_stage,initial_dwell=native_seed
        history=[item.copy() for item in initial_history]
        last=initial_action.copy()
    x_max=initial_pos[:,0].copy()
    terminal_y=initial_pos[:,1].copy()
    alive=np.ones(worlds,dtype=bool)
    finished=np.zeros(worlds,dtype=bool)
    commands=[]
    overlay=np.zeros((worlds,sim.model.nu),dtype=np.float32)
    overlay[:,sim.joint_index["left_shoulder_roll_joint"]]=arm_bias
    overlay[:,sim.joint_index["right_shoulder_roll_joint"]]=-arm_bias
    if probe:
        stage=np.full(worlds,sim.stage,dtype=np.int32)
        goals=np.array([goal["target_y"] for goal in HARD_STAGES])
        dwell=np.full(worlds, sim.dwell)
        if native_seed is not None:
            stage=initial_stage.copy()
            dwell=initial_dwell.copy()
        best_stage=stage.copy()
        knots=population[:,5:].reshape(worlds,4,sim.model.nu)
        arm_overlay=overlay.copy()
        if native_seed is not None:
            replay_lengths=np.zeros(worlds,dtype=np.int32)
            end_pos=initial_pos.copy()
            end_vel=initial_vel.copy()
            contact_history=[]
            gate_history=[]
    started=time.perf_counter()
    for tick in range(frames):
        was_terminal=finished|~alive
        pos,vel=d.qpos.numpy(),d.qvel.numpy()
        qw,qx,qy,qz=pos[:,3:7].T
        yaw=np.arctan2(2*(qw*qz+qx*qy),1-2*(qy*qy+qz*qz))
        vx=np.where(tick<planned,speed,.58)
        goal_y = lateral
        if probe:
            goal_y = goals[np.minimum(stage,len(goals)-1)]+lateral
            phase=min(2.999,tick*3/max(1,frames-1))
            lo=int(phase)
            overlay[:]=arm_overlay+knots[:,lo]*(1-(phase-lo))+knots[:,lo+1]*(phase-lo)
            np.clip(overlay,-sim.overlay_limit,sim.overlay_limit,out=overlay)
        vy=np.clip(gains*(goal_y-pos[:,1])-.4*yaw,-.3,.3)
        cmd=np.column_stack((vx,vy,np.clip(-2.3*yaw,-.28,.28))).astype(np.float32)
        commands.append(np.concatenate((cmd,overlay),axis=1))
        next_targets,gravity,last=policy_targets(sim,policy,pos,vel,cmd,history,last)
        target.assign(np.clip(next_targets+overlay,*sim.target_limits.T).astype(np.float32))
        launch()
        if probe:
            pos=d.qpos.numpy()
            supports,landed=contact_gates(sim,d,probe,pos,alive,stage,dwell)
            best_stage=np.maximum(stage,best_stage)
            finished=stage==len(goals)
            if native_seed is not None:
                contact_history.append(supports.copy())
                gate_history.append(landed.copy())
                terminal=finished|~alive
                update=replay_lengths==0
                end_pos[update]=pos[update]
                end_vel[update]=d.qvel.numpy()[update]
                replay_lengths[update&terminal]=tick+1
        else:
            alive&=(pos[:,2]>.96)&(-gravity[:,2]>.73)
        update_ranked_motion(x_max,terminal_y,pos,was_terminal,alive)
        if probe and (finished|~alive).all():
            break
    wp.synchronize()
    wall=time.perf_counter()-started
    pos=d.qpos.numpy()
    if pos.shape!=(worlds,sim.model.nq) or not np.isfinite(pos).all():
        raise RuntimeError("invalid position array in Warp batch")
    upright=1-2*np.sum(pos[:,4:6]**2,axis=1)
    if probe:
        target_y=goals[np.minimum(stage,len(goals)-1)]
        scores=100*best_stage+x_max-.8*np.abs(terminal_y-target_y)-2*~alive
    else:
        alive&=(pos[:,2]>.96)&(upright>.73)
        scores=np.where(alive,x_max-.35*np.abs(pos[:,1])-.22*(1-upright),-6+x_max)
    evaluated=len(commands)
    trajectory=None
    if native_seed is not None:
        replay_lengths[replay_lengths==0]=evaluated
        trajectory=(replay_lengths,end_pos,end_vel,np.stack(contact_history),np.stack(gate_history))
    result={"worlds":worlds,"control_frames":evaluated,"horizon_frames":frames,"wall_s":wall,
            "gpu_physics_steps_per_s":worlds*evaluated*SUBSTEPS/wall,
            "policy_frames_per_s":worlds*evaluated/wall,"gpu_survivors":int(alive.sum()),
            "top_score":float(scores.max()),"top_x":float(x_max[scores.argmax()])}
    return result,scores,alive,x_max,commands,best_stage if probe else None,trajectory


def build_execution(sim, worlds, hard, *, track_contacts=False, track_feet=False, load_stock=True):
    m=mjw.put_model(sim.model)
    if hasattr(mjw, "DeterminismType"):
        m.opt.deterministic=int(mjw.DeterminismType.ALL)
    d=mjw.put_data(sim.model,sim.data,nworld=worlds,nconmax=128,njmax=384)
    policy=batch_policy() if load_stock else None
    target=wp.array(np.broadcast_to(sim.nominal,(worlds,sim.model.nu)).astype(np.float32),ndim=2)
    kernel=[d.qpos,d.qvel,target,wp.array(sim.qpos_ids.astype(np.int32)),
            wp.array(sim.qvel_ids.astype(np.int32)),wp.array(sim.kp.astype(np.float32)),
            wp.array(sim.kd.astype(np.float32)),wp.array(sim.model.actuator_ctrlrange.astype(np.float32),ndim=2),d.ctrl]
    pole_args=None
    ram_args=None
    probe=None
    if hard:
        poles=HARD_ATLAS["poles"]
        pole_args=[d.qpos,d.qvel,d.time,wp.array(sim.pole_q.astype(np.int32)),
                   wp.array(sim.pole_v.astype(np.int32)),
                   wp.array(np.array([pole["period"] for pole in poles],dtype=np.float32)),
                   wp.array(np.array([pole["phase"] for pole in poles],dtype=np.float32)),d.qfrc_applied]
        if getattr(sim, "punch_wall", False) and getattr(sim, "rams", ()):
            rams = HARD_ATLAS["punch_wall"]["rams"]
            ram_args = [d.qpos, d.qvel, d.time, wp.array(sim.ram_q.astype(np.int32)),
                        wp.array(sim.ram_v.astype(np.int32)),
                        wp.array(np.array([r["period"] for r in rams], dtype=np.float32)),
                        wp.array(np.array([r["phase"] for r in rams], dtype=np.float32)),
                        wp.array(np.array([r["stroke"] for r in rams], dtype=np.float32)),
                        d.qfrc_applied]
    if hard or track_contacts or track_feet:
        robot=wp.array(np.isin(sim.model.geom_bodyid,list(sim.robot_bodies)).astype(np.int32))
        feet=np.isin(sim.model.geom_bodyid,list(sim.foot_bodies)).astype(np.int32)
        if track_feet:
            for side, name in enumerate(("left", "right"), 1):
                body = sim.model.body(f"{name}_ankle_roll_link").id
                feet[sim.model.geom_bodyid == body] = side
        mask=np.zeros(sim.model.ngeom,dtype=np.int32)
        for geom, bit in sim.supports.items():
            mask[geom]=1<<bit
        supports,falls=wp.zeros(worlds,dtype=int),wp.zeros(worlds,dtype=int)
        foot_supports = wp.zeros((worlds if track_feet else 1, 2), dtype=int)
        probe_args=[d.contact.geom,d.contact.worldid,d.nacon,robot,wp.array(feet),wp.array(mask),
                    sim.pit,supports,falls,track_feet,foot_supports]

        def probe():
            supports.zero_()
            falls.zero_()
            if track_feet:
                foot_supports.zero_()
            wp.launch(mark_contacts,dim=d.naconmax,inputs=probe_args)
            result = (supports.numpy(),falls.numpy().astype(bool))
            return (*result, foot_supports.numpy()) if track_feet else result

    def substep():
        if pole_args:
            wp.launch(sweeper_pd,dim=(worlds,len(HARD_ATLAS["poles"])),inputs=pole_args)
        if ram_args:
            wp.launch(punch_ram_pd,dim=(worlds,len(HARD_ATLAS["punch_wall"]["rams"])),inputs=ram_args)
        wp.launch(pd_targets,dim=(worlds,sim.model.nu),inputs=kernel)
        mjw.step(m,d)

    baseline=tuple(arr.numpy().copy() for arr in (d.qpos,d.qvel,d.qacc_warmstart,d.time))
    for _ in range(2):
        substep()
    if probe:
        mjw.forward(m,d)
        probe()
    def control_step():
        for _ in range(SUBSTEPS):
            substep()
        if probe:
            mjw.forward(m,d)
    if wp.get_device().is_cuda:
        with wp.ScopedCapture() as capture:
            control_step()

        def launch():
            wp.capture_launch(capture.graph)
        # CUDA graph nodes hold device pointers. Keep the original launch
        # operands and the MuJoCo model's mesh owners alive through replay.
        launch.graph_inputs = (m, kernel, pole_args, ram_args)
    else:
        launch=control_step
    wp.synchronize()
    return d,target,launch,policy,baseline,probe


def replay_warp(sim, execution, commands):
    """Roll a fixed tape from the reset state using only Warp dynamics."""
    d,target,launch,policy,initial,probe=execution
    for field,value in zip((d.qpos,d.qvel,d.qacc_warmstart,d.time),initial):
        field.assign(value)
    worlds=len(initial[0])
    history,last=batch_history(sim,worlds)
    stage=np.zeros(worlds,dtype=np.int32)
    dwell=np.zeros(worlds,dtype=np.int32)
    alive=np.ones(worlds,dtype=bool)
    gates=[]
    contacts=[]
    terminal=[]
    for tick,command in enumerate(commands,1):
        values=np.asarray(command,dtype=np.float64)
        head=np.broadcast_to(values[:3],(worlds,3))
        desired,_,last=policy_targets(sim,policy,d.qpos.numpy(),d.qvel.numpy(),head,history,last)
        overlay=values[3:]
        if len(overlay)==sim.model.nu:
            desired+=np.clip(overlay,-sim.overlay_limit,sim.overlay_limit)
        elif len(overlay)==2*sim.model.nu:
            reference,weight=np.split(overlay,2)
            desired+=np.clip(weight,0,1)*np.clip(reference-desired,-sim.overlay_limit,sim.overlay_limit)
        elif len(overlay):
            raise ValueError(f"invalid Warp command at frame {tick}")
        if len(overlay):
            desired=np.clip(desired,*sim.target_limits.T)
        target.assign(desired.astype(np.float32))
        launch()
        pos=d.qpos.numpy()
        supports,landed=contact_gates(sim,d,probe,pos,alive,stage,dwell)
        if landed[0]:
            gates.append(tick)
        contacts.append(int(supports[0]))
        if not alive[0] or stage[0]==len(HARD_STAGES):
            terminal.append(tick)
            break
    final=tuple(field.numpy().copy() for field in (d.qpos,d.qvel,d.qacc_warmstart,d.time))
    result={"control_frames":len(contacts),"contact_masks":contacts,
            "gate_frames":gates,"gate":int(stage[0]),"fell":not bool(alive[0]),
            "finished":bool(stage[0]==len(HARD_STAGES)),"terminal_frame":terminal[0] if terminal else None,
            "pelvis_xyz":final[0][0,:3].tolist(),"velocity_xyz":final[1][0,:3].tolist()}
    return result,final,history,last,stage,dwell


def verify_warp(sim, worlds, commands):
    """Build separate Warp execution buffers and compare fixed-tape results."""
    first=build_execution(sim,worlds,True)
    result,state,*_=replay_warp(sim,first,commands)
    second=build_execution(sim,worlds,True)
    other,repeated,*_=replay_warp(sim,second,commands)
    qpos_error=float(np.max(np.abs(state[0]-repeated[0])))
    qvel_error=float(np.max(np.abs(state[1]-repeated[1])))
    events_agree=all(result[key]==other[key] for key in
                     ("gate_frames","contact_masks","fell","finished","terminal_frame"))
    return {**result,"second_gate_frames":other["gate_frames"],"second_fell":other["fell"],
            "max_qpos_error":qpos_error,"max_qvel_error":qvel_error,
            "repeat_accepted":events_agree and qpos_error<=1e-4 and qvel_error<=1e-3}


def run(sim,worlds,frames,seed,generations,logical_population,prefix=None,journal=None,
        canonical=False,expected_seed_stage=None):
    rng=np.random.default_rng(seed)
    execution=build_execution(sim,worlds,prefix is not None)
    d,target,launch,policy,baseline,probe=execution
    checkpoint=sim.snapshot() if not canonical else None
    native_seed=None
    prefix_result=None
    if canonical:
        prefix_result,baseline,history,last,stage,dwell=replay_warp(sim,execution,prefix)
        if prefix_result["fell"] or (expected_seed_stage is not None and prefix_result["gate"]!=expected_seed_stage):
            raise ValueError(f"prefix rejected on Warp at {prefix_result['control_frames']} frames: "
                             f"gates {prefix_result['gate_frames']}, fell={prefix_result['fell']}, "
                             f"expected stage {expected_seed_stage}")
        # Branch the same physical parent in every world, with its own policy history.
        def clone(array):
            return np.repeat(array[:1],worlds,axis=0)
        baseline=tuple(clone(array) for array in baseline)
        native_seed=([clone(item) for item in history],clone(last),clone(stage),clone(dwell))
        print(json.dumps({k:v for k,v in prefix_result.items() if k!="contact_masks"}),flush=True)
    population,bounds=initial_population(rng,logical_population,frames)
    if probe:
        # Four smooth pose controls per joint; adjacent knots share noise.
        residuals=rng.normal(0.,.075,(logical_population,4,sim.model.nu))
        residuals[:,1:]+=.65*residuals[:,:-1]
        population=np.concatenate((population,residuals.reshape(logical_population,-1)),axis=1)
        bounds=np.concatenate((bounds,np.tile([-.32,.32],(4*sim.model.nu,1))),axis=0)
    stats=[]
    for index in range(generations):
        scores=np.empty(logical_population)
        best=[]
        batches=[]
        for start,count,shard in padded_shards(population,worlds):
            result,ranked,alive,x_max,commands,gates,trajectory=generation(
                sim,d,target,launch,policy,baseline,shard,frames,probe,native_seed)
            scores[start:start+count]=ranked[:count]
            result["gpu_survivors"]=int(alive[:count].sum())
            result["gpu_falls"]=count-result["gpu_survivors"]
            result["gpu_finishes"]=int(np.count_nonzero(gates[:count]==len(HARD_STAGES))) if gates is not None else None
            if gates is not None:
                result["gpu_gate_counts"]=np.bincount(gates[:count],minlength=len(HARD_STAGES)+1).tolist()
            result["candidate_control_frames"]=count*result["control_frames"]
            batches.append(result)
            for worker in np.argsort(ranked[:count])[-min(8,count):]:
                if not probe and not alive[worker]:
                    continue
                expected=None
                length=len(commands)
                if trajectory is not None:
                    lengths,qpos,qvel,contacts,gates_hit=trajectory
                    length=int(lengths[worker])
                    expected=(qpos[worker],qvel[worker],contacts[:length,worker].tolist(),
                              (np.flatnonzero(gates_hit[:length,worker])+len(prefix)+1).tolist())
                best.append((float(ranked[worker]),start+int(worker),float(x_max[worker]),
                             int(gates[worker]) if gates is not None else None,
                             bool(alive[worker]),[cmd[worker].tolist() for cmd in commands[:length]],expected))
            best=sorted(best,key=lambda candidate:candidate[0],reverse=True)[:8]
            progress=json.dumps({"generation":index+1,"candidates_done":start+count,
                                 "population":logical_population,"shard":result,
                                 "gpu_stage":int(gates[:count].max()) if gates is not None else None})
            if journal is not None:
                with journal.open("a",encoding="utf-8") as stream:
                    stream.write(progress+"\n")
            print(progress,flush=True)
        winners=[]
        for _,worker,gpu_x,gpu_stage,gpu_alive,commands,expected in best[:1] if canonical else best:
            if canonical:
                tape=prefix+commands
                fresh=build_execution(sim,worlds,True)
                replayed,final,*_=replay_warp(sim,fresh,tape)
                exp_qpos,exp_qvel,exp_contacts,exp_gates=expected
                qpos_error=float(np.max(np.abs(final[0][0]-exp_qpos)))
                qvel_error=float(np.max(np.abs(final[1][0]-exp_qvel)))
                event_match=(replayed["gate_frames"]==prefix_result["gate_frames"]+exp_gates and
                             replayed["contact_masks"]==prefix_result["contact_masks"]+exp_contacts and
                             replayed["fell"]!=gpu_alive)
                winners.append({"worker":worker,"gpu_gate":gpu_stage,"gpu_x":gpu_x,
                                "warp_replay":{k:v for k,v in replayed.items() if k!="contact_masks"},
                                "qpos_error":qpos_error,"qvel_error":qvel_error,
                                "replay_accepted":event_match and qpos_error<=1e-4 and qvel_error<=1e-3,
                                "commands":tape,"genome":population[worker].tolist()})
                continue
            sim.restore(checkpoint)
            accepted=[]
            for command in commands:
                state=sim.step(command)
                if state.fallen:
                    break
                accepted.append(command)
                if state.stage==(len(HARD_STAGES) if probe else 4):
                    break
            candidate={"worker":worker,"gpu_x":gpu_x,"gpu_gate":gpu_stage,"gpu_survived":gpu_alive,
                            "cpu_x":float(state.xyz[0]),"cpu_gate":state.stage,"cpu_fell":state.fallen,
                            "cpu_valid_control_frames":len(accepted),
                            "genome":population[worker].tolist()}
            if probe:
                tape=prefix+accepted
                gates,digest=verify_hard(sim,tape)
                candidate.update(cpu_gate_frames=gates,final_state_sha256=digest,commands=tape)
            winners.append(candidate)
        if not canonical:
            sim.restore(checkpoint)
        wall=sum(batch["wall_s"] for batch in batches)
        evaluated=sum(batch["candidate_control_frames"] for batch in batches)
        result={**batches[0],"generation":index+1,"population":logical_population,
                "genome_dimensions":population.shape[1],"shards":len(batches),
                "physical_world_evaluations":worlds*len(batches),
                "wall_s":wall,"candidate_control_frames":evaluated,
                "gpu_physics_steps_per_s":evaluated*SUBSTEPS/wall,"policy_frames_per_s":evaluated/wall,
                "gpu_survivors":sum(batch["gpu_survivors"] for batch in batches),
                "gpu_falls":sum(batch["gpu_falls"] for batch in batches),
                "gpu_finishes":sum(batch["gpu_finishes"] for batch in batches) if probe else None,
                "top_score":float(scores.max()),"top_x":best[0][2] if best else None}
        if probe:
            result["gpu_gate_counts"]=np.sum([batch["gpu_gate_counts"] for batch in batches],axis=0).tolist()
            result["prefix_frames"]=len(prefix)
            result["prefix_sha256"]=hashlib.sha256(json.dumps(prefix,separators=(",",":")).encode()).hexdigest()
            result["prefix_backend"]="warp_from_reset" if canonical else "mujoco_cpu"
        verdict_key="warp_verified_candidates" if canonical else "cpu_verified_candidates"
        result[verdict_key]=winners
        stats.append(result)
        print(json.dumps({**result,verdict_key:[{k:v for k,v in candidate.items()
                         if k not in {"commands","genome"}} for candidate in winners]}),flush=True)
        if index+1<generations:
            population=breed(rng,population,scores,bounds)
    return stats

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worlds",type=int,nargs="+",default=[32,128,512])
    parser.add_argument("--frames",type=int,default=64)
    parser.add_argument("--generations",type=int,default=1)
    parser.add_argument("--population",type=int,help="Logical generation size across GPU shards.")
    parser.add_argument("--hard",action="store_true",help="Use the full Gauntlet geometry.")
    parser.add_argument("--prefix",type=Path,default=DATA/"portfolio_reset_search.json")
    parser.add_argument("--start-frame",type=int,default=382)
    parser.add_argument("--output",type=Path,default=Path("/tmp/g1-gpu-batch.json"))
    parser.add_argument("--journal",type=Path,help="Append a progress record after every completed GPU shard.")
    parser.add_argument("--verify-warp",type=Path,help="Replay this command tape twice on Warp from reset.")
    parser.add_argument("--warp-native",action="store_true",
                        help="Use only Warp dynamics to build parents, rank candidates and replay the winner.")
    parser.add_argument("--device",default="cuda:0",help="Warp backend. Use cpu only for local validation.")
    args = parser.parse_args()
    if args.frames < 10 or min(args.worlds)<2 or args.generations<1 or (
            args.population is not None and args.population<2):
        parser.error("use at least two worlds, ten frames and one generation")
    if args.warp_native and not args.hard:
        parser.error("--warp-native requires --hard")
    wp.init()
    device = wp.get_device(args.device)
    print(f"Sampling on {device.name}",flush=True)
    if args.verify_warp:
        tape=json.loads(args.verify_warp.read_text())
        sim=Gauntlet(runup=tape.get("runup",False),parked_poles=tape.get("parked_poles",False))
        with wp.ScopedDevice(device):
            summary=verify_warp(sim,args.worlds[0],tape["commands"])
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(summary,indent=2)+"\n")
        print(json.dumps({k:v for k,v in summary.items() if k!="contact_masks"}),flush=True)
        if not summary["repeat_accepted"]:
            raise RuntimeError("two independent Warp replays disagree")
        return
    prefix=None
    expected_seed_stage=None
    if args.hard:
        replay=json.loads(args.prefix.read_text())
        sim=Gauntlet(runup=replay.get("runup",False),parked_poles=replay.get("parked_poles",False))
        if not 0<=args.start_frame<=len(replay["commands"]):
            parser.error("--start-frame must be inside the replay")
        prefix=replay["commands"][:args.start_frame]
        seed_commands=prefix
        if args.warp_native and "milestones" in replay:
            expected_seed_stage=sum(frame<=args.start_frame for frame in replay["milestones"])
    else:
        sim=Course(long_approach=True)
        seed_commands=json.loads((DATA/"fast_balance.json").read_text())["commands"][:80]
    if not args.warp_native:
        for command in seed_commands:
            sim.step(command)
    results=[]
    if args.journal is not None:
        args.journal.parent.mkdir(parents=True,exist_ok=True)
    with wp.ScopedDevice(device):
        for worlds in args.worlds:
            results.extend(run(sim,worlds,args.frames,12,args.generations,args.population or worlds,
                               prefix,args.journal,args.warp_native,expected_seed_stage))
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(json.dumps(results,indent=2)+"\n")


if __name__ == "__main__":
    main()
