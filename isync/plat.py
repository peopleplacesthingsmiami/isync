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

def pid_alive(pid):
    """True while process `pid` is running. Never signals it: on Windows os.kill(pid, 0) would
    terminate the process, so that side asks the kernel through a handle instead."""
    pid = int(pid)
    if sys.platform == "win32":
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k.WaitForSingleObject.restype = ctypes.c_uint32
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.OpenProcess(0x00100000, 0, pid)               # SYNCHRONIZE
        if not h:
            return ctypes.get_last_error() != 87            # 87: no such process. Anything else (access denied): it exists
        try:
            return k.WaitForSingleObject(h, 0) == 0x102     # WAIT_TIMEOUT: still running
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0); return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
