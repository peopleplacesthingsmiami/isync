#!/bin/bash
# Full release build: engine sidecar -> installer + signed updater artifact + latest.json.
# macOS: signed, notarized .dmg. Windows (Git Bash, or the Windows build GitHub workflow): NSIS setup .exe.
# Run from the repo root:  bash desktop/engine/release.sh
#
# Apple signing + notarization (unset = unsigned local build):
#   export APPLE_SIGNING_IDENTITY="Developer ID Application: PEOPLEPLACESTHINGSMIAMI LLC (NXU22DP68P)"
#   export APPLE_ID="you@appleid.com"
#   export APPLE_PASSWORD="xxxx-xxxx-xxxx-xxxx"        # app-specific password from appleid.apple.com
#   export APPLE_TEAM_ID="NXU22DP68P"
# Updater signing (required for the in-app updater to accept the build):
#   export TAURI_SIGNING_PRIVATE_KEY="$HOME/.tauri/isync_updater.key"
#   export TAURI_SIGNING_PRIVATE_KEY_PASSWORD="your-key-password"   # omit if the key has none
# Second platform of a release: point LATEST_PREV at the latest.json already published for this
# version and its entries are kept, so one manifest covers macOS and Windows.
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$(pwd)"

case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) PLAT=windows-x86_64; BUNDLES="nsis" ;;   # tauri.conf.json targets are the macOS ones (app+dmg)
  *)                    PLAT=darwin-aarch64; BUNDLES="" ;;
esac
PY="${ISYNC_PY:-python3}"

echo "==> 1/3 building the engine sidecar"
bash desktop/engine/build_engine.sh

echo "==> smoke-testing the built engine (reports its port, answers, exits when its parent is gone)"
SIDECAR="$(ls desktop/src-tauri/binaries/isync-engine-"$(rustc -vV | sed -n 's/host: //p')"* | head -1)"
"$PY" desktop/engine/smoke_engine.py "$SIDECAR"

echo "==> 2/3 building + bundling the app (signs/notarizes + signs updater artifact if env is set)"
cd desktop
npm run build ${BUNDLES:+-- --bundles "$BUNDLES"}
cd "$ROOT"

echo "==> 3/3 assembling latest.json for the in-app updater"
BUNDLE="desktop/src-tauri/target/release/bundle"
if [ "$PLAT" = windows-x86_64 ]; then
  INSTALLER="$(ls "$BUNDLE"/nsis/*-setup.exe 2>/dev/null | head -1 || true)"
  ARTIFACT="$INSTALLER"                                   # on Windows the updater installs the setup .exe itself
else
  INSTALLER="$(ls "$BUNDLE"/dmg/*.dmg 2>/dev/null | head -1 || true)"
  ARTIFACT="$(ls "$BUNDLE"/macos/*.app.tar.gz 2>/dev/null | head -1 || true)"
fi
if [ -z "$ARTIFACT" ] || [ ! -f "$ARTIFACT.sig" ]; then
  echo "!! updater artifact or signature missing (did you export TAURI_SIGNING_PRIVATE_KEY?)."
  echo "   installer is at: $INSTALLER"
  exit 0
fi
"$PY" desktop/engine/make_latest.py "$PLAT" "$ARTIFACT" "${LATEST_PREV:-}"
echo ""
echo "==> done. Upload to the GitHub release for this version:"
echo "    1. $INSTALLER   (humans download this)"
echo "    2. $ARTIFACT (+ its .sig)   (the updater downloads this)"
echo "    3. $BUNDLE/latest.json   (the updater reads this)"
