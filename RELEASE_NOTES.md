iSync 0.1.2. Reliability fixes that came out of user reports.

Engine
- Fixed the engine failing to start on any Mac older than macOS 27. The window opened but no iPhone was ever found. The engine now runs on macOS 12 and later, as the app always claimed.
- Closing iSync now stops its background engine. Before, the engine could keep running after the window closed.
- The engine also exits by itself if iSync crashes or is force quit, and iSync clears any leftover engine when it starts.
- iSync waits for the engine to finish starting. Before, a slow start left the app unable to see the iPhone until you reopened it. This was the cause of "installed app does not detect my device" on Windows.

Clearer status
- "Engine stopped" and "No device" are now separate states, each with its own message.
- Windows: iSync tells you when Apple's device driver is missing and points you to the Apple Devices app.
- Settings has a Copy diagnostics button for bug reports. It includes the end of a new engine log file.

Windows
- The engine ships as a folder instead of a single self-unpacking file, so it skips the unpack step at every launch and runs as one process.
