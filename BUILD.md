# Building iSync for distribution

iSync can't go on the Mac App Store (it uses low-level USB/lockdown access the App
Store sandbox forbids, same reason iMazing isn't there). It's distributed as a
Developer ID signed, notarized `.dmg`, downloaded directly. All of this runs on a Mac.

## One-time setup
- Xcode command line tools: `xcode-select --install`
- Rust: https://rustup.rs
- Node 18+
- The project venv with deps: `python3 -m venv .venv && .venv/bin/pip install -e .`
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
- Dev (`npm run dev`): the app starts the engine from `.venv/bin/python` (no build step).
- Release: the app starts the bundled `isync-engine` sidecar, so it runs on any Mac with
  no Python install and no project folder.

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

Note: current builds are aarch64 (Apple Silicon) only. latest.json has a darwin-aarch64 entry; an Intel
or universal build would add darwin-x86_64 / universal.
