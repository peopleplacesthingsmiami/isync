<p align="center">
  <img src="docs/header.png" alt="iSync" width="100%">
</p>

# iSync

A free, open-source iPhone manager for Mac. Connect over USB and get your phone's music, photos, files, and backups in one window, with nothing to pay and no account to make. Signed and notarized by Apple, so it opens with no warnings.

Most iPhone managers for Mac charge a yearly fee or keep the useful parts behind a plan. iSync is free, and all of the code is here.

It is also quick. It reads the data your phone already keeps instead of rebuilding it, so a camera roll with thousands of photos loads right away from the thumbnails the phone already made.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/overview.png" alt="Overview" width="100%"></td>
    <td width="50%"><img src="docs/music.png" alt="Music" width="100%"></td>
  </tr>
</table>

## Install

Download the latest `.dmg` from [Releases](https://github.com/peopleplacesthingsmiami/isync/releases/latest), open it, and drag iSync to Applications.

Requires Apple Silicon (M1 or newer) and macOS 12 or later. iSync updates itself: it checks on launch and installs the new version once you approve.

## What it does

### Photos

Your whole camera roll on your Mac, laid out the way the Photos app lays it out. A sidebar splits the library into your real albums and into videos, live photos, portraits, screenshots, panoramas, favorites, and bursts. The grid groups shots into days with the place and moment name your phone recorded. Thumbnails come from the phone's own cache, so scrolling stays smooth well past ten thousand items. Videos play their poster frame with the length on it. Select anything, or a whole day, and export the originals to your Mac.

### Music and playlists

A full view of the music on your phone, with search across titles, artists, and albums. Edit tags one track at a time or across hundreds at once, run find and replace over the library, and undo anything you change. Build playlists, reorder them, add or remove tracks, and rename them. Set album art from a file or a URL, or let iSync find covers for you. Export any track back to your Mac in its original file.

### Ringtones

See every ringtone on the phone and add your own. Drop in any audio file and iSync trims it to length and installs it in the format the phone expects, with no conversion step on your side. Rename or remove ringtones from the same screen.

### Backups

Run a full backup to your Mac, with optional encryption. While it runs you see real progress: the percentage, the time elapsed, and how much data has landed on disk, so a long backup never looks stuck. Once a backup exists, pull your notes, call history, and voicemail straight out of it and onto your Mac.

### Device and files

The overview tells you what you are working with: model, iOS version, storage split by what is using it, and battery health, with a More Info panel that reads the full set of identifiers (IMEI, ICCID, serial, baseband, and the rest). Browse the phone's file area and export what you want. Check which configuration profiles are installed and whether the device is supervised. Run a spyware scan that compares a backup against public threat indicators.

## Control iSync with an AI (MCP)

iSync runs an MCP server, so an AI assistant can operate it with real tools instead of screenshots. It can read your library, convert and add ringtones, export photos and files, manage apps, and run backups, all while you watch. Keep iSync open and point your assistant at it. Settings > Connect your AI has the setup with your own paths already filled in.

## Build from source

Built with a Tauri shell and a Python engine on pymobiledevice3. Requires Xcode command line tools, Rust, Node, and Python 3.

    git clone https://github.com/peopleplacesthingsmiami/isync
    cd isync
    python3 -m venv .venv && source .venv/bin/activate && pip install -e .
    cd desktop && npm install

Run in development:

    npm run dev

Build a signed, notarized release: see [BUILD.md](BUILD.md).

## License

MIT. See [LICENSE](LICENSE).
