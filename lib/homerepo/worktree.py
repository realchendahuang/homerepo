"""Lightweight git worktree orchestration (`homerepo wt`) for parallel multi-agent editing."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .config import DEFAULT_WORKTREES_ROOT
from .utils import sh_git

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def resolve_worktrees_root(cfg: dict, home_dir: Path | None = None) -> Path:
    raw = str(cfg.get("worktrees_root") or DEFAULT_WORKTREES_ROOT).strip()
    if raw.startswith("~/") and home_dir is not None:
        return (home_dir / raw[2:]).resolve()
    if raw == "~" and home_dir is not None:
        return home_dir.resolve()
    return Path(raw).expanduser().resolve()


def slugify_task(raw: str) -> str:
    slug = _SLUG_RE.sub("-", raw.strip().lower()).strip("-")
    if not slug or slug in (".", ".."):
        raise SystemExit(f"error: invalid task slug '{raw}'. Use letters, digits, or hyphens.")
    return slug[:64]


def _run_git(args: list[str], cwd: Path, timeout: int = 30) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (subprocess.SubprocessError, OSError) as exc:
        return 1, "", str(exc)


def parse_worktree_list(repo_path: Path) -> list[dict]:
    """Parse `git worktree list --porcelain` for a repository."""
    if not (repo_path / ".git").exists():
        return []
    rc, out, _ = _run_git(["worktree", "list", "--porcelain"], repo_path)
    if rc != 0 or not out:
        return []

    entries: list[dict] = []
    cur: dict | None = None
    for line in out.splitlines():
        if not line.strip():
            if cur is not None:
                entries.append(cur)
                cur = None
            continue
        if line.startswith("worktree "):
            if cur is not None:
                entries.append(cur)
            cur = {
                "path": line[len("worktree ") :].strip(),
                "head": "",
                "branch": "",
                "bare": False,
                "detached": False,
                "prunable": False,
            }
        elif cur is not None:
            if line.startswith("HEAD "):
                cur["head"] = line[len("HEAD ") :].strip()[:12]
            elif line.startswith("branch "):
                ref = line[len("branch ") :].strip()
                cur["branch"] = ref[len("refs/heads/") :] if ref.startswith("refs/heads/") else ref
            elif line == "bare":
                cur["bare"] = True
            elif line == "detached":
                cur["detached"] = True
            elif line.startswith("prunable"):
                cur["prunable"] = True
    if cur is not None:
        entries.append(cur)
    return entries


def list_secondary_worktrees(repos: list[dict]) -> list[dict]:
    """List all non-main git worktrees across one or more managed repositories."""
    results: list[dict] = []
    for proj in repos:
        if not proj.get("is_git"):
            continue
        repo_path = Path(proj["path"]).resolve()
        entries = parse_worktree_list(repo_path)
        for wt in entries:
            wt_path = Path(wt["path"]).resolve()
            if wt_path == repo_path:
                continue
            dirty_lines: list[str] = []
            exists = wt_path.is_dir()
            if exists:
                porcelain = sh_git(["status", "--porcelain"], wt_path)
                dirty_lines = [ln for ln in porcelain.splitlines() if ln.strip()]
            results.append(
                {
                    "repo": proj["name"],
                    "repo_path": str(repo_path),
                    "path": str(wt_path),
                    "branch": wt["branch"] or ("(detached)" if wt["detached"] else ""),
                    "head": wt["head"],
                    "exists": exists,
                    "dirty": bool(dirty_lines),
                    "dirty_count": len(dirty_lines),
                    "prunable": wt["prunable"],
                }
            )
    results.sort(key=lambda x: (x["repo"].lower(), x["branch"].lower(), x["path"]))
    return results


def add_worktree(
    proj: dict,
    task: str,
    *,
    worktrees_root: Path,
    base: str | None = None,
    branch: str | None = None,
) -> dict:
    """Create (or idempotently reuse) an isolated git worktree for parallel agent work."""
    if not proj.get("is_git"):
        raise SystemExit(f"error: '{proj['name']}' is not a git repository.")

    repo_path = Path(proj["path"]).resolve()
    task_slug = slugify_task(task)
    branch_name = (branch or f"wt/{task_slug}").strip()
    dst = (worktrees_root / proj["name"] / task_slug).resolve()

    # Check if worktree already exists at dst
    existing = parse_worktree_list(repo_path)
    for wt in existing:
        if Path(wt["path"]).resolve() == dst and dst.is_dir():
            return {
                "repo": proj["name"],
                "task": task_slug,
                "branch": wt["branch"] or branch_name,
                "path": str(dst),
                "status": "exists",
            }
        if wt["branch"] == branch_name:
            raise SystemExit(
                f"error: branch '{branch_name}' is already checked out in worktree: {wt['path']}"
            )

    if dst.exists():
        raise SystemExit(f"error: destination path already exists and is not a registered worktree: {dst}")

    # Verify repository has at least one commit
    head_rc, _, _ = _run_git(["rev-parse", "--verify", "HEAD"], repo_path)
    if head_rc != 0:
        raise SystemExit(f"error: repository '{proj['name']}' has no commits yet.")

    # Check if branch already exists locally
    br_rc, _, _ = _run_git(["show-ref", "--verify", "--quiet", f"refs/heads/{branch_name}"], repo_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    if br_rc == 0:
        cmd = ["worktree", "add", str(dst), branch_name]
    else:
        cmd = ["worktree", "add", "-b", branch_name, str(dst)]
        if base:
            cmd.append(base)

    rc, out, err = _run_git(cmd, repo_path, timeout=60)
    if rc != 0:
        detail = err or out or f"git worktree add failed (exit {rc})"
        raise SystemExit(f"error: {detail}")

    return {
        "repo": proj["name"],
        "task": task_slug,
        "branch": branch_name,
        "path": str(dst),
        "status": "created",
    }


def remove_worktree(
    proj: dict,
    target: str,
    *,
    worktrees_root: Path,
    force: bool = False,
    delete_branch: bool = False,
) -> dict:
    """Safely remove an isolated git worktree (blocks if dirty unless --force) and prune."""
    if not proj.get("is_git"):
        raise SystemExit(f"error: '{proj['name']}' is not a git repository.")

    repo_path = Path(proj["path"]).resolve()
    entries = parse_worktree_list(repo_path)

    # Resolve target by exact path, slug path under worktrees_root, or branch name
    target_clean = target.strip()
    candidate_slug_path: Path | None = None
    try:
        candidate_slug_path = (worktrees_root / proj["name"] / slugify_task(target_clean)).resolve()
    except SystemExit:
        candidate_slug_path = None
    candidate_abs = Path(target_clean).expanduser().resolve()

    matched: dict | None = None
    for wt in entries:
        wt_path = Path(wt["path"]).resolve()
        if wt_path == repo_path:
            continue
        if (
            wt_path == candidate_abs
            or (candidate_slug_path is not None and wt_path == candidate_slug_path)
            or wt["branch"] == target_clean
            or wt["branch"] == f"wt/{target_clean}"
        ):
            matched = wt
            break

    if matched is None:
        raise SystemExit(f"error: no secondary worktree matching '{target}' found for '{proj['name']}'.")

    wt_path = Path(matched["path"]).resolve()
    if wt_path.is_dir() and not force:
        porcelain = sh_git(["status", "--porcelain"], wt_path)
        dirty_lines = [ln for ln in porcelain.splitlines() if ln.strip()]
        if dirty_lines:
            raise SystemExit(
                f"error: worktree '{wt_path}' has {len(dirty_lines)} uncommitted change(s). "
                "Commit/stash them first or re-run with `--force`."
            )

    cmd = ["worktree", "remove"]
    if force:
        cmd.append("--force")
    cmd.append(str(wt_path))

    rc, out, err = _run_git(cmd, repo_path, timeout=30)
    if rc != 0:
        detail = err or out or f"git worktree remove failed (exit {rc})"
        raise SystemExit(f"error: {detail}")

    _run_git(["worktree", "prune"], repo_path)

    branch_deleted = False
    branch_name = matched.get("branch") or ""
    if delete_branch and branch_name:
        flag = "-D" if force else "-d"
        b_rc, _, _ = _run_git(["branch", flag, branch_name], repo_path)
        branch_deleted = b_rc == 0

    return {
        "repo": proj["name"],
        "path": str(wt_path),
        "branch": branch_name,
        "status": "removed",
        "branch_deleted": branch_deleted,
    }
