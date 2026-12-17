"""The few things that differ per OS: where the cache lives and how to show a file to the user."""
import os, sys, subprocess

def cache_dir():
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Caches/iSync")
    if sys.platform == "win32":
        # Tauri's own per-app data folder, so the uninstaller's "delete app data" clears it too.
        # (%LOCALAPPDATA%\iSync is where the installer puts the program itself.)
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
        return os.path.join(base, "com.pptm.isync", "cache")
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "iSync")

def reveal(path):
    """Show path in Finder / Explorer / the file manager: open a folder, select a file. Never raises."""
    try:
        isdir = os.path.isdir(path)
        if sys.platform == "darwin":
            subprocess.Popen(["open", path] if isdir else ["open", "-R", path])
        elif sys.platform == "win32":
            if isdir: os.startfile(path)
            # one string: explorer wants /select,"C:\a b\c" and list-quoting would wrap the whole arg
            else: subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        else:
            subprocess.Popen(["xdg-open", path if isdir else os.path.dirname(path)])
    except Exception:
        pass
