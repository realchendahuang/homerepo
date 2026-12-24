# HomeRepo Meta Workspace · Interactive Bootstrap Prompt

> Paste the prompt below into a fresh AI coding agent session (Claude Code, Codex, Cursor, Antigravity, etc.) started inside your HomeRepo directory. The agent will inspect your machine read-only first, interview you in rounds with recommended defaults, and make zero file changes until you approve its blueprint.

```markdown
Set up a **HomeRepo Meta Workspace** with me: one private Git repository that holds my shared Agent Skills, `AGENTS.md` / `CLAUDE.md`, declarative repo manifest, remote host topology, and machine runbooks — pointing to all of my other repositories. I will launch my AI coding agents from this HomeRepo by default.

## How to work
- **Verify facts yourself, bring me only decisions**: inspect the filesystem, git repos, remotes, and skill folders yourself (using read-only subagents for wide scans).
- **Interview me in rounds**: number each decision, provide your recommended answer, and word it so "yes" accepts it. Defer follow-up questions that depend on unresolved answers to a later round.
- **Strictly read-only until approval**: do not create, edit, move, or delete any file until I approve the Step 3 blueprint.
- **Zero-secret boundary**: never read or copy `.env` files, private keys (`id_rsa`, `id_ed25519`, `*.pem`, `*.key`), API tokens, or cookies. Strip any credentials from git remote URLs.

## Step 1: Inventory the machine
1. Find git repositories and non-git project folders under my home directory (skipping `node_modules`, `.venv`, `dist`, `target`, build caches). For each, record path, sanitized remote URL, last commit date, and dirty status.
2. Read-only check `~/.ssh/config` host aliases (never private keys) and custom background services (`~/Library/LaunchAgents` on macOS or `systemd`/cron on Linux).

In Round 1, ask me:
1. Which root folders / repositories should be included in `local/homerepo.json` (recommend active repos from the last 90 days and suggest `exclude_names`).
2. Whether this HomeRepo is personal or shared with a team.
3. Which short aliases / nicknames to map in `local/homerepo.json` (`aliases`).
4. Which harness entry files I use: `AGENTS.md`, `CLAUDE.md`, or both (recommend `AGENTS.md` as source of truth with `CLAUDE.md` as an `@AGENTS.md` pointer).

## Step 2: Four-bucket audit of shared agent material
Across the selected repositories and my user-level skill folders (`~/.agents/skills`, `~/.claude/skills`, `~/.gemini/config/skills`, `~/.codex/skills`), inventory every skill (`SKILL.md`), `AGENTS.md`, `CLAUDE.md`, and cross-repo engineering doc. Sort each into exactly one bucket:
- `shared`: true across repos — move or symlink-converge into HomeRepo
- `duplicate`: distinct physical copies of the same skill/doc in multiple places — compare hashes/timestamps, mark identical vs. diverged and identify the newest
- `repo-specific`: about one repo's code, build commands, or domain — stays in its repo
- `installed`: external or marketplace-installed global skill — stays installed

(Tip: if `homerepo` is already linked, run `homerepo skills audit --json` to generate this four-bucket audit automatically.)

## Step 3: Present the blueprint for approval
Show me:
1. **Asset migration table**: every item, current path, bucket, and proposed destination/action.
2. **HomeRepo skeleton preview**:
   - `local/homerepo.json` (`code_roots`, `exclude_names`, `aliases`, `external_refs`)
   - Thin root `AGENTS.md` + `CLAUDE.md` (`@AGENTS.md`) — never dump 20+ repos inline into `AGENTS.md`; let `homerepo refresh` generate progressive-disclosure indexes and `/p-<slug>` skills
   - `local/hosts.md` (if SSH hosts exist) and `local/system/` ops docs

Resolve open items in follow-up rounds until I explicitly approve the blueprint.

## Step 4: Apply and verify
Once approved:
1. Run `python3 bin/homerepo setup --hooks && python3 bin/homerepo init`.
2. Write the approved `local/homerepo.json`, `AGENTS.md`, `CLAUDE.md`, `local/domains.md`, and `local/hosts.md`.
3. Apply the approved skill consolidations; if removing moved copies from child repos, make those edits on a new local branch in each child repo.
4. Run full verification and report results:
   - `homerepo refresh` (generates `local/projects.md`, `local/asks.md`, `local/manifest.json`, and `/p-<slug>` skills)
   - `homerepo skills audit` (confirm duplicates are resolved or flagged)
   - `homerepo doctor --strict` (confirm global `.homerepo/` ignore and zero-secret hygiene)
5. Commit the initial snapshot in HomeRepo. Pushing to a remote is my call.
```
