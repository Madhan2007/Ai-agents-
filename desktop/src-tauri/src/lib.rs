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
const BRIDGE_SCRIPT_REL: &str = "jarvis_desktop_bridge/server.py";
const MAX_STDERR_BYTES: usize = 2048;

#[derive(Default)]
struct BridgeState {
    child: Mutex<Option<Child>>,
    port: Mutex<u16>,
    token: Mutex<Option<String>>,
    tray: Mutex<Option<TrayStateSnapshot>>,
    emergency_stopped: Mutex<bool>,
    stop_reason: Mutex<Option<String>>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BridgeInfo {
    pub managed: bool,
    pub running: bool,
    pub url: String,
    pub token: Option<String>,
    pub mode: String,
    pub emergency_stopped: bool,
    pub stop_reason: Option<String>,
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

fn find_bridge_script_from_candidates(candidates: &[std::path::PathBuf]) -> Option<std::path::PathBuf> {
    candidates.iter().find(|p| p.is_file()).cloned()
}

fn resolve_bridge_script() -> Option<std::path::PathBuf> {
    let mut candidates: Vec<std::path::PathBuf> = Vec::new();

    if let Some(root) = std::env::var_os("JARVIS_REPO_ROOT") {
        candidates.push(std::path::PathBuf::from(root).join(BRIDGE_SCRIPT_REL));
    }

    candidates.push(std::path::PathBuf::from("..").join(BRIDGE_SCRIPT_REL));
    candidates.push(std::path::PathBuf::from(BRIDGE_SCRIPT_REL));

    // Walk ancestors of the running executable (supports launching target/release/bundle/macos/JARVIS.app).
    if let Ok(exe_path) = std::env::current_exe() {
        for ancestor in exe_path.ancestors().skip(1).take(10) {
            candidates.push(ancestor.join(BRIDGE_SCRIPT_REL));
        }
    }

    // Fallback to compile-time workspace root for local development / unsigned builds.
    let manifest_dir = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    if let Some(repo_root) = manifest_dir.parent().and_then(|p| p.parent()) {
        candidates.push(repo_root.join(BRIDGE_SCRIPT_REL));
    }

    find_bridge_script_from_candidates(&candidates)
}

fn resolve_python_executable() -> std::path::PathBuf {
    if let Some(custom) = std::env::var_os("JARVIS_PYTHON") {
        let p = std::path::PathBuf::from(custom);
        if p.is_file() {
            return p;
        }
    }
    #[cfg(target_os = "macos")]
    {
        for candidate in [
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/usr/bin/python3",
        ] {
            let p = std::path::PathBuf::from(candidate);
            if p.is_file() {
                return p;
            }
        }
    }
    std::path::PathBuf::from("python3")
}

fn read_child_stderr_snippet(child: &mut Child, secret_token: &str) -> String {
    if let Some(stderr) = child.stderr.take() {
        let mut buf = Vec::new();
        let _ = stderr.take(MAX_STDERR_BYTES as u64).read_to_end(&mut buf);
        let text = String::from_utf8_lossy(&buf).trim().to_string();
        if text.is_empty() {
            return String::new();
        }
        let redacted = if !secret_token.is_empty() {
            text.replace(secret_token, "[REDACTED]")
        } else {
            text
        };
        return redacted.lines().take(6).collect::<Vec<_>>().join(" | ");
    }
    String::new()
}

fn wait_for_loopback_ready(port: u16, timeout: Duration, child: &mut Child) -> Result<(), String> {
    let deadline = Instant::now() + timeout;
    let addr_str = format!("{}:{}", DEFAULT_BRIDGE_HOST, port);
    while Instant::now() < deadline {
        if let Ok(Some(status)) = child.try_wait() {
            return Err(format!("Bridge process exited prematurely with status {}", status));
        }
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
                                return Ok(());
                            }
                        }
                    }
                }
            }
        }
        std::thread::sleep(Duration::from_millis(120));
    }
    Err(format!(
        "Local Python bridge failed readiness check on http://{}:{} within {}s",
        DEFAULT_BRIDGE_HOST,
        port,
        timeout.as_secs()
    ))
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

fn terminate_managed_bridge(state: &BridgeState, graceful: bool) -> Result<(), String> {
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
                        return Ok(());
                    }
                    std::thread::sleep(Duration::from_millis(60));
                }
            }
        }
        let kill_res = child.kill();
        let wait_res = child.wait();
        if let Err(err) = kill_res {
            // If process already exited, wait_res will succeed.
            if wait_res.is_err() {
                return Err(format!("Failed to terminate managed bridge process: {}", err));
            }
        }
        if let Err(err) = wait_res {
            return Err(format!("Failed to verify managed bridge process exit: {}", err));
        }
    }
    Ok(())
}

fn latch_stop_state(state: &BridgeState, reason: Option<String>) {
    *state.emergency_stopped.lock().unwrap_or_else(|e| e.into_inner()) = true;
    *state.stop_reason.lock().unwrap_or_else(|e| e.into_inner()) = reason;
}

fn clear_stop_state(state: &BridgeState) {
    *state.emergency_stopped.lock().unwrap_or_else(|e| e.into_inner()) = false;
    *state.stop_reason.lock().unwrap_or_else(|e| e.into_inner()) = None;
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
    let emergency_stopped = *state.emergency_stopped.lock().unwrap_or_else(|e| e.into_inner());
    let stop_reason = state.stop_reason.lock().unwrap_or_else(|e| e.into_inner()).clone();
    BridgeInfo {
        managed: running,
        running,
        url: format!("http://{}:{}", DEFAULT_BRIDGE_HOST, resolved_port),
        token: if running { token } else { None },
        mode: if running {
            "live".to_string()
        } else {
            "disconnected".to_string()
        },
        emergency_stopped,
        stop_reason,
    }
}

#[tauri::command]
fn start_local_bridge(state: State<'_, BridgeState>, port: Option<u16>) -> Result<BridgeInfo, String> {
    let target_port = port.unwrap_or(DEFAULT_BRIDGE_PORT);
    if target_port < 1024 {
        return Err("Refusing privileged port below 1024".to_string());
    }

    let emergency_stopped = *state.emergency_stopped.lock().unwrap_or_else(|e| e.into_inner());
    let stop_reason = state.stop_reason.lock().unwrap_or_else(|e| e.into_inner()).clone();

    let mut guard = state.child.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(child) = guard.as_mut() {
        if matches!(child.try_wait(), Ok(None)) {
            let active_port = *state.port.lock().unwrap_or_else(|e| e.into_inner());
            let resolved_port = if active_port == 0 { target_port } else { active_port };
            let token = state.token.lock().unwrap_or_else(|e| e.into_inner()).clone();
            return Ok(BridgeInfo {
                managed: true,
                running: true,
                url: format!("http://{}:{}", DEFAULT_BRIDGE_HOST, resolved_port),
                token,
                mode: "live".to_string(),
                emergency_stopped,
                stop_reason,
            });
        }
        *guard = None;
    }

    let script_path = resolve_bridge_script().ok_or_else(|| {
        format!(
            "Local Python bridge script not found ({}). Set JARVIS_REPO_ROOT or run from the repository checkout.",
            BRIDGE_SCRIPT_REL
        )
    })?;

    let python_bin = resolve_python_executable();
    let token = generate_ephemeral_token();
    let repo_root = script_path
        .parent()
        .and_then(|p| p.parent())
        .unwrap_or_else(|| std::path::Path::new("."));

    let mut cmd = Command::new(&python_bin);
    cmd.arg(&script_path)
        .arg("--host")
        .arg(DEFAULT_BRIDGE_HOST)
        .arg("--port")
        .arg(target_port.to_string())
        .env("JARVIS_BRIDGE_TOKEN", &token)
        .env("PYTHONPATH", repo_root)
        .current_dir(repo_root)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped());

    if emergency_stopped {
        cmd.env("JARVIS_EMERGENCY_STOPPED", "1");
        if let Some(ref reason) = stop_reason {
            cmd.env("JARVIS_STOP_REASON", reason);
        }
    }

    let mut child = cmd
        .spawn()
        .map_err(|e| format!("Failed to start local Python bridge using {:?}: {}", python_bin, e))?;

    let readiness = wait_for_loopback_ready(target_port, Duration::from_secs(5), &mut child);
    if let Err(reason) = readiness {
        let _ = child.kill();
        let _ = child.wait();
        let detail = read_child_stderr_snippet(&mut child, &token);
        if detail.is_empty() {
            return Err(reason);
        }
        return Err(format!("{}: {}", reason, detail));
    }

    // Drop stderr pipe handle once healthy so the child never blocks on a full pipe.
    let _ = child.stderr.take();

    *guard = Some(child);
    *state.port.lock().unwrap_or_else(|e| e.into_inner()) = target_port;
    *state.token.lock().unwrap_or_else(|e| e.into_inner()) = Some(token.clone());

    Ok(BridgeInfo {
        managed: true,
        running: true,
        url: format!("http://{}:{}", DEFAULT_BRIDGE_HOST, target_port),
        token: Some(token),
        mode: "live".to_string(),
        emergency_stopped,
        stop_reason,
    })
}

#[tauri::command]
fn stop_local_bridge(state: State<'_, BridgeState>) -> Result<String, String> {
    terminate_managed_bridge(&state, true)?;
    Ok("Managed local bridge process stopped cleanly.".to_string())
}

#[tauri::command]
fn emergency_stop_bridge(state: State<'_, BridgeState>, reason: Option<String>) -> Result<String, String> {
    latch_stop_state(&state, reason);
    terminate_managed_bridge(&state, false)?;
    Ok("Managed local bridge process terminated immediately; stop remains latched.".to_string())
}

#[tauri::command]
fn clear_emergency_stop_latch(state: State<'_, BridgeState>) -> Result<(), String> {
    clear_stop_state(&state);
    Ok(())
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
            clear_emergency_stop_latch,
            update_tray_status,
            get_tray_status,
        ])
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::Destroyed = event {
                if let Some(state) = window.app_handle().try_state::<BridgeState>() {
                    let _ = terminate_managed_bridge(&state, true);
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building JARVIS desktop application");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::ExitRequested { .. } | RunEvent::Exit) {
            if let Some(state) = app_handle.try_state::<BridgeState>() {
                let _ = terminate_managed_bridge(&state, true);
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resolves_bridge_script_in_repo_workspace() {
        let resolved = resolve_bridge_script();
        assert!(resolved.is_some(), "expected jarvis_desktop_bridge/server.py to resolve");
        assert!(resolved.unwrap().ends_with(BRIDGE_SCRIPT_REL));
    }

    #[test]
    fn generates_distinct_non_empty_tokens() {
        let t1 = generate_ephemeral_token();
        let t2 = generate_ephemeral_token();
        assert!(t1.len() >= 32);
        assert_ne!(t1, t2);
    }

    #[test]
    fn excludes_prohibited_visual_inputs_in_diagnostics() {
        let diag = get_desktop_diagnostics();
        assert!(diag.bridge_loopback_only);
        assert!(diag.excluded_inputs.contains(&"image".to_string()));
        assert!(diag.excluded_inputs.contains(&"camera".to_string()));
        assert!(diag.excluded_inputs.contains(&"video".to_string()));
        assert!(diag.excluded_inputs.contains(&"visual-screen".to_string()));
    }

    #[test]
    fn emergency_stop_latch_persists_until_explicit_clear() {
        let state = BridgeState::default();
        assert!(!*state.emergency_stopped.lock().unwrap());

        latch_stop_state(&state, Some("manual stop".to_string()));
        assert!(*state.emergency_stopped.lock().unwrap());
        assert_eq!(state.stop_reason.lock().unwrap().as_deref(), Some("manual stop"));

        // Terminating without explicit clear must leave latch set.
        assert!(terminate_managed_bridge(&state, false).is_ok());
        assert!(*state.emergency_stopped.lock().unwrap());

        clear_stop_state(&state);
        assert!(!*state.emergency_stopped.lock().unwrap());
        assert!(state.stop_reason.lock().unwrap().is_none());
    }
}
