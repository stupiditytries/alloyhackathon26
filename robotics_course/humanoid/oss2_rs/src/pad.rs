//! Compact per-frame continuous control pad (`G1Pad`) for the rolling-horizon GA.
//! Realizes cleanly into exact 32-float `Gauntlet` commands (`RawCmd::Overlay`).

use crate::noise::PinkGen;
use crate::sim::{G1Sim, G1State, NU, RawCmd};
use rand::rngs::SmallRng;

pub const CHANNELS: usize = 12;

/// Normalized continuous control vector in [-1, 1]^12 per frame:
///  0: speed       -> [-0.15, 2.35] m/s (heading-aligned forward command)
///  1: lat_bias    -> [-0.35, 0.35] m   (lateral target offset around stage target_y)
///  2: yaw_bias    -> [-0.30, 0.30] rad/s (yaw rate bias on top of stabilizer)
///  3: sw_hip      -> [-0.62, 0.62] rad (swing-leg hip_pitch overlay)
///  4: sw_knee     -> [-0.62, 0.62] rad (swing-leg knee overlay)
///  5: sw_ank      -> [-0.62, 0.62] rad (swing-leg ankle_pitch overlay)
///  6: st_hip      -> [-0.62, 0.62] rad (stance-leg hip_pitch overlay)
///  7: st_knee     -> [-0.62, 0.62] rad (stance-leg knee overlay)
///  8: st_ank      -> [-0.62, 0.62] rad (stance-leg ankle_pitch overlay)
///  9: waist_p     -> [-0.52, 0.52] rad (waist_pitch lean)
/// 10: sh_p        -> [-0.62, 0.62] rad (shoulder_pitch arm clearance/swing)
/// 11: elbow_p     -> [-0.62, 0.62] rad (elbow tuck)
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct G1Pad {
    pub u: [f32; CHANNELS],
}

impl Default for G1Pad {
    fn default() -> Self {
        // Gentle neutral standing/walking pad
        Self {
            u: [-0.88, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        }
    }
}

impl G1Pad {
    pub fn from_pink(pg: &mut PinkGen<CHANNELS>, rng: &mut SmallRng) -> Self {
        // Keep initial 1/f pink noise smoothly centered in the stable walking/climbing basin:
        // forward speed biased positive, lateral/yaw gentle, joint overlays moderate (mutations can reach full [-1, 1]).
        let g = pg.next_gauss(rng);
        let mut u = [0.0f32; CHANNELS];
        u[0] = (0.45 + 0.45 * g[0]).clamp(-1.0, 1.0);  // speed ~ 1.65 +/- 0.55 m/s
        u[1] = (0.25 * g[1]).clamp(-1.0, 1.0);          // gentle lateral bias
        u[2] = (0.20 * g[2]).clamp(-1.0, 1.0);          // gentle yaw bias
        for ch in 3..CHANNELS {
            u[ch] = (0.52 * g[ch]).clamp(-1.0, 1.0);    // ~ +/- 0.32 rad smooth 1/f climbing wave
        }
        Self { u }
    }

    pub fn pink_seq(rng: &mut SmallRng, n: usize) -> Vec<Self> {
        let mut pg = PinkGen::<CHANNELS>::new(rng);
        (0..n).map(|_| Self::from_pink(&mut pg, rng)).collect()
    }

    /// Map a warm-start physical tuple into normalized [-1, 1] channels.
    #[allow(clippy::too_many_arguments)]
    pub fn from_physical(
        speed: f64,
        lat_bias: f64,
        yaw_bias: f64,
        sw_hip: f64,
        sw_knee: f64,
        sw_ank: f64,
        st_hip: f64,
        st_knee: f64,
        st_ank: f64,
        waist_p: f64,
        sh_p: f64,
        elbow_p: f64,
    ) -> Self {
        let map = |v: f64, lo: f64, hi: f64| -> f32 {
            ((2.0 * (v - lo) / (hi - lo) - 1.0).clamp(-1.0, 1.0)) as f32
        };
        Self {
            u: [
                map(speed, -0.15, 2.35),
                map(lat_bias, -0.35, 0.35),
                map(yaw_bias, -0.30, 0.30),
                map(sw_hip, -0.62, 0.62),
                map(sw_knee, -0.62, 0.62),
                map(sw_ank, -0.62, 0.62),
                map(st_hip, -0.62, 0.62),
                map(st_knee, -0.62, 0.62),
                map(st_ank, -0.62, 0.62),
                map(waist_p, -0.52, 0.52),
                map(sh_p, -0.62, 0.62),
                map(elbow_p, -0.62, 0.62),
            ],
        }
    }

    /// Realize this pad into an exact 32-float `Gauntlet` command at `state`.
    pub fn to_raw_cmd(&self, sim: &G1Sim, state: &G1State, target_y: f64) -> RawCmd {
        let unmap = |u: f32, lo: f64, hi: f64| -> f64 {
            lo + 0.5 * (u.clamp(-1.0, 1.0) as f64 + 1.0) * (hi - lo)
        };
        let speed = unmap(self.u[0], -0.50, 2.45);
        let lat_bias = unmap(self.u[1], -0.45, 0.45);
        let yaw_bias = unmap(self.u[2], -0.55, 0.55);
        let sw_hip = unmap(self.u[3], -0.62, 0.62);
        let sw_knee = unmap(self.u[4], -0.62, 0.62);
        let sw_ank = unmap(self.u[5], -0.62, 0.62);
        let st_hip = unmap(self.u[6], -0.62, 0.62);
        let st_knee = unmap(self.u[7], -0.62, 0.62);
        let st_ank = unmap(self.u[8], -0.62, 0.62);
        let waist_p = unmap(self.u[9], -0.52, 0.52);
        let sh_p = unmap(self.u[10], -0.62, 0.62);
        let elbow_p = unmap(self.u[11], -0.62, 0.62);

        let y_cmd = ((target_y + lat_bias - state.r.xyz[1]) * 2.2).clamp(-0.45, 0.45);
        let yaw_cmd = (-2.0 * state.r.yaw + yaw_bias).clamp(-0.65, 0.65);
        let cy = state.r.yaw.cos();
        let sy = state.r.yaw.sin();
        let vx = (cy * speed + sy * y_cmd).clamp(-0.55, 2.45);
        let vy = (-sy * speed + cy * y_cmd).clamp(-0.45, 0.45);

        let j = &sim.joints;
        let mut ov = [0.0; NU];
        ov[j.waist_pitch] = waist_p;
        ov[j.left_shoulder_pitch] = sh_p;
        ov[j.right_shoulder_pitch] = sh_p;
        ov[j.left_elbow] = elbow_p;
        ov[j.right_elbow] = elbow_p;

        // Independent left (channels 3..6) and right (channels 6..9) leg overlays!
        // Lets the GA reach one leg far forward onto warp_crest/finish while pushing off with the other,
        // without discontinuous stance-flip artifacts during airborne/double-support transitions.
        ov[j.left_hip_pitch] = sw_hip;
        ov[j.left_knee] = sw_knee;
        ov[j.left_ankle_pitch] = sw_ank;
        ov[j.right_hip_pitch] = st_hip;
        ov[j.right_knee] = st_knee;
        ov[j.right_ankle_pitch] = st_ank;

        RawCmd::Overlay([vx, vy, yaw_cmd], ov)
    }
}
