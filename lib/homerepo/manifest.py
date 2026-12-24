"""Declarative repository manifest and on-demand clone (`homerepo ensure`) for HomeRepo Meta Workspace."""

from __future__ import annotations

import datetime
import json
import re
import subprocess
from pathlib import Path

from .config import DEFAULT_ACTIVE_DAYS, MANIFEST_FILENAME, load_config, resolve_aliases
from .doctor import scan_text_for_secrets
from .render import is_active_project
from .utils import atomic_write_text, sh_git

MANIFEST_VERSION = 1

_HTTP_CRED_RE = re.compile(r"^(https?://)([^/\s@]+)@(.*)$", re.I)


def sanitize_remote_url(raw_url: str) -> str:
    """Strip embedded credentials/tokens from git remote URLs so manifest.json stays secret-free."""
    url = (raw_url or "").strip()
    if not url:
        return ""
    url = _HTTP_CRED_RE.sub(r"\1\3", url)
    if scan_text_for_secrets(url):
        return ""
    return url


def portable_path(raw_path: str | Path, home_dir: Path | None = None) -> str:
    """Convert an absolute path under HOME into a portable '~/...' string."""
    p = Path(raw_path).expanduser()
    home = (home_dir or Path.home()).expanduser().resolve()
    try:
        rel = p.resolve().relative_to(home)
        return "~/" + rel.as_posix()
    except ValueError:
        raw_str = str(raw_path)
        home_str = str(home).rstrip("/")
        if raw_str == home_str:
            return "~"
        if raw_str.startswith(home_str + "/"):
            return "~/" + raw_str[len(home_str) + 1 :]
        return raw_str


def load_manifest(data_dir: Path) -> dict:
    """Load local/manifest.json if present; return empty manifest skeleton otherwise."""
    path = data_dir / MANIFEST_FILENAME
    if not path.is_file():
        return {"version": MANIFEST_VERSION, "updated_at": "", "repos": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": MANIFEST_VERSION, "updated_at": "", "repos": []}
    if not isinstance(data, dict) or not isinstance(data.get("repos"), list):
        return {"version": MANIFEST_VERSION, "updated_at": "", "repos": []}
    return data


def _project_remote_url(project: dict) -> str:
    if project.get("remote_url"):
        return sanitize_remote_url(str(project["remote_url"]))
    if not project.get("is_git"):
        return ""
    repo_path = Path(project["path"])
    if not repo_path.is_dir():
        return ""
    raw = sh_git(["remote", "get-url", "origin"], repo_path)
    if not raw:
        remotes = [r.strip() for r in sh_git(["remote"], repo_path).splitlines() if r.strip()]
        if remotes:
            raw = sh_git(["remote", "get-url", remotes[0]], repo_path)
    return sanitize_remote_url(raw)


def sync_manifest(
    data_dir: Path,
    projects: list[dict],
    cfg: dict,
    *,
    prune: bool = False,
    home_dir: Path | None = None,
    today: datetime.date | None = None,
) -> dict:
    """Merge currently scanned git repos with remotes into local/manifest.json.

    By default, previously recorded entries whose local directory is missing are
    preserved so the manifest remains usable for cross-machine bootstrap and
    on-demand `homerepo ensure`. Pass `prune=True` to drop missing entries.
    """
    ref_today = today or datetime.date.today()
    active_days = int(cfg.get("active_days", DEFAULT_ACTIVE_DAYS))
    existing = load_manifest(data_dir)
    prev_by_key: dict[str, dict] = {}
    for item in existing.get("repos") or []:
        if isinstance(item, dict) and item.get("name"):
            prev_by_key[str(item["name"]).lower()] = item

    next_by_key: dict[str, dict] = {}
    present_keys: set[str] = set()

    for p in projects:
        key = str(p["name"]).lower()
        present_keys.add(key)
        remote = _project_remote_url(p)
        if not remote:
            continue
        tier = "active" if is_active_project(p, ref_today, active_days) else "cold"
        entry = {
            "name": p["name"],
            "path": portable_path(p["path"], home_dir=home_dir),
            "remote": remote,
            "branch": p.get("branch") or "",
            "tag": p.get("tag") or "",
            "tier": tier,
            "aliases": list(p.get("aliases") or []),
            "summary": p.get("summary") or "",
        }
        next_by_key[key] = entry

    preserved: list[str] = []
    pruned: list[str] = []
    if not prune:
        for key, item in prev_by_key.items():
            if key in present_keys or key in next_by_key:
                continue
            remote = sanitize_remote_url(str(item.get("remote") or ""))
            if not remote:
                continue
            kept = dict(item)
            kept["remote"] = remote
            next_by_key[key] = kept
            preserved.append(str(item["name"]))
    else:
        for key, item in prev_by_key.items():
            if key not in present_keys:
                pruned.append(str(item["name"]))

    repos = sorted(
        next_by_key.values(),
        key=lambda r: (0 if r.get("tier") == "active" else 1, str(r.get("name", "")).lower()),
    )

    payload = {
        "version": MANIFEST_VERSION,
        "updated_at": ref_today.isoformat(),
        "repos": repos,
    }
    atomic_write_text(data_dir / MANIFEST_FILENAME, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return {
        "path": str(data_dir / MANIFEST_FILENAME),
        "total": len(repos),
        "preserved_missing": preserved,
        "pruned": pruned,
    }


def lookup_manifest_entry(data_dir: Path, query: str, cfg: dict | None = None) -> dict | None:
    """Find a repo entry in local/manifest.json by exact name, case-insensitive name, or alias."""
    manifest = load_manifest(data_dir)
    repos = manifest.get("repos") or []
    q_raw = query.strip()
    q_low = q_raw.lower()
    if not q_low:
        return None

    for item in repos:
        if item.get("name") == q_raw:
            return item
    for item in repos:
        if str(item.get("name", "")).lower() == q_low:
            return item
    for item in repos:
        if any(str(a).lower() == q_low for a in (item.get("aliases") or [])):
            return item

    # Also consult live homerepo.json aliases in case aliases changed since last refresh
    if cfg is not None:
        alias_map = resolve_aliases(cfg, [str(r.get("name", "")) for r in repos if r.get("name")])
        for repo_name, aliases in alias_map.items():
            if any(a.lower() == q_low for a in aliases):
                for item in repos:
                    if item.get("name") == repo_name:
                        return item
    return None


def _expand_manifest_path(raw_path: str, home_dir: Path | None = None) -> Path:
    if raw_path.startswith("~/") and home_dir is not None:
        return (home_dir / raw_path[2:]).resolve()
    if raw_path == "~" and home_dir is not None:
        return home_dir.resolve()
    return Path(raw_path).expanduser().resolve()


def ensure_repos(
    data_dir: Path,
    targets: list[str] | None = None,
    *,
    active_only: bool = False,
    all_repos: bool = False,
    dry_run: bool = False,
    home_dir: Path | None = None,
) -> dict:
    """Ensure requested repositories exist on disk, cloning from manifest remote if missing."""
    manifest = load_manifest(data_dir)
    repos = manifest.get("repos") or []
    cfg = load_config(data_dir) if (data_dir / "homerepo.json").is_file() else {}

    selected: list[dict] = []
    not_found: list[str] = []

    if targets:
        seen_names: set[str] = set()
        for q in targets:
            hit = lookup_manifest_entry(data_dir, q, cfg=cfg)
            if hit is None:
                not_found.append(q)
                continue
            name_low = str(hit["name"]).lower()
            if name_low not in seen_names:
                seen_names.add(name_low)
                selected.append(hit)
    elif active_only:
        selected = [r for r in repos if r.get("tier") == "active"]
    elif all_repos:
        selected = list(repos)
    else:
        # Read-only status summary across the entire manifest
        selected = list(repos)
        results: list[dict] = []
        for item in selected:
            dst = _expand_manifest_path(str(item.get("path") or ""), home_dir=home_dir)
            present = dst.is_dir()
            results.append(
                {
                    "name": item["name"],
                    "path": str(dst),
                    "portable_path": item.get("path") or "",
                    "remote": item.get("remote") or "",
                    "tier": item.get("tier") or "",
                    "status": "present" if present else "missing",
                }
            )
        return {
            "mode": "status",
            "manifest_path": str(data_dir / MANIFEST_FILENAME),
            "total": len(results),
            "present": sum(1 for r in results if r["status"] == "present"),
            "missing": sum(1 for r in results if r["status"] == "missing"),
            "results": results,
            "not_found": [],
        }

    results = []
    for item in selected:
        name = str(item["name"])
        raw_path = str(item.get("path") or "")
        remote = sanitize_remote_url(str(item.get("remote") or ""))
        dst = _expand_manifest_path(raw_path, home_dir=home_dir)

        if dst.is_dir():
            branch = sh_git(["rev-parse", "--abbrev-ref", "HEAD"], dst) if (dst / ".git").exists() else ""
            results.append(
                {
                    "name": name,
                    "path": str(dst),
                    "portable_path": raw_path,
                    "remote": remote,
                    "branch": branch,
                    "status": "present",
                }
            )
            continue

        if not remote:
            results.append(
                {
                    "name": name,
                    "path": str(dst),
                    "portable_path": raw_path,
                    "remote": "",
                    "status": "no_remote",
                    "error": "No git remote recorded in manifest.json",
                }
            )
            continue

        if dry_run:
            results.append(
                {
                    "name": name,
                    "path": str(dst),
                    "portable_path": raw_path,
                    "remote": remote,
                    "status": "would_clone",
                }
            )
            continue

        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            proc = subprocess.run(
                ["git", "clone", remote, str(dst)],
                capture_output=True,
                text=True,
                timeout=300,
            )
            if proc.returncode == 0:
                branch = sh_git(["rev-parse", "--abbrev-ref", "HEAD"], dst)
                results.append(
                    {
                        "name": name,
                        "path": str(dst),
                        "portable_path": raw_path,
                        "remote": remote,
                        "branch": branch,
                        "status": "cloned",
                    }
                )
            else:
                err = (proc.stderr or proc.stdout or f"git clone exited {proc.returncode}").strip()
                results.append(
                    {
                        "name": name,
                        "path": str(dst),
                        "portable_path": raw_path,
                        "remote": remote,
                        "status": "failed",
                        "error": err,
                    }
                )
        except (subprocess.SubprocessError, OSError) as exc:
            results.append(
                {
                    "name": name,
                    "path": str(dst),
                    "portable_path": raw_path,
                    "remote": remote,
                    "status": "failed",
                    "error": str(exc),
                }
            )

    return {
        "mode": "dry_run" if dry_run else "ensure",
        "manifest_path": str(data_dir / MANIFEST_FILENAME),
        "total": len(results),
        "present": sum(1 for r in results if r["status"] == "present"),
        "cloned": sum(1 for r in results if r["status"] == "cloned"),
        "would_clone": sum(1 for r in results if r["status"] == "would_clone"),
        "failed": sum(1 for r in results if r["status"] in ("failed", "no_remote")),
        "results": results,
        "not_found": not_found,
    }
