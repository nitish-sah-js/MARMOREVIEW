# Prompt audit, 2026-12-11

Run after reading "Unhobbling agent harnesses" (claude.dev, 2026-12-08), with the
`/claude-api prompt-audit` guide.

## Assumptions

- Project root: the repository. Scope: its agent instruction files. User-level
  configuration (`~/.claude`) was not named, so it was neither audited nor edited.
- Target model: Claude Sonnet 5.5 (the session's model).
- Files: `CLAUDE.md`, `.claude/CLAUDE.md`, `AGENTS.md`, `.claude/skills/graphify/`
  (signal search only, not read line by line), 16 `CLAUDE.md` copies under
  `.superpowers/sdd/`.
- Git history: commit log of `CLAUDE.md` only; no line-by-line blame.
- Application code makes no LLM calls that carry prompts of its own, so tool
  descriptions and request settings (groups 3 and 4) are not applicable.
- .env files, credential files, private keys, and a coding agent's settings and MCP
  files are outside this audit, so a prompt or model ID kept in one may not have been
  checked.

## Summary

`CLAUDE.md` has none of the post's loud patterns: no all-caps orders, no "double-check
your work", no reasoning scaffolds, no forced delegation, no token budgets. Its file
names, `MARBLE_*` switches and constants match the code, apart from one line about the
reference images. The larger risk is 16 old `CLAUDE.md` copies that describe the
product before seller accounts. Counts: stale or conflicting 2, history phrasing 2,
tool-skill pressure and process rules 2.

This audit did not run your code or prompts, so it has not measured what any change
does on your project. Test each change before you rely on it.

## Findings

| # | Location | Evidence | Pattern | Why | Confidence | Action |
|---|---|---|---|---|---|---|
| 1 | `CLAUDE.md` (Gotchas, "Reference tests skip missing images") | "keep all three variants committed (the edge variants exist only for `kitchen` and `portrait`)" | Volatile specifics | `render_cases.VARIANTS` has five entries, and each edge variant folder also holds `l-kitchen.png` | High | rewrite, proposed (below) |
| 2 | `.superpowers/sdd/2026-10-27-auto-surfaces/snap-*/CLAUDE.md` (16 files) | "shops upload marble slab photos with real sizes" | Instructions that contradict each other | An agent that reads files in those folders can load them; they predate seller accounts | High | flag: delete or rename (they are gitignored, so deleting cannot be undone) |
| 3 | `CLAUDE.md` (customer flow) | "(`session.ts` is gone)" | Migration-relative phrasing | Describes a file the reader never saw | Medium | removed |
| 4 | `CLAUDE.md` (Gotchas, session cookie) | "`MARBLE_SHOP_KEY` / `X-Shop-Key` no longer exist" | Migration-relative phrasing | Same | Medium | removed |
| 5 | `.claude/skills/graphify/SKILL.md:272` | "MANDATORY: You MUST use the Agent tool here. Reading files yourself one-by-one is forbidden" | Mis-calibrated sub-agents, Boosters | Forces sub-agents even for a small corpus | Medium | flag: the file is installed by graphify and an update would restore it |
| 6 | `CLAUDE.md` (graphify rules) | "use the graph before your first grep, search or source-file read ... Read raw files only for the lines these commands point to" | Fixed process guidance | Prescribes an order and limits reading; also written by graphify | Low | flag |

Size, not a finding: `CLAUDE.md` is about 90 KB and loads every session. The guide does
not allow cuts for length alone. If it should be smaller, the pipeline internals could
move into path-scoped rule files that load only when those files are worked on.

## Proposed diff (not applied)

```diff
--- CLAUDE.md
-- Reference tests skip missing images, so keep all three variants committed (the edge
-  variants exist only for `kitchen` and `portrait`). The harness clears only
+- Reference tests skip missing images, so keep every variant's folder committed (the
+  edge variants exist only for `kitchen`, `l-kitchen` and `portrait`). The harness clears only
```
