import { readJSON } from './measured-index.js';
import { loadGhostRecordings, trackKey } from './ghost-rig.js';
import { ghostSource } from './ghosts.js';

let sweep;
export async function demoTrials(route) {
  sweep ??= readJSON(ghostSource).catch(error => { sweep = null; throw error; });
  const [batch, archive] = await Promise.all([sweep, loadGhostRecordings()]);
  return { runs: batch.runs.filter(run => run.section === 'fork' && run.route === route), archive };
}

// The fork recording changes with grip and disturbance. Only a successful fork
// can be joined to the separately reset, recorded Gauntlet finish.
export function forkVariant(original, trial, archive, checkpoints) {
  const track = archive.tracks.get(trackKey(trial));
  const stride = 37;
  const order = original.robot.joint_names.map(name => archive.rig.joints.indexOf(name));
  if (!track || order.includes(-1)) throw new Error('Joint recording unavailable for this trial.');
  const frames = [];
  const terminal = trial.fall_frame ?? track[track.length - stride];
  for (let i = 0; i < track.length; i += stride) {
    const n = track[i];
    if (n > terminal) break;
    frames.push({ frame:n, elapsed_s:n/50, section:'fork',
      pelvis_xyz_m:Array.from(track.subarray(i+1,i+4), v => v/1000),
      pelvis_quat_wxyz:Array.from(track.subarray(i+4,i+8), v => v/32767),
      robot_joint_rad:order.map(j => track[i+8+j]/8192) });
  }
  const finish = trial.outcome === 'finish';
  const join = frames.at(-1);
  const delta = join.elapsed_s - original.splice.elapsed_s;
  if (finish) {
    for (const f of original.frames) {
      if (f.section !== 'fork') frames.push({ ...f, elapsed_s:f.elapsed_s+delta, frame:f.frame-original.splice.frame+join.frame });
    }
  }
  return {
    data:{ ...original, frames, elapsed_s:frames.at(-1).elapsed_s,
      splice:finish ? { ...original.splice, frame:join.frame, elapsed_s:join.elapsed_s } : null,
      buzzer_time_s:finish ? original.buzzer_time_s+delta : null },
    events:finish ? checkpoints.map(e => ({...e, time_s:e.time_s+delta})) : [],
  };
}
