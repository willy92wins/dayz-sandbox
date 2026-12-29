# DayZ Sandbox 1.1.0

*[En español más abajo](#en-español)*

DayZ Sandbox is a free, local cinema studio for DayZ. Describe a scene once in your browser: objects, infected, animals, NPC actors, cameras, time of day and weather. The studio puts it in a DayZ server on your own PC, shoots it, resets it and lets you shoot it again.

## New in 1.1.0

- **No fixed limit of NPC actors.** It was 2. We tested 64 in one scene, dressed, half of them walking. How many you can use depends on your PC.
- Actors wait for the take to begin, reach their mark every time and end facing the same way.
- Actors you delete from the scene now leave the game when you apply it again.
- Scenes with only actors now show up in the take even if your character was far away.

## Get started

You need 64-bit Windows, DayZ, and **DayZ Server** (free, in Steam under Library > Tools).

1. Download `DayZSandbox-1.1.0.zip` and extract it to a folder of its own.
2. Run `Check setup.cmd`. It lists anything missing and how to fix it, and changes nothing.
3. Run `Start DayZ Sandbox.cmd`. Your browser opens with a small scene ready and a guide to your first take.

The mod and Python are inside the ZIP. Nothing else to install.

**For NPC actors**, subscribe to these on the Steam Workshop: CF, Dabs Framework, DayZ-Expansion-Core, DayZ-Expansion-Animations and DayZ-Expansion-AI. Without them, you can still use objects, infected, animals, cameras, time and weather.

## What you can do

- **Build a scene** on a 2D map of Chernarus, made on your PC from your own game files.
- **Direct a whole cast of NPC actors:** outfit, marks to walk to, and gestures.
- **Move the camera** along a path with position, angle, field of view and focus.
- **Shoot, stop and repeat.** Camera and actors start together, and the scene goes back to its start for the next take.
- **Work with an AI, if you want.** Run `Connect AI.cmd` for Claude Code, Codex or another MCP client. It edits the same scene as you and never overwrites your changes. It cannot act in the game unless you allow it, for that session only. [AI guide](https://github.com/willy92wins/dayz-sandbox/blob/main/docs/ai-guide.md). To test your own mods in DayZDiag with an AI, see [dayz-mcp 2.0](https://github.com/willy92wins/dayz-mcp/releases/tag/v2.0).

The interface is in English and Spanish.

## Good to know

- It does not record video. Use OBS or your usual recorder on the game window.
- Chernarus only. Each scene holds up to 20 objects, 10 infected and 3 animals. Actors have no fixed limit: we tested 64.
- Infected and animals start from the same place in every take, but they move on their own.
- By default it opens DayZ's diagnostic executable, which comes with the game.
- It runs on your PC only. The studio and its link to the game listen on `127.0.0.1`, and your DayZ folders are not modified.

To check the download, compare its SHA-256 with `DayZSandbox-1.1.0.zip.sha256`.

Found a problem? [Open an issue](https://github.com/willy92wins/dayz-sandbox/issues) and attach `backend.log` from `%LOCALAPPDATA%\DayZSandbox`. Never attach `backend.json`: it holds your keys.

MIT license. Full list of changes in the [changelog](https://github.com/willy92wins/dayz-sandbox/blob/main/CHANGELOG.md). Not affiliated with Bohemia Interactive or the DayZ Expansion team.

---

## En español

DayZ Sandbox es un estudio de cine local y gratuito para DayZ. Describes la escena una vez en el navegador: objetos, infectados, animales, actores NPC, cámaras, hora y clima. El estudio la pone en un servidor de DayZ en tu propio PC, la rueda, la devuelve al principio y te deja rodarla otra vez.

### Novedades de la 1.1.0

- **Sin tope fijo de actores NPC.** Era de 2. Hemos probado 64 en una escena, vestidos y la mitad andando. Cuántos puedes usar depende de tu PC.
- Los actores esperan a que empiece la toma, llegan siempre a su marca y acaban mirando igual.
- Los actores que borras de la escena salen del juego al volver a aplicarla.
- Las escenas que solo tienen actores ya se ven en la toma aunque tu personaje estuviera lejos.

### Para empezar

Necesitas Windows de 64 bits, DayZ y **DayZ Server** (gratis, en Steam, Biblioteca > Herramientas).

1. Descarga `DayZSandbox-1.1.0.zip` y extráelo en una carpeta propia.
2. Abre `Check setup.cmd`. Dice qué falta y cómo arreglarlo, y no cambia nada.
3. Abre `Start DayZ Sandbox.cmd`. Se abre el navegador con una escena pequeña lista y una guía para tu primera toma.

El mod y Python van dentro del ZIP. No hay que instalar nada más.

**Para tener actores NPC**, suscríbete en el Workshop de Steam a CF, Dabs Framework, DayZ-Expansion-Core, DayZ-Expansion-Animations y DayZ-Expansion-AI. Sin ellos puedes usar objetos, infectados, animales, cámaras, hora y clima.

### Qué puedes hacer

- **Montar una escena** sobre un mapa 2D de Chernarus, que se genera en tu PC con los ficheros de tu juego.
- **Dirigir un reparto entero de actores NPC:** ropa, marcas a las que caminar y gestos.
- **Mover la cámara** por un camino con posición, ángulo, campo de visión y enfoque.
- **Rodar, parar y repetir.** La cámara y los actores arrancan a la vez, y la escena vuelve al principio para la siguiente toma.
- **Trabajar con una IA, si quieres.** Abre `Connect AI.cmd` para Claude Code, Codex u otro cliente MCP. Edita la misma escena que tú y nunca pisa tus cambios. No puede actuar en el juego si no se lo permites, y solo para esa sesión. [Guía de la IA](https://github.com/willy92wins/dayz-sandbox/blob/main/docs/ai-guide.es.md). Para probar tus propios mods en DayZDiag con una IA, mira [dayz-mcp 2.0](https://github.com/willy92wins/dayz-mcp/releases/tag/v2.0).

La interfaz está en inglés y español.

### Conviene saber

- No graba vídeo. Usa OBS o tu programa de siempre sobre la ventana del juego.
- Solo Chernarus. Cada escena admite hasta 20 objetos, 10 infectados y 3 animales. Los actores no tienen tope fijo: hemos probado 64.
- Los infectados y los animales salen del mismo sitio en cada toma, pero se mueven por su cuenta.
- Por defecto abre el ejecutable de diagnóstico de DayZ, que viene con el juego.
- Funciona solo en tu PC. El estudio y su conexión con el juego escuchan en `127.0.0.1`, y no modifica tus carpetas de DayZ.

Para comprobar la descarga, compara su SHA-256 con `DayZSandbox-1.1.0.zip.sha256`.

¿Algo falla? [Abre un issue](https://github.com/willy92wins/dayz-sandbox/issues) y adjunta `backend.log`, que está en `%LOCALAPPDATA%\DayZSandbox`. No adjuntes nunca `backend.json`: contiene tus claves.

Licencia MIT. Sin relación con Bohemia Interactive ni con el equipo de DayZ Expansion.
