# HomeRepo

**The zero-dependency, open-source Meta Workspace for AI Coding Agents.**

English | [简体中文](README.zh-CN.md)

> Inspired by the [Home Repo Pattern](https://www.aihero.dev/the-home-repo-pattern) — engineered into a deterministic, zero-LLM control plane that scales from 5 repos to 50+ repos, remote SSH hosts, and whole-machine operations.

---

## Why HomeRepo?

When your work spans dozens of separate repositories (public + private, multiple stacks, client repos, scripts, servers), launching an AI coding agent inside a single repo blinds it to the rest of your system.

The **Home Repo Pattern** solves this by giving your agents one central repo with `AGENTS.md`, shared skills, and pointers to other repos. **HomeRepo** takes that pattern from hand-written Markdown to a full **Meta Workspace** with zero third-party dependencies (pure Python 3 standard library):

| Capability | Hand-Written Home Repo | **HomeRepo (Meta Workspace)** |
|---|---|---|
| **Repo discovery & staleness** | Manually maintained pointer list | Zero-LLM concurrent `homerepo refresh` -> layered active/cold index (`local/projects.md`) |
| **Beyond ~20 repos (Token budget)** | Manual domain markdown files | 1:1 `/p-<slug>` project skills (`disable-model-invocation: true`, zero always-on bloat) + fuzzy `homerepo route` |
| **Cross-machine & sandbox cloning** | Copy-paste `git clone` hints | Declarative, secret-stripped `local/manifest.json` + `homerepo ensure <repo>\|--active` |
| **Cross-session project memory** | Ad-hoc notes | Zero-pollution in-place `.homerepo/STATE.md` & append-only `ASKS.md` (globally gitignored via `core.excludesfile`) |
| **Skill drift across repos** | Manual audit | Four-bucket `homerepo skills audit` (`shared` / `duplicate` / `repo-specific` / `installed`) with SHA-256 divergence check |
| **Parallel multi-agent editing** | Ad-hoc branches / conflicts | Managed isolated worktrees (`homerepo wt add\|list\|remove`) under `~/.homerepo-worktrees/` |
| **Scope** | Git repos only | **Local repos + non-Git/external workspaces + remote SSH hosts + whole-machine ops** |
| **Security guardrails** | Prompt-only reminder | Automated `homerepo doctor` secret/key/path scanner + `pre-commit` hook |

---

## Quick Start (2 Minutes)

### Option A: Use as your personal/team private HomeRepo (Recommended)

1. Click **Use this template** on GitHub to create your own **private** repository (e.g., `yourname/homerepo`), then clone it:

```bash
git clone <your-private-homerepo-url> ~/homerepo
cd ~/homerepo
```

2. Run idempotent setup (links `~/.local/bin/homerepo`, links agent skill hubs `~/.agents/skills/homerepo` + Claude/Codex/Gemini/Pi bridges, adds `.homerepo/` to your global gitignore, and installs a `pre-commit` secret guard):

```bash
python3 bin/homerepo setup --hooks          # add --alias-hr for a short `hr` command
homerepo init
```

3. Edit `local/homerepo.json` to list your `code_roots` and aliases (or let your AI agent interview you automatically):

```bash
homerepo bootstrap-prompt | pbcopy          # paste into Claude Code / Codex / Cursor / Antigravity
```

4. Scan, audit, and verify:

```bash
homerepo refresh
homerepo skills audit
homerepo tidy
homerepo doctor
```

5. Open `~/homerepo` in **Claude Code**, **Codex**, **Cursor**, **Antigravity**, or **Pi** — both `AGENTS.md` and `CLAUDE.md` (`@AGENTS.md`) work out of the box.

*(Tip: In your private clone, remove `local/` and `.agents/skills/p-*/` from `.gitignore` if you want your machine context, host topology, and declarative manifest version-controlled in your private Git repo.)*

---

## Architecture

```text
~/homerepo/                         # Your private Meta Workspace (launch all AI agents here)
├── AGENTS.md                       # Thin root constitution (progressive-disclosure routing)
├── CLAUDE.md                       # Thin `@AGENTS.md` pointer for Claude Code
├── bin/homerepo                    # Zero-dependency CLI entrypoint (Python 3.10+ stdlib only)
├── lib/homerepo/                   # Modular engine (scanner, manifest, audit, worktree, router, tidy, status, doctor...)
├── skill/SKILL.md                  # Cross-agent scheduling protocol (linked to ~/.agents/skills/homerepo)
├── templates/                      # Clean templates + bilingual BOOTSTRAP_PROMPT.md
├── tests/                          # Standard-library unittest suite
├── .agents/skills/                 # Shared skills + auto-generated `/p-<slug>` project skills
└── local/                          # Your private machine context (zero secrets)
    ├── homerepo.json               # Multi-root `code_roots` (with tags), excludes, aliases, worktrees_root
    ├── profile.md                  # Working principles & identity pointers
    ├── machine.md                  # Hardware, runtimes & toolchain map
    ├── domains.md                  # Single-source-of-truth domain pointers
    ├── hosts.md                    # Remote SSH hosts, deployed apps & operational guardrails
    ├── system/                     # Extensible machine ops slots (services.md, storage.md, ops-runbook.md)
    ├── projects.md                 # Auto-generated layered active/cold repo index
    ├── asks.md                     # Auto-folded cross-repo open decisions inbox
    ├── manifest.json               # Auto-maintained declarative portable manifest for `homerepo ensure`
    └── .index.json                 # [Git-ignored] Fast-path derived cache
```

### Zero-Pollution In-Place State (`.homerepo/`)

HomeRepo stores per-project `STATE.md`, `DECISIONS.md`, `LESSONS.md`, and `ASKS.md` directly inside `<repo>/.homerepo/` **without modifying any business repo's `.gitignore`**:

1. `homerepo setup` appends `.homerepo/` to your global git excludes file (`git config --global core.excludesfile`, or `~/.config/git/ignore`).
2. Every repository's `git status` stays 100% clean while project memory stays co-located with the code.
3. Also auto-detects legacy `.dotbox/` and `orbital/` directories seamlessly.

---

## CLI Reference

All commands run with **zero LLM tokens** and **zero external Python packages**:

| Command | Description | Example |
|---|---|---|
| `homerepo setup [--dry-run] [--hooks] [--alias-hr]` | Idempotently link CLI, skill hubs, global `.homerepo/` ignore, and `pre-commit` secret guard | `homerepo setup --hooks --alias-hr` |
| `homerepo init [dir]` | Non-destructively initialize `local/` skeletons (`homerepo.json`, `hosts.md`, `system/`) | `homerepo init` |
| `homerepo refresh [dir] [--prune] [--prune-manifest]` | Concurrent multi-root scan -> `projects.md`, `asks.md`, `manifest.json`, `.index.json`, and `/p-<slug>` skills | `homerepo refresh --prune` |
| `homerepo ensure [repo...] [--active\|--all] [--dry-run]` | Show manifest presence status or `git clone` missing repos on demand | `homerepo ensure --active --dry-run` |
| `homerepo route <query...> [--kind project\|host\|system]` | Unified fuzzy router across repos, aliases, tags, SSH hosts, and machine ops docs | `homerepo route "payments api" --json` |
| `homerepo show <repo> [--json]` | Instant handoff briefing (git status/ahead, linked deploy hosts & guardrails, full `STATE.md`, open `ASKS.md`) | `homerepo show my-api` |
| `homerepo skills sync\|list\|prune\|audit [--json]` | Manage `/p-<slug>` skills or run four-bucket cross-repo skill deduplication (`shared`/`duplicate`/`repo-specific`/`installed`) | `homerepo skills audit` |
| `homerepo wt add\|list\|remove <repo> [task]` | Manage isolated `git worktree`s for concurrent multi-agent edits on the same repo | `homerepo wt add my-api fix-auth` |
| `homerepo ask <repo> open\|done\|dropped ...` | Append-only decision log in target `ASKS.md` with immediate folding into `local/asks.md` | `homerepo ask my-api open "Ship v2?" --due 2026-12-31` |
| `homerepo state <repo> [--init] [--check]` | Inspect, lazy-create, or check line budget (default ≤ 45 lines) of `STATE.md` | `homerepo state my-api --init` |
| `homerepo hosts [--json]` | Parse and list remote SSH hosts, deployed services, and guardrails from `local/hosts.md` | `homerepo hosts --json` |
| `homerepo tidy [dir] [--live] [--system] [--json]` | Read-only tidying radar (stale dirty repos, unpushed, local-only, overdue asks, `STATE` hygiene, duplicate skills, cold repos) | `homerepo tidy --stale-days 7` |
| `homerepo status [--live] [--json]` | Whole-machine cockpit (disk, macOS LaunchAgents, `~/.ssh` metadata, HomeRepo status, home radar, repos) | `homerepo status` |
| `homerepo bootstrap-prompt [--lang en\|zh]` | Print the round-by-round interactive onboarding prompt (English or Chinese) | `homerepo bootstrap-prompt --lang en` |
| `homerepo doctor [--drift] [--strict] [--secrets-only] [--public-only]` | Verify zero-secret hygiene, global `.homerepo/` ignore, SSH/LaunchAgent/skill drift, and public-repo safety | `homerepo doctor --strict` |

---

## Multi-Root Configuration (`local/homerepo.json`)

```json
{
  "code_roots": [
    "~/code",
    { "path": "~/clients", "tag": "client" }
  ],
  "exclude_names": ["_archived-forks"],
  "active_days": 14,
  "worktrees_root": "~/.homerepo-worktrees",
  "aliases": {
    "payments-api": ["billing", "stripe-svc"]
  }
}
```

---

## Testing & Public Safety Audit

```bash
python3 -m unittest discover -s tests -v
python3 bin/homerepo doctor --public-only
```

## License

[MIT](LICENSE)
