use std::sync::Mutex;
use tauri::{Manager, State};
use tauri_plugin_shell::{process::CommandEvent, ShellExt};

struct Port(Mutex<Option<u16>>);

#[tauri::command]
fn get_port(state: State<Port>) -> Option<u16> { *state.0.lock().unwrap() }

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
        .manage(Port(Mutex::new(None)))
        .setup(|app| {
            let handle = app.handle().clone();
            // Debug (npm run dev): run the engine from the project venv so there is no build step.
            // Release (bundled .app): run the PyInstaller sidecar binary shipped with the app.
            #[cfg(debug_assertions)]
            let (mut rx, child) = {
                let home = std::env::var("HOME").unwrap_or_default();
                let py = std::env::var("ISYNC_PY")
                    .unwrap_or_else(|_| format!("{home}/Projects/iphone-sync/.venv/bin/python"));
                let cwd = std::env::var("ISYNC_DIR")
                    .unwrap_or_else(|_| format!("{home}/Projects/iphone-sync"));
                app.shell().command(py).args(["-m", "isync.server"]).current_dir(cwd)
                    .spawn().expect("failed to start engine (dev venv)")
            };
            #[cfg(not(debug_assertions))]
            let (mut rx, child) = app
                .shell()
                .sidecar("isync-engine")
                .expect("isync-engine sidecar missing (run desktop/engine/build_engine.sh)")
                .spawn()
                .expect("failed to start engine (sidecar)");
            tauri::async_runtime::spawn(async move {
                let _child = child; // keep engine alive for the app's lifetime
                while let Some(ev) = rx.recv().await {
                    if let CommandEvent::Stdout(line) = ev {
                        let s = String::from_utf8_lossy(&line);
                        if let Some(p) = s.trim().strip_prefix("PORT ") {
                            if let Ok(n) = p.trim().parse::<u16>() {
                                *handle.state::<Port>().0.lock().unwrap() = Some(n);
                            }
                        }
                    }
                }
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![get_port, check_for_update, install_update])
        .run(tauri::generate_context!())
        .expect("error while running iSync");
}
