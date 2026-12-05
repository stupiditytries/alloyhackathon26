//! GPU-accelerated `RhController` backend for `g1-oss2` on Antioch RTX Pro 6000.
//!
//! Keeps 100% of the adapted `sm64-AI-binds` search logic (`PinkGen<12>`, `breed`,
//! block crossover, `anchor_best`, `back` backward window, multi-objective sliding window)
//! in native Rust while offloading parallel rollout evaluation (`W = 256..1024` worlds)
//! over a zero-overhead binary pipe to `robotics_course/humanoid/gpu_worker.py`
//! (`mujoco_warp` CUDA graphs + CUDA 4-layer ELU MLP).

use anyhow::{Context, Result, anyhow};
use rand::rngs::SmallRng;
use rand::{Rng, SeedableRng};
use serde_json::json;
use std::cmp::Ordering;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::Path;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::time::Instant;

use crate::noise::PinkGen;
use crate::pad::{CHANNELS, G1Pad};
use crate::rh::RhConfig;

struct GpuEval {
    fitness: f64,
    end_x: f64,
    best_at: usize,
    first_done: Option<usize>,
    dones_max: usize,
    end_stage: usize,
    end_dwell: u32,
    alive_len: usize,
    stepped: usize,
    end_code: u32,
}

fn rank_gpu(a: &GpuEval, b: &GpuEval) -> Ordering {
    a.fitness
        .total_cmp(&b.fitness)
        .then_with(|| match (a.first_done, b.first_done) {
            (Some(x), Some(y)) => y.cmp(&x),
            (Some(_), None) => Ordering::Greater,
            (None, Some(_)) => Ordering::Less,
            (None, None) => Ordering::Equal,
        })
        .then_with(|| b.best_at.cmp(&a.best_at))
}

struct GpuGen {
    pads: Vec<G1Pad>,
    eval: Option<GpuEval>,
}

fn mix(mut x: u64) -> u64 {
    x ^= x >> 30;
    x = x.wrapping_mul(0xbf58476d1ce4e5b9);
    x ^= x >> 27;
    x = x.wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

fn child_gpu(parents: &[GpuGen], rng: &mut SmallRng, h: usize) -> GpuGen {
    let p = &parents[rng.random_range(0..parents.len())];
    let mut g = p.pads.clone();

    if parents.len() > 1 && rng.random_bool(0.30) {
        let q = &parents[rng.random_range(0..parents.len())];
        let n = p.pads.len().max(q.pads.len()).min(h);
        let mut r: f64 = rng.random();
        let mut c = Vec::with_capacity(n);
        for j in 0..n {
            if j == 0 || rng.random_bool(1.0 / 25.0) {
                r = rng.random();
            }
            let a = p.pads.get(j).or_else(|| q.pads.get(j)).copied().unwrap_or_default();
            let b = q.pads.get(j).or_else(|| p.pads.get(j)).copied().unwrap_or_default();
            let pad = if r < 0.40 {
                a
            } else if r < 0.80 {
                b
            } else if r < 0.90 {
                let mut u = a.u;
                u[3..].copy_from_slice(&b.u[3..]);
                G1Pad { u }
            } else {
                let mut u = b.u;
                u[3..].copy_from_slice(&a.u[3..]);
                G1Pad { u }
            };
            c.push(pad);
        }
        if c.len() < h {
            c.extend(G1Pad::pink_seq(rng, h - c.len()));
        }
        return GpuGen { pads: c, eval: None };
    }

    let len = g.len().max(1);
    let a = rng.random_range(0..len);
    let op = rng.random_range(0..5u8);
    match op {
        0 => {
            let b = (a + rng.random_range(4..45)).min(g.len());
            let scale = rng.random_range(0.08_f32..0.45_f32);
            let mut pg = PinkGen::<CHANNELS>::new(rng);
            let mode = rng.random_range(0..3u8);
            for pad in &mut g[a.min(b)..b] {
                let delta = pg.next_gauss(rng);
                for ch in 0..CHANNELS {
                    if mode == 1 && ch >= 3 { continue; }
                    if mode == 2 && ch < 3 { continue; }
                    pad.u[ch] = (pad.u[ch] + scale * delta[ch]).clamp(-1.0, 1.0);
                }
            }
        }
        1 => {
            let b = (a + rng.random_range(6..60)).min(g.len());
            let mut shift = [0.0f32; CHANNELS];
            for s in &mut shift {
                if rng.random_bool(0.45) {
                    *s = rng.random_range(-0.35_f32..0.35_f32);
                }
            }
            for pad in &mut g[a.min(b)..b] {
                for ch in 0..CHANNELS {
                    pad.u[ch] = (pad.u[ch] + shift[ch]).clamp(-1.0, 1.0);
                }
            }
        }
        2 => {
            let b = (a + rng.random_range(5..35)).min(h);
            g.truncate(h);
            let seg = G1Pad::pink_seq(rng, b.saturating_sub(a).max(1));
            let lo = a.min(g.len());
            let hi = b.min(g.len());
            g.splice(lo..hi, seg);
            g.truncate(h);
        }
        3 => {
            let b = (a + rng.random_range(8..50)).min(g.len());
            let sigma = rng.random_range(0.04_f32..0.16_f32);
            let mut pg = PinkGen::<CHANNELS>::new(rng);
            for pad in &mut g[a.min(b)..b] {
                let d = pg.next_gauss(rng);
                for ch in 0..CHANNELS {
                    pad.u[ch] = (pad.u[ch] + sigma * d[ch]).clamp(-1.0, 1.0);
                }
            }
        }
        _ => {
            g.truncate(a);
            g.extend(G1Pad::pink_seq(rng, h.saturating_sub(a)));
        }
    }
    if g.len() < h {
        g.extend(G1Pad::pink_seq(rng, h - g.len()));
    }
    GpuGen { pads: g, eval: None }
}

fn breed_gpu(pop: &mut Vec<GpuGen>, n: usize, rng: &mut SmallRng, h: usize) {
    pop.sort_by(|a, b| match (&a.eval, &b.eval) {
        (Some(x), Some(y)) => rank_gpu(y, x),
        (Some(_), None) => Ordering::Less,
        (None, Some(_)) => Ordering::Greater,
        (None, None) => Ordering::Equal,
    });
    let elite = (n / 4).max(1).min(pop.len());
    pop.truncate(elite);
    while pop.len() < n {
        let c = child_gpu(&pop[..elite], rng, h);
        pop.push(c);
    }
}

pub struct GpuPipe {
    child: Child,
    stdin: ChildStdin,
    stdout: BufReader<ChildStdout>,
}

impl Drop for GpuPipe {
    fn drop(&mut self) {
        let _ = self.stdin.write_all(&0u32.to_le_bytes());
        let _ = self.stdin.flush();
        let _ = self.child.wait();
    }
}

pub fn run_gpu_rh(
    python_bin: &str,
    seed_replay: &Path,
    from_frame: usize,
    out_path: &Path,
    seconds: f64,
    cfg: RhConfig,
    priors: Vec<Vec<G1Pad>>,
) -> Result<()> {
    let mut child = Command::new(python_bin)
        .args(["-u", "-m", "robotics_course.humanoid.gpu_worker"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()
        .with_context(|| format!("spawning GPU worker via {python_bin}"))?;

    let mut stdin = child.stdin.take().unwrap();
    let mut stdout = BufReader::new(child.stdout.take().unwrap());

    let init_msg = json!({
        "seed_replay": seed_replay.to_string_lossy(),
        "from_frame": from_frame,
        "worlds": cfg.pop,
        "gamma": cfg.gamma,
        "bonus": cfg.bonus,
        "death": cfg.death,
        "window": cfg.window,
    });
    writeln!(stdin, "{}", init_msg)?;
    stdin.flush()?;

    let mut ready_line = String::new();
    stdout.read_line(&mut ready_line)?;
    let ready: serde_json::Value = serde_json::from_str(ready_line.trim())
        .with_context(|| format!("invalid GPU worker handshake: {ready_line}"))?;
    println!("Rust g1-oss2 <-> GPU worker READY: {}", ready);

    let mut pipe = GpuPipe { child, stdin, stdout };

    let mut pop: Vec<GpuGen> = priors.into_iter().map(|pads| GpuGen { pads, eval: None }).collect();
    let mut pink_refill: Vec<PinkGen<CHANNELS>> = Vec::new();
    let mut base_frame = ready["prefix_frames"].as_u64().unwrap_or(from_frame as u64) as usize;
    let mut base_stage = ready["prefix_gate"].as_u64().unwrap_or(6) as usize;
    let mut n = 0usize;
    let mut total_frames = 0u64;
    let mut best_pads: Vec<G1Pad> = Vec::new();
    let mut best_dones_max: usize = 0;
    let mut frozen_cmds: Vec<Vec<f64>> = Vec::new();
    let mut best_overall: (usize, u32, f64, Vec<Vec<f64>>) = (base_stage, 0, 0.0, Vec::new());

    let t0 = Instant::now();
    let mut step = 0usize;

    let rng_step = |bf: usize, nv: usize, j: usize| -> SmallRng {
        SmallRng::seed_from_u64(mix(
            cfg.seed ^ mix(cfg.salt ^ mix(bf as u64 ^ mix(nv as u64 ^ mix(j as u64 + 1)))),
        ))
    };

    while t0.elapsed().as_secs_f64() < seconds {
        step += 1;

        if pop.len() < cfg.pop {
            let mut rng = rng_step(base_frame, n, 0);
            let need = cfg.pop - pop.len();
            let init_len = cfg.h + n;
            for _ in 0..need {
                pop.push(GpuGen {
                    pads: G1Pad::pink_seq(&mut rng, init_len),
                    eval: None,
                });
            }
        }

        n += cfg.k.max(1);
        let len = n + cfg.h;

        let mut rng_fill = rng_step(base_frame, n, 0x5eed);
        while pink_refill.len() < pop.len() {
            pink_refill.push(PinkGen::<CHANNELS>::new(&mut rng_fill));
        }
        for (idx, g) in pop.iter_mut().enumerate() {
            if g.pads.len() < len {
                let add = len - g.pads.len();
                for _ in 0..add {
                    g.pads.push(G1Pad::from_pink(&mut pink_refill[idx], &mut rng_fill));
                }
                g.eval = None;
            }
        }

        let min_k = n.max(1);
        let flat = n.saturating_sub(1);
        let w_in = pop.len();

        // Stream [w_in, len, 12] f32 directly to GPU worker over binary pipe
        let mut req = Vec::with_capacity(24 + w_in * len * CHANNELS * 4);
        req.extend_from_slice(&1u32.to_le_bytes());
        req.extend_from_slice(&(w_in as u32).to_le_bytes());
        req.extend_from_slice(&(len as u32).to_le_bytes());
        req.extend_from_slice(&(min_k as u32).to_le_bytes());
        req.extend_from_slice(&(flat as u32).to_le_bytes());
        req.extend_from_slice(&0u32.to_le_bytes()); // obj_idx = 0 (unfrozen full 5-obj wall window!)
        for g in &pop {
            for t in 0..len {
                let u = g.pads[t].u;
                for &v in &u {
                    req.extend_from_slice(&v.to_le_bytes());
                }
            }
        }
        pipe.stdin.write_all(&req)?;
        pipe.stdin.flush()?;

        // Read per-world results: 48 bytes per world (<ddIIIIIIII)
        let mut res_buf = vec![0u8; w_in * 48];
        pipe.stdout.read_exact(&mut res_buf)?;
        for i in 0..w_in {
            let b = &res_buf[i * 48..(i + 1) * 48];
            let fitness = f64::from_le_bytes(b[0..8].try_into().unwrap());
            let end_x = f64::from_le_bytes(b[8..16].try_into().unwrap());
            let best_at = u32::from_le_bytes(b[16..20].try_into().unwrap()) as usize;
            let fd_raw = u32::from_le_bytes(b[20..24].try_into().unwrap());
            let first_done = (fd_raw != u32::MAX).then_some(fd_raw as usize);
            let dones_max = u32::from_le_bytes(b[24..28].try_into().unwrap()) as usize;
            let end_stage = u32::from_le_bytes(b[28..32].try_into().unwrap()) as usize;
            let end_dwell = u32::from_le_bytes(b[32..36].try_into().unwrap());
            let alive_len = u32::from_le_bytes(b[36..40].try_into().unwrap()) as usize;
            let stepped = u32::from_le_bytes(b[40..44].try_into().unwrap()) as usize;
            let end_code = u32::from_le_bytes(b[44..48].try_into().unwrap());
            total_frames += stepped as u64;
            pop[i].eval = Some(GpuEval {
                fitness,
                end_x,
                best_at,
                first_done,
                dones_max,
                end_stage,
                end_dwell,
                alive_len,
                stepped,
                end_code,
            });
        }

        // Read winner realized commands
        let mut win_hdr = [0u8; 8];
        pipe.stdout.read_exact(&mut win_hdr)?;
        let bi = u32::from_le_bytes(win_hdr[0..4].try_into().unwrap()) as usize;
        let b_len = u32::from_le_bytes(win_hdr[4..8].try_into().unwrap()) as usize;
        let mut cmd_bytes = vec![0u8; b_len * 32 * 4];
        pipe.stdout.read_exact(&mut cmd_bytes)?;
        let mut best_cmds = Vec::with_capacity(b_len);
        for t in 0..b_len {
            let mut row = Vec::with_capacity(32);
            for c in 0..32 {
                let off = (t * 32 + c) * 4;
                row.push(f32::from_le_bytes(cmd_bytes[off..off + 4].try_into().unwrap()) as f64);
            }
            best_cmds.push(row);
        }

        let best = pop[bi].eval.as_ref().ok_or_else(|| anyhow!("missing winner eval"))?;
        let b_stage = best.end_stage;
        let b_dwell = best.end_dwell;
        let b_x = best.end_x;
        let b_fit = best.fitness;
        let b_end = best.end_code;
        best_pads = pop[bi].pads.clone();
        best_dones_max = best.dones_max;

        let mut cand_full = frozen_cmds.clone();
        cand_full.extend(best_cmds.iter().cloned());
        if (b_stage, b_dwell, b_x) > (best_overall.0, best_overall.1, best_overall.2) {
            best_overall = (b_stage, b_dwell, b_x, cand_full.clone());
        }

        let elapsed = t0.elapsed().as_secs_f64();
        let fps = total_frames as f64 / elapsed.max(1e-6);
        println!(
            "rust+gpu step={:3} t={:5.1}s fps={:8.0} base_f={} n={:3} best=(stg={} dw={:2} x={:.3} fit={:+.1} end={}) overall=(stg={} dw={:2} x={:.3})",
            step, elapsed, fps, base_frame, n, b_stage, b_dwell, b_x, b_fit, b_end,
            best_overall.0, best_overall.1, best_overall.2
        );

        if b_stage == 8 {
            println!("*** RUST+GPU RhController REACHED 8/8 FULL NINJA GAUNTLET CLEAR!! ***");
            best_overall = (8, 12, b_x, cand_full);
            break;
        }

        // Exact sm64-AI-binds breed + anchor_best in Rust!
        let mut rng = rng_step(base_frame, n, cfg.g + 1);
        breed_gpu(&mut pop, cfg.pop, &mut rng, len);
        if cfg.anchor > 0.0 && best_dones_max > 0 && best_pads.len() >= best_dones_max {
            let elite = (cfg.pop / 4).max(1).min(pop.len());
            for g in pop[elite..].iter_mut() {
                if rng.random_bool(cfg.anchor.min(1.0)) {
                    if g.pads.len() < best_dones_max {
                        g.pads.resize(best_dones_max, G1Pad::default());
                    }
                    g.pads[..best_dones_max].copy_from_slice(&best_pads[..best_dones_max]);
                    g.eval = None;
                }
            }
        }

        // Freeze only when backward window exceeded
        let c = if cfg.back == 0 {
            n.min(b_len)
        } else if best_dones_max > 0 && n.saturating_sub(best_dones_max) >= cfg.back {
            best_dones_max.min(b_len)
        } else if n > cfg.back_max.max(cfg.back) {
            (n - cfg.back).min(b_len)
        } else {
            0
        };

        if c > 0 {
            let mut freq = Vec::with_capacity(8 + c * 32 * 4);
            freq.extend_from_slice(&2u32.to_le_bytes());
            freq.extend_from_slice(&(c as u32).to_le_bytes());
            for row in &best_cmds[..c] {
                for &v in row {
                    freq.extend_from_slice(&(v as f32).to_le_bytes());
                }
            }
            pipe.stdin.write_all(&freq)?;
            pipe.stdin.flush()?;
            let mut fresp = [0u8; 36];
            pipe.stdout.read_exact(&mut fresp)?;
            base_stage = u32::from_le_bytes(fresp[0..4].try_into().unwrap()) as usize;
            base_frame = u32::from_le_bytes(fresp[8..12].try_into().unwrap()) as usize;
            frozen_cmds.extend(best_cmds[..c].iter().cloned());
            n = n.saturating_sub(c);
            for g in &mut pop {
                let k = c.min(g.pads.len());
                g.pads.drain(..k);
                g.eval = None;
            }
        }
    }

    // Write full trajectory JSON (prefix + best_overall)
    let mut rep: serde_json::Value = serde_json::from_str(&std::fs::read_to_string(seed_replay)?)?;
    let mut prefix: Vec<serde_json::Value> = rep["commands"]
        .as_array()
        .ok_or_else(|| anyhow!("missing commands"))?
        .iter()
        .take(if from_frame > 0 { from_frame } else { usize::MAX })
        .cloned()
        .collect();
    for row in &best_overall.3 {
        prefix.push(json!(row));
    }
    let total_len = prefix.len();
    rep["commands"] = serde_json::Value::Array(prefix);
    rep["frames"] = json!(total_len);
    rep["stage"] = json!(best_overall.0);
    rep["finish"] = json!(best_overall.0 == 8);
    if let Some(obj) = rep.as_object_mut() {
        obj.remove("final_state_sha256");
    }
    std::fs::write(out_path, serde_json::to_string(&rep)? + "\n")?;
    println!(
        "Wrote Rust+GPU replay ({} frames, gpu_stage={}/8, gpu_x={:.3}) to {}",
        total_len,
        best_overall.0,
        best_overall.2,
        out_path.display()
    );
    Ok(())
}
