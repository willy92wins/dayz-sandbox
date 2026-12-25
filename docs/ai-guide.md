# Using DayZ Sandbox with an AI

[En español](ai-guide.es.md)

An AI can work on the same scene as you, live, through MCP. You see each change as it happens, and if you both touch the same thing, yours stays.

## Connect it

1. Start the studio once. That creates the AI's own key, separate from yours.
2. Run `Connect AI.cmd`. It finds Claude Code and Codex and asks before adding `dayz-sandbox` to each one. For any other MCP client it prints the configuration to paste.
3. Restart the AI client if it was open, and keep the studio running while you use it.

From a checkout: `python app/launcher/studio.py connect-ai`, run from `DayZSandbox_dev/`. Add `--client claude` or `--client codex` to skip the question.

The registration holds the path of the studio's `backend.json`, never a key. If you move the studio to another folder, run `Connect AI.cmd` again. To remove it:

```
claude mcp remove -s user dayz-sandbox
codex mcp remove dayz-sandbox
```

## Try it

> Build a roadblock at dawn near 6180, 7630: two wrecks, a campfire and two survivors who meet and shake hands. Add a slow camera move towards them.

## What it can do

| | Always | Only with your permission |
|---|---|---|
| Read the scene, the allowed classes and what the game reports | yes | |
| Edit the draft | yes | |
| Ask you to apply it, with a card you approve | yes | |
| Apply the scene, remove it, set the weather | | yes |
| Move the camera, prepare, shoot, stop and repeat takes | | yes |
| Give itself permission, resume itself after a pause, read your profile | never | never |

## The session permission

It is off every time the studio starts. In the **AI** tab, choose **Allow applying and rolling** and confirm. The status bar then says the AI can apply and shoot.

- **Remove permission** takes effect at once: no new order from the AI gets in. An order the game already has will finish. If a take is rolling, stop it yourself from the takes panel or with the in-game key.
- **Pause AI** blocks edits and game orders until you resume. Resuming brings the permission back if you had not removed it.
- **Disconnect** cancels the AI's key until the studio restarts.
- With a take in progress, the AI can only shoot it or stop it.

The AI's key is stored in `backend.json` in the studio's working folder. The permission limits what that key can do. It is not a barrier against an AI that you let read your files or run commands on your PC, because your own key is in the same file.

## Next to dayz-mcp

DayZ Sandbox directs scenes. [dayz-mcp](https://github.com/willy92wins/dayz-mcp) starts DayZ and tests mods. They use different ports and can both be registered, but the game that the studio starts belongs to the studio: dayz-mcp cannot control it.

## When something fails

| The AI says | What to do |
|---|---|
| `backend_unreachable` | Start the studio. |
| `unauthorized` | The AI was disconnected. Restart the studio. |
| `forbidden` | It needs the session permission. |
| `ai_paused` | Resume it in the IA tab. |
| `take_locked` | Wait for the take to end, or stop it. |
| `client_not_in_game`, `no_director` | Join the server with the game that the studio opened. |
| `expansion_unavailable` | The scene has survivors and Expansion AI is missing. |
