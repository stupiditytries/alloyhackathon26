use std::env;
use std::path::PathBuf;

fn find_mujoco_dir() -> PathBuf {
    if let Ok(dir) = env::var("MUJOCO_DIR") {
        let p = PathBuf::from(dir);
        if p.join("include/mujoco/mujoco.h").exists() {
            return p;
        }
    }
    let candidates = [
        "/home/vscode/.cache/uv/archive-v0/PPdxLop0GKOnKKH9/lib/python3.12/site-packages/mujoco",
        "/home/vscode/.cache/uv/archive-v0/X22I8MHImQ7VsXxb/lib/python3.12/site-packages/mujoco",
        "/workspaces/alloy2026/.venv/lib/python3.12/site-packages/mujoco",
    ];
    for c in candidates {
        let p = PathBuf::from(c);
        if p.join("include/mujoco/mujoco.h").exists() {
            return p;
        }
    }
    panic!("Could not find MuJoCo include/lib directory; set MUJOCO_DIR");
}

fn main() {
    println!("cargo:rerun-if-changed=csrc/mj_bridge.c");
    println!("cargo:rerun-if-env-changed=MUJOCO_DIR");

    if env::var("CARGO_FEATURE_CPU_SIM").is_err() {
        return;
    }

    let mj_dir = find_mujoco_dir();
    let inc = mj_dir.join("include");

    cc::Build::new()
        .file("csrc/mj_bridge.c")
        .include(&inc)
        .opt_level(3)
        .compile("mj_bridge");

    println!("cargo:rustc-link-search=native={}", mj_dir.display());
    println!("cargo:rustc-link-arg=-Wl,-rpath,{}", mj_dir.display());
    let so_path = mj_dir.join("libmujoco.so.4.1.0");
    if so_path.exists() {
        println!("cargo:rustc-link-arg={}", so_path.display());
    } else {
        println!("cargo:rustc-link-lib=dylib=mujoco");
    }
    println!("cargo:rustc-link-lib=dylib=m");
}
