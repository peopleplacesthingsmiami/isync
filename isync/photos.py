from . import files

def export(lockdown, local_dir):
    """Export the camera roll (/DCIM) to a local folder."""
    files.pull(lockdown, "/DCIM", local_dir)
