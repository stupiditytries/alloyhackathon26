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

    if cmd == "spline" {
        use rand::rngs::SmallRng;
        use rand::{Rng, SeedableRng};
        use rayon::prelude::*;

        let mut seed_replay: Option<PathBuf> = None;
        let mut from_frame: usize = 0;
        let mut out_path = PathBuf::from("/tmp/g1_spline_out.json");
        let mut seconds: f64 = 90.0;
        let mut pop_n: usize = 160;
        let mut knots: usize = 8;
        let mut horizon: usize = 110;
        let mut threads: usize = 10;
        let mut seed: u64 = 42;
        let mut i = 2;
        while i < args.len() {
            match args[i].as_str() {
                "--seed-replay" => { i += 1; seed_replay = Some(PathBuf::from(&args[i])); }
                "--from" => { i += 1; from_frame = args[i].parse()?; }
                "--out" => { i += 1; out_path = PathBuf::from(&args[i]); }
                "--seconds" => { i += 1; seconds = args[i].parse()?; }
                "--pop" => { i += 1; pop_n = args[i].parse()?; }
                "--knots" => { i += 1; knots = args[i].parse()?; }
                "--horizon" => { i += 1; horizon = args[i].parse()?; }
                "--threads" => { i += 1; threads = args[i].parse()?; }
                "--seed" => { i += 1; seed = args[i].parse()?; }
                other => anyhow::bail!("unknown flag {other}"),
            }
            i += 1;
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
        let fin_idx = factory.atlas.surfaces.iter().position(|s| s.id == "finish").expect("finish surface");
        let fin_bit: u32 = 1u32 << fin_idx;

        println!(
            "SplineES start: frame={} stage={}/8 xyz=({:.3},{:+.3},{:.3}) pop={} knots={} horizon={} threads={} budget={:.0}s",
            base_state.frame, base_state.stage,
            base_state.r.xyz[0], base_state.r.xyz[1], base_state.r.xyz[2],
            pop_n, knots, horizon, threads, seconds
        );

        let pool = rayon::ThreadPoolBuilder::new().num_threads(threads).build()?;
        let mut workers: Vec<crate::sim::G1Sim> = Vec::with_capacity(threads);
        for _ in 0..threads {
            let mut w = factory.spawn()?;
            w.load_state(&base_save);
            workers.push(w);
        }

        let dim = knots * 32;
        let mut mean = vec![0.0f64; dim];
        let mut sigma = vec![0.35f64; dim];
        for k in 0..knots {
            mean[k * 32] = 1.4;
            sigma[k * 32] = 0.65;
            sigma[k * 32 + 1] = 0.30;
            sigma[k * 32 + 2] = 0.35;
        }

        let mut rng = SmallRng::seed_from_u64(seed);
        let mut randn = |r: &mut SmallRng| -> f64 {
            let u1: f64 = r.random::<f64>().max(1e-12);
            let u2: f64 = r.random::<f64>();
            (-2.0 * u1.ln()).sqrt() * (std::f64::consts::TAU * u2).cos()
        };

        let mut best_global: Option<((usize, usize, u32, i64), Vec<RawCmd>, usize, usize, f64, f64)> = None;
        let mut total_frames = 0u64;
        let t0 = Instant::now();
        let mut gen = 0usize;

        while t0.elapsed().as_secs_f64() < seconds {
            gen += 1;
            let mut cands: Vec<Vec<f64>> = Vec::with_capacity(pop_n);
            for ci in 0..pop_n {
                let mut v = vec![0.0f64; dim];
                let scale = if ci == 0 {
                    0.0
                } else if ci % 5 == 0 {
                    1.65 // 20% wide exploration bursts!
                } else {
                    1.0
                };
                for j in 0..dim {
                    let raw = mean[j] + scale * sigma[j] * randn(&mut rng);
                    let ch = j % 32;
                    v[j] = if ch == 0 {
                        raw.clamp(-0.6, 2.45)
                    } else if ch == 1 {
                        raw.clamp(-0.55, 0.55)
                    } else if ch == 2 {
                        raw.clamp(-0.85, 0.85)
                    } else {
                        raw.clamp(-0.62, 0.62)
                    };
                }
                cands.push(v);
            }

            let chunk = (pop_n + threads - 1) / threads;
            let evals: Vec<(usize, (usize, usize, u32, i64), Vec<RawCmd>, usize, f64, f64, usize)> = pool.install(|| {
                workers
                    .par_iter_mut()
                    .enumerate()
                    .flat_map(|(ti, w)| {
                        let lo = ti * chunk;
                        let hi = ((ti + 1) * chunk).min(pop_n);
                        let mut out = Vec::with_capacity(hi.saturating_sub(lo));
                        for ci in lo..hi {
                            let cand = &cands[ci];
                            w.load_state(&base_save);
                            let mut cmds = Vec::with_capacity(horizon);
                            let mut max_stg = base_state.stage;
                            let mut max_dw = 0u32;
                            let mut fin_frames = 0usize;
                            let mut best_fit = -1e9f64;
                            let mut best_len = 0usize;
                            let mut end_x = base_state.r.xyz[0];
                            let mut end_z = base_state.r.xyz[2];
                            let mut stepped = 0usize;
                            for t in 0..horizon {
                                let cur = w.read();
                                let rc = if cur.stage >= 7
                                    && cur.r.xyz[0] >= 8.78
                                    && (cur.r.support & fin_bit) != 0
                                    && cur.r.upright >= 0.85
                                {
                                    // Smooth auto-brake to lock in Stage 8 finish hold!
                                    let vx = ((8.98_f64 - cur.r.xyz[0]) * 1.4_f64).clamp(-0.20, 0.55);
                                    let vy = ((0.03_f64 - cur.r.xyz[1]) * 1.6_f64).clamp(-0.25, 0.25);
                                    let yw = (-2.2_f64 * cur.r.yaw).clamp(-0.40, 0.40);
                                    RawCmd::Vel([vx, vy, yw])
                                } else {
                                    let u = (t as f64 / (horizon.saturating_sub(15).max(1)) as f64)
                                        .min(1.0)
                                        * (knots - 1) as f64;
                                    let i0 = (u.floor() as usize).min(knots - 1);
                                    let i1 = (i0 + 1).min(knots - 1);
                                    let frac = u - i0 as f64;
                                    let mut vel = [0.0f64; 3];
                                    let mut ov = [0.0f64; 29];
                                    for c in 0..3 {
                                        vel[c] = (1.0 - frac) * cand[i0 * 32 + c]
                                            + frac * cand[i1 * 32 + c];
                                    }
                                    for c in 0..29 {
                                        ov[c] = (1.0 - frac) * cand[i0 * 32 + 3 + c]
                                            + frac * cand[i1 * 32 + 3 + c];
                                    }
                                    RawCmd::Overlay(vel, ov)
                                };
                                let st = w.step(&rc).unwrap();
                                stepped += 1;
                                if st.fallen {
                                    break;
                                }
                                cmds.push(rc);
                                max_stg = max_stg.max(st.stage);
                                max_dw = max_dw.max(st.dwell);
                                if (st.r.support & fin_bit) != 0 {
                                    fin_frames += 1;
                                }
                                let max_fz = st.r.left_foot[2].max(st.r.right_foot[2]);
                                let min_fx = st.r.left_foot[0].min(st.r.right_foot[0]);
                                let max_fx = st.r.left_foot[0].max(st.r.right_foot[0]);
                                let on_fin = (st.r.support & fin_bit) != 0;
                                // Pull pelvis (and trailing foot) forward OVER the planted finish foot,
                                // and penalize kicking a foot way out in front or high in the air!
                                let foot_overreach = (max_fx - st.r.xyz[0] - 0.32).max(0.0);
                                let fit = 950.0 * st.r.xyz[0].min(9.05)
                                    + 300.0 * min_fx.min(8.95)
                                    + 220.0 * st.r.xyz[2].min(2.22)
                                    + 300.0 * st.r.upright
                                    - 420.0 * st.r.pitch.abs()
                                    - 350.0 * foot_overreach
                                    - 240.0 * (max_fz - 1.62).max(0.0)
                                    - 220.0 * (st.r.xyz[1] - 0.03).abs()
                                    - 60.0 * st.r.vel[1].abs()
                                    + 35.0 * (fin_frames as f64)
                                    + if on_fin && st.r.xyz[0] >= 8.70 { 500.0 } else { 0.0 }
                                    + if on_fin && st.r.xyz[0] >= 8.88 { 1500.0 } else { 0.0 }
                                    + 700.0 * max_stg as f64
                                    + 350.0 * max_dw as f64;
                                if fit > best_fit || st.stage == 8 {
                                    best_fit = fit;
                                    best_len = cmds.len();
                                    end_x = st.r.xyz[0];
                                    end_z = st.r.xyz[2];
                                }
                                if st.stage == 8 {
                                    break;
                                }
                            }
                            cmds.truncate(best_len);
                            let sc = (
                                max_stg,
                                max_dw as usize,
                                max_dw,
                                (best_fit * 100.0) as i64,
                            );
                            out.push((ci, sc, cmds, stepped, end_x, end_z, best_len));
                        }
                        out
                    })
                    .collect()
            });

            let mut ranked = evals;
            for r in &ranked {
                total_frames += r.3 as u64;
            }
            ranked.sort_by(|a, b| b.1.cmp(&a.1));

            let top = &ranked[0];
            let improved = best_global.as_ref().map(|b| top.1 > b.0).unwrap_or(true);
            if improved {
                best_global = Some((top.1, top.2.clone(), top.6, top.1.1, top.4, top.5));
            }

            let elite_k = (pop_n / 8).clamp(8, 24).min(ranked.len());
            let mut new_mean = vec![0.0f64; dim];
            for e in &ranked[..elite_k] {
                let c = &cands[e.0];
                for j in 0..dim {
                    new_mean[j] += c[j] / elite_k as f64;
                }
            }
            for j in 0..dim {
                let mut var = 0.0f64;
                for e in &ranked[..elite_k] {
                    let diff = cands[e.0][j] - new_mean[j];
                    var += diff * diff / elite_k as f64;
                }
                mean[j] = 0.45 * mean[j] + 0.55 * new_mean[j];
                let lo = if j % 32 == 0 { 0.10 } else { 0.06 };
                let hi = if j % 32 == 0 { 0.70 } else { 0.48 };
                sigma[j] = (0.85 * sigma[j] + 0.15 * (var.sqrt() + 0.05)).clamp(lo, hi);
            }

            let elapsed = t0.elapsed().as_secs_f64();
            let fps = total_frames as f64 / elapsed.max(1e-6);
            let bg = best_global.as_ref().unwrap();
            if gen <= 5 || gen % 10 == 0 || improved || bg.0.0 == 8 {
                println!(
                    "spline gen={:3} t={:5.1}s fps={:6.0} best=(stg={} fin={:2} dw={:2} x={:.3} z={:.3} fit={:.0}) global=(stg={} fin={:2} dw={:2} x={:.3} z={:.3})",
                    gen, elapsed, fps,
                    top.1.0, top.1.1, top.1.2, top.4, top.5, top.1.3 as f64 / 100.0,
                    bg.0.0, bg.0.1, bg.0.2, bg.4, bg.5
                );
            }
            if bg.0.0 == 8 {
                println!("*** SPLINE ES REACHED STAGE 8/8 FULL NINJA GAUNTLET CLEAR!! ***");
                break;
            }
        }

        if let Some((_, best_cmds, _, _, _, _)) = best_global {
            let mut full_cmds = prefix_cmds.clone();
            full_cmds.extend(best_cmds.iter().cloned());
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
            println!("Wrote verified smooth 29-DoF replay to {}", out_path.display());
            if v_stage < 8 {
                dump_failure_physics(&factory, &prefix_cmds, &best_cmds)?;
            }
        }
        return Ok(());
    }

    println!("Usage:\n  g1-oss2 verify <replay.json>\n  g1-oss2 rh --seed-replay <path> --from <frame> --out <path> --seconds 60\n  g1-oss2 spline --seed-replay <path> --from <frame> --out <path> --seconds 90");
    Ok(())
}
