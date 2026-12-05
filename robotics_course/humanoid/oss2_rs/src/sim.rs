//! Native MuJoCo 4.1.0 + ONNX Runtime 1.32.0 adapter for the Unitree G1 Ninja Gauntlet.
//! Matches `robotics_course/humanoid/sim.py` and `robotics_course/humanoid/hard/course.py` bit-for-bit.

use anyhow::{Context, Result, anyhow};
use ort::environment::Environment;
use ort::session::Session;
use ort::value::Tensor;
use serde::Deserialize;
use std::collections::HashMap;
use std::ffi::CString;
use std::os::raw::{c_char, c_double, c_int};
use std::path::{Path, PathBuf};
use std::sync::{Arc, OnceLock};

pub const DT: f64 = 0.02;
pub const SUBSTEPS: i32 = 10;
pub const NU: usize = 29;
pub const OVERLAY_LIMIT: f64 = 0.62;

// Policy constants from unitree_rl_lab/.../velocity/v0/params/deploy.yaml
pub const JOINT_IDS_MAP: [i32; NU] = [
    0, 6, 12, 1, 7, 13, 2, 8, 14, 3, 9, 15, 22, 4, 10, 16, 23, 5, 11, 17, 24, 18, 25, 19, 26, 20,
    27, 21, 28,
];
pub const DEFAULT_JOINT_POS: [f64; NU] = [
    -0.1, -0.1, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.3, 0.3, 0.3, 0.3, -0.2, -0.2, 0.25, -0.25,
    0.0, 0.0, 0.0, 0.0, 0.97, 0.97, 0.15, -0.15, 0.0, 0.0, 0.0, 0.0,
];
pub const STIFFNESS: [f64; NU] = [
    100.0, 100.0, 100.0, 150.0, 40.0, 40.0, 100.0, 100.0, 100.0, 150.0, 40.0, 40.0, 200.0, 200.0,
    200.0, 40.0, 40.0, 40.0, 40.0, 40.0, 40.0, 40.0, 40.0, 40.0, 40.0, 40.0, 40.0, 40.0, 40.0,
];
pub const DAMPING: [f64; NU] = [
    2.0, 2.0, 2.0, 4.0, 2.0, 2.0, 2.0, 2.0, 2.0, 4.0, 2.0, 2.0, 5.0, 5.0, 5.0, 10.0, 10.0, 10.0,
    10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0,
];
pub const ACTION_SCALE: f64 = 0.25;

#[repr(C)]
struct G1Mj {
    _private: [u8; 0],
}

#[repr(C)]
#[derive(Clone, Copy, Debug, Default)]
pub struct G1Readout {
    pub xyz: [f64; 3],
    pub vel: [f64; 3],
    pub yaw: f64,
    pub pitch: f64,
    pub upright: f64,
    pub fallen_geom: i32,
    pub support: u32,
    pub stance: u32,
    pub ball_support_normal: f64,
    pub ball_support_normal_y: f64,
    pub support_ball_vz: f64,
    pub time: f64,
    pub pole_angle: [f64; 2],
    pub pole_omega: [f64; 2],
    pub left_foot: [f64; 3],
    pub right_foot: [f64; 3],
    pub ball_pos: [[f64; 3]; 3],
    pub ball_q: [[f64; 3]; 3],
    pub ball_vz: [f64; 3],
}

extern "C" {
    fn g1_mj_create(xml_path: *const c_char) -> *mut G1Mj;
    fn g1_mj_clone_model(proto: *const G1Mj) -> *mut G1Mj;
    fn g1_mj_destroy(g: *mut G1Mj);
    fn g1_mj_state_size(g: *const G1Mj) -> c_int;
    fn g1_mj_joint_index(g: *const G1Mj, joint_name: *const c_char) -> c_int;
    fn g1_mj_configure_course(
        g: *mut G1Mj,
        n_surfaces: c_int,
        surface_names: *const *const c_char,
        n_balls: c_int,
        ball_names: *const *const c_char,
        n_poles: c_int,
        pole_names: *const *const c_char,
        pole_periods: *const c_double,
        pole_phases: *const c_double,
    );
    fn g1_mj_reset(g: *mut G1Mj, start_height: c_double, start_x: c_double, nominal: *const c_double);
    fn g1_mj_get_state(g: *const G1Mj, out_buf: *mut c_double);
    fn g1_mj_set_state(g: *mut G1Mj, in_buf: *const c_double);
    fn g1_mj_obs_terms(
        g: *const G1Mj,
        nominal: *const c_double,
        order: *const i32,
        out_ang_vel: *mut c_double,
        out_proj_grav: *mut c_double,
        out_qpos_rel: *mut c_double,
        out_qvel_rel: *mut c_double,
    );
    fn g1_mj_step_substeps(
        g: *mut G1Mj,
        target_in: *const c_double,
        kp: *const c_double,
        kd: *const c_double,
        substeps: c_int,
        clip_targets: c_int,
    );
    fn g1_mj_readout(g: *const G1Mj, out: *mut G1Readout);
}

#[derive(Clone, Debug, Deserialize)]
pub struct Atlas {
    pub name: String,
    pub start_height: f64,
    pub pit_height: f64,
    pub runup: Runup,
    pub surfaces: Vec<Surface>,
    pub poles: Vec<Pole>,
    pub balls: Vec<Ball>,
    pub stages: Vec<Stage>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Runup {
    pub start_x: f64,
    pub surface_start_x: f64,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Surface {
    pub id: String,
    pub x: [f64; 2],
    pub y: f64,
    pub width: f64,
    pub top: f64,
    #[serde(default)]
    pub rise: f64,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Pole {
    pub id: String,
    pub x: f64,
    pub pivot_y: f64,
    pub pivot_z: f64,
    pub length: f64,
    pub period: f64,
    pub phase: f64,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Ball {
    pub id: String,
    pub x: f64,
    pub y: f64,
    pub z: f64,
    pub radius: f64,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Stage {
    pub id: String,
    pub surface: String,
    pub gate_x: f64,
    pub target_y: f64,
}

/// Complete immutable state snapshot after a control step.
#[derive(Clone, Copy, Debug, Default)]
pub struct G1State {
    pub r: G1Readout,
    pub stage: usize,
    pub dwell: u32,
    pub fallen: bool,
    pub frame: u32,
}

/// Exact savestate (under ~5 KB) for instant microsecond rollback/sync.
#[derive(Clone)]
pub struct G1Save {
    pub physics: Vec<f64>,
    pub last_action: [f32; NU],
    pub hist_ang: [[f64; 3]; 5],
    pub hist_grav: [[f64; 3]; 5],
    pub hist_cmd: [[f64; 3]; 5],
    pub hist_qpos: [[f64; NU]; 5],
    pub hist_qvel: [[f64; NU]; 5],
    pub hist_act: [[f32; NU]; 5],
    pub stage: usize,
    pub dwell: u32,
    pub fallen: bool,
    pub frame: u32,
}

/// Command passed to `G1Sim::step`: matches Python Gauntlet's 3, 32, or 61-float formats.
#[derive(Clone, Debug)]
pub enum RawCmd {
    Vel([f64; 3]),
    Overlay([f64; 3], [f64; NU]),
    MaskedRef([f64; 3], [f64; NU], [f64; NU]),
}

impl RawCmd {
    pub fn from_slice(v: &[f64]) -> Result<Self> {
        match v.len() {
            3 => Ok(RawCmd::Vel([v[0], v[1], v[2]])),
            32 => {
                let mut ov = [0.0; NU];
                ov.copy_from_slice(&v[3..32]);
                Ok(RawCmd::Overlay([v[0], v[1], v[2]], ov))
            }
            61 => {
                let mut r = [0.0; NU];
                let mut m = [0.0; NU];
                r.copy_from_slice(&v[3..32]);
                m.copy_from_slice(&v[32..61]);
                Ok(RawCmd::MaskedRef([v[0], v[1], v[2]], r, m))
            }
            n => Err(anyhow!("unexpected command width {n}")),
        }
    }

    pub fn to_vec(&self) -> Vec<f64> {
        match self {
            RawCmd::Vel(v) => v.to_vec(),
            RawCmd::Overlay(v, ov) => {
                let mut out = Vec::with_capacity(32);
                out.extend_from_slice(v);
                out.extend_from_slice(ov);
                out
            }
            RawCmd::MaskedRef(v, r, m) => {
                let mut out = Vec::with_capacity(61);
                out.extend_from_slice(v);
                out.extend_from_slice(r);
                out.extend_from_slice(m);
                out
            }
        }
    }
}

pub struct JointIds {
    pub left_hip_pitch: usize,
    pub left_hip_roll: usize,
    pub left_knee: usize,
    pub left_ankle_pitch: usize,
    pub left_ankle_roll: usize,
    pub right_hip_pitch: usize,
    pub right_hip_roll: usize,
    pub right_knee: usize,
    pub right_ankle_pitch: usize,
    pub right_ankle_roll: usize,
    pub waist_pitch: usize,
    pub left_shoulder_pitch: usize,
    pub left_shoulder_roll: usize,
    pub left_elbow: usize,
    pub right_shoulder_pitch: usize,
    pub right_shoulder_roll: usize,
    pub right_elbow: usize,
}

/// Shared blueprint that spawns independent thread-local `G1Sim` instances.
pub struct G1Factory {
    pub atlas: Arc<Atlas>,
    pub stage_mask: [u32; 8],
    pub nominal: [f64; NU],
    pub policy_path: PathBuf,
    pub xml_path: PathBuf,
    pub runup: bool,
    pub parked_poles: bool,
    pub joints: Arc<JointIds>,
    ort_env: Environment,
    proto: *mut G1Mj,
}

unsafe impl Send for G1Factory {}
unsafe impl Sync for G1Factory {}

impl Drop for G1Factory {
    fn drop(&mut self) {
        unsafe { g1_mj_destroy(self.proto) };
    }
}

static ORT_ENV: OnceLock<Environment> = OnceLock::new();

fn init_ort_once() -> Result<Environment> {
    if let Some(env) = ORT_ENV.get() {
        return Ok(env.clone());
    }
    let dylib = std::env::var("ORT_DYLIB_PATH").ok().unwrap_or_else(|| {
        for cand in [
            "/home/vscode/.cache/uv/archive-v0/PPdxLop0GKOnKKH9/lib/python3.12/site-packages/onnxruntime/capi/libonnxruntime.so.1.32.0",
            "/home/vscode/.cache/uv/archive-v0/X22I8MHImQ7VsXxb/lib/python3.12/site-packages/onnxruntime/capi/libonnxruntime.so.1.32.0",
        ] {
            if Path::new(cand).exists() {
                return cand.to_string();
            }
        }
        "libonnxruntime.so".to_string()
    });
    let env = ort::init_from(&dylib)
        .map_err(|e| anyhow!("ort::init_from({dylib}) failed: {e}"))?
        .build()
        .map_err(|e| anyhow!("ort env build failed: {e}"))?;
    let _ = ORT_ENV.set(env.clone());
    Ok(env)
}

fn build_terrain_xml(atlas: &Atlas, runup: bool, parked_poles: bool) -> String {
    let mut parts = String::new();
    parts.push_str(r#"<geom name="pit" type="plane" size="18 10 .1" rgba=".08 .15 .23 1"/>"#);
    for pad in &atlas.surfaces {
        let lo = if runup && pad.id == "runway" {
            atlas.runup.surface_start_x
        } else {
            pad.x[0]
        };
        let hi = pad.x[1];
        let y = pad.y;
        let top = pad.top;
        let rise = pad.rise;
        let angle = rise.atan2(hi - lo);
        let thickness = 0.085_f64;
        let color = if rise == 0.0 { ".17 .54 .68" } else { ".87 .58 .15" };
        let hx = (hi - lo).hypot(rise) / 2.0;
        let hy = pad.width / 2.0;
        let px = (hi + lo) / 2.0 + thickness * angle.sin();
        let pz = top + rise / 2.0 - thickness * angle.cos();
        parts.push_str(&format!(
            r#"<geom name="{}" type="box" size="{hx} {hy} {thickness}" pos="{px} {y} {pz}" euler="0 {} 0" friction=".88 .008 .001" rgba="{color} 1"/>"#,
            pad.id, -angle
        ));
    }
    for ball in &atlas.balls {
        parts.push_str(&format!(
            r#"
        <body name="{id}_body" pos="{x} {y} {z}">
          <joint type="slide" axis="1 0 0" stiffness="1700" damping="21" range="-.085 .085" limited="true"/>
          <joint type="slide" axis="0 1 0" stiffness="1200" damping="17" range="-.12 .12" limited="true"/>
          <joint type="slide" axis="0 0 1" stiffness="2200" damping="16" springref=".035" range="-.14 .09" limited="true"/>
          <geom name="{id}" type="sphere" size="{r}" mass="7"
                friction="1 .012 .001" solref=".018 .48" rgba=".91 .12 .16 1"/>
        </body>"#,
            id = ball.id,
            x = ball.x,
            y = ball.y,
            z = ball.z,
            r = ball.radius
        ));
    }
    for pole in &atlas.poles {
        let pz = if parked_poles { pole.pivot_z + 2.0 } else { pole.pivot_z };
        parts.push_str(&format!(
            r#"
        <geom type="capsule" fromto="{x} {py} 0 {x} {py} {pz}"
              size=".055" contype="0" conaffinity="0" rgba=".32 .36 .45 1"/>
        <body pos="{x} {py} {pz}">
          <joint name="{id}_joint" type="hinge" axis="1 0 0" damping="1"
                 limited="true" range="-1.24 1.24"/>
          <geom name="{id}" type="capsule" fromto="0 0 0 0 0 {neg_len}"
                size=".095" mass="4.8" friction=".56 .009 .001" rgba=".98 .58 .09 1"/>
        </body>"#,
            id = pole.id,
            x = pole.x,
            py = pole.pivot_y,
            pz = pz,
            neg_len = -pole.length
        ));
    }
    parts
}

impl G1Factory {
    pub fn new(repo_root: &Path, runup: bool, parked_poles: bool) -> Result<Self> {
        let ort_env = init_ort_once()?;
        let assets = std::env::var("ALLOY_G1_ASSETS")
            .map(PathBuf::from)
            .unwrap_or_else(|_| repo_root.join(".antioch/g1-assets"));
        let model_dir = assets.join("unitree_mujoco/unitree_robots/g1");
        let policy_path =
            assets.join("unitree_rl_lab/deploy/robots/g1_29dof/config/policy/velocity/v0/exported/policy.onnx");
        let atlas_path = repo_root.join("robotics_course/humanoid/hard/atlas.json");
        let atlas: Atlas = serde_json::from_str(
            &std::fs::read_to_string(&atlas_path)
                .with_context(|| format!("reading {}", atlas_path.display()))?,
        )?;

        // Inline g1_29dof.xml with absolute meshdir so mj_loadXML resolves meshes cleanly from /tmp
        let g1_xml_raw = std::fs::read_to_string(model_dir.join("g1_29dof.xml"))?;
        let meshes_dir = model_dir.join("meshes");
        let g1_xml_patched = g1_xml_raw.replace(
            r#"meshdir="meshes""#,
            &format!(r#"meshdir="{}""#, meshes_dir.display()),
        );
        let g1_patched_path = PathBuf::from("/tmp/g1_29dof_oss2_patched.xml");
        std::fs::write(&g1_patched_path, g1_xml_patched)?;

        let terrain = build_terrain_xml(&atlas, runup, parked_poles);
        let full_xml = format!(
            r#"<mujoco model="G1 Ninja Course">
  <include file="{}"/>
  <option timestep="{}" integrator="implicitfast"/>
  <visual><global offwidth="1280" offheight="720"/><quality shadowsize="2048"/></visual>
  <worldbody>
    <light pos="2 -4 5" dir="0 .4 -1" directional="true" diffuse=".88 .88 .88"/>
    <light pos="1 4 4" dir="0 -.7 -1" directional="true" diffuse=".35 .4 .48"/>
    {}
  </worldbody>
</mujoco>"#,
            g1_patched_path.display(),
            DT / SUBSTEPS as f64,
            terrain
        );
        let xml_path = PathBuf::from(format!(
            "/tmp/g1_gauntlet_oss2_r{}_p{}.xml",
            runup as u8, parked_poles as u8
        ));
        std::fs::write(&xml_path, full_xml)?;

        let c_xml = CString::new(xml_path.to_str().unwrap())?;
        let proto = unsafe { g1_mj_create(c_xml.as_ptr()) };
        if proto.is_null() {
            return Err(anyhow!("g1_mj_create failed on {}", xml_path.display()));
        }

        // Configure support geoms, balls, and poles in the exact order of hard/course.py
        let surf_c: Vec<CString> = atlas
            .surfaces
            .iter()
            .map(|s| CString::new(s.id.as_str()).unwrap())
            .collect();
        let surf_ptrs: Vec<*const c_char> = surf_c.iter().map(|s| s.as_ptr()).collect();
        let ball_c: Vec<CString> = atlas
            .balls
            .iter()
            .map(|b| CString::new(b.id.as_str()).unwrap())
            .collect();
        let ball_ptrs: Vec<*const c_char> = ball_c.iter().map(|s| s.as_ptr()).collect();
        let pole_c: Vec<CString> = atlas
            .poles
            .iter()
            .map(|p| CString::new(p.id.as_str()).unwrap())
            .collect();
        let pole_ptrs: Vec<*const c_char> = pole_c.iter().map(|s| s.as_ptr()).collect();
        let pole_periods: Vec<f64> = atlas.poles.iter().map(|p| p.period).collect();
        let pole_phases: Vec<f64> = atlas.poles.iter().map(|p| p.phase).collect();

        unsafe {
            g1_mj_configure_course(
                proto,
                surf_ptrs.len() as c_int,
                surf_ptrs.as_ptr(),
                ball_ptrs.len() as c_int,
                ball_ptrs.as_ptr(),
                pole_ptrs.len() as c_int,
                pole_ptrs.as_ptr(),
                pole_periods.as_ptr(),
                pole_phases.as_ptr(),
            );
        }

        let mut sup_map = HashMap::new();
        for (i, s) in atlas.surfaces.iter().enumerate() {
            sup_map.insert(s.id.as_str(), i);
        }
        for (i, b) in atlas.balls.iter().enumerate() {
            sup_map.insert(b.id.as_str(), atlas.surfaces.len() + i);
        }
        let mut stage_mask = [0u32; 8];
        for (i, st) in atlas.stages.iter().enumerate() {
            stage_mask[i] = 1u32 << sup_map[st.surface.as_str()];
        }

        let mut nominal = [0.0; NU];
        for i in 0..NU {
            nominal[JOINT_IDS_MAP[i] as usize] = DEFAULT_JOINT_POS[i];
        }

        let jid = |name: &str| -> usize {
            let cs = CString::new(name).unwrap();
            let idx = unsafe { g1_mj_joint_index(proto, cs.as_ptr()) };
            assert!(idx >= 0, "missing joint {name}");
            idx as usize
        };
        let joints = Arc::new(JointIds {
            left_hip_pitch: jid("left_hip_pitch_joint"),
            left_hip_roll: jid("left_hip_roll_joint"),
            left_knee: jid("left_knee_joint"),
            left_ankle_pitch: jid("left_ankle_pitch_joint"),
            left_ankle_roll: jid("left_ankle_roll_joint"),
            right_hip_pitch: jid("right_hip_pitch_joint"),
            right_hip_roll: jid("right_hip_roll_joint"),
            right_knee: jid("right_knee_joint"),
            right_ankle_pitch: jid("right_ankle_pitch_joint"),
            right_ankle_roll: jid("right_ankle_roll_joint"),
            waist_pitch: jid("waist_pitch_joint"),
            left_shoulder_pitch: jid("left_shoulder_pitch_joint"),
            left_shoulder_roll: jid("left_shoulder_roll_joint"),
            left_elbow: jid("left_elbow_joint"),
            right_shoulder_pitch: jid("right_shoulder_pitch_joint"),
            right_shoulder_roll: jid("right_shoulder_roll_joint"),
            right_elbow: jid("right_elbow_joint"),
        });

        Ok(Self {
            atlas: Arc::new(atlas),
            stage_mask,
            nominal,
            policy_path,
            xml_path,
            runup,
            parked_poles,
            joints,
            ort_env,
            proto,
        })
    }

    pub fn spawn(&self) -> Result<G1Sim> {
        let mj = unsafe { g1_mj_clone_model(self.proto) };
        let state_size = unsafe { g1_mj_state_size(mj) } as usize;
        let session = Session::builder(&self.ort_env)
            .map_err(|e| anyhow!("ort builder: {e}"))?
            .with_intra_threads(1)
            .map_err(|e| anyhow!("ort intra threads: {e}"))?
            .with_inter_threads(1)
            .map_err(|e| anyhow!("ort inter threads: {e}"))?
            .commit_from_file(&self.policy_path)
            .map_err(|e| anyhow!("ort commit_from_file: {e}"))?;
        let mut sim = G1Sim {
            mj,
            state_size,
            session,
            atlas: self.atlas.clone(),
            stage_mask: self.stage_mask,
            nominal: self.nominal,
            start_x: if self.runup { self.atlas.runup.start_x } else { 0.0 },
            joints: self.joints.clone(),
            last_action: [0.0; NU],
            hist_ang: [[0.0; 3]; 5],
            hist_grav: [[0.0; 3]; 5],
            hist_cmd: [[0.0; 3]; 5],
            hist_qpos: [[0.0; NU]; 5],
            hist_qvel: [[0.0; NU]; 5],
            hist_act: [[0.0; NU]; 5],
            stage: 0,
            dwell: 0,
            fallen: false,
            frame: 0,
        };
        sim.reset();
        Ok(sim)
    }
}

pub struct G1Sim {
    mj: *mut G1Mj,
    state_size: usize,
    session: Session,
    pub atlas: Arc<Atlas>,
    pub stage_mask: [u32; 8],
    pub nominal: [f64; NU],
    pub start_x: f64,
    pub joints: Arc<JointIds>,
    last_action: [f32; NU],
    hist_ang: [[f64; 3]; 5],
    hist_grav: [[f64; 3]; 5],
    hist_cmd: [[f64; 3]; 5],
    hist_qpos: [[f64; NU]; 5],
    hist_qvel: [[f64; NU]; 5],
    hist_act: [[f32; NU]; 5],
    pub stage: usize,
    pub dwell: u32,
    pub fallen: bool,
    pub frame: u32,
}

unsafe impl Send for G1Sim {}

impl Drop for G1Sim {
    fn drop(&mut self) {
        unsafe { g1_mj_destroy(self.mj) };
    }
}

impl G1Sim {
    pub fn reset(&mut self) {
        unsafe {
            g1_mj_reset(
                self.mj,
                self.atlas.start_height,
                self.start_x,
                self.nominal.as_ptr(),
            );
        }
        self.stage = 0;
        self.dwell = 0;
        self.fallen = false;
        self.frame = 0;
        self.last_action = [0.0; NU];
        let mut ang = [0.0; 3];
        let mut grav = [0.0; 3];
        let mut qp = [0.0; NU];
        let mut qv = [0.0; NU];
        unsafe {
            g1_mj_obs_terms(
                self.mj,
                self.nominal.as_ptr(),
                JOINT_IDS_MAP.as_ptr(),
                ang.as_mut_ptr(),
                grav.as_mut_ptr(),
                qp.as_mut_ptr(),
                qv.as_mut_ptr(),
            );
        }
        for i in 0..5 {
            self.hist_ang[i] = ang;
            self.hist_grav[i] = grav;
            self.hist_cmd[i] = [0.0; 3];
            self.hist_qpos[i] = qp;
            self.hist_qvel[i] = qv;
            self.hist_act[i] = [0.0; NU];
        }
    }

    pub fn save_state(&self) -> G1Save {
        let mut physics = vec![0.0; self.state_size];
        unsafe { g1_mj_get_state(self.mj, physics.as_mut_ptr()) };
        G1Save {
            physics,
            last_action: self.last_action,
            hist_ang: self.hist_ang,
            hist_grav: self.hist_grav,
            hist_cmd: self.hist_cmd,
            hist_qpos: self.hist_qpos,
            hist_qvel: self.hist_qvel,
            hist_act: self.hist_act,
            stage: self.stage,
            dwell: self.dwell,
            fallen: self.fallen,
            frame: self.frame,
        }
    }

    pub fn load_state(&mut self, s: &G1Save) {
        unsafe { g1_mj_set_state(self.mj, s.physics.as_ptr()) };
        self.last_action = s.last_action;
        self.hist_ang = s.hist_ang;
        self.hist_grav = s.hist_grav;
        self.hist_cmd = s.hist_cmd;
        self.hist_qpos = s.hist_qpos;
        self.hist_qvel = s.hist_qvel;
        self.hist_act = s.hist_act;
        self.stage = s.stage;
        self.dwell = s.dwell;
        self.fallen = s.fallen;
        self.frame = s.frame;
    }

    pub fn sync_from(&mut self, base: &G1Sim) {
        let s = base.save_state();
        self.load_state(&s);
    }

    pub fn read(&self) -> G1State {
        let mut r = G1Readout::default();
        unsafe { g1_mj_readout(self.mj, &mut r) };
        let fallen = self.fallen || (r.fallen_geom != 0);
        G1State {
            r,
            stage: self.stage,
            dwell: self.dwell,
            fallen,
            frame: self.frame,
        }
    }

    fn advance(&mut self, cmd: &RawCmd) -> Result<()> {
        let vel3 = match cmd {
            RawCmd::Vel(v) | RawCmd::Overlay(v, _) | RawCmd::MaskedRef(v, _, _) => *v,
        };
        let mut ang = [0.0; 3];
        let mut grav = [0.0; 3];
        let mut qp = [0.0; NU];
        let mut qv = [0.0; NU];
        unsafe {
            g1_mj_obs_terms(
                self.mj,
                self.nominal.as_ptr(),
                JOINT_IDS_MAP.as_ptr(),
                ang.as_mut_ptr(),
                grav.as_mut_ptr(),
                qp.as_mut_ptr(),
                qv.as_mut_ptr(),
            );
        }
        // Shift history deques left by 1 and push newest at slot 4
        for i in 0..4 {
            self.hist_ang[i] = self.hist_ang[i + 1];
            self.hist_grav[i] = self.hist_grav[i + 1];
            self.hist_cmd[i] = self.hist_cmd[i + 1];
            self.hist_qpos[i] = self.hist_qpos[i + 1];
            self.hist_qvel[i] = self.hist_qvel[i + 1];
            self.hist_act[i] = self.hist_act[i + 1];
        }
        self.hist_ang[4] = ang;
        self.hist_grav[4] = grav;
        self.hist_cmd[4] = vel3;
        self.hist_qpos[4] = qp;
        self.hist_qvel[4] = qv;
        self.hist_act[4] = self.last_action;

        // Term-major 480-float observation vector (matches sim.py line 77!)
        let mut obs = Vec::with_capacity(480);
        for t in &self.hist_ang {
            for &x in t { obs.push(x as f32); }
        }
        for t in &self.hist_grav {
            for &x in t { obs.push(x as f32); }
        }
        for t in &self.hist_cmd {
            for &x in t { obs.push(x as f32); }
        }
        for t in &self.hist_qpos {
            for &x in t { obs.push(x as f32); }
        }
        for t in &self.hist_qvel {
            for &x in t { obs.push(x as f32); }
        }
        for t in &self.hist_act {
            for &x in t { obs.push(x); }
        }

        let tensor = Tensor::from_array(([1usize, 480usize], obs.into_boxed_slice()))
            .map_err(|e| anyhow!("ort tensor: {e}"))?;
        let outputs = self.session.run(ort::inputs![tensor])
            .map_err(|e| anyhow!("ort run: {e}"))?;
        let (_, act_slice) = outputs[0].try_extract_tensor::<f32>()
            .map_err(|e| anyhow!("ort extract: {e}"))?;
        self.last_action.copy_from_slice(&act_slice[..NU]);

        let mut target = self.nominal;
        for i in 0..NU {
            target[JOINT_IDS_MAP[i] as usize] += ACTION_SCALE * (self.last_action[i] as f64);
        }
        let clip_targets = match cmd {
            RawCmd::Vel(_) => 0,
            RawCmd::Overlay(_, ov) => {
                for i in 0..NU {
                    target[i] += ov[i].clamp(-OVERLAY_LIMIT, OVERLAY_LIMIT);
                }
                1
            }
            RawCmd::MaskedRef(_, reference, mask) => {
                for i in 0..NU {
                    let w = mask[i].clamp(0.0, 1.0);
                    target[i] += w * (reference[i] - target[i]).clamp(-OVERLAY_LIMIT, OVERLAY_LIMIT);
                }
                1
            }
        };

        unsafe {
            g1_mj_step_substeps(
                self.mj,
                target.as_ptr(),
                STIFFNESS.as_ptr(),
                DAMPING.as_ptr(),
                SUBSTEPS,
                clip_targets,
            );
        }
        self.frame += 1;
        Ok(())
    }

    pub fn step(&mut self, cmd: &RawCmd) -> Result<G1State> {
        self.advance(cmd)?;
        let st = self.read();
        self.fallen = st.fallen;
        if !self.fallen && self.stage < self.atlas.stages.len() {
            let goal = &self.atlas.stages[self.stage];
            let mut landed =
                (st.r.support & self.stage_mask[self.stage]) != 0 && st.r.xyz[0] >= goal.gate_x;
            if self.stage == self.atlas.stages.len() - 1 {
                if landed && st.r.vel[0].hypot(st.r.vel[1]) < 0.17 {
                    self.dwell += 1;
                } else {
                    self.dwell = 0;
                }
                landed = self.dwell >= 12;
            }
            if landed {
                self.stage += 1;
                return Ok(self.read());
            }
        }
        Ok(st)
    }
}
