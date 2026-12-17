"""Write the in-app updater manifest (latest.json). Run from the repo root:
    python desktop/engine/make_latest.py <platform> <artifact> [existing latest.json]
<platform> is the Tauri updater key (darwin-aarch64, windows-x86_64); <artifact>.sig must exist.
Platforms already in the existing latest.json are kept when it is for the same version, so the
macOS and Windows builds (made on different machines) end up in one manifest."""
import json, sys, os, datetime

BUNDLE = "desktop/src-tauri/target/release/bundle"

def latest(prev, ver, notes, platform, sig, url):
    plats = dict(prev["platforms"]) if prev and prev.get("version") == ver else {}
    plats[platform] = {"signature": sig, "url": url}
    return {"version": ver, "notes": notes,
            "pub_date": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "platforms": plats}

def _read(fp): return open(fp, encoding="utf-8").read().strip()

if __name__ == "__main__":
    platform, art = sys.argv[1], sys.argv[2]
    out = os.path.join(BUNDLE, "latest.json")
    cfg = json.loads(_read("desktop/src-tauri/tauri.conf.json"))
    ver = cfg["version"]
    base = cfg["plugins"]["updater"]["endpoints"][0].split("/releases/")[0]   # https://github.com/OWNER/REPO
    prev_fp = next((p for p in sys.argv[3:] + [out] if p and os.path.exists(p)), None)
    notes = _read("RELEASE_NOTES.md") if os.path.exists("RELEASE_NOTES.md") else os.environ.get("NOTES", "")
    doc = latest(json.loads(_read(prev_fp)) if prev_fp else None, ver, notes, platform, _read(art + ".sig"),
                 f"{base}/releases/download/v{ver}/{os.path.basename(art)}")
    with open(out, "w", encoding="utf-8") as f: json.dump(doc, f, indent=2)
    print("    wrote", out, "| version", ver, "| platforms", ", ".join(sorted(doc["platforms"])))
