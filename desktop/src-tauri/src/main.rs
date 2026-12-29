#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;
use std::io::Write;
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use tauri::webview::WebviewBuilder;
use tauri::{AppHandle, LogicalPosition, LogicalSize, Manager, WebviewUrl, WindowBuilder, WindowEvent};

const TOOLBAR_HEIGHT: f64 = 44.0;
const CONTROL_WIDTH: f64 = 440.0;
const DEFAULT_WIDTH: f64 = 1280.0;
const DEFAULT_HEIGHT: f64 = 780.0;

struct AppState {
    panel_visible: Mutex<bool>,
    workspace_mode: Mutex<String>,
    project_root: PathBuf,
}

fn looks_like_antimateri_root(path: &Path) -> bool {
    path.is_dir() && (path.join("pyproject.toml").is_file() || path.join(".venv").is_dir())
}

fn resolve_project_root() -> PathBuf {
    if let Ok(env_home) = std::env::var("ANTIMATERI_HOME") {
        let p = PathBuf::from(env_home);
        let _ = fs::create_dir_all(&p);
        return p;
    }
    #[cfg(debug_assertions)]
    {
        if let Some(root) = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .and_then(|p| p.parent())
        {
            if looks_like_antimateri_root(root) {
                return root.to_path_buf();
            }
        }
    }
    #[cfg(target_os = "macos")]
    if let Ok(home) = std::env::var("HOME") {
        let app_support = PathBuf::from(home)
            .join("Library")
            .join("Application Support")
            .join("Antimateri");
        let _ = fs::create_dir_all(&app_support);
        return app_support;
    }
    #[cfg(target_os = "windows")]
    if let Ok(appdata) = std::env::var("APPDATA") {
        let data_dir = PathBuf::from(appdata).join("Antimateri");
        let _ = fs::create_dir_all(&data_dir);
        return data_dir;
    }
    #[cfg(target_os = "linux")]
    if let Ok(home) = std::env::var("HOME") {
        let data_dir = PathBuf::from(home)
            .join(".local")
            .join("share")
            .join("antimateri");
        let _ = fs::create_dir_all(&data_dir);
        return data_dir;
    }
    if let Ok(cwd) = std::env::current_dir() {
        if looks_like_antimateri_root(&cwd) {
            return cwd;
        }
    }
    PathBuf::from(".")
}

fn is_port_open(port: u16) -> bool {
    let addr: SocketAddr = format!("127.0.0.1:{}", port).parse().unwrap();
    TcpStream::connect_timeout(&addr, Duration::from_millis(250)).is_ok()
}

fn ensure_backend_running(project_root: &Path) {
    if is_port_open(8768) && is_port_open(8767) {
        return;
    }

    let logs_dir = project_root.join("logs");
    let _ = fs::create_dir_all(&logs_dir);
    let log_file = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(logs_dir.join("app.log"))
        .ok();

    #[cfg(target_os = "windows")]
    let (backend_name, cf_name) = ("antimateri-backend.exe", "cloudflared.exe");
    #[cfg(not(target_os = "windows"))]
    let (backend_name, cf_name) = ("antimateri-backend", "cloudflared");

    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|d| d.to_path_buf()));
    let sidecar_backend = exe_dir.as_ref().map(|d| d.join(backend_name));
    let sidecar_cloudflared = exe_dir.as_ref().map(|d| d.join(cf_name));

    let mut cmd = if let Some(bin) = sidecar_backend.filter(|p| p.is_file()) {
        let mut c = Command::new(bin);
        c.args(["--default-mode", "cloudflare"])
            .env("ANTIMATERI_HOME", project_root);
        if let Some(cf) = sidecar_cloudflared.filter(|p| p.is_file()) {
            c.env("ANTIMATERI_CLOUDFLARED", cf);
        }
        c
    } else {
        #[cfg(target_os = "windows")]
        let python_bin = project_root.join(".venv").join("Scripts").join("python.exe");
        #[cfg(not(target_os = "windows"))]
        let python_bin = project_root.join(".venv").join("bin").join("python");

        let mut c = if python_bin.exists() {
            let mut inner = Command::new(python_bin);
            inner.args(["-m", "antimateri.cli", "--default-mode", "cloudflare"]);
            inner
        } else {
            let mut inner = Command::new("uv");
            inner.args(["run", "python", "-m", "antimateri.cli", "--default-mode", "cloudflare"]);
            inner
        };
        c.env("ANTIMATERI_HOME", project_root);
        c
    };

    cmd.current_dir(project_root).stdin(Stdio::null());
    #[cfg(target_os = "windows")]
    cmd.creation_flags(0x08000000);
    #[cfg(not(target_os = "windows"))]
    {
        let existing_path = std::env::var("PATH").unwrap_or_default();
        let home_local_bin = std::env::var("HOME")
            .map(|h| format!("{h}/.local/bin"))
            .unwrap_or_default();
        let combined_path = if existing_path.is_empty() {
            format!(
                "{}:{}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/snap/bin",
                project_root.join(".venv/bin").display(),
                home_local_bin
            )
        } else {
            format!(
                "{}:{}:{}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/snap/bin",
                project_root.join(".venv/bin").display(),
                existing_path,
                home_local_bin
            )
        };
        cmd.env("PATH", combined_path);
    }

    if let Some(f) = log_file {
        if let Ok(f_err) = f.try_clone() {
            cmd.stdout(Stdio::from(f));
            cmd.stderr(Stdio::from(f_err));
        }
    } else {
        cmd.stdout(Stdio::null()).stderr(Stdio::null());
    }

    let _ = cmd.spawn();

    let deadline = Instant::now() + Duration::from_secs(20);
    while Instant::now() < deadline {
        if is_port_open(8768) {
            break;
        }
        thread::sleep(Duration::from_millis(250));
    }
}

fn read_trimmed(path: &Path) -> String {
    fs::read_to_string(path)
        .map(|s| s.trim().to_string())
        .unwrap_or_default()
}

fn copy_to_clipboard(text: &str) -> Result<(), String> {
    #[cfg(target_os = "macos")]
    let mut child = Command::new("pbcopy")
        .stdin(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Failed to spawn pbcopy: {e}"))?;

    #[cfg(target_os = "windows")]
    let mut child = Command::new("clip")
        .creation_flags(0x08000000)
        .stdin(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Failed to spawn clip: {e}"))?;

    #[cfg(target_os = "linux")]
    let mut child = Command::new("wl-copy")
        .stdin(Stdio::piped())
        .spawn()
        .or_else(|_| {
            Command::new("xclip")
                .args(["-selection", "clipboard"])
                .stdin(Stdio::piped())
                .spawn()
        })
        .or_else(|_| {
            Command::new("xsel")
                .args(["--clipboard", "--input"])
                .stdin(Stdio::piped())
                .spawn()
        })
        .map_err(|e| format!("No clipboard tool (wl-copy/xclip/xsel) found: {e}"))?;

    if let Some(stdin) = child.stdin.as_mut() {
        stdin
            .write_all(text.as_bytes())
            .map_err(|e| format!("Failed to write clipboard: {e}"))?;
    }
    child
        .wait()
        .map_err(|e| format!("Clipboard wait failed: {e}"))?;
    Ok(())
}

fn layout_webviews(app: &AppHandle, width: f64, height: f64, panel_visible: bool, mode: &str) {
    let body_h = (height - TOOLBAR_HEIGHT).max(100.0);

    if let Some(toolbar) = app.get_webview("toolbar") {
        let _ = toolbar.set_position(LogicalPosition::new(0.0, 0.0));
        let _ = toolbar.set_size(LogicalSize::new(width, TOOLBAR_HEIGHT));
    }

    if mode == "ide" {
        let control_w = if panel_visible {
            (width * 0.25).clamp(300.0, 380.0)
        } else {
            0.0
        };
        let remaining = (width - control_w).max(600.0);
        let gemini_w = (remaining * 0.38).clamp(340.0, 520.0);
        let ide_w = (remaining - gemini_w).max(260.0);

        if let Some(ide) = app.get_webview("ide") {
            let _ = ide.show();
            let _ = ide.set_position(LogicalPosition::new(0.0, TOOLBAR_HEIGHT));
            let _ = ide.set_size(LogicalSize::new(ide_w, body_h));
        }
        if let Some(gemini) = app.get_webview("gemini") {
            let _ = gemini.set_position(LogicalPosition::new(ide_w, TOOLBAR_HEIGHT));
            let _ = gemini.set_size(LogicalSize::new(gemini_w, body_h));
        }
        if let Some(control) = app.get_webview("control") {
            if panel_visible {
                let _ = control.show();
                let _ = control.set_position(LogicalPosition::new(ide_w + gemini_w, TOOLBAR_HEIGHT));
                let _ = control.set_size(LogicalSize::new(control_w, body_h));
            } else {
                let _ = control.hide();
            }
        }
        return;
    }

    // Default "chat" mode
    if let Some(ide) = app.get_webview("ide") {
        let _ = ide.hide();
    }
    let control_w = if panel_visible {
        CONTROL_WIDTH.min((width * 0.45).max(320.0))
    } else {
        0.0
    };
    let gemini_w = (width - control_w).max(320.0);

    if let Some(gemini) = app.get_webview("gemini") {
        let _ = gemini.set_position(LogicalPosition::new(0.0, TOOLBAR_HEIGHT));
        let _ = gemini.set_size(LogicalSize::new(gemini_w, body_h));
    }
    if let Some(control) = app.get_webview("control") {
        if panel_visible {
            let _ = control.show();
            let _ = control.set_position(LogicalPosition::new(gemini_w, TOOLBAR_HEIGHT));
            let _ = control.set_size(LogicalSize::new(control_w, body_h));
        } else {
            let _ = control.hide();
        }
    }
}

#[tauri::command]
fn set_workspace_mode(
    app: AppHandle,
    state: tauri::State<AppState>,
    mode: String,
) -> Result<serde_json::Value, String> {
    let next_mode = if mode == "ide" { "ide" } else { "chat" };
    {
        let mut mode_guard = state
            .workspace_mode
            .lock()
            .map_err(|_| "Mode lock poisoned".to_string())?;
        *mode_guard = next_mode.to_string();
    }
    let next_panel = if next_mode == "ide" { false } else { true };
    {
        let mut visible_guard = state
            .panel_visible
            .lock()
            .map_err(|_| "State lock poisoned".to_string())?;
        *visible_guard = next_panel;
    }

    if let Some(window) = app.get_window("main") {
        let scale = window.scale_factor().unwrap_or(1.0);
        let size = window
            .inner_size()
            .map_err(|e| format!("inner_size error: {e}"))?;
        let logical = size.to_logical::<f64>(scale);
        layout_webviews(&app, logical.width, logical.height, next_panel, next_mode);
    }
    Ok(serde_json::json!({ "mode": next_mode, "panel_visible": next_panel }))
}

#[tauri::command]
fn toggle_control_panel(app: AppHandle, state: tauri::State<AppState>) -> Result<bool, String> {
    let mut visible_guard = state
        .panel_visible
        .lock()
        .map_err(|_| "State lock poisoned".to_string())?;
    *visible_guard = !*visible_guard;
    let visible = *visible_guard;
    drop(visible_guard);
    let mode = state
        .workspace_mode
        .lock()
        .map(|g| g.clone())
        .unwrap_or_else(|_| "chat".to_string());

    if let Some(window) = app.get_window("main") {
        let scale = window.scale_factor().unwrap_or(1.0);
        let size = window
            .inner_size()
            .map_err(|e| format!("inner_size error: {e}"))?;
        let logical = size.to_logical::<f64>(scale);
        layout_webviews(&app, logical.width, logical.height, visible, &mode);
    }
    Ok(visible)
}

#[tauri::command]
fn reload_gemini(app: AppHandle) -> Result<(), String> {
    if let Some(gemini) = app.get_webview("gemini") {
        gemini
            .eval("window.location.reload()")
            .map_err(|e| format!("Failed to reload Gemini webview: {e}"))?;
    }
    Ok(())
}

#[tauri::command]
fn copy_mcp_url(state: tauri::State<AppState>) -> Result<String, String> {
    let url = read_trimmed(&state.project_root.join("public-url.txt"));
    if !url.is_empty() {
        copy_to_clipboard(&url)?;
    }
    Ok(url)
}

#[tauri::command]
fn copy_secret_token(state: tauri::State<AppState>) -> Result<String, String> {
    let tok = read_trimmed(&state.project_root.join("secret-token.txt"));
    if !tok.is_empty() {
        copy_to_clipboard(&tok)?;
    }
    Ok(tok)
}

fn main() {
    let project_root = resolve_project_root();
    ensure_backend_running(&project_root);

    let admin_token = read_trimmed(&project_root.join("admin-token.txt"));
    let control_url = if admin_token.is_empty() {
        "http://127.0.0.1:8768/".to_string()
    } else {
        format!("http://127.0.0.1:8768/#token={}", admin_token)
    };
    let ide_url = if admin_token.is_empty() {
        "http://127.0.0.1:8768/ide".to_string()
    } else {
        format!("http://127.0.0.1:8768/ide#token={}", admin_token)
    };

    tauri::Builder::default()
        .manage(AppState {
            panel_visible: Mutex::new(true),
            workspace_mode: Mutex::new("chat".to_string()),
            project_root: project_root.clone(),
        })
        .invoke_handler(tauri::generate_handler![
            set_workspace_mode,
            toggle_control_panel,
            reload_gemini,
            copy_mcp_url,
            copy_secret_token
        ])
        .setup(move |app| {
            let window_builder = WindowBuilder::new(app, "main")
                .title("Antimateri")
                .inner_size(DEFAULT_WIDTH, DEFAULT_HEIGHT)
                .min_inner_size(960.0, 640.0);
            #[cfg(target_os = "macos")]
            let window_builder = window_builder
                .title_bar_style(tauri::TitleBarStyle::Overlay)
                .hidden_title(true);
            let window = window_builder.build()?;

            let toolbar_builder =
                WebviewBuilder::new("toolbar", WebviewUrl::App("index.html".into()));
            window.add_child(
                toolbar_builder,
                LogicalPosition::new(0.0, 0.0),
                LogicalSize::new(DEFAULT_WIDTH, TOOLBAR_HEIGHT),
            )?;

            let gemini_profile = app
                .path()
                .app_data_dir()
                .unwrap_or_else(|_| project_root.join("logs"))
                .join("gemini-profile");
            let _ = fs::create_dir_all(&gemini_profile);

            let gemini_url: tauri::Url = "https://gemini.google.com".parse()?;
            let gemini_builder = WebviewBuilder::new("gemini", WebviewUrl::External(gemini_url))
                .data_directory(gemini_profile);
            window.add_child(
                gemini_builder,
                LogicalPosition::new(0.0, TOOLBAR_HEIGHT),
                LogicalSize::new(DEFAULT_WIDTH - CONTROL_WIDTH, DEFAULT_HEIGHT - TOOLBAR_HEIGHT),
            )?;

            let parsed_control_url: tauri::Url = control_url.parse()?;
            let control_builder =
                WebviewBuilder::new("control", WebviewUrl::External(parsed_control_url));
            window.add_child(
                control_builder,
                LogicalPosition::new(DEFAULT_WIDTH - CONTROL_WIDTH, TOOLBAR_HEIGHT),
                LogicalSize::new(CONTROL_WIDTH, DEFAULT_HEIGHT - TOOLBAR_HEIGHT),
            )?;

            let parsed_ide_url: tauri::Url = ide_url.parse()?;
            let ide_builder =
                WebviewBuilder::new("ide", WebviewUrl::External(parsed_ide_url));
            let ide_webview = window.add_child(
                ide_builder,
                LogicalPosition::new(0.0, TOOLBAR_HEIGHT),
                LogicalSize::new(DEFAULT_WIDTH * 0.6, DEFAULT_HEIGHT - TOOLBAR_HEIGHT),
            )?;
            let _ = ide_webview.hide();

            if let Ok(size) = window.inner_size() {
                let scale = window.scale_factor().unwrap_or(1.0);
                let logical = size.to_logical::<f64>(scale);
                layout_webviews(app.handle(), logical.width, logical.height, true, "chat");
            }

            let handle = app.handle().clone();
            window.on_window_event(move |event| {
                if let WindowEvent::Resized(physical_size) = event {
                    if let Some(win) = handle.get_window("main") {
                        let scale = win.scale_factor().unwrap_or(1.0);
                        let logical = physical_size.to_logical::<f64>(scale);
                        let state = handle.state::<AppState>();
                        let visible = state
                            .panel_visible
                            .lock()
                            .map(|g| *g)
                            .unwrap_or(true);
                        let mode = state
                            .workspace_mode
                            .lock()
                            .map(|g| g.clone())
                            .unwrap_or_else(|_| "chat".to_string());
                        layout_webviews(&handle, logical.width, logical.height, visible, &mode);
                    }
                }
            });

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running Antimateri Desktop");
}
