//! Rolling-horizon GA controller (`RhController`) adapted directly from
//! `sm64-AI-binds/objective-rrt-v2/search/src/ga/rhstep.rs` and `ga.rs`.
//!
//! Preserves:
//! - Persistent shifted population (`pop`, lookahead `h`, commit `k`, gens `g`)
//! - Per-slot 1/f `PinkGen` incremental refills (never collapses to white noise)
//! - Multi-objective forward window with discounted ETA-decrease fitness (`play`)
//! - Anti-pre-death-peak penalty (`fitness -= death_disc * death`)
//! - Exact `rank`: fitness -> earlier first done -> earlier peak
//! - Block crossover + pink span splice + continuous bias/nudge + cut-refill (`breed`)
//! - `anchor_best`: half of children lock prefix up to best plan's latest objective meet
//! - True `back` backward window: keeps base `B` at least `back` frames behind the frontier
//!   (rounded to an objective meet) so the GA re-optimizes approaches through earlier gates!

use anyhow::Result;
use rand::rngs::SmallRng;
use rand::{Rng, SeedableRng};
use rayon::prelude::*;
use std::cmp::Ordering;
use std::sync::atomic::{AtomicUsize, Ordering as AtomicOrd};

use crate::noise::PinkGen;
use crate::objectives::{Eta, Objective};
use crate::pad::{CHANNELS, G1Pad};
use crate::sim::{G1Factory, G1Save, G1Sim, G1State, RawCmd};

#[derive(Clone, Debug)]
pub struct RhConfig {
    pub pop: usize,
    pub h: usize,
    pub k: usize,
    pub g: usize,
    pub gamma: f64,
    pub bonus: f64,
    pub death: f64,
    pub back: usize,
    pub back_max: usize,
    pub anchor: f64,
    pub window: usize,
    pub seed: u64,
    pub salt: u64,
    pub threads: usize,
}

impl Default for RhConfig {
    fn default() -> Self {
        Self {
            pop: 128,
            h: 160,
            k: 2,
            g: 2,
            gamma: 0.99,
            bonus: 350.0,
            death: 55.0,
            back: 50,
            back_max: 220,
            anchor: 0.5,
            window: 3,
            seed: 1,
            salt: 0,
            threads: 10,
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum End {
    Horizon,
    Done,
    Died,
}

struct Eval {
    pads: Vec<G1Pad>,
    realized: Vec<RawCmd>,
    dones: Vec<usize>,
    end: End,
    fitness: f64,
    at: usize,
    stepped: usize,
    end_stage: usize,
    end_x: f64,
    end_dwell: u32,
    end_eta: f64,
}

fn rank(a: &Eval, b: &Eval) -> Ordering {
    a.fitness
        .total_cmp(&b.fitness)
        .then_with(|| match (a.dones.first(), b.dones.first()) {
            (Some(x), Some(y)) => y.cmp(x),
            (Some(_), None) => Ordering::Greater,
            (None, Some(_)) => Ordering::Less,
            (None, None) => Ordering::Equal,
        })
        .then_with(|| b.at.cmp(&a.at))
}

struct Gen {
    pads: Vec<G1Pad>,
    eval: Option<Eval>,
}

impl Gen {
    fn new(pads: Vec<G1Pad>) -> Self {
        Self { pads, eval: None }
    }
}

struct Worker {
    cur: G1Sim,
    tmp: G1Sim,
}

fn mix(mut x: u64) -> u64 {
    x ^= x >> 30;
    x = x.wrapping_mul(0xbf58476d1ce4e5b9);
    x ^= x >> 27;
    x = x.wrapping_mul(0x94d049bb133111eb);
    x ^ (x >> 31)
}

/// Exact port of `ga.rs::play()` for G1Sim + continuous `G1Pad` plans.
#[allow(clippy::too_many_arguments)]
fn play(
    sim: &mut G1Sim,
    stages: &[&dyn Objective],
    start_state: &G1State,
    pads: &[G1Pad],
    len: usize,
    min_k: usize,
    flat: usize,
    gamma: f64,
    bonus: f64,
    death: f64,
) -> Result<Eval> {
    let mut stage = 0usize;
    let mut prev = 0.0;
    while stage < stages.len() {
        let e0 = stages[stage].eta(start_state);
        if e0.done() {
            stage += 1;
            continue;
        }
        prev = e0.frames();
        break;
    }

    let mut cur_state = *start_state;
    let mut out_pads = Vec::with_capacity(len);
    let mut realized = Vec::with_capacity(len);
    let mut dones = Vec::new();
    let mut end = End::Horizon;
    let mut stepped = 0usize;

    let mut best_x_seen = start_state.r.xyz[0];
    let mut best_stage_seen = start_state.stage;
    let mut best_dwell_seen = start_state.dwell;
    let mut at_x = start_state.r.xyz[0];
    let mut sums = Vec::with_capacity(len);
    let mut xs = Vec::with_capacity(len);
    let mut sum = 0.0_f64;
    let mut disc = 1.0_f64;
    let mut death_disc = 0.0_f64;

    let mut push_reward = |r: f64, sums: &mut Vec<f64>| -> f64 {
        let d = disc;
        sum += d * r;
        if sums.len() >= flat {
            disc *= gamma;
        }
        sums.push(sum);
        d
    };

    for f in 0..len {
        if stage >= stages.len() {
            end = End::Done;
            break;
        }
        let Some(&pad) = pads.get(f) else { break };
        let obj = stages[stage];
        let raw = pad.to_raw_cmd(sim, &cur_state, obj.target_y());
        let st = sim.step(&raw)?;
        stepped += 1;

        if st.fallen {
            death_disc = push_reward(-death, &mut sums);
            end = End::Died;
            cur_state = st;
            break;
        }

        let eta = obj.eta(&st);
        if matches!(eta, Eta::Lost) || (!eta.done() && !eta.frames().is_finite()) {
            death_disc = push_reward(-death, &mut sums);
            end = End::Died;
            cur_state = st;
            break;
        }

        out_pads.push(pad);
        realized.push(raw);
        if st.r.xyz[0] > best_x_seen { best_x_seen = st.r.xyz[0]; }
        if st.stage > best_stage_seen { best_stage_seen = st.stage; }
        if st.dwell > best_dwell_seen { best_dwell_seen = st.dwell; }
        xs.push(st.r.xyz[0]);

        let mut r = prev - eta.frames();
        if eta.done() {
            r += bonus;
            dones.push(f + 1);
            stage += 1;
            while stage < stages.len() {
                let e2 = stages[stage].eta(&st);
                if e2.done() {
                    r += bonus;
                    dones.push(f + 1);
                    stage += 1;
                    continue;
                }
                prev = e2.frames();
                break;
            }
        } else {
            prev = eta.frames();
        }
        push_reward(r, &mut sums);
        cur_state = st;

        if stage >= stages.len() {
            end = End::Done;
            break;
        }
    }

    let min_t = min_k.min(sums.len()).max(1);
    let (mut fitness, mut at) = (f64::NEG_INFINITY, 0usize);
    if let Some((i, &s)) = sums
        .iter()
        .enumerate()
        .skip(min_t - 1)
        .max_by(|a, b| a.1.total_cmp(&b.1).then(b.0.cmp(&a.0)))
    {
        fitness = s;
        // Exact anti-pre-death-peak rule from `sm64-AI-binds/search/src/ga.rs:1053`!
        if end == End::Died && dones.is_empty() && i + 1 < sums.len() {
            fitness -= death_disc * death;
        }
        at = i + 1;
        at_x = xs.get(i).copied().unwrap_or(best_x_seen);
    }

    Ok(Eval {
        pads: out_pads,
        realized,
        dones,
        end,
        fitness,
        at,
        stepped,
        end_stage: best_stage_seen,
        end_x: best_x_seen.max(at_x),
        end_dwell: best_dwell_seen,
        end_eta: if stage < stages.len() { prev } else { 0.0 },
    })
}

/// Exact port of `ga.rs::child` & `breed` for continuous 12-channel `G1Pad` trajectories.
fn child(parents: &[Gen], rng: &mut SmallRng, h: usize) -> Gen {
    let p = &parents[rng.random_range(0..parents.len())];
    let mut g = p.pads.clone();

    // 30% block crossover (runs of ~25 frames; sometimes mixing velocity channels 0..3 with leg/body overlays 3..12!)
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
        return Gen::new(c);
    }

    let len = g.len().max(1);
    let active = p
        .eval
        .as_ref()
        .map(|e| e.stepped)
        .unwrap_or(len)
        .clamp(4, len);
    // Focus 90% of mutations inside the live pre-death horizon [0..active] so we never
    // waste 85%+ of rollouts mutating dead air after a fall!
    let span = if rng.random_bool(0.90) { active } else { len };
    let a = rng.random_range(0..span);
    let op = rng.random_range(0..5u8);
    match op {
        0 => {
            // Smooth pink-noise perturbation added to a span [a..b] of 4..45 frames
            let max_w = (span.saturating_sub(a)).clamp(4, 45);
            let b = (a + rng.random_range(3..=max_w)).min(g.len());
            let scale = rng.random_range(0.12_f32..0.55_f32);
            let mut pg = PinkGen::<CHANNELS>::new(rng);
            // Option to perturb subset of channels (legs only, vel only, or all)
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
            // Constant directional/posture shift over a window [a..b] (like SM64's stick turn op!)
            let max_w = (span.saturating_sub(a)).clamp(6, 50);
            let b = (a + rng.random_range(4..=max_w)).min(g.len());
            let mut shift = [0.0f32; CHANNELS];
            for s in &mut shift {
                if rng.random_bool(0.50) {
                    *s = rng.random_range(-0.45_f32..0.45_f32);
                }
            }
            for pad in &mut g[a.min(b)..b] {
                for ch in 0..CHANNELS {
                    pad.u[ch] = (pad.u[ch] + shift[ch]).clamp(-1.0, 1.0);
                }
            }
        }
        2 => {
            // Splice a fresh pink-noise segment over [a..b]
            let max_w = (span.saturating_sub(a)).clamp(5, 35);
            let b = (a + rng.random_range(4..=max_w)).min(h);
            g.truncate(h);
            let seg = G1Pad::pink_seq(rng, b.saturating_sub(a).max(1));
            let lo = a.min(g.len());
            let hi = b.min(g.len());
            g.splice(lo..hi, seg);
            g.truncate(h);
        }
        3 => {
            // Fine local gaussian polish across the active window
            let max_w = (span.saturating_sub(a)).clamp(6, 40);
            let b = (a + rng.random_range(4..=max_w)).min(g.len());
            let sigma = rng.random_range(0.05_f32..0.22_f32);
            let mut pg = PinkGen::<CHANNELS>::new(rng);
            for pad in &mut g[a.min(b)..b] {
                let d = pg.next_gauss(rng);
                for ch in 0..CHANNELS {
                    pad.u[ch] = (pad.u[ch] + sigma * d[ch]).clamp(-1.0, 1.0);
                }
            }
        }
        _ => {
            // Cut at `a`, refill with fresh pink noise
            g.truncate(a);
            g.extend(G1Pad::pink_seq(rng, h.saturating_sub(a)));
        }
    }
    if g.len() < h {
        g.extend(G1Pad::pink_seq(rng, h - g.len()));
    }
    Gen::new(g)
}

fn breed(pop: &mut Vec<Gen>, n: usize, rng: &mut SmallRng, h: usize) {
    pop.sort_by(|a, b| match (&a.eval, &b.eval) {
        (Some(x), Some(y)) => rank(y, x),
        (Some(_), None) => Ordering::Less,
        (None, Some(_)) => Ordering::Greater,
        (None, None) => Ordering::Equal,
    });
    let elite_cap = (n / 4).max(1).min(pop.len());
    // Deduplicate identical-trajectory clones in the elite pool so diversity never collapses!
    let mut kept: Vec<Gen> = Vec::with_capacity(n);
    let mut seen: Vec<(usize, i64, i64)> = Vec::with_capacity(elite_cap);
    let mut overflow: Vec<Gen> = Vec::new();
    for g in pop.drain(..) {
        if kept.len() < elite_cap {
            let sig = g.eval.as_ref().map(|e| {
                (e.stepped, (e.fitness * 4.0).round() as i64, (e.end_x * 100.0).round() as i64)
            });
            if let Some(s) = sig {
                if !seen.contains(&s) {
                    seen.push(s);
                    kept.push(g);
                    continue;
                }
            }
            overflow.push(g);
        }
    }
    for g in overflow {
        if kept.len() >= elite_cap {
            break;
        }
        kept.push(g);
    }
    let elite = kept.len().max(1);
    *pop = kept;
    let immigrants = (n / 8).max(2);
    let child_target = n.saturating_sub(immigrants);
    while pop.len() < child_target {
        let c = child(&pop[..elite], rng, h);
        pop.push(c);
    }
    while pop.len() < n {
        pop.push(Gen::new(G1Pad::pink_seq(rng, h)));
    }
}

pub struct StepOut {
    pub frozen_cmds: Vec<RawCmd>,
    pub best_full_cmds: Vec<RawCmd>,
    pub best_end_stage: usize,
    pub best_end_x: f64,
    pub best_end_dwell: u32,
    pub best_done_all: bool,
    pub best_fitness: f64,
    pub best_eta: f64,
    pub met_frozen: usize,
    pub frontier: usize,
    pub frames_stepped: u64,
    pub best_end: End,
}

pub struct RhController {
    pub cfg: RhConfig,
    workers: Vec<Worker>,
    pool: rayon::ThreadPool,
    pop: Vec<Gen>,
    pink_refill: Vec<PinkGen<CHANNELS>>,
    base_state: G1State,
    pub generation: u64,
    pub total_frames: u64,
    pub anchored: u64,
    n: usize,
    best_pads: Vec<G1Pad>,
    best_dones: Vec<usize>,
}

impl RhController {
    pub fn new(factory: &G1Factory, base_save: &G1Save, base_state: G1State, cfg: RhConfig) -> Result<Self> {
        let threads = cfg.threads.max(1);
        let pool = rayon::ThreadPoolBuilder::new().num_threads(threads).build()?;
        let mut workers = Vec::with_capacity(threads);
        for _ in 0..threads {
            let mut cur = factory.spawn()?;
            cur.load_state(base_save);
            let mut tmp = factory.spawn()?;
            tmp.load_state(base_save);
            workers.push(Worker { cur, tmp });
        }
        Ok(Self {
            cfg,
            workers,
            pool,
            pop: Vec::new(),
            pink_refill: Vec::new(),
            base_state,
            generation: 0,
            total_frames: 0,
            anchored: 0,
            n: 0,
            best_pads: Vec::new(),
            best_dones: Vec::new(),
        })
    }

    pub fn inject(&mut self, plans: Vec<Vec<G1Pad>>) {
        for p in plans {
            self.pop.push(Gen::new(p));
        }
    }

    pub fn base_state(&self) -> G1State {
        self.base_state
    }

    fn rng(&self, j: usize) -> SmallRng {
        let f = self.base_state.frame as u64;
        let n = self.n as u64;
        SmallRng::seed_from_u64(mix(
            self.cfg.seed
                ^ mix(self.cfg.salt
                    ^ mix(f ^ mix(n ^ mix(self.generation ^ mix(j as u64 + 1))))),
        ))
    }

    fn evaluate(&mut self, stages: &[&dyn Objective], len: usize, min_k: usize, flat: usize) -> Result<()> {
        let todo: Vec<usize> = (0..self.pop.len())
            .filter(|&i| self.pop[i].eval.is_none())
            .collect();
        if todo.is_empty() {
            return Ok(());
        }
        let pop = &self.pop;
        let base_state = self.base_state;
        let gamma = self.cfg.gamma;
        let bonus = self.cfg.bonus;
        let death = self.cfg.death;
        let next = AtomicUsize::new(0);

        let results: Vec<Result<Vec<(usize, Eval)>>> = self.pool.install(|| {
            self.workers
                .par_iter_mut()
                .map(|w| {
                    let mut out = Vec::new();
                    loop {
                        let j = next.fetch_add(1, AtomicOrd::Relaxed);
                        let Some(&i) = todo.get(j) else { break };
                        w.tmp.sync_from(&w.cur);
                        let e = play(
                            &mut w.tmp,
                            stages,
                            &base_state,
                            &pop[i].pads,
                            len,
                            min_k,
                            flat,
                            gamma,
                            bonus,
                            death,
                        )?;
                        out.push((i, e));
                    }
                    Ok(out)
                })
                .collect()
        });

        for r in results {
            for (i, e) in r? {
                self.total_frames += e.stepped as u64;
                self.pop[i].eval = Some(e);
            }
        }
        Ok(())
    }

    fn anchor_best(&mut self, rng: &mut SmallRng) {
        let share = self.cfg.anchor;
        let Some(&keep) = self.best_dones.iter().max() else {
            return;
        };
        if share <= 0.0 || keep == 0 || self.best_pads.len() < keep {
            return;
        }
        let elite = (self.cfg.pop / 4).max(1).min(self.pop.len());
        for g in self.pop[elite..].iter_mut() {
            if !rng.random_bool(share.min(1.0)) {
                continue;
            }
            if g.pads.len() < keep {
                g.pads.resize(keep, G1Pad::default());
            }
            g.pads[..keep].copy_from_slice(&self.best_pads[..keep]);
            g.eval = None;
            self.anchored += 1;
        }
    }

    pub fn step(&mut self, stages: &[&dyn Objective]) -> Result<StepOut> {
        anyhow::ensure!(!stages.is_empty(), "rh: empty objective window");
        let f0 = self.total_frames;
        let h = self.cfg.h;

        // Populate initial pink-noise population if smaller than cfg.pop
        if self.pop.len() < self.cfg.pop {
            let mut rng = self.rng(0);
            let need = self.cfg.pop - self.pop.len();
            let init_len = h + self.n;
            for _ in 0..need {
                self.pop.push(Gen::new(G1Pad::pink_seq(&mut rng, init_len)));
            }
        }

        // Advance frontier by k frames
        self.n += self.cfg.k.max(1);
        let n = self.n;
        let len = n + h;

        // Persistent per-slot 1/f pink-noise tail refill (exact rhstep.rs pattern!)
        let mut rng_fill = self.rng(0x5eed);
        while self.pink_refill.len() < self.pop.len() {
            self.pink_refill.push(PinkGen::<CHANNELS>::new(&mut rng_fill));
        }
        for (idx, g) in self.pop.iter_mut().enumerate() {
            if g.pads.len() < len {
                let add = len - g.pads.len();
                for _ in 0..add {
                    g.pads.push(G1Pad::from_pink(&mut self.pink_refill[idx], &mut rng_fill));
                }
                g.eval = None;
            }
        }

        let min_k = n.max(1);
        let flat = n.saturating_sub(1);

        for gi in 0..self.cfg.g.max(1) {
            self.evaluate(stages, len, min_k, flat)?;
            self.generation += 1;
            if gi + 1 < self.cfg.g {
                if let Some(bi) = (0..self.pop.len())
                    .filter(|&i| self.pop[i].eval.is_some())
                    .max_by(|&a, &b| {
                        rank(
                            self.pop[a].eval.as_ref().unwrap(),
                            self.pop[b].eval.as_ref().unwrap(),
                        )
                    })
                {
                    let best = self.pop[bi].eval.as_ref().unwrap();
                    self.best_pads = self.pop[bi].pads.clone();
                    self.best_dones = best.dones.iter().copied().filter(|&d| d <= n).collect();
                }
                let mut rng = self.rng(gi + 1);
                breed(&mut self.pop, self.cfg.pop, &mut rng, len);
                self.anchor_best(&mut rng);
            }
        }
        self.evaluate(stages, len, min_k, flat)?;

        let bi = (0..self.pop.len())
            .filter(|&i| self.pop[i].eval.is_some())
            .max_by(|&a, &b| {
                rank(
                    self.pop[a].eval.as_ref().unwrap(),
                    self.pop[b].eval.as_ref().unwrap(),
                )
            })
            .unwrap();
        let best = self.pop[bi].eval.as_ref().unwrap();
        let best_fitness = best.fitness;
        let best_end = best.end;
        let best_done_all = best.end == End::Done;
        let best_end_stage = best.end_stage;
        let best_end_x = best.end_x;
        let best_end_dwell = best.end_dwell;
        let best_eta = best.end_eta;
        let best_full_cmds = best.realized.clone();
        let reach = best.pads.len();

        self.best_pads = self.pop[bi].pads.clone();
        self.best_dones = best.dones.iter().copied().filter(|&d| d <= n).collect();

        // Exact backward-window freeze logic from `rhstep.rs:687-700`, hardened against
        // suicidal freezes on dying rollouts (Godfather Secret #5: never commit within
        // 20 frames of a fall, and never let `n` run away past `reach` while stuck!).
        if best_end == End::Died {
            self.n = self.n.min(reach.saturating_add(16));
        }
        let back = self.cfg.back;
        let mut c = if best_end_stage >= 8 {
            reach
        } else if back == 0 {
            let mut c = n.min(reach);
            if let Some(&d) = best.dones.first() {
                c = c.min(d);
            }
            c
        } else {
            let mut c = self
                .best_dones
                .iter()
                .copied()
                .filter(|&d| n.saturating_sub(d) >= back)
                .max()
                .unwrap_or(0);
            if c == 0 && n > self.cfg.back_max.max(back) {
                c = n - back;
            }
            c.min(reach)
        };
        if best_end == End::Died && best_end_stage < 8 && reach.saturating_sub(c) < 24 {
            c = 0;
        }

        // Breed on this generation's ranking, anchored to latest objective meet, then freeze & shift
        let mut rng = self.rng(self.cfg.g + 1);
        breed(&mut self.pop, self.cfg.pop, &mut rng, len);
        self.anchor_best(&mut rng);

        let mut frozen_cmds = Vec::new();
        let mut met_frozen = 0usize;

        if c > 0 {
            let freeze_cmds = best_full_cmds[..c].to_vec();
            let met_before = self.count_met_at_base(stages);
            self.pool.install(|| {
                self.workers.par_iter_mut().for_each(|w| {
                    for cmd in &freeze_cmds {
                        let _ = w.cur.step(cmd);
                    }
                });
            });
            self.total_frames += (c * self.workers.len()) as u64;
            self.base_state = self.workers[0].cur.read();
            let met_after = self.count_met_at_base(stages);
            met_frozen = met_after.saturating_sub(met_before);
            frozen_cmds = freeze_cmds;

            self.n = self.n.saturating_sub(c);
            let drain_b = c.min(self.best_pads.len());
            self.best_pads.drain(..drain_b);
            self.best_dones = self
                .best_dones
                .iter()
                .filter(|&&d| d > c)
                .map(|&d| d - c)
                .collect();
            for g in &mut self.pop {
                let k = c.min(g.pads.len());
                g.pads.drain(..k);
                g.eval = None;
            }
        }

        Ok(StepOut {
            frozen_cmds,
            best_full_cmds,
            best_end_stage,
            best_end_x,
            best_end_dwell,
            best_done_all,
            best_fitness,
            best_eta,
            met_frozen,
            frontier: self.n,
            frames_stepped: self.total_frames - f0,
            best_end,
        })
    }

    fn count_met_at_base(&self, stages: &[&dyn Objective]) -> usize {
        let mut m = 0;
        for obj in stages {
            if obj.eta(&self.base_state).done() {
                m += 1;
            } else {
                break;
            }
        }
        m
    }
}
