//! Minimal least-privilege Tauri v2 host for JARVIS Desktop.
//!
//! Security boundaries:
//! - No arbitrary shell execution exposed to the webview.
//! - Only loopback HTTP bridge metadata (127.0.0.1) is accepted.
//! - Managed Python bridge child process is terminated cleanly on emergency stop or app exit.
//! - Exposes typed system tray state interface so UI updates remain decoupled from OS chrome.

use serde::{Deserialize, Serialize};
use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::{Manager, RunEvent, State};

const DEFAULT_BRIDGE_HOST: &str = "127.0.0.1";
const DEFAULT_BRIDGE_PORT: u16 = 8765;

#[derive(Default)]
struct BridgeState {
    child: Mutex<Option<Child>>,
    port: Mutex<u16>,
    token: Mutex<Option<String>>,
    tray: Mutex<Option<TrayStateSnapshot>>,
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
pub struct TrayStateSnapshot {
    pub voice_state: String,
    pub tooltip: String,
    pub microphone_active: bool,
    pub muted: bool,
    pub backend_connected: bool,
    pub emergency_stopped: bool,
    pub pending_approvals: u32,
    pub active_tasks: u32,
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
    #[cfg(unix)]
    {
        use std::fs::File;
        if let Ok(mut f) = File::open("/dev/urandom") {
            let mut buf = [0u8; 32];
            if f.read_exact(&mut buf).is_ok() {
                return buf.iter().map(|b| format!("{:02x}", b)).collect();
            }
        }
    }
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    format!("{:032x}{:016x}", now, std::process::id())
}

fn wait_for_loopback_ready(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    let addr_str = format!("{}:{}", DEFAULT_BRIDGE_HOST, port);
    while Instant::now() < deadline {
        if let Ok(mut addrs) = addr_str.to_socket_addrs() {
            if let Some(addr) = addrs.next() {
                if let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(200)) {
                    let req = format!(
                        "GET /v1/health HTTP/1.1\r\nHost: {}:{}\r\nConnection: close\r\n\r\n",
                        DEFAULT_BRIDGE_HOST, port
                    );
                    if stream.write_all(req.as_bytes()).is_ok() {
                        let mut buf = [0u8; 64];
                        if let Ok(n) = stream.read(&mut buf) {
                            if n > 0 && std::str::from_utf8(&buf[..n]).unwrap_or("").contains("200 OK") {
                                return true;
                            }
                        }
                    }
                }
            }
        }
        std::thread::sleep(Duration::from_millis(120));
    }
    false
}

fn request_graceful_shutdown(port: u16, token: &str) {
    let addr_str = format!("{}:{}", DEFAULT_BRIDGE_HOST, port);
    if let Ok(mut addrs) = addr_str.to_socket_addrs() {
        if let Some(addr) = addrs.next() {
            if let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(300)) {
                let req = format!(
                    "POST /v1/shutdown HTTP/1.1\r\nHost: {}:{}\r\nX-Jarvis-Token: {}\r\nContent-Length: 2\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n{{}}",
                    DEFAULT_BRIDGE_HOST, port, token
                );
                let _ = stream.write_all(req.as_bytes());
                let _ = stream.flush();
            }
        }
    }
}

fn terminate_managed_bridge(state: &BridgeState, graceful: bool) {
    let port = *state.port.lock().unwrap_or_else(|e| e.into_inner());
    let token = state.token.lock().unwrap_or_else(|e| e.into_inner()).take();
    let mut guard = state.child.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(mut child) = guard.take() {
        if graceful && port >= 1024 {
            if let Some(tok) = token.as_deref() {
                request_graceful_shutdown(port, tok);
                let deadline = Instant::now() + Duration::from_millis(1200);
                while Instant::now() < deadline {
                    if matches!(child.try_wait(), Ok(Some(_))) {
                        return;
                    }
                    std::thread::sleep(Duration::from_millis(60));
                }
            }
        }
        let _ = child.kill();
        let _ = child.wait();
    }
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
    drop(guard);

    let ready = wait_for_loopback_ready(target_port, Duration::from_secs(4));
    if !ready {
        terminate_managed_bridge(&state, false);
        return Err(format!(
            "Local Python bridge failed readiness check on http://{}:{} within 4s",
            DEFAULT_BRIDGE_HOST, target_port
        ));
    }

    Ok(BridgeInfo {
        managed: true,
        running: true,
        url: format!("http://{}:{}", DEFAULT_BRIDGE_HOST, target_port),
        token: Some(token),
        mode: "live".to_string(),
    })
}

#[tauri::command]
fn stop_local_bridge(state: State<'_, BridgeState>) -> Result<String, String> {
    terminate_managed_bridge(&state, true);
    Ok("Managed local bridge process stopped cleanly.".to_string())
}

#[tauri::command]
fn emergency_stop_bridge(state: State<'_, BridgeState>) -> Result<String, String> {
    terminate_managed_bridge(&state, false);
    Ok("Managed local bridge process terminated immediately.".to_string())
}

#[tauri::command]
fn update_tray_status(state: State<'_, BridgeState>, tray_state: TrayStateSnapshot) -> Result<(), String> {
    *state.tray.lock().unwrap_or_else(|e| e.into_inner()) = Some(tray_state);
    Ok(())
}

#[tauri::command]
fn get_tray_status(state: State<'_, BridgeState>) -> Option<TrayStateSnapshot> {
    state.tray.lock().unwrap_or_else(|e| e.into_inner()).clone()
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .manage(BridgeState::default())
        .invoke_handler(tauri::generate_handler![
            get_desktop_diagnostics,
            get_bridge_info,
            start_local_bridge,
            stop_local_bridge,
            emergency_stop_bridge,
            update_tray_status,
            get_tray_status,
        ])
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                if let Some(state) = window.app_handle().try_state::<BridgeState>() {
                    terminate_managed_bridge(&state, true);
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building JARVIS desktop application");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::ExitRequested { .. } | RunEvent::Exit) {
            if let Some(state) = app_handle.try_state::<BridgeState>() {
                terminate_managed_bridge(&state, true);
            }
        }
    });
}
