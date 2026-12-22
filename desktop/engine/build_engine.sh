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
# Windows ships the engine as a folder (exe + _internal): a one-file build unpacks itself to %TEMP%
# on every start, which antivirus rescans each time (slow first paint) and runs as two processes.
EXT=""; MODE=--onefile
case "$TRIPLE" in *windows*) EXT=".exe"; MODE=--onedir ;; esac   # Tauri wants isync-engine-<triple>.exe

# Only bundle metadata for packages this OS actually has (apple_compress is macOS-only).
META=()
for m in apple_compress pymobiledevice3 ipsw_parser pyimg4 construct; do
  "$PY" -c "import importlib.metadata as m, sys; m.version(sys.argv[1])" "$m" 2>/dev/null && META+=(--copy-metadata "$m")
done

echo "==> building isync-engine with PyInstaller"
"$PY" -m PyInstaller --noconfirm $MODE --name isync-engine \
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

case "$TRIPLE" in *apple-darwin*)
  # A venv made from Homebrew's Python yields an engine that only loads on this Mac's macOS or newer.
  echo "==> checking the engine runs on every macOS the app supports"
  "$PY" desktop/engine/check_min_macos.py "dist/isync-engine" ;;
esac

echo "==> staging the binary as a Tauri sidecar"
BIN_DIR="desktop/src-tauri/binaries"
mkdir -p "$BIN_DIR"
rm -rf "$BIN_DIR/_internal"
if [ "$MODE" = --onedir ]; then
  cp "dist/isync-engine/isync-engine$EXT" "$BIN_DIR/isync-engine-$TRIPLE$EXT"
  cp -R "dist/isync-engine/_internal" "$BIN_DIR/_internal"   # bundled beside the exe by tauri.windows.conf.json
else
  cp "dist/isync-engine$EXT" "$BIN_DIR/isync-engine-$TRIPLE$EXT"
fi
chmod +x "$BIN_DIR/isync-engine-$TRIPLE$EXT"
echo "==> done. sidecar: $BIN_DIR/isync-engine-$TRIPLE$EXT"
