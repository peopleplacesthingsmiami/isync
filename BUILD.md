# Building iSync for distribution

iSync can't go on the Mac App Store (it uses low-level USB/lockdown access the App
Store sandbox forbids, same reason iMazing isn't there). It's distributed as a
Developer ID signed, notarized `.dmg`, downloaded directly. The Mac build runs on a Mac; the
Windows installer is built separately (see "Windows build" at the end).

## One-time setup
- Xcode command line tools: `xcode-select --install`
- Rust: https://rustup.rs
- Node 18+
- Python from the **python.org installer** (https://www.python.org/downloads/macos/), not Homebrew.
  The engine binary carries the Python it was built with. Homebrew compiles its Python, OpenSSL and
  SQLite for the macOS of the machine they are on, so an engine built from a Homebrew venv fails to
  load on any older macOS: the window opens, the engine dies, no iPhone is ever found. 0.1.0 and
  0.1.1 shipped that way and only ran on macOS 27. python.org builds run on old macOS versions.
- The project venv with deps, made from that Python:
  `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m venv .venv && .venv/bin/pip install -e .`
  `build_engine.sh` checks the finished engine against `minimumSystemVersion` in tauri.conf.json
  (`desktop/engine/check_min_macos.py`) and stops the build if any library inside needs a newer macOS.
- For signing: a **Developer ID Application** certificate in your Keychain (create it
  at developer.apple.com > Certificates, under Team NXU22DP68P), and an app-specific
  password for your Apple ID (appleid.apple.com > Sign-In and Security).

## Build the engine sidecar first (and test it)
    bash desktop/engine/build_engine.sh
    ./dist/isync-engine        # should print "PORT <n>" and "MCP_PORT 19173"; Ctrl-C to stop

If it prints a port and the phone works, the bundle is good. If it crashes with a
missing module, add that module to the `--hidden-import`/`--collect-all` list in
`desktop/engine/build_engine.sh` and rebuild.

## Build the app
Unsigned local build (for testing on your own Mac):
    bash desktop/engine/release.sh

Signed + notarized build (for distribution):
    export APPLE_SIGNING_IDENTITY="Developer ID Application: PEOPLEPLACESTHINGSMIAMI LLC (NXU22DP68P)"
    export APPLE_ID="you@appleid.com"
    export APPLE_PASSWORD="xxxx-xxxx-xxxx-xxxx"
    export APPLE_TEAM_ID="NXU22DP68P"
    bash desktop/engine/release.sh

The `.dmg` lands in `desktop/src-tauri/target/release/bundle/dmg/`. Notarization is
done by `tauri build` when the APPLE_* variables are set.

## How it runs
- Dev (`npm run dev`): the app starts the engine from the repo's venv (`.venv/bin/python`, or
  `.venv\Scripts\python.exe` on Windows; override with `ISYNC_PY`). No build step.
- Release: the app starts the bundled `isync-engine` sidecar, so it runs on any Mac or PC with
  no Python install and no project folder.
- Engine lifecycle: the app stops the engine when it exits and passes its own pid as
  `ISYNC_PARENT_PID`; the engine polls that pid and exits when it is gone, so a crash or force
  quit leaves nothing behind. A release build also clears leftover `isync-engine` processes at launch.
- The UI polls the `engine_status` command until the engine reports its port (no time limit) and
  shows "Engine stopped" if the engine process dies.
- Engine output goes to `engine.log` in the app log folder (`~/Library/Logs/com.pptm.isync/` on
  macOS, `%LOCALAPPDATA%\com.pptm.isync\logs\` on Windows). Settings > Copy diagnostics copies its tail.
- `release.sh` smoke-tests the built engine before bundling (`desktop/engine/smoke_engine.py`:
  reports its port, answers HTTP, exits when its parent is gone). No iPhone needed.

## Auto-update (in-app updater)

iSync checks GitHub for a newer signed release on launch and from Settings -> Check for Updates,
shows the release notes, and installs on confirm. Built on tauri-plugin-updater.

Signing key (one time): `cd desktop && npx tauri signer generate -w ~/.tauri/isync_updater.key`
The public key lives in tauri.conf.json (plugins.updater.pubkey). Keep the private key + password secret.

### Cutting a release
1. Bump `version` in `desktop/src-tauri/tauri.conf.json` and `desktop/src-tauri/Cargo.toml`.
2. Put the changelog in `RELEASE_NOTES.md` at the repo root (shown in the in-app update dialog).
3. Export Apple + updater env (see top of desktop/engine/release.sh), then:
   `bash desktop/engine/release.sh`
4. Create a GitHub release tagged `v<version>` and upload the 3 files it prints:
   the `.dmg` (humans), the `.app.tar.gz` (updater payload), and `latest.json` (update manifest).
   The updater endpoint is `/releases/latest/download/latest.json`, so the newest release wins automatically.

Note: Mac builds are aarch64 (Apple Silicon) only. latest.json has a darwin-aarch64 entry; an Intel
or universal build would add darwin-x86_64 / universal.

## Windows build

The same two scripts build Windows. `release.sh` detects Windows (Git Bash), builds
`isync-engine-x86_64-pc-windows-msvc.exe`, bundles an NSIS installer
(`bundle/nsis/iSync_<version>_x64-setup.exe`) and writes the `windows-x86_64` entry of latest.json.

On Windows the engine is a PyInstaller folder build: `isync-engine.exe` plus an `_internal` folder
that `tauri.windows.conf.json` installs beside it. A one-file build unpacks to %TEMP% at every
start, which is slow under antivirus and runs as two processes. The workflow installs the finished
setup .exe silently and runs the smoke test against the installed engine, so a build whose installed
engine cannot start never reaches the publish step.

No Windows PC needed: GitHub repo > Actions > "Windows build" > Run workflow
(`.github/workflows/windows.yml`). It runs the tests on Windows, builds, and attaches the installer
to the run. For the in-app updater, add two repo secrets first (Settings > Secrets and variables >
Actions): `TAURI_SIGNING_PRIVATE_KEY` (contents of `~/.tauri/isync_updater.key`) and
`TAURI_SIGNING_PRIVATE_KEY_PASSWORD`.

Releasing both platforms:
1. Cut the Mac release as above (GitHub release `v<version>` with the .dmg, .app.tar.gz and latest.json).
2. Run "Windows build" with **publish** ticked. It downloads that release's latest.json, adds the
   Windows entry next to the macOS one, and uploads the installer, its .sig and the merged latest.json.

On a Windows PC instead: install Python 3.10+, Rust (MSVC), Node 18+ and Git for Windows, then in Git Bash
`python -m venv .venv && .venv/Scripts/python -m pip install -e . && (cd desktop && npm ci) && ISYNC_PY=.venv/Scripts/python bash desktop/engine/release.sh`.
`npm run dev` on Windows needs `ISYNC_PY` and `ISYNC_DIR` set (the defaults are Mac paths).

What Windows users need: Apple's device service, which comes with the Apple Devices app (Microsoft
Store) or iTunes. Without it the phone never shows up. Ringtone conversion needs ffmpeg
(`winget install Gyan.FFmpeg`). The installer is not Authenticode-signed, so SmartScreen shows
"Windows protected your PC" until a code-signing certificate is added.
