# Domains (Single Source of Truth Map)

> Route cross-project or whole-machine work to the right source of truth. Never duplicate large docs into HomeRepo.

| Domain | Source of Truth | Notes |
|---|---|---|
| **Local Code Repositories** | `~/code/*` (configured in `local/homerepo.json`) | Auto-indexed via `homerepo refresh` -> `local/projects.md` |
| **Declarative Repo Manifest** | `local/manifest.json` | Portable paths + sanitized remotes for `homerepo ensure` |
| **Remote SSH Hosts & Deployments** | `local/hosts.md` | Zero secrets; query via `homerepo hosts` / `homerepo route` |
| **Whole-Machine Operations** | `local/system/README.md` | Services, storage, runbooks, and system decisions |
| **Cross-Repo Open Asks** | `local/asks.md` | Auto-folded from per-repo `ASKS.md` files |
