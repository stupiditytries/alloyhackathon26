mod gpu;
mod noise;
mod objectives;
mod pad;
mod rh;
mod sim;

use anyhow::Result;
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::time::Instant;

use crate::objectives::{full_course_objectives, wall_to_finish_objectives, Objective};
use crate::pad::G1Pad;
use crate::rh::{RhConfig, RhController};
use crate::sim::{G1Factory, RawCmd};

#[derive(Deserialize, Serialize, Clone)]
struct ReplayFile {
    #[serde(flatten)]
    extra: serde_json::Map<String, serde_json::Value>,
    commands: Vec<Vec<f64>>,
    #[serde(default)]
    stage: usize,
    #[serde(default)]
    frames: usize,
    #[serde(default)]
    finish: bool,
    #[serde(default)]
    milestones: Vec<usize>,
    #[serde(default)]
    final_xyz: [f64; 3],
}

fn verify_replay(factory: &G1Factory, commands: &[RawCmd]) -> Result<(usize, Vec<usize>, [f64; 3], u32)> {
    let mut s = factory.spawn()?;
    let mut milestones = Vec::new();
    for (i, c) in commands.iter().enumerate() {
        let old = s.stage;
        let st = s.step(c)?;
        if st.fallen {
            anyhow::bail!("fell at frame {}", i + 1);
        }
        if st.stage > old {
            milestones.push(i + 1);
        }
    }
    let st = s.read();
    Ok((st.stage, milestones, st.r.xyz, st.dwell))
}

fn build_wall_priors(len: usize) -> Vec<Vec<G1Pad>> {
    // Seed a handful of physically grounded warm-start priors alongside pure 1/f pink noise
    // (mirrors rhstep.rs `inject` / `set_prior`).
    let mut plans = Vec::new();
    // Prior 1: verified Stage-7 wall-climb profile + smooth crest-to-finish transition + brake
    let mut p1 = Vec::with_capacity(len);
    for f in 0..len {
        let pad = if f < 22 {
            G1Pad::from_physical(1.95, 0.0, 0.0, -0.25, 0.48, -0.25, 0.12, -0.32, -0.60, -0.04, 0.22, 0.12)
        } else if f < 68 {
            G1Pad::from_physical(2.10, 0.0, 0.0, -0.26, 0.50, -0.30, 0.18, -0.30, -0.60, -0.04, 0.25, 0.14)
        } else if f < 105 {
            G1Pad::from_physical(1.45, 0.0, 0.0, -0.35, 0.45, -0.54, 0.42, 0.05, -0.32, -0.02, 0.28, 0.18)
        } else {
            G1Pad::from_physical(0.05, 0.0, 0.0, -0.10, 0.12, -0.12, 0.0, 0.0, -0.05, 0.0, 0.10, 0.05)
        };
        p1.push(pad);
    }
    plans.push(p1);

    // Prior 2: moderate sprint + strong hip lift + forward torso lean + early brake
    let mut p2 = Vec::with_capacity(len);
    for f in 0..len {
        let pad = if f < 35 {
            G1Pad::from_physical(1.75, 0.0, 0.0, -0.45, 0.40, -0.45, 0.20, -0.35, -0.58, 0.18, 0.40, 0.35)
        } else if f < 95 {
            G1Pad::from_physical(1.65, 0.0, 0.0, -0.55, 0.38, -0.58, 0.35, -0.25, -0.55, 0.22, 0.45, 0.40)
        } else {
            G1Pad::from_physical(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        };
        p2.push(pad);
    }
    plans.push(p2);

    // Prior 3: energetic fast climb all the way to crest, longer runup
    let mut p3 = Vec::with_capacity(len);
    for f in 0..len {
        let pad = if f < 22 {
            G1Pad::from_physical(2.10, 0.0, 0.0, -0.20, 0.35, -0.20, 0.05, -0.20, -0.40, 0.0, 0.20, 0.10)
        } else if f < 85 {
            G1Pad::from_physical(1.90, 0.0, 0.0, -0.32, 0.46, -0.50, 0.35, -0.22, -0.55, 0.0, 0.30, 0.20)
        } else {
            G1Pad::from_physical(0.15, 0.0, 0.0, -0.15, 0.20, -0.20, 0.05, 0.0, -0.10, 0.0, 0.15, 0.10)
        };
        p3.push(pad);
    }
    plans.push(p3);
    plans
}

fn dump_failure_physics(factory: &G1Factory, prefix: &[RawCmd], tail: &[RawCmd]) -> Result<()> {
    let mut s = factory.spawn()?;
    for c in prefix {
        s.step(c)?;
    }
    let start = prefix.len();
    let total = tail.len();
    let show_from = total.saturating_sub(25);
    println!("--- Physics Truth Dump (last {} frames of best rollout) ---", total - show_from);
    for (i, c) in tail.iter().enumerate() {
        let st = s.step(c)?;
        if i >= show_from || st.fallen {
            let v3 = match c {
                RawCmd::Vel(v) | RawCmd::Overlay(v, _) | RawCmd::MaskedRef(v, _, _) => *v,
            };
            println!(
                "  f={:3} stg={} dw={:2} x={:.3} y={:+.3} z={:.3} vx={:+.2} vy={:+.2} vz={:+.2} p={:+.2} up={:.2} stc={} sup=0x{:x} lf=({:.2},{:.2}) rf=({:.2},{:.2}) cmd_vx={:.2} fallen={}",
                start + i + 1,
                st.stage,
                st.dwell,
                st.r.xyz[0],
                st.r.xyz[1],
                st.r.xyz[2],
                st.r.vel[0],
                st.r.vel[1],
                st.r.vel[2],
                st.r.pitch,
                st.r.upright,
                st.r.stance,
                st.r.support,
                st.r.left_foot[0],
                st.r.left_foot[2],
                st.r.right_foot[0],
                st.r.right_foot[2],
                v3[0],
                st.fallen
            );
            if st.fallen {
                break;
            }
        }
    }
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let repo_root = std::env::var("ANTIOCH_PROJECT_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|_| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")));
    let cmd = args.get(1).map(|s| s.as_str()).unwrap_or("help");

    if cmd == "verify" {
        let path = Path::new(args.get(2).expect("pass replay path"));
        let rep: ReplayFile = serde_json::from_str(&std::fs::read_to_string(path)?)?;
        let raw_cmds: Vec<RawCmd> = rep
            .commands
            .iter()
            .map(|c| RawCmd::from_slice(c))
            .collect::<Result<_>>()?;
        let factory = G1Factory::new(&repo_root, true, false)?;
        let t0 = Instant::now();
        let (stage, milestones, xyz, dwell) = verify_replay(&factory, &raw_cmds)?;
        let dt = t0.elapsed().as_secs_f64();
        println!(
            "Rust verified {} frames in {:.3}s ({:.0} fps): stage={}/8 dwell={} milestones={:?} xyz={:?}",
            raw_cmds.len(),
            dt,
            raw_cmds.len() as f64 / dt,
            stage,
            dwell,
            milestones,
            xyz
        );
        return Ok(());
    }

    if cmd == "rh" {
        // Parse simple flags:
        // g1-oss2 rh --seed-replay <path> --from <frame> --out <path> --seconds <sec>
        //            --pop 128 --h 150 --k 2 --g 2 --back 50 --threads 10 --seed 1 --window 3
        let mut seed_replay: Option<PathBuf> = None;
        let mut from_frame: usize = 0;
        let mut out_path = PathBuf::from("/tmp/g1_rh_out.json");
        let mut seconds: f64 = 60.0;
        let mut gpu_python: Option<String> = None;
        let mut cfg = RhConfig::default();
        let mut i = 2;
        while i < args.len() {
            match args[i].as_str() {
                "--seed-replay" => { i += 1; seed_replay = Some(PathBuf::from(&args[i])); }
                "--from" => { i += 1; from_frame = args[i].parse()?; }
                "--out" => { i += 1; out_path = PathBuf::from(&args[i]); }
                "--seconds" => { i += 1; seconds = args[i].parse()?; }
                "--gpu-python" => { i += 1; gpu_python = Some(args[i].clone()); }
                "--pop" => { i += 1; cfg.pop = args[i].parse()?; }
                "--h" => { i += 1; cfg.h = args[i].parse()?; }
                "--k" => { i += 1; cfg.k = args[i].parse()?; }
                "--g" => { i += 1; cfg.g = args[i].parse()?; }
                "--back" => { i += 1; cfg.back = args[i].parse()?; }
                "--back-max" => { i += 1; cfg.back_max = args[i].parse()?; }
                "--window" => { i += 1; cfg.window = args[i].parse()?; }
                "--threads" => { i += 1; cfg.threads = args[i].parse()?; }
                "--seed" => { i += 1; cfg.seed = args[i].parse()?; }
                "--salt" => { i += 1; cfg.salt = args[i].parse()?; }
                other => anyhow::bail!("unknown flag {other}"),
            }
            i += 1;
        }

        if let Some(py_bin) = gpu_python {
            let rp = seed_replay.expect("--gpu-python requires --seed-replay");
            return crate::gpu::run_gpu_rh(
                &py_bin,
                &rp,
                from_frame,
                &out_path,
                seconds,
                cfg.clone(),
                build_wall_priors(cfg.h + 40),
            );
        }

        let factory = G1Factory::new(&repo_root, true, false)?;
        let mut sim = factory.spawn()?;
        let mut template: Option<ReplayFile> = None;
        let mut prefix_cmds: Vec<RawCmd> = Vec::new();

        if let Some(ref rp) = seed_replay {
            let rep: ReplayFile = serde_json::from_str(&std::fs::read_to_string(rp)?)?;
            let cut = if from_frame > 0 { from_frame.min(rep.commands.len()) } else { rep.commands.len() };
            for c in &rep.commands[..cut] {
                let rc = RawCmd::from_slice(c)?;
                let st = sim.step(&rc)?;
                anyhow::ensure!(!st.fallen, "seed replay fell before cut frame {cut}");
                prefix_cmds.push(rc);
            }
            template = Some(rep);
        }

        let base_save = sim.save_state();
        let base_state = sim.read();
        println!(
            "RhController start: frame={} stage={}/8 xyz=({:.3},{:+.3},{:.3}) pop={} h={} k={} g={} back={} win={} threads={} budget={:.0}s",
            base_state.frame, base_state.stage,
            base_state.r.xyz[0], base_state.r.xyz[1], base_state.r.xyz[2],
            cfg.pop, cfg.h, cfg.k, cfg.g, cfg.back, cfg.window, cfg.threads, seconds
        );

        let all_objs: Vec<Box<dyn Objective>> = if base_state.stage >= 6 {
            wall_to_finish_objectives(&factory.atlas)
        } else {
            full_course_objectives(&factory.atlas)
        };
        let mut obj_idx = 0usize;
        while obj_idx < all_objs.len() && all_objs[obj_idx].eta(&base_state).done() {
            obj_idx += 1;
        }

        let mut ctl = RhController::new(&factory, &base_save, base_state, cfg.clone())?;
        if base_state.stage >= 6 {
            ctl.inject(build_wall_priors(cfg.h + 40));
        }

        let mut frozen_cmds: Vec<RawCmd> = Vec::new();
        let mut best_overall: (usize, u32, f64, Vec<RawCmd>) = (base_state.stage, 0, base_state.r.xyz[0], Vec::new());

        let t0 = Instant::now();
        let mut step_num = 0usize;
        while obj_idx < all_objs.len() && t0.elapsed().as_secs_f64() < seconds {
            step_num += 1;
            let win_end = (obj_idx + cfg.window).min(all_objs.len());
            let win_refs: Vec<&dyn Objective> = all_objs[obj_idx..win_end]
                .iter()
                .map(|b| b.as_ref())
                .collect();

            let out = ctl.step(&win_refs)?;
            let mut candidate_full = frozen_cmds.clone();
            candidate_full.extend(out.best_full_cmds.iter().cloned());

            let key = (out.best_end_stage, out.best_end_dwell, out.best_end_x);
            let best_key = (best_overall.0, best_overall.1, best_overall.2);
            if key > best_key {
                best_overall = (out.best_end_stage, out.best_end_dwell, out.best_end_x, candidate_full.clone());
            }

            if !out.frozen_cmds.is_empty() {
                frozen_cmds.extend(out.frozen_cmds);
            }
            // Slide objective queue past frozen met objectives
            while obj_idx < all_objs.len() && all_objs[obj_idx].eta(&ctl.base_state()).done() {
                println!(
                    "  [MET @ t={:.1}s] objective '{}' frozen at frame {} (stage={}/8)",
                    t0.elapsed().as_secs_f64(),
                    all_objs[obj_idx].key(),
                    ctl.base_state().frame,
                    ctl.base_state().stage
                );
                obj_idx += 1;
            }

            let elapsed = t0.elapsed().as_secs_f64();
            let fps = ctl.total_frames as f64 / elapsed.max(1e-6);
            if step_num <= 5 || step_num % 5 == 0 || out.best_end_stage == 8 || out.best_done_all {
                println!(
                    "step={:3} t={:5.1}s fps={:6.0} obj={}/{}:{} base_f={} n={:3} best=(stg={} dw={:2} x={:.3} fit={:+.1} end={:?}) overall=(stg={} dw={:2} x={:.3})",
                    step_num,
                    elapsed,
                    fps,
                    obj_idx,
                    all_objs.len(),
                    all_objs.get(obj_idx).map(|o| o.key()).unwrap_or_else(|| "DONE".into()),
                    ctl.base_state().frame,
                    out.frontier,
                    out.best_end_stage,
                    out.best_end_dwell,
                    out.best_end_x,
                    out.best_fitness,
                    out.best_end,
                    best_overall.0,
                    best_overall.1,
                    best_overall.2,
                );
            }

            if out.best_end_stage == 8 {
                println!("*** REACHED STAGE 8/8 FULL NINJA GAUNTLET CLEAR!! ***");
                best_overall = (8, 12, out.best_end_x, candidate_full);
                break;
            }
        }

        // Save and verify the best full trajectory from frame 0!
        let mut full_cmds = prefix_cmds.clone();
        full_cmds.extend(best_overall.3.iter().cloned());
        if !best_overall.3.is_empty() {
            let (v_stage, milestones, xyz, dwell) = verify_replay(&factory, &full_cmds)?;
            println!(
                "VERIFIED FROM RESET: {} frames, stage={}/8, dwell={}, milestones={:?}, xyz=({:.3},{:+.3},{:.3})",
                full_cmds.len(), v_stage, dwell, milestones, xyz[0], xyz[1], xyz[2]
            );
            let mut out_rep = template.unwrap_or(ReplayFile {
                extra: serde_json::Map::new(),
                commands: Vec::new(),
                stage: 0,
                frames: 0,
                finish: false,
                milestones: Vec::new(),
                final_xyz: [0.0; 3],
            });
            out_rep.commands = full_cmds.iter().map(|c| c.to_vec()).collect();
            out_rep.frames = full_cmds.len();
            out_rep.stage = v_stage;
            out_rep.finish = v_stage == 8;
            out_rep.milestones = milestones;
            out_rep.final_xyz = xyz;
            out_rep.extra.remove("final_state_sha256");
            std::fs::write(&out_path, serde_json::to_string(&out_rep)? + "\n")?;
            println!("Wrote verified replay to {}", out_path.display());
            if v_stage < 8 {
                dump_failure_physics(&factory, &prefix_cmds, &best_overall.3)?;
            }
        }
        return Ok(());
    }

    println!("Usage:\n  g1-oss2 verify <replay.json>\n  g1-oss2 rh --seed-replay <path> --from <frame> --out <path> --seconds 60");
    Ok(())
}
