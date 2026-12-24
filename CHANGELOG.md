# Changelog

## v0.1.0 (2026-12-24)

Initial open-source release of **HomeRepo** — the zero-dependency Meta Workspace for AI Coding Agents.

### Highlights
- **Zero-LLM Multi-Root Engine**: `homerepo refresh`, `homerepo route`, `homerepo show`, `homerepo hosts`, `homerepo tidy`, and `homerepo status`.
- **1:1 Progressive-Disclosure Project Skills**: Automatic `/p-<slug>` generation (`disable-model-invocation: true`) with preserved manual sections (`<!-- homerepo:manual:start -->`).
- **Declarative Manifest & On-Demand Clone**: `local/manifest.json` with secret-stripped remotes and `homerepo ensure <repo>|--active|--all`.
- **Four-Bucket Cross-Repo Skill Audit**: `homerepo skills audit` classifying `shared`, `duplicate` (identical vs. diverged), `repo-specific`, and `installed` skills.
- **Parallel Multi-Agent Worktrees**: `homerepo wt add|list|remove` for isolated concurrent editing on the same repository.
- **Zero-Pollution In-Place State**: `.homerepo/STATE.md` and append-only `ASKS.md` ignored globally via `core.excludesfile` (also auto-detects `.dotbox/` and `orbital/`).
- **Multi-Harness Support & Security Guardrails**: Root `AGENTS.md` + `CLAUDE.md` (`@AGENTS.md`), bilingual `homerepo bootstrap-prompt`, `homerepo setup --hooks [--alias-hr]`, and `homerepo doctor --public-only`.
