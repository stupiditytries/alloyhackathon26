//! Ordered multi-objective window with monotonic frame-scale ETAs,
//! directly mirroring `obrrt_core::Objective` / `Eta` from `sm64-AI-binds`.

use crate::sim::{Atlas, G1State};

#[derive(Clone, Copy, Debug)]
pub enum Eta {
    Done,
    Lost,
    Frames(f64),
}

impl Eta {
    pub fn done(self) -> bool {
        matches!(self, Eta::Done)
    }

    pub fn frames(self) -> f64 {
        match self {
            Eta::Done => 0.0,
            Eta::Lost => f64::INFINITY,
            Eta::Frames(x) => x,
        }
    }
}

pub trait Objective: Send + Sync {
    fn key(&self) -> String;
    fn target_y(&self) -> f64;
    fn eta(&self, st: &G1State) -> Eta;
}

/// Reach a native Gauntlet stage (`stage >= target_stage`).
pub struct StageObj {
    pub name: String,
    pub target_stage: usize,
    pub gate_x: f64,
    pub target_y: f64,
    pub is_ball: bool,
    pub is_finish: bool,
}

impl Objective for StageObj {
    fn key(&self) -> String {
        self.name.clone()
    }

    fn target_y(&self) -> f64 {
        self.target_y
    }

    fn eta(&self, st: &G1State) -> Eta {
        if st.fallen {
            return Eta::Lost;
        }
        if st.stage >= self.target_stage {
            return Eta::Done;
        }
        let x = st.r.xyz[0];
        let y = st.r.xyz[1];
        let vx = st.r.vel[0];
        let vy = st.r.vel[1];
        // Express ETA on a 200-per-meter scale so climbing progress outweighs a fall penalty
        // (avoids coward local optimum of standing still before the 12 cm riser!).
        let dist = (self.gate_x - x).max(0.0);
        let lat = (self.target_y - y).abs();
        let mut frames = 200.0 * dist
            + 90.0 * lat
            + 18.0 * st.r.yaw.abs()
            + 20.0 * st.r.pitch.abs()
            + 30.0 * (1.0 - st.r.upright).max(0.0);
        if self.is_finish {
            // Guide into finish zone x in [8.88, 9.35] and decelerate to < 0.17 m/s for 12 frames!
            let horiz_spd = vx.hypot(vy);
            let overshoot = (x - 9.35).max(0.0);
            let rem_dwell = 12u32.saturating_sub(st.dwell) as f64;
            let lead_foot_x = st.r.left_foot[0].max(st.r.right_foot[0]);
            frames = 220.0 * dist
                + 90.0 * (8.65 - lead_foot_x).max(0.0)
                + 150.0 * (2.08 - st.r.xyz[2]).max(0.0)
                + 260.0 * overshoot
                + 100.0 * lat
                + 110.0 * (horiz_spd - 0.12).max(0.0)
                + 16.0 * rem_dwell
                + 35.0 * st.r.pitch.abs()
                + 60.0 * (1.0 - st.r.upright).max(0.0)
                + 18.0 * st.r.yaw.abs();
        } else if self.target_stage == 7 {
            // Warped wall crest: pull BOTH lead foot AND pelvis up and forward with strong
            // forward speed while staying upright so the G1 vaults cleanly over the lip!
            let lead_foot_x = st.r.left_foot[0].max(st.r.right_foot[0]);
            let lead_foot_z = st.r.left_foot[2].max(st.r.right_foot[2]);
            frames = 220.0 * dist
                + 160.0 * (8.60 - lead_foot_x).max(0.0)
                + 160.0 * (1.42 - lead_foot_z).max(0.0)
                + 160.0 * (1.92 - st.r.xyz[2]).max(0.0)
                + 45.0 * (1.50 - vx).max(0.0)
                + 90.0 * lat
                + 40.0 * st.r.pitch.abs()
                + 80.0 * (1.0 - st.r.upright).max(0.0)
                + 18.0 * st.r.yaw.abs();
        } else if self.is_ball {
            let lead_foot_x = st.r.left_foot[0].max(st.r.right_foot[0]);
            frames += 50.0 * (self.gate_x - lead_foot_x).max(0.0);
        }
        Eta::Frames(frames.max(0.01))
    }
}

/// Intermediate landmark along the warped wall (keeps the 69-frame gamma half-life sharp!).
pub struct LandmarkObj {
    pub name: String,
    pub min_stage: usize,
    pub support_bit: u32,
    pub target_x: f64,
    pub target_y: f64,
    pub min_z: f64,
}

impl Objective for LandmarkObj {
    fn key(&self) -> String {
        self.name.clone()
    }

    fn target_y(&self) -> f64 {
        self.target_y
    }

    fn eta(&self, st: &G1State) -> Eta {
        if st.fallen {
            return Eta::Lost;
        }
        let x = st.r.xyz[0];
        let y = st.r.xyz[1];
        let z = st.r.xyz[2];
        let has_sup = self.support_bit == 0 || (st.r.support & self.support_bit) != 0;
        let passed = st.stage > self.min_stage
            || (self.name == "warp_middle_mid" && x >= 7.85)
            || (self.name == "warp_crest_touch" && x >= 8.20 && z >= 1.75);
        if passed
            || (st.stage >= self.min_stage
                && has_sup
                && x >= self.target_x
                && z >= self.min_z
                && st.r.upright >= 0.88)
        {
            return Eta::Done;
        }
        let dist = (self.target_x - x).max(0.0);
        let lat = (self.target_y - y).abs();
        let dz = (self.min_z - z).max(0.0);
        let lead_foot_x = st.r.left_foot[0].max(st.r.right_foot[0]);
        let foot_dist = (self.target_x - lead_foot_x).max(0.0);
        let frames = 200.0 * dist
            + 120.0 * foot_dist
            + 90.0 * lat
            + 160.0 * dz
            + 18.0 * st.r.yaw.abs()
            + 40.0 * st.r.pitch.abs()
            + 80.0 * (1.0 - st.r.upright).max(0.0);
        Eta::Frames(frames.max(0.01))
    }
}

/// Foot-first climbing landmark: pulls the lead foot up and over steep steps/crests
/// before pulling the pelvis forward (eliminates the nose-dive local optimum!).
pub struct FootClimbObj {
    pub name: String,
    pub support_bit: u32,
    pub target_foot_x: f64,
    pub target_foot_z: f64,
    pub target_pelvis_x: f64,
    pub min_pelvis_z: f64,
    pub target_y: f64,
}

impl Objective for FootClimbObj {
    fn key(&self) -> String {
        self.name.clone()
    }

    fn target_y(&self) -> f64 {
        self.target_y
    }

    fn eta(&self, st: &G1State) -> Eta {
        if st.fallen {
            return Eta::Lost;
        }
        let x = st.r.xyz[0];
        let y = st.r.xyz[1];
        let z = st.r.xyz[2];
        let lf = st.r.left_foot;
        let rf = st.r.right_foot;
        let lead_fx = lf[0].max(rf[0]);
        let lead_fz = if lf[0] >= rf[0] { lf[2] } else { rf[2] };
        let has_sup = self.support_bit == 0 || (st.r.support & self.support_bit) != 0;
        if has_sup
            && lead_fx >= self.target_foot_x
            && lead_fz >= self.target_foot_z
            && x >= self.target_pelvis_x
            && z >= self.min_pelvis_z
            && st.r.upright >= 0.85
        {
            return Eta::Done;
        }
        let fdx = (self.target_foot_x - lead_fx).max(0.0);
        let fdz = (self.target_foot_z - lead_fz).max(0.0);
        let pdx = (self.target_pelvis_x - x).max(0.0);
        let pdz = (self.min_pelvis_z - z).max(0.0);
        let lat = (self.target_y - y).abs();
        let frames = 380.0 * fdx
            + 240.0 * fdz
            + 200.0 * pdx
            + 160.0 * pdz
            + 55.0 * (1.30 - st.r.vel[0]).max(0.0)
            + 60.0 * lat
            + 25.0 * st.r.pitch.abs()
            + 50.0 * (1.0 - st.r.upright).max(0.0)
            + 15.0 * st.r.yaw.abs();
        Eta::Frames(frames.max(0.01))
    }
}

/// Build the full ordered objective queue for the warped wall + finish (from stage 6 -> 8).
pub fn wall_to_finish_objectives(atlas: &Atlas) -> Vec<Box<dyn Objective>> {
    let sup_bit = |id: &str| -> u32 {
        let idx = atlas
            .surfaces
            .iter()
            .position(|s| s.id == id)
            .expect("surface exists");
        1u32 << idx
    };
    vec![
        Box::new(LandmarkObj {
            name: "warp_middle_mid".into(),
            min_stage: 6,
            support_bit: sup_bit("warp_middle"),
            target_x: 7.45,
            target_y: 0.03,
            min_z: 1.40,
        }),
        Box::new(FootClimbObj {
            name: "crest_high_foot".into(),
            support_bit: 0,
            target_foot_x: 8.05,
            target_foot_z: 1.18,
            target_pelvis_x: 8.15,
            min_pelvis_z: 1.80,
            target_y: 0.03,
        }),
        Box::new(StageObj {
            name: "gate7_warped_wall".into(),
            target_stage: 7,
            gate_x: 8.33,
            target_y: 0.03,
            is_ball: false,
            is_finish: false,
        }),
        Box::new(FootClimbObj {
            name: "finish_foot_plant".into(),
            support_bit: sup_bit("finish"),
            target_foot_x: 8.60,
            target_foot_z: 1.40,
            target_pelvis_x: 8.58,
            min_pelvis_z: 1.98,
            target_y: 0.03,
        }),
        Box::new(StageObj {
            name: "gate8_finish_hold".into(),
            target_stage: 8,
            gate_x: 8.88,
            target_y: 0.03,
            is_ball: false,
            is_finish: true,
        }),
    ]
}

/// Build the full 8-stage Gauntlet objective queue from reset (stages 0..8 + wall landmarks).
pub fn full_course_objectives(atlas: &Atlas) -> Vec<Box<dyn Objective>> {
    let mut objs: Vec<Box<dyn Objective>> = Vec::new();
    for (i, st) in atlas.stages.iter().enumerate().take(6) {
        let is_ball = atlas.balls.iter().any(|b| b.id == st.surface);
        objs.push(Box::new(StageObj {
            name: format!("gate{}_{}", i + 1, st.id),
            target_stage: i + 1,
            gate_x: st.gate_x,
            target_y: st.target_y,
            is_ball,
            is_finish: false,
        }));
    }
    objs.extend(wall_to_finish_objectives(atlas));
    objs
}
