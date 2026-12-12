# LifeOS — the commands worth knowing

Only the ones you will actually use. Everything else: `lifeos --help`, or ask Aether.

## Starting a session

| Command | What it does | Why / when |
|---|---|---|
| `lifeos --local` | Starts Claude with the LifeOS system prompt, **in the folder you are in** | The normal way to work on a project: you get LifeOS *and* the project's own `CLAUDE.md`. Run it from the project folder, e.g. `cd ~/coding/projects/marbe_image` first |
| `lifeos` | Same, but moves to `~/.claude` first | For LifeOS-only work (goals, setup). The project's `CLAUDE.md` does **not** load |
| `lifeos --local -r` | Pick a previous session and continue it | Picking up yesterday's work with its full context |
| `claude` | Plain Claude Code | Still has hooks, statusline, skills and your TELOS; only the LifeOS system prompt is missing. Use it if you need your claude.ai connectors and a `lifeos` session doesn't show them |

## Inside a session (type these as messages)

| Command | What it does | How to use |
|---|---|---|
| `/ISA` | Writes the **Ideal State Artifact**: one document saying what "done" means for a project, a one-line summary at the top, checkable criteria below | `/ISA seed Marble Visualizer` drafts one from the existing code and docs. `/ISA scaffold <feature>` for something new. `/ISA restate` reads the summary back so you confirm the direction. `/ISA check` audits whether it is complete |
| `/interview` | Fills in your goals, challenges and strategies (TELOS) by asking questions | Run it when goals change, or to finish the sections still on sample text (Mission, Problems, Ideal State, Risks) |
| `/Telos` | Edits one TELOS section directly | Quick change without the full interview, e.g. "mark G0 done" |
| `/c` | Continue: pick the work back up where it stopped | After an interruption, or when Claude stopped too early |
| `/r` | Recommend: my one pick for each open question in the last answer | When I give you options and you want me to choose |
| `/s` | Status: what is running and why it is slow | When a long task seems stuck |
| `/cs <topic>` | Searches your past sessions | "What did we decide about the countertop edge?" |
| `/er <text>` | Logs a complaint or bug about LifeOS | Anything LifeOS did wrong; it feeds the improvement queue |
| `/usage` | Claude Code's own plan-limit screen | Same numbers as the statusline's LIMITS row |

## Thinking tools (use when a decision is hard)

| Command | What it does |
|---|---|
| `/Research <question>` | Multi-source web research with checked links |
| `/RedTeam <plan>` | Attacks a plan to find its weak points before you commit |
| `/FirstPrinciples <problem>` | Strips a problem to its real constraints and rebuilds the answer |
| `/Council <question>` | Several expert viewpoints debate it in rounds |

## Health and dashboard

| Command | What it does |
|---|---|
| `lifeos doctor` | Lists every LifeOS capability: live, broken (with the fix), or off |
| Pulse dashboard | Open `http://localhost:31337`. It does **not** start by itself on Windows; start it from PowerShell with the line below |

```powershell
$env:HOME=$env:USERPROFILE; Start-Process "$env:APPDATA\npm\node_modules\bun\bin\bun.exe" -ArgumentList "run","pulse.ts" -WorkingDirectory "$env:USERPROFILE\.claude\LIFEOS\PULSE" -WindowStyle Hidden
```

## Your statusline

- Code: `~/.claude/LIFEOS/USER/CUSTOMIZATIONS/STATUSLINE/Premium.ts` (tests next to it: `bun test` in that folder).
- `API-equiv` is what the session would cost at API prices; on your subscription you are not billed it.
- LIMITS (5h, 7d, and per-model weekly such as Fable) asks the same endpoint `/usage` does, at most once a minute, so it matches `/usage`. No tokens, no model call. If that check fails it falls back to Claude Code's own numbers, marked `~cc` (about a point behind). Set the env var `PREMIUM_STATUSLINE_LIVE=0` to turn the live check off.
