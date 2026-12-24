"""Read-only, zero-LLM whole-machine cockpit report for HomeRepo."""

from __future__ import annotations

import datetime
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Callable

from .config import (
    DEFAULT_DATA_DIR,
    REPO_ROOT,
    load_config,
)
from .scanner import load_index_cache, scan_projects
from .tidy import build_tidy_report
from .utils import sh_git

DEFAULT_MIN_FREE_GIB = 50.0
DEFAULT_MAX_USED_PCT = 85.0
DEFAULT_DISK_PATHS = ("/", "/System/Volumes/Data") if sys.platform == "darwin" else ("/",)
LEGACY_SSH_MARKERS: tuple[str, ...] = ()
REQUIRED_SSH_DOCS: tuple[str, ...] = ()

_SSH_SKIP_DIRS = {
    "secrets",
    "backups",
    "backup",
    "archive",
    "keys",
    "agent",
    ".git",
    "__pycache__",
    ".wrangler",
}
_SSH_SKIP_TOP_DIRS = {"guests"}
_SSH_SKIP_KEY_ENDINGS = ("_ed25519", "_rsa", "_ecdsa", "_dsa", "_ed25519.pub", "_rsa.pub", "_ecdsa.pub", "_dsa.pub")
_SSH_SKIP_EXACT_FILES = {
    ".ds_store",
    "authorized_keys",
    "known_hosts",
    "known_hosts.old",
    ".env",
}
_SSH_SKIP_SUFFIXES = {
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".crt",
    ".der",
    ".bak",
    ".old",
    ".orig",
    ".tmp",
    ".sock",
    ".gz",
    ".zip",
    ".tar",
    ".tgz",
    ".png",
    ".jpg",
    ".jpeg",
    ".pdf",
    ".bin",
}
_SSH_SKIP_NAME_SUBSTRINGS = (
    "secret",
    "token",
    "credential",
    "password",
    "passwd",
    "private",
    "backup",
    ".bak",
)
_SSH_MAX_SCAN_BYTES = 512 * 1024

_HOME_STANDARD_NAMES = {
    "applications",
    "desktop",
    "documents",
    "downloads",
    "library",
    "movies",
    "music",
    "pictures",
    "public",
    "google drive",
    "onedrive",
    "orbstack",
    "virtual machines.localized",
    "code",
    "homerepo",
    "go",
    "tools",
    "projects",
    "models",
    "memory",
    "orbital",
    "wechatprojects",
}
_HOME_EXACT_SUSPICIOUS = {
    "default-workspace": "orphan-looking workspace dir",
    "test.txt": "stray test file",
    "untitled": "untitled item",
    "new folder": "default temp folder",
}
_HOME_SUSPICIOUS_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"backup|bak", re.I), "backup-named item"),
    (re.compile(r"(?:^|[-_.])(tmp|temp)(?:$|[-_.])", re.I), "temp-named item"),
    (re.compile(r"(?:^|[-_.])diag(?:$|[-_.])", re.I), "diagnostic output"),
    (re.compile(r"(?:^|[-_.])old(?:$|[-_.])", re.I), "old/archived item"),
    (re.compile(r"(?:^|[-_.])copy(?:$|[-_.])", re.I), "copy-named item"),
    (re.compile(r"orphan", re.I), "orphan-named item"),
    (re.compile(r"scratch", re.I), "scratch item"),
)
_HOME_SUSPICIOUS_SUFFIXES = {".tmp", ".bak", ".old", ".log"}


def format_bytes(num_bytes: int | float) -> str:
    value = float(max(0, num_bytes))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024.0 or unit == "TiB":
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TiB"


def _has_weird_filename(raw: str) -> bool:
    if "|" in raw:
        return True
    for ch in raw:
        code = ord(ch)
        if code < 32 or code == 127:
            return True
    return False


def check_disk_usage(
    paths: tuple[str, ...] | None = None,
    *,
    min_free_gib: float = DEFAULT_MIN_FREE_GIB,
    max_used_pct: float = DEFAULT_MAX_USED_PCT,
    usage_fn: Callable[[str], object] | None = None,
) -> list[dict]:
    """Inspect disk usage for configured mount paths (read-only)."""
    targets = paths if paths is not None else DEFAULT_DISK_PATHS
    get_usage = usage_fn or shutil.disk_usage
    results: list[dict] = []

    for p in targets:
        if p != "/" and usage_fn is None and not os.path.exists(p):
            continue
        try:
            du = get_usage(p)
            total = int(du.total)  # type: ignore[attr-defined]
            used = int(du.used)  # type: ignore[attr-defined]
            free = int(du.free)  # type: ignore[attr-defined]
        except OSError as exc:
            results.append(
                {
                    "path": p,
                    "error": str(exc),
                    "warning": True,
                    "warnings": [f"disk {p}: unreadable ({exc})"],
                }
            )
            continue

        used_pct = round((used / total) * 100.0, 1) if total > 0 else 0.0
        free_gib = free / (1024.0 ** 3)
        item_warnings: list[str] = []
        if free_gib < min_free_gib:
            item_warnings.append(f"disk {p}: free {free_gib:.1f} GiB < {min_free_gib:.0f} GiB threshold")
        if used_pct > max_used_pct:
            item_warnings.append(f"disk {p}: used {used_pct:.1f}% > {max_used_pct:.0f}% threshold")

        results.append(
            {
                "path": p,
                "total_bytes": total,
                "used_bytes": used,
                "free_bytes": free,
                "total_human": format_bytes(total),
                "used_human": format_bytes(used),
                "free_human": format_bytes(free),
                "used_pct": used_pct,
                "warning": bool(item_warnings),
                "warnings": item_warnings,
            }
        )
    return results


def parse_launchctl_output(output: str) -> dict:
    """Parse `launchctl list` output into non-Apple running count and non-zero exit alerts."""
    total = 0
    running = 0
    alerts: list[dict] = []

    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(None, 2)
        if len(parts) != 3:
            continue
        pid_raw, status_raw, label = parts
        if pid_raw.upper() == "PID" and label.lower() == "label":
            continue
        if label.startswith("com.apple.") or label.startswith("application.com.apple."):
            continue

        total += 1
        if pid_raw.isdigit() and int(pid_raw) > 0:
            running += 1

        if status_raw != "-":
            try:
                exit_code = int(status_raw)
            except ValueError:
                exit_code = None
            if exit_code is not None and exit_code != 0:
                alerts.append(
                    {
                        "label": label,
                        "pid": pid_raw,
                        "exit_code": exit_code,
                    }
                )

    alerts.sort(key=lambda x: x["label"].lower())
    return {
        "available": True,
        "error": "",
        "total": total,
        "running": running,
        "idle": max(0, total - running),
        "alerts": alerts,
    }


def check_launchagents(*, output: str | None = None) -> dict:
    """Query `launchctl list` on macOS (or parse provided mock output) gracefully."""
    if output is not None:
        return parse_launchctl_output(output)
    if sys.platform != "darwin":
        return {
            "available": False,
            "skipped": True,
            "error": "macOS-only (skipped on this OS)",
            "total": 0,
            "running": 0,
            "idle": 0,
            "alerts": [],
        }
    try:
        res = subprocess.run(
            ["launchctl", "list"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        return {
            "available": False,
            "error": str(exc),
            "total": 0,
            "running": 0,
            "idle": 0,
            "alerts": [],
        }

    if res.returncode != 0:
        err = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
        return {
            "available": False,
            "error": err,
            "total": 0,
            "running": 0,
            "idle": 0,
            "alerts": [],
        }
    return parse_launchctl_output(res.stdout)


def _should_skip_ssh_scan_file(filename: str, rel_parts: tuple[str, ...]) -> bool:
    if len(rel_parts) >= 2 and rel_parts[0].lower() in _SSH_SKIP_TOP_DIRS:
        return True
    for part in rel_parts[:-1]:
        if part.lower() in _SSH_SKIP_DIRS:
            return True
    low = filename.lower()
    if low in _SSH_SKIP_EXACT_FILES:
        return True
    if low.startswith(("id_", "cm-", ".env.", "known_hosts")):
        return True
    if low.endswith(_SSH_SKIP_KEY_ENDINGS):
        return True
    if any(tok in low for tok in _SSH_SKIP_NAME_SUBSTRINGS):
        return True
    suffix = Path(low).suffix
    if suffix in _SSH_SKIP_SUFFIXES:
        return True
    return False


def check_ssh_control_plane(
    ssh_dir: Path | None = None,
    *,
    legacy_markers: tuple[str, ...] = LEGACY_SSH_MARKERS,
) -> dict:
    """Inspect ~/.ssh control-plane metadata & active non-secret docs (never reads keys/secrets/backups)."""
    root = (ssh_dir or (Path.home() / ".ssh")).expanduser()
    if not root.is_dir():
        return {
            "path": str(root),
            "exists": False,
            "total_bytes": 0,
            "total_human": "0 B",
            "weird_filenames": [],
            "docs_present": {doc: False for doc in REQUIRED_SSH_DOCS},
            "missing_docs": list(REQUIRED_SSH_DOCS),
            "legacy_hits": [],
            "scanned_files": 0,
        }

    total_bytes = 0
    weird_filenames: list[str] = []
    legacy_hits: list[dict] = []
    scanned_files = 0

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root)
        rel_dir_parts = () if rel_dir == Path(".") else rel_dir.parts

        for dname in dirnames:
            rel_d = "/".join((*rel_dir_parts, dname))
            if _has_weird_filename(dname):
                weird_filenames.append(repr(rel_d))

        for fname in filenames:
            rel_parts = (*rel_dir_parts, fname)
            rel_posix = "/".join(rel_parts)
            if _has_weird_filename(fname):
                weird_filenames.append(repr(rel_posix))

            fpath = Path(dirpath) / fname
            try:
                st = os.lstat(fpath)
            except OSError:
                continue

            if stat.S_ISREG(st.st_mode):
                total_bytes += st.st_size
            else:
                # Never open sockets, FIFOs, symlinks, or device nodes.
                continue

            if _should_skip_ssh_scan_file(fname, rel_parts):
                continue
            if st.st_size > _SSH_MAX_SCAN_BYTES:
                continue

            try:
                raw = fpath.read_bytes()
            except OSError:
                continue
            if b"\x00" in raw:
                continue

            scanned_files += 1
            text = raw.decode("utf-8", errors="replace")
            for marker in legacy_markers:
                cnt = text.count(marker)
                if cnt > 0:
                    legacy_hits.append({"path": rel_posix, "marker": marker, "count": cnt})

    docs_present = {doc: (root / doc).is_file() for doc in REQUIRED_SSH_DOCS}
    missing_docs = [doc for doc, ok in docs_present.items() if not ok]
    weird_filenames.sort()
    legacy_hits.sort(key=lambda x: (x["path"].lower(), x["marker"]))

    return {
        "path": str(root),
        "exists": True,
        "total_bytes": total_bytes,
        "total_human": format_bytes(total_bytes),
        "weird_filenames": weird_filenames,
        "docs_present": docs_present,
        "missing_docs": missing_docs,
        "legacy_hits": legacy_hits,
        "scanned_files": scanned_files,
    }


def check_homerepo_self(repo_root: Path | None = None) -> dict:
    """Inspect HomeRepo repo self-status (dirty count, remote presence, ahead count)."""
    root = (repo_root or REPO_ROOT).resolve()
    is_git = (root / ".git").exists()
    if not is_git:
        return {
            "path": str(root),
            "is_git": False,
            "branch": "",
            "dirty": False,
            "dirty_count": 0,
            "has_remote": False,
            "remotes": [],
            "remote_warning": True,
            "ahead": 0,
        }

    branch = sh_git(["rev-parse", "--abbrev-ref", "HEAD"], root)
    porcelain = sh_git(["status", "--porcelain"], root)
    dirty_lines = [ln for ln in porcelain.splitlines() if ln.strip()]
    remote_v = sh_git(["remote", "-v"], root)
    remotes = sorted({ln.split()[0] for ln in remote_v.splitlines() if ln.strip()})
    has_remote = bool(remotes)

    ahead = 0
    if has_remote:
        ahead_raw = sh_git(["rev-list", "--count", "@{u}..HEAD"], root)
        if ahead_raw.isdigit():
            ahead = int(ahead_raw)

    return {
        "path": str(root),
        "is_git": True,
        "branch": branch,
        "dirty": bool(dirty_lines),
        "dirty_count": len(dirty_lines),
        "has_remote": has_remote,
        "remotes": remotes,
        "remote_warning": not has_remote,
        "ahead": ahead,
    }


def check_home_radar(home_dir: Path | None = None) -> dict:
    """Read-only scan of top-level ~/ for suspicious temp/backup/orphan-looking entries."""
    home = (home_dir or Path.home()).expanduser()
    if not home.is_dir():
        return {"home": str(home), "candidates": [], "count": 0}

    candidates: list[dict] = []
    try:
        entries = sorted(home.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return {"home": str(home), "candidates": [], "count": 0}

    for entry in entries:
        name = entry.name
        if name.startswith("."):
            continue
        low = name.lower()
        if low in _HOME_STANDARD_NAMES:
            continue

        reason = _HOME_EXACT_SUSPICIOUS.get(low, "")
        if not reason:
            for pat, label in _HOME_SUSPICIOUS_PATTERNS:
                if pat.search(name):
                    reason = label
                    break
        if not reason and entry.suffix.lower() in _HOME_SUSPICIOUS_SUFFIXES:
            reason = f"temp/log suffix ({entry.suffix})"
        if not reason:
            continue

        try:
            st = os.lstat(entry)
            if stat.S_ISLNK(st.st_mode):
                kind = "symlink"
            elif stat.S_ISDIR(st.st_mode):
                kind = "dir"
            else:
                kind = "file"
        except OSError:
            kind = "unknown"

        candidates.append({"name": name, "kind": kind, "reason": reason})

    return {"home": str(home), "candidates": candidates, "count": len(candidates)}


def _extract_tidy_summary(tidy_report: dict | None, *, cached: bool = False) -> dict | None:
    if not tidy_report:
        return None
    s = tidy_report.get("summary") or {}
    return {
        "total_projects": int(s.get("total_projects", 0)),
        "dirty_total": int(s.get("dirty_total", 0)),
        "stale_dirty": int(s.get("stale_dirty", 0)),
        "unpushed": int(s.get("unpushed", 0)),
        "no_remote": int(s.get("no_remote", 0)),
        "stale_asks": int(s.get("stale_asks", 0)),
        "state_over_limit": int(s.get("state_over_limit", 0)),
        "state_missing_active": int(s.get("state_missing_active", 0)),
        "cold_repos": int(s.get("cold_repos", 0)),
        "actionable_count": int(s.get("actionable_count", 0)),
        "cached": bool(cached or tidy_report.get("cached", False)),
    }


def build_status_report(
    *,
    data_dir: Path | None = None,
    cfg: dict | None = None,
    repo_root: Path | None = None,
    home_dir: Path | None = None,
    ssh_dir: Path | None = None,
    disk_paths: tuple[str, ...] | None = None,
    disk_usage_fn: Callable[[str], object] | None = None,
    launchctl_output: str | None = None,
    tidy_report: dict | None = None,
    live: bool = False,
    min_free_gib: float = DEFAULT_MIN_FREE_GIB,
    max_used_pct: float = DEFAULT_MAX_USED_PCT,
    today: datetime.date | None = None,
) -> dict:
    """Assemble the complete read-only whole-machine cockpit report."""
    ref_today = today or datetime.date.today()
    disk = check_disk_usage(
        disk_paths,
        min_free_gib=min_free_gib,
        max_used_pct=max_used_pct,
        usage_fn=disk_usage_fn,
    )
    launchagents = check_launchagents(output=launchctl_output)
    ssh_health = check_ssh_control_plane(ssh_dir=ssh_dir)
    homerepo_self = check_homerepo_self(repo_root=repo_root)
    home_radar = check_home_radar(home_dir=home_dir)

    used_cache = False
    if tidy_report is None:
        resolved_data = data_dir if data_dir is not None else DEFAULT_DATA_DIR
        active_cfg = cfg
        if active_cfg is None and (resolved_data / "homerepo.json").is_file():
            active_cfg = load_config(resolved_data)
        if active_cfg is not None:
            cached_res = None if live else load_index_cache(resolved_data, active_cfg)
            if cached_res is not None:
                projects, open_asks = cached_res
                used_cache = True
            else:
                projects, open_asks = scan_projects(active_cfg, include_state_full=False)
            tidy_report = build_tidy_report(projects, open_asks, active_cfg, today=ref_today)

    tidy_summary = _extract_tidy_summary(tidy_report, cached=used_cache)

    warnings: list[str] = []
    for d in disk:
        warnings.extend(d.get("warnings") or [])
    if not launchagents["available"] and not launchagents.get("skipped"):
        warnings.append(f"launchagents: unavailable ({launchagents['error']})")
    elif launchagents["alerts"]:
        warnings.append(f"launchagents: {len(launchagents['alerts'])} non-Apple item(s) with non-zero exit code")
    if ssh_health["exists"]:
        if ssh_health["weird_filenames"]:
            warnings.append(f"ssh: {len(ssh_health['weird_filenames'])} stray/unusual filename(s)")
        if ssh_health["missing_docs"]:
            warnings.append(f"ssh: missing doc(s): {', '.join(ssh_health['missing_docs'])}")
        if ssh_health["legacy_hits"]:
            warnings.append(f"ssh: {len(ssh_health['legacy_hits'])} active file(s) reference legacy home path(s)")
    if homerepo_self["is_git"] and homerepo_self["remote_warning"]:
        warnings.append("homerepo: no git remote configured (local-only backup)")
    elif homerepo_self["ahead"] > 0:
        warnings.append(f"homerepo: {homerepo_self['ahead']} unpushed commit(s)")

    return {
        "generated_on": ref_today.isoformat(),
        "disk": disk,
        "launchagents": launchagents,
        "ssh": ssh_health,
        "homerepo": homerepo_self,
        "home_radar": home_radar,
        "tidy_summary": tidy_summary,
        "warnings": warnings,
    }


def format_status_report(report: dict, *, include_tidy: bool = True) -> str:
    """Format a whole-machine status report as readable Markdown/text."""
    lines = [f"# HomeRepo Machine Status ({report['generated_on']})"]

    # 1. Disk
    lines.append("\n## Disk")
    if not report["disk"]:
        lines.append("- (no volumes inspected)")
    for d in report["disk"]:
        if d.get("error"):
            lines.append(f"- [WARN] `{d['path']}`: {d['error']}")
            continue
        badge = "[WARN]" if d.get("warning") else "[OK]"
        lines.append(
            f"- {badge} `{d['path']}`: {d['used_human']} used / {d['total_human']} total "
            f"({d['used_pct']:.1f}% used, {d['free_human']} free)"
        )

    # 2. LaunchAgents
    la = report["launchagents"]
    lines.append("\n## LaunchAgents (non-Apple)")
    if not la["available"]:
        lines.append(f"- [WARN] unavailable: {la['error']}")
    else:
        badge = "[WARN]" if la["alerts"] else "[OK]"
        lines.append(
            f"- {badge} {la['running']} running / {la['total']} total "
            f"({len(la['alerts'])} non-zero exit alert(s))"
        )
        for alert in la["alerts"][:15]:
            lines.append(f"  - `{alert['label']}` exit={alert['exit_code']} pid={alert['pid']}")
        if len(la["alerts"]) > 15:
            lines.append(f"  - ... (+{len(la['alerts']) - 15} more)")

    # 3. ~/.ssh control plane
    ssh = report["ssh"]
    lines.append("\n## ~/.ssh Control Plane")
    if not ssh["exists"]:
        lines.append(f"- [WARN] `{ssh['path']}` not found")
    else:
        ssh_warn = bool(ssh["weird_filenames"] or ssh["missing_docs"] or ssh["legacy_hits"])
        badge = "[WARN]" if ssh_warn else "[OK]"
        lines.append(
            f"- {badge} size: {ssh['total_human']} · active files scanned: {ssh['scanned_files']}"
        )
        for doc, ok in ssh["docs_present"].items():
            lines.append(f"  - [{'OK' if ok else 'MISSING'}] `{doc}`")
        if ssh["weird_filenames"]:
            lines.append(f"  - [WARN] weird filename(s): {', '.join(ssh['weird_filenames'][:10])}")
        if ssh["legacy_hits"]:
            hit_desc = ", ".join(f"{h['path']} ({h['count']})" for h in ssh["legacy_hits"][:10])
            lines.append(f"  - [WARN] legacy path ref(s): {hit_desc}")

    # 4. ~/homerepo self-status
    db = report["homerepo"]
    lines.append("\n## HomeRepo Repo")
    if not db["is_git"]:
        lines.append(f"- [WARN] `{db['path']}` is not a git repository")
    else:
        bits = [f"branch={db['branch'] or '—'}"]
        bits.append(f"dirty ({db['dirty_count']})" if db["dirty"] else "clean")
        if db["has_remote"]:
            bits.append(f"remote={','.join(db['remotes'])}")
            if db["ahead"] > 0:
                bits.append(f"ahead {db['ahead']}")
        else:
            bits.append("no remote")
        badge = "[WARN]" if (db["remote_warning"] or db["ahead"] > 0) else "[OK]"
        lines.append(f"- {badge} {' · '.join(bits)}")

    # 5. Home radar
    hr = report["home_radar"]
    lines.append(f"\n## Home Radar ({hr['home']}, read-only)")
    if not hr["candidates"]:
        lines.append("- [OK] no suspicious top-level temp/backup/orphan items detected")
    else:
        lines.append(f"- [INFO] {hr['count']} candidate item(s) to review manually (never auto-deleted):")
        for c in hr["candidates"][:20]:
            lines.append(f"  - `{c['name']}` ({c['kind']}) — {c['reason']}")
        if hr["count"] > 20:
            lines.append(f"  - ... (+{hr['count'] - 20} more; use `--json` for full list)")

    # 6. Repo tidy summary
    ts = report.get("tidy_summary")
    if include_tidy and ts is not None:
        cache_tag = " [cached]" if ts.get("cached") else ""
        lines.append(f"\n## Repos Tidy Summary{cache_tag}")
        lines.append(
            f"- total: {ts['total_projects']} · dirty: {ts['dirty_total']} · unpushed: {ts['unpushed']} · "
            f"no-remote: {ts['no_remote']} · stale asks: {ts['stale_asks']} · "
            f"missing STATE: {ts['state_missing_active']} · over-limit STATE: {ts['state_over_limit']}"
        )

    warn_cnt = len(report["warnings"])
    if warn_cnt == 0:
        lines.append("\nResult: OK — no cockpit warnings.")
    else:
        lines.append(f"\nResult: {warn_cnt} warning(s) (read-only scan).")
    return "\n".join(lines)
