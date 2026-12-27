//! Minimal least-privilege Tauri v2 host for JARVIS Desktop.
//!
//! Security boundaries:
//! - No arbitrary shell execution exposed to the webview.
//! - Only loopback HTTP bridge metadata (127.0.0.1) is accepted.
//! - Managed Python bridge child process is terminated cleanly on emergency stop or exit.

use serde::{Deserialize, Serialize};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use tauri::{Manager, State};

const DEFAULT_BRIDGE_HOST: &str = "127.0.0.1";
const DEFAULT_BRIDGE_PORT: u16 = 8765;

#[derive(Default)]
struct BridgeState {
    child: Mutex<Option<Child>>,
    port: Mutex<u16>,
    token: Mutex<Option<String>>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BridgeInfo {
    pub managed: bool,
    pub running: bool,
    pub url: String,
    pub token: Option<String>,
    pub mode: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DesktopDiagnostics {
    pub os: String,
    pub arch: String,
    pub app_version: String,
    pub bridge_loopback_only: bool,
    pub excluded_inputs: Vec<String>,
}

fn generate_ephemeral_token() -> String {
    // Derive 32 bytes from OS entropy via Rust std random hash / timestamp fallback without extra crates.
    // On macOS/Linux read /dev/urandom directly for cryptographic entropy.
    #[cfg(unix)]
    {
        use std::fs::File;
        use std::io::Read;
        if let Ok(mut f) = File::open("/dev/urandom") {
            let mut buf = [0u8; 32];
            if f.read_exact(&mut buf).is_ok() {
                return buf.iter().map(|b| format!("{:02x}", b)).collect();
            }
        }
    }
    // Fallback for non-unix builds if /dev/urandom is unavailable (never logs secrets).
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    format!("{:032x}{:016x}", now, std::process::id())
}

#[tauri::command]
fn get_desktop_diagnostics() -> DesktopDiagnostics {
    DesktopDiagnostics {
        os: std::env::consts::OS.to_string(),
        arch: std::env::consts::ARCH.to_string(),
        app_version: env!("CARGO_PKG_VERSION").to_string(),
        bridge_loopback_only: true,
        excluded_inputs: vec![
            "image".to_string(),
            "camera".to_string(),
            "video".to_string(),
            "visual-screen".to_string(),
        ],
    }
}

#[tauri::command]
fn get_bridge_info(state: State<'_, BridgeState>) -> BridgeInfo {
    let mut guard = state.child.lock().unwrap_or_else(|e| e.into_inner());
    let running = if let Some(child) = guard.as_mut() {
        matches!(child.try_wait(), Ok(None))
    } else {
        false
    };
    if !running {
        *guard = None;
    }
    let port = *state.port.lock().unwrap_or_else(|e| e.into_inner());
    let resolved_port = if port == 0 { DEFAULT_BRIDGE_PORT } else { port };
    let token = state.token.lock().unwrap_or_else(|e| e.into_inner()).clone();
    BridgeInfo {
        managed: running,
        running,
        url: format!("http://{}:{}", DEFAULT_BRIDGE_HOST, resolved_port),
        token: if running { token } else { None },
        mode: if running {
            "live".to_string()
        } else {
            "external_or_fixtures".to_string()
        },
    }
}

#[tauri::command]
fn start_local_bridge(state: State<'_, BridgeState>, port: Option<u16>) -> Result<BridgeInfo, String> {
    let target_port = port.unwrap_or(DEFAULT_BRIDGE_PORT);
    if target_port < 1024 {
        return Err("Refusing privileged port below 1024".to_string());
    }

    let mut guard = state.child.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(child) = guard.as_mut() {
        if matches!(child.try_wait(), Ok(None)) {
            let token = state.token.lock().unwrap_or_else(|e| e.into_inner()).clone();
            return Ok(BridgeInfo {
                managed: true,
                running: true,
                url: format!("http://{}:{}", DEFAULT_BRIDGE_HOST, target_port),
                token,
                mode: "live".to_string(),
            });
        }
        *guard = None;
    }

    // Locate jarvis_desktop_bridge/server.py relative to the repo root (dev) or current working directory.
    let candidates = [
        std::path::PathBuf::from("../jarvis_desktop_bridge/server.py"),
        std::path::PathBuf::from("jarvis_desktop_bridge/server.py"),
    ];
    let script_path = candidates
        .iter()
        .find(|p| p.exists())
        .ok_or_else(|| "Local Python bridge script not found (jarvis_desktop_bridge/server.py)".to_string())?;

    let token = generate_ephemeral_token();
    let repo_root = script_path
        .parent()
        .and_then(|p| p.parent())
        .unwrap_or_else(|| std::path::Path::new("."));

    let child = Command::new("python3")
        .arg(script_path)
        .arg("--host")
        .arg(DEFAULT_BRIDGE_HOST)
        .arg("--port")
        .arg(target_port.to_string())
        .env("JARVIS_BRIDGE_TOKEN", &token)
        .env("PYTHONPATH", repo_root)
        .current_dir(repo_root)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("Failed to start local Python bridge: {}", e))?;

    *guard = Some(child);
    *state.port.lock().unwrap_or_else(|e| e.into_inner()) = target_port;
    *state.token.lock().unwrap_or_else(|e| e.into_inner()) = Some(token.clone());

    Ok(BridgeInfo {
        managed: true,
        running: true,
        url: format!("http://{}:{}", DEFAULT_BRIDGE_HOST, target_port),
        token: Some(token),
        mode: "live".to_string(),
    })
}

#[tauri::command]
fn emergency_stop_bridge(state: State<'_, BridgeState>) -> Result<String, String> {
    let mut guard = state.child.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(mut child) = guard.take() {
        let _ = child.kill();
        let _ = child.wait();
        *state.token.lock().unwrap_or_else(|e| e.into_inner()) = None;
        return Ok("Managed local bridge process terminated.".to_string());
    }
    Ok("No managed bridge process was running.".to_string())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .manage(BridgeState::default())
        .invoke_handler(tauri::generate_handler![
            get_desktop_diagnostics,
            get_bridge_info,
            start_local_bridge,
            emergency_stop_bridge,
        ])
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                if let Some(state) = window.app_handle().try_state::<BridgeState>() {
                    if let Ok(mut guard) = state.child.lock() {
                        if let Some(mut child) = guard.take() {
                            let _ = child.kill();
                            let _ = child.wait();
                        }
                    }
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running JARVIS desktop application");
}
