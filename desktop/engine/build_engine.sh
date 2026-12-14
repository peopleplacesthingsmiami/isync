#!/bin/bash
# Build the iSync engine into a standalone binary and drop it where Tauri expects a sidecar.
# Run on macOS from the repo root:  bash desktop/engine/build_engine.sh
set -euo pipefail
cd "$(dirname "$0")/../.."          # repo root
PY="${ISYNC_PY:-.venv/bin/python}"

echo "==> ensuring PyInstaller is in the venv"
"$PY" -m pip install --quiet pyinstaller

echo "==> target triple"
TRIPLE="$(rustc -vV | sed -n 's/host: //p')"   # e.g. aarch64-apple-darwin
echo "    $TRIPLE"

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
cp "dist/isync-engine" "$BIN_DIR/isync-engine-$TRIPLE"
chmod +x "$BIN_DIR/isync-engine-$TRIPLE"
echo "==> done. sidecar: $BIN_DIR/isync-engine-$TRIPLE"
