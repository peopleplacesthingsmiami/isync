#!/bin/bash
# Build the iSync engine into a standalone binary and drop it where Tauri expects a sidecar.
# Run from the repo root on macOS, or on Windows in Git Bash:  bash desktop/engine/build_engine.sh
set -euo pipefail
cd "$(dirname "$0")/../.."          # repo root
PY="${ISYNC_PY:-$(ls .venv/bin/python .venv/Scripts/python.exe 2>/dev/null | head -1 || true)}"

echo "==> ensuring PyInstaller is in the venv"
"$PY" -m pip install --quiet pyinstaller

echo "==> target triple"
TRIPLE="$(rustc -vV | sed -n 's/host: //p')"   # e.g. aarch64-apple-darwin
echo "    $TRIPLE"
EXT=""; case "$TRIPLE" in *windows*) EXT=".exe" ;; esac   # Tauri wants isync-engine-<triple>.exe

echo "==> building isync-engine with PyInstaller"
"$PY" -m PyInstaller --noconfirm --onefile --name isync-engine \
  --console --paths . \
  --collect-all pymobiledevice3 \
  --collect-all construct \
  --collect-all mutagen \
  --collect-all PIL \
  --collect-all pillow_heif \
  --copy-metadata apple_compress \
  --copy-metadata pymobiledevice3 \
  --copy-metadata ipsw_parser \
  --copy-metadata pyimg4 \
  --copy-metadata construct \
  --collect-submodules isync \
  --hidden-import isync.server \
  isync_engine_main.py

echo "==> staging the binary as a Tauri sidecar"
BIN_DIR="desktop/src-tauri/binaries"
mkdir -p "$BIN_DIR"
cp "dist/isync-engine$EXT" "$BIN_DIR/isync-engine-$TRIPLE$EXT"
chmod +x "$BIN_DIR/isync-engine-$TRIPLE$EXT"
echo "==> done. sidecar: $BIN_DIR/isync-engine-$TRIPLE$EXT"
