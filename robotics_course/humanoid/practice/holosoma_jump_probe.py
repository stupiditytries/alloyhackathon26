"""Opt-in comparison of stock walking and Holosoma tracking a jump reference."""
import argparse
from collections import deque
import hashlib
import json
from pathlib import Path

import mujoco as mj
import numpy as np
import onnxruntime as ort

from ..jump import JumpCourse, digest
from ..sim import DT
from .course import PracticeCourse
from .policy_sampler import candidates, heading, landing_commands
from .warp_run import replay_practice, run_practice

WEIGHTS_URL = ('https://github.com/amazon-far/holosoma/releases/download/'
               'holosoma-tracker-v1.0/holosoma_local_fastsac.onnx')
WEIGHTS_SHA256 = '60da9bc2a20e8f3c3f561b7a3e8c36d4e1aaf21b725a3409b9d52b6e416a0aee'


def run(checkpoint, reference, output):
    with checkpoint.open('rb') as weights_file:
        weights_sha256 = hashlib.file_digest(weights_file, 'sha256').hexdigest()
    if weights_sha256 != WEIGHTS_SHA256:
        raise ValueError(f'Holosoma weights SHA-256 mismatch: {weights_sha256}')
    source = json.loads(reference.read_text())
    motion = JumpCourse(source['kicker_rise'], source['mat_height'])
    motion.reset()
    takeoff = source['takeoff'][0]
    positions = []
    for tick, command in enumerate(source['commands'], 1):
        motion.step(command)
        if takeoff-16 <= tick <= takeoff+30:
            positions.append(motion.data.qpos.copy())
    if digest(motion.snapshot()) != source['final_state_sha256'] or len(positions) != 47:
        raise ValueError('Archived jump failed verification or lacks the full reference window')
    positions = np.array(positions)

    course = PracticeCourse('tilted', 0., tile_gap=.03)
    goals, speeds, _, _ = candidates(course, 57, 2, .18)
    goals = np.repeat(goals[2:3], 3, axis=0)
    speeds = np.repeat(speeds[2:3], 3, axis=0)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    session = ort.InferenceSession(str(checkpoint), options,
                                   providers=['CPUExecutionProvider'])
    meta = session.get_modelmeta().custom_metadata_map
    groups = json.loads(meta['holosoma_tracker_observation_layout'])
    if (meta['holosoma_tracker_history_initialization'] != 'repeat_first'
            or meta['holosoma_tracker_anchor_body'] != 'pelvis'
            or float(meta['holosoma_tracker_control_rate_hz']) != round(1/DT)
            or tuple(group['name'] for group in groups) != ('actor_obs', 'actor_targets')):
        raise ValueError('Unsupported Holosoma observation contract')
    motor_order = np.array([course.joint_index[name] for name in json.loads(meta['dof_names'])])
    ref_motor_order = np.array([motion.joint_index[name] for name in json.loads(meta['dof_names'])])
    ref = positions[:, motion.qpos_ids[ref_motor_order]]
    ref_vel = np.diff(ref, append=ref[-1:], axis=0)/DT
    ref_yaw = heading(positions[:, 3:7])
    default = np.array(json.loads(meta['default_joint_pos']))
    scale = np.array(json.loads(meta['action_scale']))
    observation_clip = float(meta['holosoma_tracker_observation_clip'])
    action_clip = float(meta['holosoma_tracker_action_clip'])
    history = [[deque(maxlen=groups[0]['history_length']) for _ in groups[0]['terms']]
               for _ in range(3)]
    last_action = np.zeros((3, 29))
    starts = [-1, -1, -1]
    start_x = [0., .91, .99]
    weights = [0., .24, .38]
    active_contacts = [[] for _ in weights]
    traces = []

    def controller(obs, speeds, frame):
        q, v = obs['qpos'], obs['qvel']
        velocity, _, _, _ = landing_commands(obs, goals, speeds)
        command = np.column_stack((velocity, np.zeros((len(velocity), 2*course.model.nu))))
        live = obs['alive'] & ~obs['finished']
        for row in np.flatnonzero(live):
            if 0.98 <= q[row, 0] <= 1.75:
                active_contacts[row].append((frame, int(obs['support'][row]), float(q[row, 0]),
                                             float(q[row, 2]), float(v[row, 2])))
            if not weights[row]:
                continue
            pos = q[row, course.qpos_ids[motor_order]]
            vel = v[row, course.qvel_ids[motor_order]]
            quat = np.asarray(q[row, 3:7], dtype=np.float64)
            rmat = np.empty(9)
            mj.mju_quat2Mat(rmat, quat)
            for buffer, term in zip(history[row], (-rmat[6:9], v[row, 3:6], pos-default, vel,
                                                    last_action[row])):
                if not buffer:
                    buffer.extend([term.copy()]*buffer.maxlen)
                else:
                    buffer.append(term.copy())
            if starts[row] < 0 and q[row, 0] >= start_x[row]:
                starts[row] = frame
            if starts[row] < 0 or frame-starts[row] >= 38:
                continue
            age = frame-starts[row]
            values = [np.ravel(buffer) for buffer in history[row]]
            # Align the reference heading to the live pelvis while keeping its pitch and roll.
            goal_heading = heading(quat)
            for term in groups[1]['terms']:
                key = term['kind']
                indices = np.minimum(len(ref)-1, age+np.array(term.get('frames', [0])))
                if key == 'ref_joint_pos':
                    value = ref[indices].ravel()
                elif key == 'ref_joint_vel':
                    value = ref_vel[indices].ravel()
                elif key == 'ref_anchor_ori_6d':
                    value = []
                    for i in indices:
                        a = (goal_heading - ref_yaw[i])/2
                        aligned = np.empty(4)
                        rotation = np.empty(9)
                        mj.mju_mulQuat(aligned, np.array([np.cos(a), 0, 0, np.sin(a)]),
                                       positions[i, 3:7])
                        mj.mju_quat2Mat(rotation, aligned)
                        value.extend((rmat.reshape(3,3).T @ rotation.reshape(3,3))[:, :2].ravel())
                elif key == 'constant':
                    value = term['value']
                elif key == 'zeros':
                    value = np.zeros(term['dim'])
                else:
                    raise ValueError(f'Unsupported Holosoma target term {key}')
                values.append(np.asarray(value)*term['scale'])
            obs_vector = np.clip(np.concatenate(values).astype(np.float32),
                                 -observation_clip, observation_clip)[None]
            raw = session.run(['actions'], {'obs': obs_vector})[0][0]
            last_action[row] = np.clip(raw, -action_clip, action_clip)
            command[row, 3+motor_order] = default + scale*last_action[row]
            command[row, 3+course.model.nu:] = weights[row]*min(1., (age+1)/7, (38-age)/8)
        traces.append(command.copy())
        return command

    print('Starting Holosoma reset-origin Warp CPU matched stock/jump-retarget ablation', flush=True)
    result = run_practice(course, speeds, 250, controller, device='cpu', source='holosoma_jump_reference')
    print('candidate gate/fall:', [(r['gate'], r['fell'], r['end_frame']) for r in result['trials']], flush=True)
    # Independently verify the best tracker candidate even if stock ranks higher.
    choice = max(result['trials'][1:],
                 key=lambda row: (row['gate'], not row['fell'], row['final_qpos'][0]))
    world = choice['world']
    tape = [cmd[world].tolist() for cmd in traces[:choice['end_frame']]]
    repeat = replay_practice(course, tape, device='cpu', sample_every=2, worlds=3)['best']
    for field in ('gate_frames', 'fell', 'finished', 'end_frame'):
        if choice[field] != repeat[field]:
            raise RuntimeError(f'Independent reset replay disagrees on {field}')
    if any(repeat['contact_masks'][frame-1] != support
           for frame, support, *_ in active_contacts[world]):
        raise RuntimeError('Independent reset replay disagrees on support near the seam')
    errors = {key: float(np.max(np.abs(np.subtract(repeat[key], choice[key]))))
              for key in ('final_qpos', 'final_qvel')}
    if errors['final_qpos'] > 1e-4 or errors['final_qvel'] > 1e-3:
        raise RuntimeError(f'Independent reset replay diverged: {errors}')
    report = {**repeat, 'verified': True, 'max_replay_errors': errors, 'source': result['source'],
              'backend': result['backend'], 'course': 'tilted', 'tilt_degrees': 0., 'control_hz': 50,
              'atlas': course.atlas, 'stock_goal_targets': goals[0].tolist(), 'stock_speed': float(speeds[0,0]),
              'ref_source': reference.name, 'weights_sha256': weights_sha256,
              'weights_url': WEIGHTS_URL, 'weights_release': 'holosoma-tracker-v1.0', 'ref_source_range': [takeoff-16,takeoff+30],
              'ref_air_frames': source['air_frames'], 'selected_live_world': world,
              'arms': [{'weight': w, 'start_x': x, 'actual_start_frame': start,
                        'states_near_seam': contacts, **record}
                       for w,x,start,contacts,record in zip(weights,start_x,starts,active_contacts,result['trials'])]}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, separators=(',',':'))+'\n')
    print('Verified trial', choice['world'], repeat['gate'], errors, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint', required=True, type=Path)
    parser.add_argument('--reference', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    run(args.checkpoint, args.reference, args.output)


if __name__ == '__main__':
    main()
