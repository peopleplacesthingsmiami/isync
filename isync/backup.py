import subprocess, sys

# ponytail: v1 shells to pymobiledevice3's own backup2 CLI (stable, handles the heavy
# MobileBackup2 handshake). Swap to the Mobilebackup2Service class when the UI needs live progress.
def backup(udid, out_dir, full=False):
    cmd = [sys.executable,"-m","pymobiledevice3","backup2","backup",out_dir]
    if full: cmd.append("--full")
    if udid: cmd[4:4] = ["--udid", udid]
    return subprocess.call(cmd)

def restore(udid, src_dir):
    cmd = [sys.executable,"-m","pymobiledevice3","backup2","restore",src_dir,"--system","--settings"]
    if udid: cmd[4:4] = ["--udid", udid]
    return subprocess.call(cmd)
