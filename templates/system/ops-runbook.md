# Operations Runbook & System Decisions

> Record recurring machine troubleshooting playbooks and system-level decisions here.

## Quick Diagnostics
- `homerepo status` — Whole-machine cockpit overview (disk, services, SSH metadata, repos)
- `homerepo tidy` — Cross-repo hygiene radar (stale dirty repos, unpushed commits, overdue asks, duplicate skills)
- `homerepo doctor --drift` — Security, global gitignore, and drift check
