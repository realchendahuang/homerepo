"""Cross-repo Agent Skills four-bucket audit (shared / duplicate / repo-specific / installed).

Inspired by the Home Repo Pattern's Step 2 inventory, adapted for HomeRepo Meta Workspace:
- Symlinks pointing to the same realpath are recognized as converged single sources (never false duplicates).
- Auto-generated 1:1 project skills (`managed_by: homerepo`) are excluded from noise.
- Real duplicate copies across repos/user dirs are hashed to distinguish identical copies from diverged drift.
"""

from __future__ import annotations

import datetime
import hashlib
import os
from pathlib import Path

from .config import REPO_ROOT
from .skills import default_skills_dir

_SKIP_DIR_NAMES = {".git", "__pycache__", "node_modules", ".venv", ".pytest_cache"}
_SKIP_FILE_NAMES = {".DS_Store", "Thumbs.db"}


def _is_homerepo_managed_project_skill(skill_dir: Path) -> bool:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return False
    try:
        head = skill_md.read_text(encoding="utf-8", errors="replace")[:800]
    except OSError:
        return False
    return "managed_by: homerepo" in head


def _hash_skill_dir(real_dir: Path) -> tuple[str, int, float]:
    """Return (sha256_prefix, skill_md_bytes, latest_mtime) for a resolved skill directory."""
    h = hashlib.sha256()
    skill_md = real_dir / "SKILL.md"
    md_bytes = 0
    latest_mtime = 0.0
    try:
        st = skill_md.stat()
        md_bytes = st.st_size
        latest_mtime = st.st_mtime
    except OSError:
        pass

    files: list[Path] = []
    for root, dirs, filenames in os.walk(real_dir):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIR_NAMES)
        for fn in sorted(filenames):
            if fn in _SKIP_FILE_NAMES:
                continue
            files.append(Path(root) / fn)

    for fp in files:
        try:
            rel = fp.relative_to(real_dir).as_posix()
            st = fp.stat()
            if st.st_mtime > latest_mtime:
                latest_mtime = st.st_mtime
            # Cap single file read at 256KB to stay fast even if a skill carries media/assets
            data = fp.read_bytes()[:262144]
            h.update(rel.encode("utf-8"))
            h.update(b"\x00")
            h.update(data)
            h.update(b"\x00")
        except OSError:
            continue

    return h.hexdigest()[:16], md_bytes, latest_mtime


def _short_path(p: Path, home_dir: Path | None = None) -> str:
    home = (home_dir or Path.home()).expanduser().resolve()
    raw = str(p)
    home_str = str(home).rstrip("/")
    if raw.startswith(home_str + "/"):
        return "~/" + raw[len(home_str) + 1 :]
    return raw


def _scan_skills_parent(
    parent: Path,
    *,
    scope: str,
    owner: str,
    include_managed: bool = False,
) -> list[dict]:
    if not parent.is_dir():
        return []
    found: list[dict] = []
    try:
        children = sorted(parent.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []

    for child in children:
        if child.name.startswith("."):
            continue
        if not child.is_dir():
            continue
        skill_md = child / "SKILL.md"
        if not skill_md.is_file():
            continue
        if not include_managed and _is_homerepo_managed_project_skill(child):
            continue
        try:
            resolved = child.resolve(strict=True)
        except OSError:
            continue
        found.append(
            {
                "name": child.name,
                "entry_path": child,
                "realpath": resolved,
                "is_symlink": child.is_symlink(),
                "scope": scope,  # "workspace" | "repo" | "user"
                "owner": owner,
            }
        )
    return found


def audit_skills(
    projects: list[dict],
    data_dir: Path,
    *,
    repo_root: Path | None = None,
    home_dir: Path | None = None,
    include_user_dirs: bool = True,
) -> dict:
    """Audit skills across Meta Workspace, managed repos, and user-level skill folders.

    Classifies every non-generated skill into exactly one of four buckets:
    - `shared`: single real source hosted in or symlink-converged with Meta Workspace
    - `duplicate`: >= 2 distinct real copies of the same skill name (identical or diverged)
    - `repo_specific`: single real source living inside one managed repo
    - `installed`: single real source living only in user-level skill directories
    """
    home = (home_dir or Path.home()).expanduser().resolve()
    ws_skills_dir = default_skills_dir(repo_root=repo_root, data_dir=data_dir)
    homerepo_core_skill = ((repo_root or REPO_ROOT).resolve() / "skill").resolve()

    occurrences: list[dict] = []

    # 1. Meta Workspace shared skills
    occurrences.extend(
        _scan_skills_parent(ws_skills_dir, scope="workspace", owner="homerepo")
    )

    # 2. Managed project repos (.agents/skills & .claude/skills)
    seen_repo_roots: set[Path] = set()
    for p in projects:
        rp = Path(p["path"]).expanduser()
        try:
            rp_resolved = rp.resolve()
        except OSError:
            continue
        if rp_resolved in seen_repo_roots or not rp_resolved.is_dir():
            continue
        seen_repo_roots.add(rp_resolved)
        for sub in (".agents/skills", ".claude/skills"):
            occurrences.extend(
                _scan_skills_parent(rp_resolved / sub, scope="repo", owner=str(p["name"]))
            )

    # 3. User-level skill directories
    if include_user_dirs:
        user_parents = [
            (home / ".agents" / "skills", "~/.agents/skills"),
            (home / ".claude" / "skills", "~/.claude/skills"),
            (home / ".gemini" / "config" / "skills", "~/.gemini/config/skills"),
            (home / ".codex" / "skills", "~/.codex/skills"),
            (home / ".pi" / "agent" / "skills", "~/.pi/agent/skills"),
        ]
        for up, label in user_parents:
            occurrences.extend(_scan_skills_parent(up, scope="user", owner=label))

    # Group by skill name (case-insensitive key, preserve display name)
    by_name: dict[str, list[dict]] = {}
    for occ in occurrences:
        key = occ["name"].lower()
        by_name.setdefault(key, []).append(occ)

    shared: list[dict] = []
    duplicate: list[dict] = []
    repo_specific: list[dict] = []
    installed: list[dict] = []

    for key in sorted(by_name.keys()):
        occs = by_name[key]
        display_name = occs[0]["name"]

        # Group occurrences by resolved realpath so valid symlinks collapse to one physical source
        by_real: dict[Path, list[dict]] = {}
        for o in occs:
            by_real.setdefault(o["realpath"], []).append(o)

        if len(by_real) >= 2:
            copies: list[dict] = []
            hashes: set[str] = set()
            for rpath, r_occs in sorted(by_real.items(), key=lambda kv: str(kv[0])):
                digest, md_bytes, latest_mtime = _hash_skill_dir(rpath)
                hashes.add(digest)
                mtime_iso = (
                    datetime.datetime.fromtimestamp(latest_mtime).strftime("%Y-%m-%d %H:%M")
                    if latest_mtime > 0
                    else ""
                )
                scopes = sorted({o["scope"] for o in r_occs})
                owners = sorted({o["owner"] for o in r_occs})
                copies.append(
                    {
                        "realpath": str(rpath),
                        "display_path": _short_path(rpath, home_dir=home),
                        "hash": digest,
                        "skill_md_bytes": md_bytes,
                        "mtime": latest_mtime,
                        "mtime_iso": mtime_iso,
                        "scopes": scopes,
                        "owners": owners,
                        "entries": [_short_path(o["entry_path"], home_dir=home) for o in r_occs],
                    }
                )
            copies.sort(key=lambda c: (-c["mtime"], c["display_path"]))
            status = "identical" if len(hashes) == 1 else "diverged"
            duplicate.append(
                {
                    "name": display_name,
                    "status": status,
                    "copy_count": len(copies),
                    "newest_path": copies[0]["display_path"],
                    "copies": copies,
                }
            )
            continue

        # Single physical realpath
        rpath, r_occs = next(iter(by_real.items()))
        scopes = {o["scope"] for o in r_occs}
        owners = sorted({o["owner"] for o in r_occs})
        entries = [_short_path(o["entry_path"], home_dir=home) for o in r_occs]
        record = {
            "name": display_name,
            "realpath": str(rpath),
            "display_path": _short_path(rpath, home_dir=home),
            "scopes": sorted(scopes),
            "owners": owners,
            "entries": entries,
            "symlinked": any(o["is_symlink"] for o in r_occs),
        }

        if "workspace" in scopes or rpath == homerepo_core_skill:
            shared.append(record)
        elif "repo" in scopes:
            repo_specific.append(record)
        else:
            installed.append(record)

    # Sort duplicates: diverged first, then by name
    duplicate.sort(key=lambda d: (0 if d["status"] == "diverged" else 1, d["name"].lower()))

    diverged_count = sum(1 for d in duplicate if d["status"] == "diverged")
    identical_count = sum(1 for d in duplicate if d["status"] == "identical")

    return {
        "summary": {
            "total": len(shared) + len(duplicate) + len(repo_specific) + len(installed),
            "shared": len(shared),
            "duplicate": len(duplicate),
            "duplicate_diverged": diverged_count,
            "duplicate_identical": identical_count,
            "repo_specific": len(repo_specific),
            "installed": len(installed),
        },
        "shared": shared,
        "duplicate": duplicate,
        "repo_specific": repo_specific,
        "installed": installed,
    }


def format_skills_audit(report: dict) -> str:
    s = report["summary"]
    lines = [
        "# HomeRepo Skills Audit (Four-Bucket Inventory)",
        (
            f"Total {s['total']} non-generated skill(s) · "
            f"shared={s['shared']} · duplicate={s['duplicate']} "
            f"(diverged={s['duplicate_diverged']}, identical={s['duplicate_identical']}) · "
            f"repo-specific={s['repo_specific']} · installed={s['installed']}"
        ),
    ]

    if report["duplicate"]:
        lines.append(f"\n## 1. Duplicate (Action Recommended) [{len(report['duplicate'])}]")
        for item in report["duplicate"]:
            tag = "DIVERGED" if item["status"] == "diverged" else "IDENTICAL"
            lines.append(
                f"- **[{tag}] {item['name']}** ({item['copy_count']} distinct copies; newest: `{item['newest_path']}`)"
            )
            for c in item["copies"]:
                owners = ", ".join(c["owners"])
                lines.append(
                    f"    - `{c['display_path']}`  (hash `{c['hash']}`, {c['skill_md_bytes']}B, {c['mtime_iso'] or '—'}, owners: {owners})"
                )
    else:
        lines.append("\n## 1. Duplicate [0]\n- CLEAN — no duplicate skill copies across repos or user directories.")

    if report["shared"]:
        lines.append(f"\n## 2. Shared in Meta Workspace [{len(report['shared'])}]")
        for item in report["shared"]:
            sym = " (symlink-converged)" if item["symlinked"] else ""
            lines.append(f"- **{item['name']}**{sym} -> `{item['display_path']}`")

    if report["repo_specific"]:
        lines.append(f"\n## 3. Repo-Specific [{len(report['repo_specific'])}]")
        for item in report["repo_specific"]:
            owners = ", ".join(item["owners"])
            lines.append(f"- **{item['name']}** ({owners}) -> `{item['display_path']}`")

    if report["installed"]:
        lines.append(f"\n## 4. User-Installed [{len(report['installed'])}]")
        for item in report["installed"][:20]:
            owners = ", ".join(item["owners"])
            lines.append(f"- **{item['name']}** ({owners}) -> `{item['display_path']}`")
        if len(report["installed"]) > 20:
            lines.append(f"- ... (+{len(report['installed']) - 20} more; use `--json` for full list)")

    return "\n".join(lines)
