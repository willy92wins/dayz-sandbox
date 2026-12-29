# DayZ Sandbox

A local cinema and machinima studio for DayZ. A creator describes a scene once — objects, infected, animals, NPC actors with outfits, cameras, time of day and weather — and the studio applies it to a DayZ server running on their own PC, shoots it, resets it and repeats it identically.

This repository holds the product's code and documentation.

| | | |
|---|---|---|
| ![Chernarus at dawn, scene weather and time applied by the studio](docs/img/paisaje.jpg) | ![Two NPC actors placed by a scene](docs/img/actores.jpg) | ![A built scene seen from a saved camera](docs/img/escena.jpg) |

*Frames from a 60-second trailer shot with M1 in December 2026: every shot is a saved scene and camera, applied and filmed by the studio, and recorded with an external tool.*

## Status

**Milestone M1 (cinema MVP on Chernarus) closed on 4 December 2026** ([#37](https://github.com/willy92wins/dayz-sandbox/pull/37)). **Version 1.0.0 was the first public release.** Download the latest one from [Releases](https://github.com/willy92wins/dayz-sandbox/releases). The signed mods come inside the ZIP and are also on the Steam Workshop: [DayZ Sandbox](https://steamcommunity.com/sharedfiles/filedetails/?id=3865442259) and [DayZ Sandbox Expansion Actors](https://steamcommunity.com/sharedfiles/filedetails/?id=3865443263). What is still missing is listed below.

What works, proven in real game sessions:

- **Scene as a document.** Save, load, apply, reset and repeat a scene of objects, infected, animals and NPC actors, without touching anything that does not belong to it. Buildings and vehicles are placed resting on the ground and ready to use.
- **NPC actors** through Expansion AI: outfit, go to a mark, and vanilla gestures (8 certified for v1.0), with a scene rejected before anything is applied when Expansion is missing.
- **Cameras and takes.** Saved cameras and camera paths with keyframes, HUD hidden, and a take that starts the camera and the actors in the same tick and can be stopped from the web or with an in-game key.
- **Shooting preparation in the web UI.** A preparation panel lists what the game confirmed before arming a take (scene, your game, camera, marks, HUD and protection) with the fix for each failure; a map-preview timeline estimates the camera keys, actor moves and weather without touching the game; Shift+F9, Enter and Esc/Space prepare, shoot and stop.
- **Time and weather** applied with each take, including optional snow.
- **Scene budgets** with an adaptive guard, measured against a server frame-rate floor.
- **A 2D map of Chernarus** in the web UI: the scene's entities on the game's own satellite imagery, click to place, drag to move, wheel to zoom. The image is generated locally from your DayZ install and is never distributed. Its georeferencing is checked against certified points; aligning placed objects with the ground is still pending in-game measurement.
- **Live co-editing, person + AI.** Both edit the same draft; the AI never overwrites a human change. It cannot touch the game unless you turn on a permission that lasts for that session and that you can cut at any moment. It connects over MCP: see the [AI guide](docs/ai-guide.md).
- **English and Spanish.** The web UI follows the browser's language; change it under Tools > Language. Texts live in the code in Spanish, with their English in `DayZSandbox_dev/app/web/src/en.ts`.
- **Fully local.** The backend and the in-game bridge listen only on `127.0.0.1` and require a credential.

What is not done yet:

- **Clean PC.** The ZIP has been installed and used on a second PC, but not yet on one that never had the project.
- **Retail game client.** The launcher uses DayZ's diagnostic executable by default. `--build retail` works and is where most of the 1.0 measurements were taken, but not every criterion has been checked there.
- Known bugs: [`DayZSandbox_dev/bugs.md`](DayZSandbox_dev/bugs.md).

The acceptance criteria and their state are in [`product-spec.md`](product-spec.md).

## Install

Download `DayZSandbox-1.1.0.zip` from [Releases](https://github.com/willy92wins/dayz-sandbox/releases).

You need Windows, DayZ, and **DayZ Server** (free, in Steam under Library > Tools). The ZIP brings its own Python, so you do not have to install it. NPC actors also need five Workshop mods: CF, Dabs Framework, DayZ-Expansion-Core, DayZ-Expansion-Animations and DayZ-Expansion-AI. Everything else works without them.

1. Extract the ZIP to a folder of its own.
2. Run `Check setup.cmd`. It lists what is missing and how to fix it, and changes nothing.
3. Run `Start DayZ Sandbox.cmd`. It prepares its working folder, opens the studio in your browser, starts a local server and joins it with the game.
4. Follow the guide at the top of the studio. It opens with a small ready-made scene and takes you to your first take, one button at a time.

`Open trailer scene.cmd` opens the scene our trailer was shot with, cameras included. It has its own folder, so your scene stays as it is. Without the actor mods, Mirek and Linda are missing.

The studio keeps its data in `%LOCALAPPDATA%\DayZSandbox` and never writes to your DayZ or DayZ Server folders: it copies the standard Chernarus mission files into its own mission and leaves out what other mods added to it. The local server has a random password and is meant for your PC only. Press Ctrl+C in the launcher window to close everything.

It listens on ports 8785 and 8786, so it can run next to [dayz-mcp](https://github.com/willy92wins/dayz-mcp), which uses 8765. To change them, edit `port` and `bridge_port` in `backend.json` in that folder.

From a checkout, the same launcher is `python app/launcher/studio.py doctor|setup|start --mods <folder with the built mods>`, run from `DayZSandbox_dev/`. It needs Python 3.10 or later.

To work with an AI, run `Connect AI.cmd`: it registers the studio in Claude Code or Codex. See the [AI guide](docs/ai-guide.md).

## Quick start (development)

You need Python 3.14 and Node with npm. DayZ is only required for in-game testing, not for running the tests or starting the backend.

```bash
git clone https://github.com/willy92wins/dayz-sandbox.git
cd dayz-sandbox/DayZSandbox_dev

# app tests
python -m unittest discover -s app/tests -t app

# build the web UI
cd app/web
npm ci --ignore-scripts
npm run build
```

The QA harness under `DayZSandbox_dev/qa/` holds the frozen test oracles of each M1 spike. Some of its modules need evidence from real sessions that is not in the repo, and a few take close to an hour; they are run per spike, not as one suite.

To start the local backend, from `DayZSandbox_dev/`:

```bash
python app/backend/server.py --config backend.json
```

That config file is not in the repo (it holds credentials). The format is:

```json
{
  "port": 8785,
  "scene": "data/scene.json",
  "catalog": "fixtures/catalog-m1.json",
  "human_key": "",
  "ai_key": ""
}
```

The map image is built once from your own DayZ install (about 5 s; it reads `Addons/worlds_chernarusplus_data.pbo` from the default Steam path, or pass `--pbo`):

```bash
python tools/mapa_satelite.py   # writes data/mapa/chernarus.png and chernarus.json (git-ignored)
```

Without it the map panel shows a 1 km grid and still works.

To check that the generated image is aligned with the game's coordinates (north up, east right, 4 m/px), run the verifier against the six certified Chernarus points in `qa/fixtures/s_mapa_puntos.json`:

```bash
python tools/verificar_mapa.py --png data/mapa/chernarus.png   # 6/6 PASS, exit 0; non-zero if any point fails
```

The numbers from the last run (expected pixel, measured coastline transition, land/sea medians, PBO and PNG hashes) are in [`DayZSandbox_dev/evidence/2026-12-14-mapa-georref.json`](DayZSandbox_dev/evidence/2026-12-14-mapa-georref.json); the PNG itself is not committed.

If the keys are missing, the server generates them, writes them to the file, and does not print them. It listens on `http://127.0.0.1:<port>`. Without a scene file it starts with the sample scene `fixtures/escena-basica-cine.json`. Without a built web UI, the backend still starts, and `GET /` reports that the build is missing.

## Roadmap

- **M1 (closed)** — Cinema MVP on Chernarus, with Expansion AI as the optional NPC adapter.
- **1.0 (released)** — Installer, signed mods, English and Spanish UI, and the optional per-session permission that lets an AI apply and shoot.
- **M2** — A first-party cinema AI (a repeatable path puppet) and map changes with a session restart, with no third-party mod dependencies.
- **M3** — An AI that proposes and coordinates scenes, always with human approval.

Out of scope for this version, among other things: recording video inside the product, events and roleplay, a hosted multi-user server, several directors editing at once, and a 3D viewport in the web UI. Details are in [`product-spec.md`](product-spec.md) and [`backlog-post-v1.md`](backlog-post-v1.md).

## Repository layout

- [`product-spec.md`](product-spec.md) — product specification: what counts as done, and the state of each criterion.
- [`DayZSandbox/`](DayZSandbox/) — the mod (server + client).
- [`DayZSandbox_Expansion/`](DayZSandbox_Expansion/) — the optional adapter for Expansion AI actors.
- [`DayZSandbox_dev/`](DayZSandbox_dev/) — app (`app/backend`, `app/web`, `app/mcp`), schemas, fixtures, the `qa/` harness and tests, plans and evidence from game sessions.
- [`plans/`](plans/) — milestone plans.
- [`research/`](research/) — prior research.
- [`tickets/`](tickets/) — MCP tool tickets.
- [`ui/`](ui/) — UI design and a static prototype ([`ui/prototipo/estudio.html`](ui/prototipo/estudio.html)).
- [`_encargo/`](_encargo/) — reference material read by the frozen QA oracles.
- [`hooks/`](hooks/) — the pre-push filter that keeps personal data out of this public repo.
- [`backlog-post-v1.md`](backlog-post-v1.md) — post-MVP backlog.

Most planning and evidence documents are written in Spanish.

DayZ is a trademark of Bohemia Interactive. This project is unofficial and is not affiliated with Bohemia Interactive.

## License

[MIT](LICENSE). The release ZIP includes the notices of the third-party packages it ships.
