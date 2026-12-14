import argparse, json
from .conn import require_device
from . import device, files, photos, backup, music, capture

def main(argv=None):
    p = argparse.ArgumentParser(prog="isync", description="Personal iPhone manager (faster iMazing).")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    g = sub.add_parser("ls"); g.add_argument("path", nargs="?", default="/")
    g = sub.add_parser("pull"); g.add_argument("remote"); g.add_argument("local")
    g = sub.add_parser("push"); g.add_argument("local"); g.add_argument("remote")
    g = sub.add_parser("photos-export"); g.add_argument("dest")
    g = sub.add_parser("backup"); g.add_argument("dest"); g.add_argument("--full", action="store_true")
    g = sub.add_parser("restore"); g.add_argument("src")
    sub.add_parser("music-add")  # stub
    g = sub.add_parser("capture-sync"); g.add_argument("dest")
    def _pids(s): return [int(x) for x in s.split(",") if x.strip()]
    g = sub.add_parser("music-delete-playlist"); g.add_argument("pid", type=int); g.add_argument("--commit", action="store_true")
    g = sub.add_parser("music-delete-track");    g.add_argument("pid", type=int); g.add_argument("--commit", action="store_true")
    g = sub.add_parser("music-rename-playlist");  g.add_argument("pid", type=int); g.add_argument("name"); g.add_argument("--members", default=""); g.add_argument("--commit", action="store_true")
    g = sub.add_parser("music-set-members");      g.add_argument("pid", type=int); g.add_argument("--members", required=True); g.add_argument("--commit", action="store_true")
    g = sub.add_parser("music-add-track");        g.add_argument("path"); g.add_argument("--commit", action="store_true")
    g = sub.add_parser("music-create-playlist");  g.add_argument("name"); g.add_argument("--members", default=""); g.add_argument("--commit", action="store_true")
    g = sub.add_parser("music-add-folder");       g.add_argument("folder"); g.add_argument("--commit", action="store_true")
    g = sub.add_parser("music-list");             g.add_argument("query", nargs="?", default=None)
    g = sub.add_parser("music-rm-track");         g.add_argument("title"); g.add_argument("--commit", action="store_true")
    g = sub.add_parser("music-rm-playlist");      g.add_argument("name"); g.add_argument("--commit", action="store_true")
    g = sub.add_parser("music-playlist-add");     g.add_argument("playlist"); g.add_argument("--tracks", required=True); g.add_argument("--commit", action="store_true")
    g = sub.add_parser("music-tag");              g.add_argument("title"); g.add_argument("--set", action="append", default=[], metavar="key=value"); g.add_argument("--commit", action="store_true")
    a = p.parse_args(argv)

    if a.cmd and a.cmd.startswith("music-"):
        from . import music
        mem=[int(x) for x in getattr(a,"members","" ).split(",") if x.strip()] if hasattr(a,"members") else []
        if a.cmd=="music-delete-playlist": r=music.delete_playlist(a.pid, a.commit)
        elif a.cmd=="music-delete-track":  r=music.delete_track(a.pid, a.commit)
        elif a.cmd=="music-rename-playlist": r=music.rename_playlist(a.pid, a.name, mem, a.commit)
        elif a.cmd=="music-set-members":   r=music.set_members(a.pid, mem, a.commit)
        elif a.cmd=="music-add-track":     r=music.add_track(a.path, a.commit)
        elif a.cmd=="music-create-playlist": r=music.create_playlist_run(a.name, mem, a.commit)
        elif a.cmd=="music-add-folder":
            res=music.add_folder(a.folder, a.commit); music.report_batch(res); return
        elif a.cmd=="music-list": music.list_library(a.query); return
        elif a.cmd=="music-rm-track":   r=music.rm_track(a.title, a.commit)
        elif a.cmd=="music-rm-playlist": r=music.rm_playlist(a.name, a.commit)
        elif a.cmd=="music-playlist-add": r=music.playlist_add(a.playlist, [x for x in a.tracks.split(";") if x.strip()], a.commit)
        elif a.cmd=="music-tag":
            changes={}
            for kv in a.set:
                k,_,v=kv.partition("="); changes[k.strip()]=v
            if not changes: raise SystemExit("give at least one --set key=value")
            r=music.update_track(a.title, changes, a.commit)
        music.report(r); return

    if a.cmd in ("backup","restore"):
        ld = require_device(); udid = ld.udid
        return backup.backup(udid, a.dest, a.full) if a.cmd=="backup" else backup.restore(udid, a.src)

    ld = require_device()
    if a.cmd == "info": print(json.dumps(device.info(ld), indent=2))
    elif a.cmd == "ls": files.ls(ld, a.path)
    elif a.cmd == "pull": files.pull(ld, a.remote, a.local)
    elif a.cmd == "push": files.push(ld, a.local, a.remote)
    elif a.cmd == "photos-export": photos.export(ld, a.dest)
    elif a.cmd == "music-add": music.add()
    elif a.cmd == "capture-sync": capture.capture(ld, a.dest)

if __name__ == "__main__":
    main()
