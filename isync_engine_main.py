"""PyInstaller entry point: runs the iSync HTTP engine as a standalone binary (the Tauri
sidecar). Equivalent to `python -m isync.server`."""
from isync.server import main
if __name__ == "__main__":
    main()
