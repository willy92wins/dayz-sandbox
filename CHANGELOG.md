# Changelog

## 1.0.0 (unreleased)

First public release. In preparation; nothing has been published yet.

### Added

- Launcher (`app/launcher/studio.py`) with `doctor`, `setup` and `start`: finds DayZ and DayZ Server, prepares a working folder without touching either install, and starts the backend, the server and the game.
- One-time browser sign-in: the launcher opens the web UI with a ticket that works once and expires after 60 seconds, so no key has to be copied.
- `GET /api/status`: version, and whether the game's server and client are connected.
- `tools/build_release.py`: builds the release ZIP, with third-party notices and checksums.
- `qa/build_core_pbo.py --mod` also builds the Expansion adapter.

### Changed

- License: from PolyForm Noncommercial 1.0.0 to MIT.
- The default web port is now 8785, because dayz-mcp uses 8765. Installs made by the launcher use 8786 for the in-game bridge.

### Removed

- Two reference files copied from Expansion AI, which has its own license. Nothing used them.
