---
name: homerepo
description: Meta Workspace control-plane protocol (HomeRepo) for routing across multiple local repositories, external projects, remote SSH hosts, and whole-machine operations, while maintaining zero-pollution in-place STATE.md / ASKS.md and parallel git worktrees.
---

# HomeRepo · Meta Workspace Control-Plane Protocol

**Core Philosophy**: Keep business code and repo-specific docs in their native repositories; keep cross-repo steering, shared Agent Skills, declarative repo manifests, remote host topology, and machine runbooks in one private **HomeRepo Meta Workspace**.

## 1. Progressive-Disclosure Routing (Never Blind-Scan)

When a task involves local projects, external workspaces, remote servers, or machine operations:

1. **Zero-LLM Unified Routing**:
   - Known project -> invoke `/p-<slug>` (`.agents/skills/p-<slug>/SKILL.md`, zero always-on context bloat).
   - Fuzzy intent / unknown repo / remote server / machine ops -> run `homerepo route "<query>"` (`--kind project|host|system --top N --live --json`).
   - Full layered index -> `local/projects.md` (run `homerepo refresh` if stale).
   - Remote SSH hosts -> `homerepo hosts [--json]` / `local/hosts.md`.
   - Machine ops -> `local/system/README.md`.
2. **Instant Handoff Briefing (Never Rely on Memory)**:
   - Run `homerepo show <repo>` to inspect absolute path, git branch/dirty/ahead status, linked remote deploy hosts & guardrails, `AGENTS.md` / `CLAUDE.md` pointers, full `STATE.md`, and open `ASKS.md`.
   - If the repo is in `local/manifest.json` but missing locally -> run `homerepo ensure <repo>` to clone it into its canonical path on demand.
   - Read target repo's own `AGENTS.md` / `CLAUDE.md` before editing.
3. **Whole-Machine Hygiene & Audits**:
   - Run `homerepo tidy` for stale dirty repos, unpushed commits, local-only repos, overdue asks, `STATE.md` budget violations, and duplicate skills.
   - Run `homerepo skills audit` for four-bucket skill deduplication (`shared` / `duplicate` / `repo-specific` / `installed`).

## 2. Operating Guardrails

1. **Zero-Pollution `.homerepo/` State**: Per-repo `.homerepo/` directories are ignored via your global git `core.excludesfile`, keeping every business repository's `git status` clean without touching its `.gitignore`.
2. **Explicit Isolation & Parallel Worktrees**: Run all repo commands with explicit working directories (`git -C <repo>` or `cd <repo> && ...`). When multiple agents edit the same git repository concurrently, allocate an isolated worktree via `homerepo wt add <repo> <task>` and clean up via `homerepo wt remove <repo> <task>` when done.
3. **Read-Only First & Guardrail Compliance**: Inspect remote hosts and local services read-only first; respect every `guardrail` in `local/hosts.md` and confirm before restarting production services or deleting data.
4. **Zero-Secret Red Line**: Never store private keys, passwords, API tokens, cookies, or `.env` files in HomeRepo or any `.homerepo/` file. Verify anytime with `homerepo doctor`.

## 3. In-Place Micro-Contract & End-of-Turn Handoff

For active projects, lazily maintain inside `<repo>/.homerepo/` (also auto-detects `.dotbox/` and `orbital/`):
- `STATE.md` (overwrite, ≤ 45 lines): current focus, status, commands, next 1–3 steps (`homerepo state <repo> --init|--check`).
- `DECISIONS.md` (supersede cleanly, never contradict): key architectural decisions.
- `LESSONS.md` (append/keep): non-obvious pitfalls & fixes.
- `ASKS.md` (strictly append-only): cross-session human decisions via `homerepo ask <repo> open|done|dropped ...`.

After substantial cross-repo edits, update target `STATE.md`, record any open human decisions via `homerepo ask`, and run `homerepo refresh`.

## 4. CLI Quick Reference

| Command | Purpose |
|---|---|
| `homerepo setup [--dry-run] [--hooks] [--alias-hr]` | Idempotent install/heal of CLI, skill symlinks, global `.homerepo/` ignore, and pre-commit secret guard |
| `homerepo init [dir]` | Initialize `local/` templates (`homerepo.json`, `hosts.md`, `system/`) non-destructively |
| `homerepo refresh [dir] [--prune] [--prune-manifest]` | Concurrent zero-LLM scan -> `projects.md`, `asks.md`, `manifest.json`, `.index.json`, and `/p-<slug>` skills |
| `homerepo ensure [repo...] [--active\|--all] [--dry-run]` | Inspect `local/manifest.json` or clone missing repositories on demand |
| `homerepo skills sync\|list\|prune\|audit [--json]` | Manage `/p-<slug>` project skills or run four-bucket cross-repo skill deduplication |
| `homerepo wt add\|list\|remove <repo> [task]` | Create, inspect, and safely remove isolated `git worktree`s for parallel multi-agent work |
| `homerepo route <query...> [--kind project\|host\|system]` | Unified fuzzy router across repos, remote hosts, and machine ops docs |
| `homerepo show <repo> [--json]` | Fast-path project handoff briefing with linked deploy hosts & guardrails |
| `homerepo ask <repo> open\|done\|dropped ...` | Append-only decision inbox with instant `local/asks.md` folding |
| `homerepo state <repo> [--init] [--check]` | Inspect, lazy-create, or line-budget check `STATE.md` |
| `homerepo tidy [dir] [--live] [--system] [--json]` | Read-only whole-machine tidying radar |
| `homerepo status [--live] [--json]` | Read-only whole-machine cockpit (disk, services, SSH metadata, HomeRepo, home radar, repos) |
| `homerepo bootstrap-prompt [--lang en\|zh]` | Print interactive round-by-round bootstrap prompt for new machines or teams |
| `homerepo doctor [--drift] [--strict] [--secrets-only] [--public-only]` | Verify zero-secret hygiene, global ignore, drift, and public-export safety |
