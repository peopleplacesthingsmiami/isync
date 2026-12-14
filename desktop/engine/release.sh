#!/bin/bash
# Full release build on macOS: engine sidecar -> signed, notarized .dmg + signed updater artifact + latest.json.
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
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT="$(pwd)"

echo "==> 1/3 building the engine sidecar"
bash desktop/engine/build_engine.sh

echo "==> 2/3 building + bundling the app (signs/notarizes + signs updater artifact if env is set)"
cd desktop
npm run build
cd "$ROOT"

echo "==> 3/3 assembling latest.json for the in-app updater"
BUNDLE="desktop/src-tauri/target/release/bundle"
TARGZ="$(ls "$BUNDLE"/macos/*.app.tar.gz 2>/dev/null | head -1 || true)"
DMG="$(ls "$BUNDLE"/dmg/*.dmg 2>/dev/null | head -1 || true)"
if [ -z "$TARGZ" ] || [ ! -f "$TARGZ.sig" ]; then
  echo "!! updater artifact or signature missing (did you export TAURI_SIGNING_PRIVATE_KEY?)."
  echo "   .dmg is at: $DMG"
  exit 0
fi
python3 - "$TARGZ" <<'PY'
import json, sys, os, datetime
targz = sys.argv[1]
sig = open(targz + ".sig").read().strip()
cfg = json.load(open("desktop/src-tauri/tauri.conf.json"))
ver = cfg["version"]
endpoint = cfg["plugins"]["updater"]["endpoints"][0]       # https://github.com/OWNER/REPO/releases/latest/download/latest.json
base = endpoint.split("/releases/")[0]                     # https://github.com/OWNER/REPO
tag = "v" + ver
asset = os.path.basename(targz)
notes_path = "RELEASE_NOTES.md"
notes = open(notes_path).read().strip() if os.path.exists(notes_path) else os.environ.get("NOTES", "")
latest = {
    "version": ver,
    "notes": notes,
    "pub_date": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    "platforms": {
        "darwin-aarch64": {"signature": sig, "url": f"{base}/releases/download/{tag}/{asset}"},
    },
}
out = os.path.join("desktop/src-tauri/target/release/bundle", "latest.json")
json.dump(latest, open(out, "w"), indent=2)
print("    wrote", out)
print("    version", ver, "tag", tag)
if "__OWNER__" in base:
    print("    !! endpoint still has __OWNER__/__REPO__ placeholder - set the real repo in tauri.conf.json before publishing")
PY
echo ""
echo "==> done. Upload these 3 files to GitHub release tag v$(python3 -c "import json;print(json.load(open('desktop/src-tauri/tauri.conf.json'))['version'])"):"
echo "    1. $DMG                         (humans download this)"
echo "    2. $TARGZ   (+ its .sig)         (the updater downloads this)"
echo "    3. $BUNDLE/latest.json           (the updater reads this)"
