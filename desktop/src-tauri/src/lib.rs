use std::{fs::OpenOptions, io::Write, path::PathBuf, sync::Mutex};
use tauri::{Manager, RunEvent, State};
use tauri_plugin_shell::{process::{CommandChild, CommandEvent}, ShellExt};

// Everything the shell knows about the engine process it started.
#[derive(Default)]
struct Engine {
    port: Mutex<Option<u16>>,
    exited: Mutex<Option<String>>,       // why the engine is not running, once it is not
    child: Mutex<Option<CommandChild>>,  // kept so the engine can be stopped when the app exits
    log: Mutex<Option<PathBuf>>,
}

#[derive(serde::Serialize)]
struct EngineStatus { port: Option<u16>, exited: Option<String> }

// The UI polls this until the engine reports its port, and again whenever a request fails,
// so "engine not running" is never shown as "no iPhone".
#[tauri::command]
fn engine_status(e: State<Engine>) -> EngineStatus {
    EngineStatus { port: *e.port.lock().unwrap(), exited: e.exited.lock().unwrap().clone() }
}

fn log_line(e: &Engine, line: &str) {
    if let Some(p) = e.log.lock().unwrap().as_ref() {
        if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(p) {
            let _ = writeln!(f, "{}", line.trim_end());
        }
    }
}

// One block of text a user can paste into a bug report: versions, engine state, end of the engine log.
#[tauri::command]
fn diagnostics(app: tauri::AppHandle, e: State<Engine>) -> String {
    let log = e.log.lock().unwrap().clone();
    let tail = log.as_ref().and_then(|p| std::fs::read_to_string(p).ok()).map(|s| {
        let lines: Vec<&str> = s.lines().collect();
        lines[lines.len().saturating_sub(200)..].join("\n")
    }).unwrap_or_default();
    let port = *e.port.lock().unwrap();
    let exited = e.exited.lock().unwrap().clone();
    format!(
        "iSync {} on {} {}\nengine port: {:?}\nengine stopped: {:?}\nlog file: {:?}\n--- engine log, last 200 lines ---\n{}",
        app.package_info().version, std::env::consts::OS, std::env::consts::ARCH, port, exited, log, tail
    )
}

// An engine left over from a crashed or pre-0.1.2 app would compete for the phone.
// ponytail: matched by process name, so a second open iSync loses its engine too; single-instance lock if that matters.
#[cfg(not(debug_assertions))]
fn kill_stale_engines() {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let _ = std::process::Command::new("taskkill")
            .args(["/F", "/T", "/IM", "isync-engine.exe"])
            .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
            .status();
    }
    #[cfg(not(windows))]
    {
        let _ = std::process::Command::new("pkill").args(["-x", "isync-engine"]).status();
    }
}

#[derive(serde::Serialize)]
struct UpdateInfo { version: String, notes: String, date: Option<String> }

// Check GitHub for a newer signed release. Returns None when already current.
#[tauri::command]
async fn check_for_update(app: tauri::AppHandle) -> Result<Option<UpdateInfo>, String> {
    use tauri_plugin_updater::UpdaterExt;
    let updater = app.updater().map_err(|e| e.to_string())?;
    match updater.check().await {
        Ok(Some(u)) => Ok(Some(UpdateInfo {
            version: u.version.clone(),
            notes: u.body.clone().unwrap_or_default(),
            date: u.date.map(|d| d.to_string()),
        })),
        Ok(None) => Ok(None),
        Err(e) => Err(e.to_string()),
    }
}

// Download + verify signature + install the latest release, then relaunch.
// ponytail: re-checks inside install (one extra request) to avoid holding a stale handle.
#[tauri::command]
async fn install_update(app: tauri::AppHandle) -> Result<(), String> {
    use tauri_plugin_updater::UpdaterExt;
    let updater = app.updater().map_err(|e| e.to_string())?;
    let update = updater.check().await.map_err(|e| e.to_string())?
        .ok_or_else(|| "no update available".to_string())?;
    update.download_and_install(|_, _| {}, || {}).await.map_err(|e| e.to_string())?;
    app.restart()
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(Engine::default())
        .setup(|app| {
            let handle = app.handle().clone();
            let eng = app.state::<Engine>();
            if let Ok(dir) = app.path().app_log_dir() {
                let _ = std::fs::create_dir_all(&dir);
                let p = dir.join("engine.log");
                // start a fresh file once it passes 1 MB
                if std::fs::metadata(&p).map(|m| m.len() > 1_000_000).unwrap_or(false) { let _ = std::fs::remove_file(&p); }
                *eng.log.lock().unwrap() = Some(p);
            }
            log_line(&eng, &format!("=== iSync {} starting ===", app.package_info().version));
            // The engine watches this pid and exits when it is gone (isync/server.py _watch_parent).
            let me = std::process::id().to_string();
            // Debug (npm run dev): run the engine from the project venv so there is no build step.
            // Release (installed app): run the PyInstaller sidecar binary shipped with the app.
            #[cfg(debug_assertions)]
            let spawned = {
                let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
                let py = std::env::var("ISYNC_PY").map(PathBuf::from).unwrap_or_else(|_| {
                    let win = root.join(".venv/Scripts/python.exe");
                    if win.exists() { win } else { root.join(".venv/bin/python") }
                });
                let cwd = std::env::var("ISYNC_DIR").map(PathBuf::from).unwrap_or_else(|_| root.clone());
                app.shell().command(py).args(["-m", "isync.server"]).current_dir(cwd)
                    .env("ISYNC_PARENT_PID", &me).spawn()
            };
            #[cfg(not(debug_assertions))]
            let spawned = {
                kill_stale_engines();
                app.shell().sidecar("isync-engine").and_then(|c| c.env("ISYNC_PARENT_PID", &me).spawn())
            };
            match spawned {
                Err(err) => {
                    let msg = format!("engine failed to start: {err}");
                    log_line(&eng, &msg);
                    *eng.exited.lock().unwrap() = Some(msg);
                }
                Ok((mut rx, child)) => {
                    *eng.child.lock().unwrap() = Some(child);
                    tauri::async_runtime::spawn(async move {
                        let eng = handle.state::<Engine>();
                        while let Some(ev) = rx.recv().await {
                            match ev {
                                CommandEvent::Stdout(line) => {
                                    let s = String::from_utf8_lossy(&line);
                                    if let Some(p) = s.trim().strip_prefix("PORT ") {
                                        if let Ok(n) = p.trim().parse::<u16>() {
                                            *eng.port.lock().unwrap() = Some(n);
                                        }
                                    }
                                    log_line(&eng, &s);
                                }
                                CommandEvent::Stderr(line) => log_line(&eng, &String::from_utf8_lossy(&line)),
                                CommandEvent::Error(err) => log_line(&eng, &format!("engine io error: {err}")),
                                CommandEvent::Terminated(p) => {
                                    let msg = format!("engine exited (code {:?}, signal {:?})", p.code, p.signal);
                                    log_line(&eng, &msg);
                                    *eng.exited.lock().unwrap() = Some(msg);
                                }
                                _ => {}
                            }
                        }
                    });
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![engine_status, diagnostics, check_for_update, install_update])
        .build(tauri::generate_context!())
        .expect("error while building iSync")
        .run(|app, event| {
            // Closing the window ends the app: stop the engine with it.
            if let RunEvent::Exit = event {
                let child = app.state::<Engine>().child.lock().unwrap().take();
                if let Some(child) = child { let _ = child.kill(); }
            }
        });
}
