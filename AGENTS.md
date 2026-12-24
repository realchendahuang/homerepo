# HomeRepo — Personal / Team Meta Workspace

A zero-dependency Meta Workspace coordinating local repositories, external projects, remote SSH hosts, and whole-machine operations. `CLAUDE.md` is a thin pointer to this file.

## Progressive-Disclosure Loading (Never Blind-Scan)
- Known project: invoke `/p-<slug>` (`.agents/skills/p-<slug>/SKILL.md`); run `homerepo refresh --prune` after adding/removing repos.
- Fuzzy lookup: `homerepo route "<query>"` (`--kind project|host|system --live --json`) or browse `local/projects.md`.
- Single-repo briefing: `homerepo show <repo>` | Clone missing repo on demand: `homerepo ensure <repo>` (`--active` / `--dry-run`, backed by `local/manifest.json`) | State file: `homerepo state <repo> --init|--check`.
- Parallel multi-agent isolation: before editing the same git repo from concurrent agents, run `homerepo wt add <repo> <task>` and clean up with `homerepo wt remove <repo> <task>` (`homerepo wt list` to inspect).
- Remote hosts: `homerepo hosts` / `local/hosts.md` (zero secrets).
- Machine operations: `local/system/README.md` (`services.md` / `storage.md` / `ops-runbook.md`).
- Audits & decisions: `homerepo tidy` | `homerepo skills audit` (four-bucket skill deduplication) | `homerepo ask <repo> open|done|dropped ...` | `homerepo setup --hooks`.
- Source-of-truth pointers: `local/profile.md`, `local/machine.md`, `local/domains.md`, `local/asks.md`, `local/manifest.json`.

## Operating Rules
- **Read before editing**: inspect target repo's `AGENTS.md` / `CLAUDE.md` and `STATE.md` (`.homerepo/STATE.md`, `.dotbox/STATE.md`, or `orbital/PROJECT_STATE.md`) first.
- **Explicit directory isolation**: run commands with `git -C <repo>` or `cd <repo> && ...`, respecting target repo test/release checks.
- **Read-only first**: inspect remote hosts and local services read-only first; respect every guardrail in `local/hosts.md` and confirm before destructive operations.
- **End-of-turn handoff**: after substantial cross-repo changes, update target `STATE.md` (≤ 45 lines, `homerepo state <repo> --check`), record human decisions via `homerepo ask`, and run `homerepo refresh`.
- **Zero-secret red line**: keep large business assets in their native repos; never store private keys, passwords, API tokens, cookies, or `.env` files anywhere in HomeRepo. Verify with `homerepo doctor`.
