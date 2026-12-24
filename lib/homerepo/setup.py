"""Idempotent bootstrap, self-healing symlinks, global gitignore, and pre-commit guardrails."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from .config import REPO_ROOT
from .doctor import check_global_gitignore
from .utils import atomic_write_text

_HOOK_MARKER = "# homerepo-pre-commit"
_PRE_COMMIT_SCRIPT = (
    "#!/usr/bin/env bash\n"
    f"{_HOOK_MARKER} — guard against committing secrets, key files, or derived cache\n"
    "set -euo pipefail\n"
    'REPO_ROOT="$(git rev-parse --show-toplevel)"\n'
    'exec python3 "$REPO_ROOT/bin/homerepo" doctor --secrets-only\n'
)


def _ensure_symlink(link_path: Path, target_path: Path, *, dry_run: bool) -> tuple[str, str]:
    """Ensure link_path is a symlink pointing to target_path without clobbering real files."""
    expected = target_path.resolve()
    if link_path.is_symlink():
        try:
            if link_path.resolve() == expected:
                return "ok", f"already linked -> {expected}"
        except OSError:
            pass
        if dry_run:
            return "would_update", f"would relink -> {expected}"
        link_path.unlink(missing_ok=True)
        link_path.symlink_to(expected)
        return "updated", f"relinked -> {expected}"

    if link_path.exists():
        return "conflict", f"non-symlink already exists at {link_path}"

    if dry_run:
        return "would_create", f"would link -> {expected}"
    link_path.parent.mkdir(parents=True, exist_ok=True)
    link_path.symlink_to(expected)
    return "created", f"linked -> {expected}"


def _ensure_global_homerepo_ignore(*, dry_run: bool, home_dir: Path | None = None) -> tuple[str, Path, str]:
    ok, ignore_path, source = check_global_gitignore(home_dir=home_dir)
    if ok:
        return "ok", ignore_path, f"already ignores .homerepo/ ({source})"

    if dry_run:
        verb = "append '.homerepo/' to" if ignore_path.is_file() else "create with '.homerepo/' at"
        return "would_update", ignore_path, f"would {verb} {ignore_path} ({source})"

    existing = ""
    if ignore_path.is_file():
        existing = ignore_path.read_text(encoding="utf-8", errors="replace")
    if existing and not existing.endswith("\n"):
        existing += "\n"
    if not existing:
        existing = "# Global gitignore (managed by HomeRepo)\n"
    atomic_write_text(ignore_path, existing + ".homerepo/\n")
    return "updated", ignore_path, f"added '.homerepo/' to {ignore_path} ({source})"


def _ensure_pre_commit_hook(repo_root: Path, *, dry_run: bool) -> tuple[str, Path, str]:
    git_dir = repo_root / ".git"
    hook_path = git_dir / "hooks" / "pre-commit"
    if not git_dir.is_dir():
        return "skipped", hook_path, "not a git repository"

    if hook_path.is_file():
        try:
            content = hook_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return "conflict", hook_path, f"unreadable existing hook ({exc})"
        if _HOOK_MARKER in content:
            if content == _PRE_COMMIT_SCRIPT and os.access(hook_path, os.X_OK):
                return "ok", hook_path, "homerepo pre-commit hook already installed"
            if dry_run:
                return "would_update", hook_path, "would update homerepo pre-commit hook"
            atomic_write_text(hook_path, _PRE_COMMIT_SCRIPT)
            hook_path.chmod(hook_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            return "updated", hook_path, "updated homerepo pre-commit hook"
        return "conflict", hook_path, "custom pre-commit hook already exists (kept untouched)"

    if dry_run:
        return "would_create", hook_path, "would install homerepo pre-commit hook"
    atomic_write_text(hook_path, _PRE_COMMIT_SCRIPT)
    hook_path.chmod(hook_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return "created", hook_path, "installed homerepo pre-commit hook"


def run_setup(
    *,
    dry_run: bool = False,
    install_hooks: bool = False,
    alias_hr: bool = False,
    json_output: bool = False,
    home_dir: Path | None = None,
    repo_root: Path | None = None,
) -> int:
    """Idempotently install/heal HomeRepo CLI symlink, global gitignore, skill symlinks, and optional git hook."""
    home = (home_dir or Path.home()).expanduser().resolve()
    repo = (repo_root or REPO_ROOT).resolve()
    actions: list[dict] = []
    conflicts = 0

    # 1. CLI symlink (~/.local/bin/homerepo -> <repo>/bin/homerepo)
    cli_link = home / ".local" / "bin" / "homerepo"
    cli_status, cli_detail = _ensure_symlink(cli_link, repo / "bin" / "homerepo", dry_run=dry_run)
    if cli_status == "conflict":
        conflicts += 1
    actions.append({"step": "cli_link", "target": str(cli_link), "status": cli_status, "detail": cli_detail})

    if alias_hr:
        hr_link = home / ".local" / "bin" / "hr"
        hr_status, hr_detail = _ensure_symlink(hr_link, repo / "bin" / "homerepo", dry_run=dry_run)
        if hr_status == "conflict":
            conflicts += 1
        actions.append({"step": "cli_alias_hr", "target": str(hr_link), "status": hr_status, "detail": hr_detail})

    # 2. Global gitignore (.homerepo/)
    gi_status, gi_path, gi_detail = _ensure_global_homerepo_ignore(dry_run=dry_run, home_dir=home)
    actions.append({"step": "global_gitignore", "target": str(gi_path), "status": gi_status, "detail": gi_detail})

    # 3. Unified skill hub (~/.agents/skills/homerepo -> <repo>/skill) + bridges for installed CLI hosts
    skill_src = repo / "skill"
    hub_link = home / ".agents" / "skills" / "homerepo"
    hub_st, hub_detail = _ensure_symlink(hub_link, skill_src, dry_run=dry_run)
    if hub_st == "conflict":
        conflicts += 1
    actions.append(
        {
            "step": "skill_link",
            "target": str(hub_link),
            "label": "~/.agents/skills/homerepo",
            "status": hub_st,
            "detail": hub_detail,
        }
    )

    bridge_target = hub_link if (not dry_run and hub_link.exists()) else skill_src
    bridge_hosts = [
        ("~/.gemini/config/skills/homerepo", home / ".gemini" / "config" / "skills"),
        ("~/.claude/skills/homerepo", home / ".claude" / "skills"),
        ("~/.codex/skills/homerepo", home / ".codex" / "skills"),
        ("~/.pi/agent/skills/homerepo", home / ".pi" / "agent" / "skills"),
    ]
    for label, parent in bridge_hosts:
        if not parent.is_dir():
            actions.append(
                {
                    "step": "skill_link",
                    "target": str(parent / "homerepo"),
                    "label": label,
                    "status": "skipped",
                    "detail": "host skills directory absent",
                }
            )
            continue
        # If link already resolves to skill_src (either directly or via ~/.agents/skills/homerepo), keep as ok
        link_path = parent / "homerepo"
        if link_path.is_symlink():
            try:
                if link_path.resolve() == skill_src.resolve():
                    actions.append(
                        {
                            "step": "skill_link",
                            "target": str(link_path),
                            "label": label,
                            "status": "ok",
                            "detail": f"already linked -> {link_path.readlink()}",
                        }
                    )
                    continue
            except OSError:
                pass
        if dry_run:
            st, detail = _ensure_symlink(link_path, hub_link if hub_link.exists() else skill_src, dry_run=True)
        else:
            if link_path.is_symlink():
                link_path.unlink(missing_ok=True)
            if link_path.exists():
                st, detail = "conflict", f"non-symlink already exists at {link_path}"
            else:
                link_path.symlink_to(bridge_target)
                st, detail = "created", f"bridged -> {bridge_target}"
        if st == "conflict":
            conflicts += 1
        actions.append(
            {
                "step": "skill_link",
                "target": str(link_path),
                "label": label,
                "status": st,
                "detail": detail,
            }
        )

    # 4. Optional pre-commit leak-guard hook
    if install_hooks:
        hk_status, hk_path, hk_detail = _ensure_pre_commit_hook(repo, dry_run=dry_run)
        if hk_status == "conflict":
            conflicts += 1
        actions.append({"step": "pre_commit_hook", "target": str(hk_path), "status": hk_status, "detail": hk_detail})

    payload = {
        "repo": str(repo),
        "home": str(home),
        "dry_run": dry_run,
        "conflicts": conflicts,
        "actions": actions,
    }
    if json_output:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if conflicts else 0

    mode = " [dry-run]" if dry_run else ""
    print(f"HomeRepo setup{mode}: repo={repo}")
    for act in actions:
        tag = act["status"].upper()
        name = act.get("label") or act["step"]
        print(f"  [{tag}] {name}: {act['detail']}")
    if conflicts:
        print(f"Result: {conflicts} conflict(s) require manual resolution")
        return 1
    print("Result: SETUP OK")
    return 0
