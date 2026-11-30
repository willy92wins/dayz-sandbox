# DayZ Studio

A local cinema and machinima studio for DayZ. From the browser, a creator prepares, applies, shoots, and resets scenes on a server running on their PC — no JSON or scripts to edit.

This repository (`dayz-sandbox`) holds the product's code and documentation. The product was previously called DayZ Sandbox. The current milestone is **M1**, the cinema MVP on Chernarus: there is no installer yet, and no build that can shoot a take end to end in a live session.

## What we're building

M1's goal, as agreed in the product specification:

- **Scene as a document.** Objects, infected, animals, NPC actors with outfits, marks, and gestures, plus time of day and weather. Save, load, apply, reset, and repeat, without touching anything that does not belong to the scene.
- **Shooting.** Saved cameras and camera paths with keyframes (position, orientation, FOV, and focus), with the HUD hidden. A take starts the camera and the actors together, and can be stopped from the web UI or with an in-game key.
- **Web UI.** A 2D Chernarus map, scene tree, inspector, template library, a queue of observed states, and customizable layouts.
- **Fully local.** The backend and the bridge listen only on `127.0.0.1` and require a credential. The studio works with MCP turned off.
- **Live co-editing, person + AI.** Both edit the same draft at once; the AI never overwrites a human change and cannot apply, shoot, stop, or remove anything from the game.
- **NPC actors.** In M1, Expansion AI is the optional adapter. Without Expansion, a scene with actors is rejected before anything is applied. Each take is recorded with OBS or another external tool: the studio does not capture the clip itself.

None of the above is signed off in a live session yet. What is already on `main` is the foundation: the mod, the web app with its local backend, the scene document, the off-game actor pipeline, co-editing (AI tab, presence, apply proposal, history, batch undo, and disconnect AI), the optional MCP facade, and the test harness.

This repository does not include screenshots or GIFs. They will belong here once M1 is further along.

## Quick start

You need Python 3.14. The web UI is built with Node and npm. DayZ is only required for in-game testing, not for running the tests or starting the backend.

```bash
git clone https://github.com/willy92wins/dayz-sandbox.git
cd dayz-sandbox/DayZSandbox_dev

# harness tests (stdlib only)
python -m unittest discover -s qa/tests -t qa

# app tests
python -m unittest discover -s app/tests -t app

# build the web UI
cd app/web
npm ci --ignore-scripts
npm run build
```

To start the local backend, from `DayZSandbox_dev/`:

```bash
python app/backend/server.py --config backend.json
```

That config file is not in the repo (it holds credentials). The format is:

```json
{
  "port": 8765,
  "scene": "data/scene.json",
  "catalog": "fixtures/catalog-m1.json",
  "human_key": "",
  "ai_key": ""
}
```

If the keys are missing, the server generates them, writes them to the file, and does not print them. It listens on `http://127.0.0.1:<port>`. Without a built web UI, the backend still starts, and `GET /` reports that the build is missing.

A static visual prototype lives at [`ui/prototipo/estudio.html`](ui/prototipo/estudio.html). It is meant to give a sense of the interface; it is not connected to the game.

## Status and roadmap

**M1 is in progress.** Public `main` is dated 27 November 2026 and does not yet include all of the camera, take, map, persistence, performance, or real Expansion AI adapter work: some of it lives on branches and in open PRs, and several in-session tests are still unsigned. M1 is for personal use, with no installer.

- **M1 (in progress)** — Cinema MVP on Chernarus, with Expansion AI as the optional NPC adapter.
- **M2** — A first-party cinema AI (a repeatable path puppet) and map changes with a session restart, with no third-party mod dependencies.
- **M3** — An AI that proposes and coordinates scenes, always with human approval.

Out of scope for this version, among other things: recording video inside the product, events and roleplay, a hosted multi-user server, several directors editing at once, and a 3D viewport in the web UI. Details are in [`product-spec.md`](product-spec.md) and [`backlog-post-v1.md`](backlog-post-v1.md).

## Repository layout

- [`product-spec.md`](product-spec.md) — product specification (what counts as done).
- [`DayZSandbox/`](DayZSandbox/) — the mod (server + client).
- [`DayZSandbox_dev/`](DayZSandbox_dev/) — app (`app/backend`, `app/web`, `app/mcp`), schemas, fixtures, `qa/` harness, and tests.
- [`plans/`](plans/) — M1 milestone plans.
- [`research/`](research/) — prior research.
- [`tickets/`](tickets/) — MCP tool tickets.
- [`ui/`](ui/) — UI design and the static prototype.
- [`backlog-post-v1.md`](backlog-post-v1.md) — post-MVP backlog.

DayZ is a trademark of Bohemia Interactive. This project is unofficial and is not affiliated with Bohemia Interactive.

## License

[PolyForm Noncommercial 1.0.0](LICENSE.md): free for non-commercial use. For commercial use, contact the author.
