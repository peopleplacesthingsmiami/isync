<p align="center">
  <img src="docs/header.png" alt="iSync" width="100%">
</p>

# iSync

A fast, free iPhone manager for Mac. Browse and edit your music, manage playlists and ringtones, run backups, and export your photos, files, notes, and call history. Signed and notarized by Apple, so it installs with no warnings.

iSync is an open alternative to iMazing. It talks to your iPhone over the same lockdown and usbmux services, with a Tauri shell and a Python engine built on pymobiledevice3.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/overview.png" alt="Overview" width="100%"></td>
    <td width="50%"><img src="docs/music.png" alt="Music" width="100%"></td>
  </tr>
</table>

## Install

Download the latest `.dmg` from [Releases](https://github.com/peopleplacesthingsmiami/isync/releases/latest), open it, and drag iSync to Applications.

Requires Apple Silicon (M1 or newer) and macOS 12 or later. iSync checks for updates on its own and installs them when you approve.

## What it does

Music and playlists
- Browse, search, and edit your library and tags
- Create, edit, and delete playlists
- Album art: set from a file or URL, find covers, remove
- Bulk tag editing, find and replace, undo and redo
- Export tracks back to your Mac

Ringtones
- List, add, rename, and delete ringtones
- Add any audio file as a ringtone, trimmed and kept in its original format

Device and data
- Device info, storage breakdown, and battery health
- Rename your device
- Backups with optional encryption
- Export notes, call history, and voicemail
- Browse and export files and photos
- Configuration profiles and supervision status
- Spyware scan that checks a backup against public indicators

## Control iSync with an AI (MCP)

The engine runs an MCP server so an AI assistant can drive iSync with real tools: read the library, convert and add ringtones, export photos and files, manage apps, and run backups. Keep iSync open while the assistant works. Settings > Connect your AI shows the setup with your paths filled in.

## Build from source

Requires Xcode command line tools, Rust, Node, and Python 3.

    git clone https://github.com/peopleplacesthingsmiami/isync
    cd isync
    python3 -m venv .venv && source .venv/bin/activate && pip install -e .
    cd desktop && npm install

Run in development:

    npm run dev

Build a signed, notarized release: see [BUILD.md](BUILD.md).

## License

MIT. See [LICENSE](LICENSE).
