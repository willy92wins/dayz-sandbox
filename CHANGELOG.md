# Changelog

## 1.1.0

### Changed

- Scenes no longer have a fixed limit of NPC actors. It was 2. We tested 64 in one scene, dressed, half of them walking; how many you can use depends on your PC.

### Fixed

- Actors now reach their mark in every take. Before, Expansion could put them to sleep and they covered only part of the way.
- Actors end every take facing the same way. Before, each take could leave them turned differently.
- Actors wait at their starting point until the take begins. Before, they walked to their mark as soon as you applied the scene.
- An actor deleted from the scene now leaves the game the next time you apply. Before, it stayed there until you reset.
- If a scene has only actors, your character is now moved near them before the take. Before, it stayed where it was, and the camera could show an empty field.

## 1.0.0

First public release.

### Added

- Launcher (`app/launcher/studio.py`) with `doctor`, `setup` and `start`: finds DayZ and DayZ Server, prepares a working folder without touching either install, and starts the backend, the server and the game.
- A guide for your first take: a small ready-made scene and a four-step bar that takes you from joining the game to rolling, one button at a time. Open it again from Tools.
- `Open trailer scene.cmd` opens the scene our trailer was shot with, in its own folder, so your scene stays as it is.
- One-time browser sign-in: the launcher opens the web UI with a ticket that works once and expires after 60 seconds, so no key has to be copied.
- With Expansion AI installed, the studio's own mission starts with Expansion's random patrols turned off, so no stray NPCs walk into a scene. Set `Enabled` to 1 in the mission's `AIPatrolSettings.json` to bring them back.
- When DayZ Server updates, the launcher refreshes only the standard mission files. Your saved game (`storage_1`), your Expansion settings and any folder added by another mod stay as they were.
- The web UI is in English and Spanish. It follows the browser's language and can be changed under Tools > Language.
- While the studio is connected, whoever directs takes no damage, and infected and animals ignore them, with or without a take running. It ends when the studio closes.
- Per-session AI permission: off by default. You can let the AI apply and shoot from the web UI and take it back at any moment.
- MCP: tools to apply, remove, set weather, run cameras and shoot takes, plus the scene reference, the state of the game and usage instructions for the AI.
- `Connect AI.cmd` (`studio.py connect-ai`) registers the studio in Claude Code or Codex, asking first. [AI guide](docs/ai-guide.md) in English and Spanish.
- The release ZIP includes the official Python 3.14.11 embeddable package for 64-bit Windows, unmodified, so Python does not have to be installed.
- `GET /api/status`: version, and whether the game's server and client are connected.
- `tools/build_release.py`: builds the release ZIP, with third-party notices and checksums.
- Both mods in the ZIP are signed, with their public key (`DayZSandbox.bikey`) next to them.
- `qa/build_core_pbo.py --mod` also builds the Expansion adapter.

### Changed

- License: from PolyForm Noncommercial 1.0.0 to MIT.
- The default web port is now 8785, because dayz-mcp uses 8765. Installs made by the launcher use 8786 for the in-game bridge.
- The local web server now accepts bursts of connections. Before, Windows refused any beyond about six at once, which could hit the page while loading or an AI working at the same time.
- The MCP facade never sends the AI's key through a system proxy.

### Fixed

- "Repeat take" now works without Expansion AI. Before, it put the scene back and then stopped with an error, because there were no actors to check.
- The launcher no longer makes Windows Firewall ask about Python the first time. It now checks whether the game port is free without opening it.
- Gestures set to play when an actor reaches a mark now play in takes. Before, preparing the take dropped them, and only the gestures set by time were kept.
- Camera paths now show their last key before the camera lets go. Before, they ended up to one frame short.
- The Takes panel fits its default width, so no button is cut off, and it scrolls when the list of takes is long.
- The status bar shows whether the server and your game are connected. Before, it always said "No data".
- Every take now starts with the scene's time and weather. Before, you had to send them to the game by hand, or the take kept the server's. If the time changed, arming waits about 15 seconds until your game shows it.
- `GET /api/status` no longer reports the game as connected after you close it while the server keeps running.

### Removed

- Two reference files copied from Expansion AI, which has its own license. Nothing used them.
