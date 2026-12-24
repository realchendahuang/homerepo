"""Concurrent multi-root project scanner, single-repo fast path, and JSON index cache."""

from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .asks import parse_open_asks
from .config import (
    ASKS_CANDIDATES,
    DECISIONS_CANDIDATES,
    DEFAULT_CACHE_TTL_SECONDS,
    INDEX_CACHE_FILENAME,
    INDEX_CACHE_VERSION,
    LESSONS_CANDIDATES,
    REPO_ROOT,
    STATE_CANDIDATES,
    load_descriptions_map,
    lookup_alias_targets,
    parse_code_roots,
    resolve_aliases,
)
from .utils import (
    atomic_write_text,
    extract_summary,
    find_first,
    read_state_full,
    read_state_snippet,
    sh_git,
)


def inspect_single_project(
    entry: Path,
    root_raw: str,
    tag: str,
    desc_map: dict[str, str],
    include_state_full: bool = False,
) -> dict:
    is_git = (entry / ".git").exists()
    branch = sh_git(["rev-parse", "--abbrev-ref", "HEAD"], entry) if is_git else ""
    last_date = sh_git(["log", "-1", "--format=%cs"], entry) if is_git else ""
    porcelain = sh_git(["status", "--porcelain"], entry) if is_git else ""
    dirty_lines = [ln for ln in porcelain.splitlines() if ln.strip()]
    dirty = bool(dirty_lines)
    dirty_count = len(dirty_lines)

    has_remote = bool(sh_git(["remote"], entry)) if is_git else False
    remote_url = ""
    if is_git and has_remote:
        raw_remote = sh_git(["remote", "get-url", "origin"], entry)
        if not raw_remote:
            remotes = [r.strip() for r in sh_git(["remote"], entry).splitlines() if r.strip()]
            if remotes:
                raw_remote = sh_git(["remote", "get-url", remotes[0]], entry)
        if raw_remote:
            import re as _re

            remote_url = _re.sub(r"^(https?://)([^/\s@]+)@", r"\1", raw_remote.strip(), flags=_re.I)
    ahead = 0
    if is_git and has_remote:
        ahead_raw = sh_git(["rev-list", "--count", "@{u}..HEAD"], entry)
        if ahead_raw.isdigit():
            ahead = int(ahead_raw)

    agents_path = entry / "AGENTS.md" if (entry / "AGENTS.md").is_file() else None
    claude_path = entry / "CLAUDE.md" if (entry / "CLAUDE.md").is_file() else None
    state_path = find_first(entry, STATE_CANDIDATES)
    asks_path = find_first(entry, ASKS_CANDIDATES)
    decisions_path = find_first(entry, DECISIONS_CANDIDATES)
    lessons_path = find_first(entry, LESSONS_CANDIDATES)

    markers: list[str] = []
    if agents_path:
        markers.append("AGENTS")
    if claude_path:
        markers.append("CLAUDE")

    state_snippet = ""
    state_full = ""
    state_lines = 0
    if state_path:
        markers.append("STATE")
        state_snippet = read_state_snippet(state_path)
        full_text = read_state_full(state_path)
        state_lines = len(full_text.splitlines())
        if include_state_full:
            state_full = full_text

    repo_open_asks: list[dict] = []
    if asks_path:
        repo_open_asks = parse_open_asks(asks_path, entry.name, entry)
        if repo_open_asks:
            markers.append(f"ASKS:{len(repo_open_asks)}")

    return {
        "name": entry.name,
        "path": str(entry),
        "root": root_raw,
        "tag": tag,
        "summary": extract_summary(entry, desc_map, state_path=state_path),
        "is_git": is_git,
        "branch": branch,
        "last_date": last_date,
        "dirty": dirty,
        "dirty_count": dirty_count,
        "has_remote": has_remote,
        "remote_url": remote_url,
        "ahead": ahead,
        "markers": markers,
        "state": state_snippet,
        "state_full": state_full,
        "state_lines": state_lines,
        "open_asks": repo_open_asks,
        "aliases": [],
        "pointers": {
            "agents": str(agents_path) if agents_path else None,
            "claude": str(claude_path) if claude_path else None,
            "state": str(state_path) if state_path else None,
            "asks": str(asks_path) if asks_path else None,
            "decisions": str(decisions_path) if decisions_path else None,
            "lessons": str(lessons_path) if lessons_path else None,
        },
    }


def _collect_entries(cfg: dict) -> list[tuple[Path, str, str]]:
    global_excludes = set(cfg.get("exclude_names") or [])
    roots = parse_code_roots(cfg)
    seen_paths: set[Path] = set()
    entries: list[tuple[Path, str, str]] = []

    for root_info in roots:
        root = root_info["path"]
        if root is None or not root.is_dir():
            continue
        tag = root_info["tag"]
        excludes = global_excludes | root_info["exclude_names"]
        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            if entry.name in excludes:
                continue
            resolved = entry.resolve()
            if resolved == REPO_ROOT or resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            entries.append((entry, root_info["raw"], tag))
    return entries


def scan_projects(cfg: dict, include_state_full: bool = False) -> tuple[list[dict], list[dict]]:
    desc_map = load_descriptions_map(cfg)
    entries = _collect_entries(cfg)

    projects: list[dict] = []
    if len(entries) <= 2:
        for entry, root_raw, tag in entries:
            projects.append(inspect_single_project(entry, root_raw, tag, desc_map, include_state_full))
    else:
        max_workers = min(8, len(entries))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [
                pool.submit(inspect_single_project, entry, root_raw, tag, desc_map, include_state_full)
                for entry, root_raw, tag in entries
            ]
            for fut in futs:
                projects.append(fut.result())

    open_asks: list[dict] = []
    for p in projects:
        if p["open_asks"]:
            open_asks.extend(p["open_asks"])

    alias_map = resolve_aliases(cfg, [p["name"] for p in projects])
    for p in projects:
        p["aliases"] = alias_map.get(p["name"], [])

    projects.sort(
        key=lambda p: (
            0 if p["dirty"] else 1,
            -(int(p["last_date"].replace("-", "")) if p["last_date"].replace("-", "").isdigit() else 0),
            0 if p["state"] else 1,
            p["name"].lower(),
        )
    )
    open_asks.sort(key=lambda a: (0 if a["due"] else 1, a["due"] or "9999-99-99", a["project"].lower()))
    return projects, open_asks


def _compute_cache_signature(data_dir: Path, cfg: dict) -> str:
    """Fingerprint config + root directory mtimes so structural changes immediately invalidate cache."""
    parts: list[str] = [f"v{INDEX_CACHE_VERSION}"]
    cfg_path = data_dir / "homerepo.json"
    try:
        parts.append(f"cfg:{cfg_path.stat().st_mtime_ns}")
    except OSError:
        parts.append("cfg:none")

    desc_file = cfg.get("descriptions_file")
    if desc_file:
        dp = Path(str(desc_file)).expanduser()
        try:
            parts.append(f"desc:{dp.stat().st_mtime_ns}")
        except OSError:
            parts.append("desc:missing")

    for r in parse_code_roots(cfg):
        rp = r["path"]
        if rp is not None and rp.is_dir():
            try:
                parts.append(f"root:{rp}:{rp.stat().st_mtime_ns}")
            except OSError:
                parts.append(f"root:{rp}:err")
        else:
            parts.append(f"root:{r['raw']}:missing")

    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


def save_index_cache(data_dir: Path, cfg: dict, projects: list[dict], open_asks: list[dict]) -> None:
    payload = {
        "version": INDEX_CACHE_VERSION,
        "generated_at": time.time(),
        "signature": _compute_cache_signature(data_dir, cfg),
        "projects": projects,
        "open_asks": open_asks,
    }
    atomic_write_text(data_dir / INDEX_CACHE_FILENAME, json.dumps(payload, ensure_ascii=False))


def load_index_cache(
    data_dir: Path,
    cfg: dict,
    max_age_seconds: int = DEFAULT_CACHE_TTL_SECONDS,
) -> tuple[list[dict], list[dict]] | None:
    cache_path = data_dir / INDEX_CACHE_FILENAME
    if not cache_path.is_file():
        return None
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("version") != INDEX_CACHE_VERSION:
        return None
    gen_at = payload.get("generated_at")
    if not isinstance(gen_at, (int, float)) or (time.time() - gen_at) > max_age_seconds:
        return None
    if payload.get("signature") != _compute_cache_signature(data_dir, cfg):
        return None
    projects = payload.get("projects")
    open_asks = payload.get("open_asks")
    if not isinstance(projects, list) or not isinstance(open_asks, list):
        return None
    return projects, open_asks


def _attach_aliases_for_single(cfg: dict, project: dict) -> dict:
    alias_map = resolve_aliases(cfg, [project["name"]])
    project["aliases"] = alias_map.get(project["name"], [])
    return project


def resolve_target_repo(
    repo_arg: str,
    cfg: dict,
    projects: list[dict] | None = None,
    include_state_full: bool = True,
) -> dict:
    """Resolve a target repo by path, exact name, or alias — using a single-repo fast path before full scan."""
    # 1. Explicit directory path
    candidate_path = Path(repo_arg).expanduser()
    if candidate_path.is_dir():
        resolved = candidate_path.resolve()
        if projects:
            for p in projects:
                if Path(p["path"]).resolve() == resolved:
                    return p
        desc_map = load_descriptions_map(cfg)
        matched_root = ""
        matched_tag = ""
        for r in parse_code_roots(cfg):
            rp = r["path"]
            if rp is not None and resolved.parent == rp:
                matched_root = r["raw"]
                matched_tag = r["tag"]
                break
        proj = inspect_single_project(resolved, matched_root, matched_tag, desc_map, include_state_full)
        return _attach_aliases_for_single(cfg, proj)

    # 2. Fast path when full project list was not pre-loaded: inspect only the exact matching directory
    if projects is None:
        query_raw = repo_arg.strip()
        query_low = query_raw.lower()
        alias_targets = [t.lower() for t in lookup_alias_targets(cfg, query_low)]
        global_excludes = set(cfg.get("exclude_names") or [])
        roots = parse_code_roots(cfg)

        # Build lightweight name -> (entry, root_raw, tag) map without spawning any git processes
        exact_match: tuple[Path, str, str] | None = None
        ci_match: tuple[Path, str, str] | None = None
        alias_match: tuple[Path, str, str] | None = None

        for root_info in roots:
            root = root_info["path"]
            if root is None or not root.is_dir():
                continue
            tag = root_info["tag"]
            excludes = global_excludes | root_info["exclude_names"]
            for entry in root.iterdir():
                if not entry.is_dir() or entry.name.startswith(".") or entry.name in excludes:
                    continue
                if entry.resolve() == REPO_ROOT:
                    continue
                if entry.name == query_raw:
                    exact_match = (entry, root_info["raw"], tag)
                    break
                name_low = entry.name.lower()
                if ci_match is None and name_low == query_low:
                    ci_match = (entry, root_info["raw"], tag)
                if alias_match is None and name_low in alias_targets:
                    alias_match = (entry, root_info["raw"], tag)
            if exact_match is not None:
                break

        hit = exact_match or ci_match or alias_match
        if hit is not None:
            desc_map = load_descriptions_map(cfg)
            proj = inspect_single_project(hit[0], hit[1], hit[2], desc_map, include_state_full)
            return _attach_aliases_for_single(cfg, proj)

        # Fallback: full scan to provide helpful fuzzy suggestions
        projects, _ = scan_projects(cfg, include_state_full=include_state_full)

    # 3. Search inside already-loaded projects list
    for p in projects:
        if p["name"] == repo_arg:
            return p
    low = repo_arg.strip().lower()
    for p in projects:
        if p["name"].lower() == low:
            return p
    for p in projects:
        if any(a.lower() == low for a in p.get("aliases") or []):
            return p

    from .router import route_projects

    suggestions = route_projects(projects, repo_arg, top=3)
    hint = ""
    if suggestions:
        names = ", ".join(m["name"] for m in suggestions)
        hint = f" Did you mean: {names}?"
    raise SystemExit(f"error: repo '{repo_arg}' not found.{hint}")
