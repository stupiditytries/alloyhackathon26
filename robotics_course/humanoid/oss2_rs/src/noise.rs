//! Pink (1/f) noise generator adapted directly from
//! `sm64-AI-binds/objective-rrt-v2/search/src/noise.rs`.
//! Each channel is an independent 16-octave sum of AR(1) processes with time
//! constants 2, 4, ..., 2^16 frames (unit variance, stationary from frame 0).

use rand::Rng;
use rand::rngs::SmallRng;

const OCTAVES: usize = 16;

fn gauss(rng: &mut SmallRng) -> f32 {
    let u1: f32 = rng.random_range(1e-7..1.0);
    let u2: f32 = rng.random();
    (-2.0 * u1.ln()).sqrt() * (std::f32::consts::TAU * u2).cos()
}

/// Standard normal CDF (Abramowitz & Stegun 7.1.26) — maps N(0,1) -> U(0,1).
pub fn phi(z: f32) -> f32 {
    let x = z as f64 / std::f64::consts::SQRT_2;
    let t = 1.0 / (1.0 + 0.3275911 * x.abs());
    let y = 1.0
        - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t
            + 0.254829592)
            * t
            * (-x * x).exp();
    (0.5 * (1.0 + if x >= 0.0 { y } else { -y })) as f32
}

#[derive(Clone)]
struct Pink {
    rho: [f32; OCTAVES],
    gain: f32,
    x: [f32; OCTAVES],
}

impl Pink {
    fn new(rng: &mut SmallRng) -> Self {
        let mut rho = [0.0; OCTAVES];
        let mut x = [0.0; OCTAVES];
        for k in 0..OCTAVES {
            rho[k] = 1.0 - 1.0 / 2f32.powi(k as i32 + 1);
            x[k] = gauss(rng);
        }
        Self {
            rho,
            gain: (1.0 / OCTAVES as f32).sqrt(),
            x,
        }
    }

    fn next(&mut self, rng: &mut SmallRng) -> f32 {
        let mut sum = 0.0;
        for k in 0..OCTAVES {
            let r = self.rho[k];
            self.x[k] = r * self.x[k] + (1.0 - r * r).sqrt() * gauss(rng);
            sum += self.x[k];
        }
        sum * self.gain
    }
}

/// Persistent C-channel 1/f pink noise generator for incremental rolling-horizon refills.
#[derive(Clone)]
pub struct PinkGen<const C: usize> {
    ch: [Pink; C],
}

impl<const C: usize> PinkGen<C> {
    pub fn new(rng: &mut SmallRng) -> Self {
        Self {
            ch: std::array::from_fn(|_| Pink::new(rng)),
        }
    }

    /// Returns C channels mapped uniformly into [-1.0, 1.0] via standard normal CDF.
    pub fn next_unit(&mut self, rng: &mut SmallRng) -> [f32; C] {
        std::array::from_fn(|i| (2.0 * phi(self.ch[i].next(rng)) - 1.0).clamp(-1.0, 1.0))
    }

    /// Returns C channels as raw zero-mean unit-variance 1/f Gaussian samples.
    pub fn next_gauss(&mut self, rng: &mut SmallRng) -> [f32; C] {
        std::array::from_fn(|i| self.ch[i].next(rng))
    }
}
