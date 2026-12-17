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

# Only bundle metadata for packages this OS actually has (apple_compress is macOS-only).
META=()
for m in apple_compress pymobiledevice3 ipsw_parser pyimg4 construct; do
  "$PY" -c "import importlib.metadata as m, sys; m.version(sys.argv[1])" "$m" 2>/dev/null && META+=(--copy-metadata "$m")
done

echo "==> building isync-engine with PyInstaller"
"$PY" -m PyInstaller --noconfirm --onefile --name isync-engine \
  --console --paths . \
  --collect-all pymobiledevice3 \
  --collect-all construct \
  --collect-all mutagen \
  --collect-all PIL \
  --collect-all pillow_heif \
  "${META[@]}" \
  --collect-submodules isync \
  --hidden-import isync.server \
  isync_engine_main.py

echo "==> staging the binary as a Tauri sidecar"
BIN_DIR="desktop/src-tauri/binaries"
mkdir -p "$BIN_DIR"
cp "dist/isync-engine$EXT" "$BIN_DIR/isync-engine-$TRIPLE$EXT"
chmod +x "$BIN_DIR/isync-engine-$TRIPLE$EXT"
echo "==> done. sidecar: $BIN_DIR/isync-engine-$TRIPLE$EXT"
